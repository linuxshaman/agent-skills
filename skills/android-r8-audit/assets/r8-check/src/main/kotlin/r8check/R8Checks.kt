package r8check

import com.android.tools.smali.dexlib2.iface.ClassDef
import com.android.tools.smali.dexlib2.iface.value.TypeEncodedValue
import org.objectweb.asm.Opcodes
import org.objectweb.asm.tree.ClassNode
import java.io.File
import java.io.Serializable

private val identifier = Regex("[A-Za-z_$][A-Za-z0-9_$]*")
private fun String.isBinaryName() = split('.').all { identifier.matches(it) }

internal data class AuditScope(
    val packages: Set<String>,
    val retrofitGson: Boolean = false,
    val parcelables: Boolean = false,
    val workers: Boolean = false,
    val routeAnnotation: String = "",
    val routeMethod: String = "",
) : Serializable {
    val routes get() = routeAnnotation.isNotEmpty()

    init {
        require(packages.isNotEmpty() && packages.all { it.isBinaryName() }) {
            "Set r8Check.packages to project package names without wildcards"
        }
        require(
            (!routes && routeMethod.isEmpty()) ||
                (routeAnnotation.isBinaryName() && identifier.matches(routeMethod))
        ) { "Configure both the route annotation binary name and the companion method" }
        require(retrofitGson || parcelables || workers || routes) {
            "Enable at least one contract in r8Check"
        }
    }
}

private const val WORKER = "androidx/work/ListenableWorker"
private const val PARCELABLE = "Landroid/os/Parcelable;"
private const val CREATOR = "Landroid/os/Parcelable\$Creator;"
private const val LOADER_CREATOR = "Landroid/os/Parcelable\$ClassLoaderCreator;"

internal data class R8Result(val summary: String, val errors: Set<String>)

internal fun verifyR8(inputs: List<File>, outputs: Set<File>, scope: AuditScope): R8Result {
    fun output(name: String) = checkNotNull(outputs.singleOrNull { it.name == name }) {
        "Expected one $name from R8, got: $outputs"
    }
    val classes = projectClasses(inputs, scope)
    val missingPackages = scope.packages.filter { prefix ->
        val path = prefix.replace('.', '/') + "/"
        classes.keys.none { it.startsWith(path) }
    }
    check(missingPackages.isEmpty()) { "No pre-R8 classes in $missingPackages" }
    val services = classes.filterValues { cls ->
        scope.retrofitGson && cls.access and Opcodes.ACC_INTERFACE != 0 &&
            cls.methods.any { it.isEndpoint() }
    }
    val names = R8Names()
    val id = names.readMapping(output("mapping.txt"), services.keys, classes.keys)
    if (scope.retrofitGson) names.readUsage(output("usage.txt"), services.keys)
    val dex = dexClasses(outputs, id)
    val errors = sortedSetOf<String>()
    val summary = mutableListOf<String>()
    fun count(label: String, value: Int) {
        summary += "$label = $value"
        if (value == 0) errors += "No $label found. Check variant, packages and enabled checks."
    }
    if (scope.retrofitGson) {
        val retrofit = RetrofitChecks(classes, dex, names, errors)
        services.values.forEach(retrofit::checkService)
        count("Retrofit endpoints", retrofit.endpoints)
        count("JSON types", retrofit.models)
    }
    if (scope.parcelables || scope.workers || scope.routes) {
        val keys = if (scope.workers) names.workerBindings.keys(dex.values) else emptySet()
        val android = AndroidChecks(classes, dex, names, keys, errors, scope)
        classes.values.forEach(android::checkClass)
        if (scope.parcelables) count("Parcelables", android.parcelables)
        if (scope.workers) count("workers", android.workers)
        if (scope.routes) count("routes", android.links)
    }
    summary += "violations = ${errors.size}"
    return R8Result(summary.joinToString(), errors)
}

