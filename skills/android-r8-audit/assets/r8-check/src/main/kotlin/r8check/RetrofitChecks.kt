package r8check

import com.android.tools.smali.dexlib2.AnnotationVisibility
import com.android.tools.smali.dexlib2.iface.Annotation
import com.android.tools.smali.dexlib2.iface.ClassDef
import com.android.tools.smali.dexlib2.iface.value.ArrayEncodedValue
import com.android.tools.smali.dexlib2.iface.value.StringEncodedValue
import org.objectweb.asm.Opcodes
import org.objectweb.asm.Type
import org.objectweb.asm.signature.SignatureReader
import org.objectweb.asm.signature.SignatureVisitor
import org.objectweb.asm.signature.SignatureWriter
import org.objectweb.asm.tree.AnnotationNode
import org.objectweb.asm.tree.ClassNode
import org.objectweb.asm.tree.MethodNode

private const val HTTP = "Lretrofit2/http/"
private const val SERIALIZED = "com/google/gson/annotations/SerializedName"
private val bodyAnnotations = setOf("${HTTP}Body;", "${HTTP}Part;", "${HTTP}PartMap;")
private val verbs = setOf("GET", "POST", "PUT", "DELETE", "PATCH", "HEAD", "HTTP", "OPTIONS")

internal fun MethodNode.isEndpoint(): Boolean = visibleAnnotations.orEmpty().any {
    it.desc.startsWith(HTTP) && it.desc.removePrefix(HTTP).removeSuffix(";") in verbs
}

private fun AnnotationNode.attribute(key: String): Any? =
    values.orEmpty().chunked(2).firstOrNull { it.first() == key }?.last()

private fun Annotation.attribute(key: String) = elements.firstOrNull { it.name == key }?.value

private fun Set<Annotation>.signature(): String? {
    val parts = firstOrNull { it.type == "Ldalvik/annotation/Signature;" }?.attribute("value")
    return (parts as? ArrayEncodedValue)?.value?.joinToString("") {
        (it as StringEncodedValue).value
    }
}

internal fun Set<Annotation>.runtime(type: String) =
    firstOrNull { it.type == type && it.visibility == AnnotationVisibility.RUNTIME }

private fun String.superclassSignature(): String {
    val writer = SignatureWriter()
    SignatureReader(this).accept(object : SignatureVisitor(Opcodes.ASM9) {
        override fun visitSuperclass() = writer
    })
    return writer.toString()
}

