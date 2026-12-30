package r8check

import com.android.tools.smali.dexlib2.dexbacked.DexBackedDexFile
import com.android.tools.smali.dexlib2.iface.ClassDef
import org.objectweb.asm.ClassReader
import org.objectweb.asm.Type
import org.objectweb.asm.tree.ClassNode
import java.io.File
import java.util.zip.ZipFile

internal fun projectClasses(
    inputs: List<File>,
    scope: AuditScope,
): Map<String, ClassNode> = buildMap {
    val packages = scope.packages.map { it.replace('.', '/') + "/" }
    fun collect(path: String, bytes: () -> ByteArray) {
        if (!path.endsWith(".class") || packages.none(path::startsWith)) return
        val node = ClassNode()
        ClassReader(bytes()).accept(node, ClassReader.SKIP_CODE or ClassReader.SKIP_DEBUG)
        check(put(node.name, node) == null) { "Duplicate input class: ${node.name}" }
    }

    for (input in inputs.distinct()) {
        if (input.isDirectory) {
            for (file in input.walkTopDown().filter { it.isFile }) {
                collect(file.relativeTo(input).invariantSeparatorsPath, file::readBytes)
            }
        } else {
            ZipFile(input).use { zip ->
                for (entry in zip.entries()) {
                    collect(entry.name) { zip.getInputStream(entry).use { it.readBytes() } }
                }
            }
        }
    }
}

internal class R8Names {
    private val types = mutableMapOf<String, String>()
    private val members = mutableMapOf<String, String>()
    private val removed = mutableSetOf<String>()
    val workerBindings = WorkerBindings()

    fun type(name: String): String = types[name] ?: name
    fun descriptor(name: String): String = "L${type(name)};"
    fun method(owner: String, signature: String): String =
        members["$owner.$signature"] ?: signature.substringBefore('(')

    fun field(owner: String, name: String, descriptor: String): String =
        members["$owner.${Type.getType(descriptor).className} $name"] ?: name

    fun wasRemoved(owner: String, signature: String): Boolean =
        owner in removed || "$owner.$signature" in removed

    fun readMapping(file: File, services: Set<String>, project: Set<String>): String {
        var id: String? = null
        var owner = ""
        var inProject = false
        file.forEachLine { line ->
            when {
                line.startsWith("# pg_map_id: ") -> id = line.substringAfter(": ").trim()
                line.endsWith(':') && !line.startsWith(' ') && " -> " in line -> {
                    owner = line.substringBefore(" -> ").replace('.', '/')
                    types[owner] = line.substringAfter(" -> ").dropLast(1).replace('.', '/')
                    inProject = owner in project
                }
                line.startsWith("    ") && !line.startsWith("    #") && " -> " in line -> {
                    if ('(' in line) {
                        workerBindings.record(owner, type(owner), line)
                        if (owner in services && ") -> " in line) {
                            val signature = line.substringBefore(" -> ").substringAfterLast(' ')
                            members["$owner.$signature"] = line.substringAfter(" -> ")
                        }
                    } else if (inProject) {
                        val field = line.substringBefore(" -> ").trimStart()
                        members["$owner.$field"] = line.substringAfter(" -> ")
                    }
                }
            }
        }
        return checkNotNull(id) { "Missing pg_map_id in $file" }
    }

    fun readUsage(file: File, services: Set<String>) {
        var owner = ""
        file.forEachLine { line ->
            if (!line.startsWith(' ')) {
                owner = line.removeSuffix(":").replace('.', '/')
                if (!line.endsWith(':')) removed.add(owner)
            } else if (owner in services && line.endsWith(')')) {
                removed.add("$owner.${line.substringAfterLast(' ')}")
            }
        }
    }
}

private val mapId = Regex("\"pg-map-id\":\"([^\"]+)\"")

internal fun dexMapId(marker: String): String? {
    if (!marker.startsWith("~~R8{") || "\"backend\":\"dex\"" !in marker) return null
    return mapId.find(marker)?.groupValues?.get(1)
}

internal fun dexClasses(
    files: Set<File>,
    expectedId: String,
): Map<String, ClassDef> = buildMap {
    val dexFiles = files.filter { it.extension == "dex" }
    check(dexFiles.isNotEmpty()) { "No DEX files in R8 outputs" }
    for (file in dexFiles) {
        val dex = DexBackedDexFile(null, file.readBytes())
        val markers = mutableSetOf<String>()
        for (string in dex.stringSection) {
            dexMapId(string)?.let(markers::add)
        }
        check(markers == setOf(expectedId)) {
            "R8 mapping $expectedId does not match ${file.name}: $markers"
        }
        for (cls in dex.classes) {
            check(put(cls.type, cls) == null) { "Duplicate DEX class: ${cls.type}" }
        }
    }
}