internal class AndroidChecks(
    private val source: Map<String, ClassNode>,
    private val dex: Map<String, ClassDef>,
    private val names: R8Names,
    private val workerKeys: Set<String>,
    private val errors: MutableSet<String>,
    private val scope: AuditScope,
) {
    var parcelables = 0
        private set
    var workers = 0
        private set
    var links = 0
        private set
    private val link = scope.routeAnnotation.replace('.', '/')

    private fun String.inherits(parent: String): Boolean {
        if (this == parent) return true
        val cls = dex[this] ?: return false
        return cls.superclass?.inherits(parent) == true ||
            cls.interfaces.any { it.inherits(parent) }
    }

    fun checkClass(input: ClassNode) {
        val name = input.name
        val label = name.replace('/', '.')
        val cls = dex[names.descriptor(name)]
        if (scope.routes && input.visibleAnnotations.orEmpty().any { it.desc == "L$link;" }) {
            links++
            val companion = dex[names.descriptor("$name\$Companion")]
            if (cls?.annotations?.runtime(names.descriptor(link)) == null ||
                cls.annotations.runtime(names.descriptor("kotlin/Metadata")) == null ||
                cls.staticFields.none { it.name == "Companion" && it.type == companion?.type } ||
                companion == null || companion.methods.none {
                    it.name == scope.routeMethod &&
                        it.parameterTypes == listOf("Landroid/net/Uri;")
                }
            ) {
                errors += "$label: missing ${scope.routeAnnotation}, Kotlin metadata " +
                    "or Companion.${scope.routeMethod}(Uri)"
            }
        }
        val hilt = scope.workers && input.invisibleAnnotations.orEmpty().any {
            it.desc == "Landroidx/hilt/work/HiltWorker;"
        }
        if (hilt && (cls == null || cls.accessFlags and Opcodes.ACC_ABSTRACT != 0)) {
            errors += "$label: no concrete Hilt worker in DEX"
        }
        if (cls == null || cls.accessFlags and Opcodes.ACC_ABSTRACT != 0) return

        if (scope.parcelables &&
            (cls.type.inherits(PARCELABLE) || "android/os/Parcelable" in input.interfaces)
        ) {
            parcelables++
            val flags = Opcodes.ACC_PUBLIC or Opcodes.ACC_STATIC or Opcodes.ACC_FINAL
            val creator = cls.staticFields.singleOrNull { it.name == "CREATOR" }
            if (cls.type != "L$name;" || creator == null ||
                creator.accessFlags and flags != flags ||
                !(creator.type.inherits(CREATOR) || creator.type.inherits(LOADER_CREATOR))
            ) {
                errors += "$label: changed Parcelable name or missing public static final CREATOR"
            }
            val creatorClass = "$name\$Creator"
            if (creatorClass in source) {
                val owner = dex[names.descriptor(creatorClass)]?.annotations
                    ?.find { it.type == "Ldalvik/annotation/EnclosingClass;" }
                    ?.elements?.find { it.name == "value" }?.value as? TypeEncodedValue
                if (owner?.value != cls.type) {
                    errors += "$label: lost Parcelable creator owner for typed reads"
                }
            }
        }
        if (scope.workers && (hilt || cls.type.inherits(names.descriptor(WORKER)))) {
            workers++
            if (cls.type != "L$name;" || !cls.type.inherits(names.descriptor(WORKER))) {
                errors += "$label: worker name or base class changed"
            }
            if (hilt && label !in workerKeys) errors += "$label: missing Hilt worker key"
            val args = listOf(
                "Landroid/content/Context;",
                names.descriptor("androidx/work/WorkerParameters"),
            )
            val hasConstructor = cls.methods.any {
                it.name == "<init>" && it.accessFlags and Opcodes.ACC_PUBLIC != 0 &&
                    it.parameterTypes == args
            }
            if (!hilt && !hasConstructor) {
                errors += "$label: missing public Worker(Context, WorkerParameters) constructor"
            }
        }
    }
}