internal class RetrofitChecks(
    private val source: Map<String, ClassNode>,
    private val dex: Map<String, ClassDef>,
    private val names: R8Names,
    private val errors: MutableSet<String>,
) {
    private val visited = mutableSetOf<String>()
    private val serialized = names.descriptor(SERIALIZED)
    val models get() = visited.size
    var endpoints = 0
        private set

    fun checkService(service: ClassNode) {
        val owner = service.name
        val api = dex[names.descriptor(owner)]
        for (method in service.methods.filter { it.isEndpoint() }) {
            val params = Type.getArgumentTypes(method.desc)
            val args = params.joinToString(",") { it.className }
            val signature = "${method.name}($args)"
            // Only skip an exact removal recorded by this variant's shrinker.
            if (names.wasRemoved(owner, signature)) continue
            val path = "${owner.replace('/', '.')}.${method.name}"
            val targetName = names.method(owner, signature)
            val expected = rewrite(method.desc)
            val target = api?.methods?.singleOrNull {
                it.name == targetName && expected == it.parameterTypes.joinToString(
                    separator = "", prefix = "(", postfix = ")${it.returnType}"
                )
            }
            if (target == null) {
                errors += "$path: missing Retrofit method in DEX ($targetName$expected)"
                continue
            }
            endpoints++
            checkAnnotations(path, method.visibleAnnotations, target.annotations)
            val body = mutableSetOf<Int>()
            target.parameters.forEachIndexed { index, param ->
                val annotations = method.visibleParameterAnnotations?.get(index).orEmpty()
                checkAnnotations("$path parameter $index", annotations, param.annotations)
                if (annotations.any { it.desc in bodyAnnotations } ||
                    params[index].descriptor == "Lkotlin/coroutines/Continuation;"
                ) {
                    body += index
                }
                val arg = params[index]
                if (arg.sort == Type.OBJECT && source[arg.internalName]?.isEnum() == true) {
                    checkModel(arg.internalName, path)
                }
            }
            val roots = mutableListOf<String>()
            val original = method.signature ?: method.desc
            val mapped = rewrite(original, roots, body)
            val actual = target.annotations.signature() ?: expected
            if (mapped == actual) {
                roots.forEach { checkModel(it, path) }
            } else {
                reportTypeChange(path, original, actual)
            }
        }
    }

    private fun checkAnnotations(
        path: String,
        original: List<AnnotationNode>?,
        actual: Set<Annotation>,
    ) {
        for (a in original.orEmpty().filter { it.desc.startsWith(HTTP) }) {
            val retained = actual.runtime(names.descriptor(Type.getType(a.desc).internalName))
            val value = a.attribute("value") as? String
            val kept = retained?.attribute("value") as? StringEncodedValue
            if (retained == null || value != null && kept?.value != value) {
                errors += "$path: lost or changed @${a.desc.removePrefix(HTTP).removeSuffix(";")}"
            }
        }
    }

    private fun checkModel(name: String, parent: String) {
        val model = source[name] ?: return
        if (!visited.add(name)) return
        val path = "$parent -> ${name.replace('/', '.')}"
        val target = dex[names.descriptor(name)]
        if (target == null) {
            errors += "$path: missing JSON type in DEX"
            return
        }
        if (model.isEnum()) {
            val constants = target.staticFields.associateBy { field ->
                val key = field.annotations.runtime(serialized)?.attribute("value")
                (key as? StringEncodedValue)?.value ?: field.name
            }
            for (field in model.fields.filter { it.access and Opcodes.ACC_ENUM != 0 }) {
                val annotation = field.visibleAnnotations?.find { it.desc == "L$SERIALIZED;" }
                val key = annotation?.attribute("value") as? String ?: field.name
                val constant = constants[key]
                if (constant == null) {
                    errors += "$path: missing enum field ${field.name}"
                } else {
                    checkJsonName(
                        "$path.${field.name}",
                        annotation,
                        constant.annotations.runtime(serialized),
                    )
                }
            }
            return
        }
        if (model.access and Opcodes.ACC_ABSTRACT == 0 &&
            target.accessFlags and Opcodes.ACC_ABSTRACT != 0
        ) {
            errors += "$path: R8 made this concrete JSON type abstract"
        }
        if (model.methods.any { it.name == "<init>" && it.desc == "()V" } &&
            target.methods.none { it.name == "<init>" && it.parameterTypes.isEmpty() }
        ) {
            errors += "$path: no-arg constructor removed, Gson defaults may change"
        }

        val fields = target.instanceFields.associateBy { field ->
            val value = field.annotations.runtime(serialized)?.attribute("value")
            (value as? StringEncodedValue)?.value ?: field.name
        }
        for (field in model.fields) {
            val skip = Opcodes.ACC_STATIC or Opcodes.ACC_TRANSIENT or Opcodes.ACC_SYNTHETIC
            if (field.access and skip != 0) continue
            val annotation = field.visibleAnnotations?.find { it.desc == "L$SERIALIZED;" }
            val key = annotation?.attribute("value") as? String ?: field.name
            val location = "$path.$key"
            val mapped = names.field(name, field.name, field.desc)
            val actual = fields[key]
            if (actual == null) {
                errors += "$location: missing JSON field (removed or renamed)"
                continue
            }
            if (actual.name != mapped) {
                errors += "$location: expected DEX field $mapped for this key, found ${actual.name}"
                continue
            }
            checkJsonName(location, annotation, actual.annotations.runtime(serialized))
            val original = field.signature ?: field.desc
            val found = actual.annotations.signature() ?: actual.type
            checkType(location, original, found)
        }
        val supertype = model.signature?.superclassSignature()
        if (supertype != null && '<' in supertype) {
            val found = target.annotations.signature()?.superclassSignature()
                ?: target.superclass ?: "Ljava/lang/Object;"
            checkType("$path superclass", supertype, found)
        } else {
            model.superName?.let { checkModel(it, path) }
        }
    }

    private fun checkType(path: String, original: String, actual: String) {
        val nested = mutableListOf<String>()
        if (rewrite(original, nested) == actual) {
            nested.forEach { checkModel(it, path) }
        } else {
            reportTypeChange(path, original, actual)
        }
    }

    private fun checkJsonName(path: String, annotation: AnnotationNode?, kept: Annotation?) {
        if (annotation == null) return
        val value = kept?.attribute("value") as? StringEncodedValue
        val aliases = (kept?.attribute("alternate") as? ArrayEncodedValue)?.value.orEmpty()
        if (value?.value != annotation.attribute("value") ||
            aliases.map { (it as StringEncodedValue).value } !=
            (annotation.attribute("alternate") as? List<*>).orEmpty()
        ) {
            errors += "$path: lost @SerializedName or its aliases"
        }
    }

    private fun rewrite(
        signature: String,
        references: MutableList<String>? = null,
        body: Set<Int> = emptySet(),
    ): String {
        val writer = object : SignatureWriter() {
            var index = 0
            var collect = true

            override fun visitParameterType(): SignatureWriter {
                collect = index++ in body
                super.visitParameterType()
                return this
            }

            override fun visitReturnType(): SignatureWriter {
                collect = true
                super.visitReturnType()
                return this
            }

            override fun visitClassType(name: String) {
                if (collect) references?.add(name)
                super.visitClassType(names.type(name))
            }
        }
        val reader = SignatureReader(signature)
        if ('(' in signature) reader.accept(writer) else reader.acceptType(writer)
        return writer.toString()
    }

    private fun reportTypeChange(path: String, original: String, actual: String) {
        errors += "$path: expected ${display(original)}, found ${display(actual)} in DEX"
    }

    private fun display(signature: String) = signature
        .replace(Regex("L([\\w/$]+)(?=[;<])")) { it.groupValues[1].replace('/', '.') }
        .replace(Regex(";(?=[^>)])"), ", ")
        .replace(";", "")

    private fun ClassNode.isEnum() = access and Opcodes.ACC_ENUM != 0
}
