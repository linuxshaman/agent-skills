package r8check

import com.android.build.api.artifact.ScopedArtifact
import com.android.build.api.variant.ApplicationAndroidComponentsExtension
import com.android.build.api.variant.ScopedArtifacts
import org.gradle.api.DefaultTask
import org.gradle.api.GradleException
import org.gradle.api.Plugin
import org.gradle.api.Project
import org.gradle.api.file.ConfigurableFileCollection
import org.gradle.api.file.Directory
import org.gradle.api.file.RegularFile
import org.gradle.api.provider.ListProperty
import org.gradle.api.provider.Property
import org.gradle.api.provider.SetProperty
import org.gradle.api.tasks.Classpath
import org.gradle.api.tasks.Input
import org.gradle.api.tasks.InputFiles
import org.gradle.api.tasks.PathSensitive
import org.gradle.api.tasks.PathSensitivity
import org.gradle.api.tasks.TaskAction
import org.gradle.kotlin.dsl.getByType
import org.gradle.kotlin.dsl.register
import org.gradle.work.DisableCachingByDefault

abstract class R8CheckExtension {
    abstract val variants: SetProperty<String>
    abstract val packages: SetProperty<String>
    abstract val retrofitGson: Property<Boolean>
    abstract val parcelables: Property<Boolean>
    abstract val workers: Property<Boolean>
    abstract val routeAnnotation: Property<String>
    abstract val routeMethod: Property<String>
}

class R8CheckPlugin : Plugin<Project> {
    override fun apply(target: Project) {
        val options = target.extensions.create("r8Check", R8CheckExtension::class.java)
        val registered = mutableSetOf<String>()
        target.pluginManager.withPlugin("com.android.application") {
            val android = target.extensions.getByType<ApplicationAndroidComponentsExtension>()
            android.onVariants { variant ->
                if (variant.name !in options.variants.get()) return@onVariants
                require(variant.isMinifyEnabled) { "${variant.name} is not minified" }
                registered.add(variant.name)
                val contracts = AuditScope(
                    packages = options.packages.get().toSet(),
                    retrofitGson = options.retrofitGson.getOrElse(false),
                    parcelables = options.parcelables.getOrElse(false),
                    workers = options.workers.getOrElse(false),
                    routeAnnotation = options.routeAnnotation.getOrElse(""),
                    routeMethod = options.routeMethod.getOrElse(""),
                )
                val suffix = variant.name.replaceFirstChar { it.uppercase() }
                // Verify these task names and outputs when changing AGP versions.
                val minify = target.tasks.named { it == "minify${suffix}WithR8" }
                val outputs = target.files(minify).asFileTree.matching {
                    include("classes*.dex", "mapping.txt", "usage.txt")
                }
                val verify = target.tasks.register<CheckR8>("check${suffix}R8") {
                    group = "verification"
                    description = "Check runtime contracts in the shrunk $suffix DEX"
                    scope.set(contracts)
                    r8Files.from(outputs)
                }
                variant.artifacts.forScope(ScopedArtifacts.Scope.ALL).use(verify)
                    .toGet(ScopedArtifact.CLASSES, CheckR8::jars, CheckR8::directories)
                target.tasks.configureEach {
                    if (name == "assemble$suffix" || name == "bundle$suffix") {
                        dependsOn(verify)
                    }
                }
            }
        }
        target.afterEvaluate {
            val selected = options.variants.get()
            require(selected.isNotEmpty()) { "Set r8Check.variants to full variant names" }
            val missing = selected - registered
            require(missing.isEmpty()) { "Unknown or disabled application variants: $missing" }
        }
    }
}

@DisableCachingByDefault(because = "Checks the current R8 outputs without writing artifacts")
internal abstract class CheckR8 : DefaultTask() {
    @get:Input
    abstract val scope: Property<AuditScope>

    @get:Classpath
    abstract val jars: ListProperty<RegularFile>

    @get:Classpath
    abstract val directories: ListProperty<Directory>

    @get:InputFiles
    @get:PathSensitive(PathSensitivity.NAME_ONLY)
    abstract val r8Files: ConfigurableFileCollection

    @TaskAction
    fun check() {
        val classes = (directories.get() + jars.get()).map { it.asFile }
        val result = verifyR8(classes, r8Files.files, scope.get())
        logger.lifecycle("$path: ${result.summary}")
        if (result.errors.isNotEmpty()) {
            throw GradleException(result.errors.joinToString("\n", "$path failed:\n"))
        }
    }
}
