package r8check

import com.android.tools.smali.dexlib2.immutable.ImmutableClassDef
import org.junit.Assert.assertEquals
import org.junit.Assert.assertThrows
import org.junit.Assert.assertTrue
import org.junit.Rule
import org.junit.Test
import org.junit.rules.TemporaryFolder
import org.objectweb.asm.ClassWriter
import org.objectweb.asm.Opcodes
import org.objectweb.asm.tree.AnnotationNode
import org.objectweb.asm.tree.ClassNode

class AuditScopeTest {
    @get:Rule
    val temp = TemporaryFolder()

    private val packages = setOf("org.example.app")

    @Test
    fun requiresExplicitPackagesAndAtLeastOneContract() {
        assertThrows(IllegalArgumentException::class.java) { AuditScope(packages) }
        assertThrows(IllegalArgumentException::class.java) {
            AuditScope(emptySet(), workers = true)
        }
        assertThrows(IllegalArgumentException::class.java) {
            AuditScope(setOf("org.example.*"), retrofitGson = true)
        }
    }

    @Test
    fun requiresBothRouteSettings() {
        assertThrows(IllegalArgumentException::class.java) {
            AuditScope(packages, routeAnnotation = "org.example.Route")
        }
        assertThrows(IllegalArgumentException::class.java) {
            AuditScope(packages, parcelables = true, routeMethod = "parse")
        }
    }

    @Test
    fun reportsConfiguredRouteAndMethodWithoutUnrelatedChecks() {
        val scope = AuditScope(
            packages, routeAnnotation = "org.example.Entry", routeMethod = "fromUri"
        )
        val node = ClassNode().apply {
            name = "org/example/app/Route"
            visibleAnnotations = listOf(AnnotationNode("Lorg/example/Entry;"))
            invisibleAnnotations = listOf(AnnotationNode("Landroidx/hilt/work/HiltWorker;"))
        }
        val target = ImmutableClassDef(
            "Lorg/example/app/Route;", 0, null, listOf("Landroid/os/Parcelable;"),
            null, null, null, null,
        )
        val errors = mutableSetOf<String>()
        val checks = AndroidChecks(
            mapOf(node.name to node), mapOf(target.type to target),
            R8Names(), emptySet(), errors, scope,
        )
        checks.checkClass(node)
        assertEquals(0, checks.parcelables)
        assertEquals(0, checks.workers)
        assertEquals(1, checks.links)
        assertTrue(errors.single().contains("org.example.Entry"))
        assertTrue(errors.single().contains("Companion.fromUri(Uri)"))
    }

    @Test
    fun usesPackageBoundariesAndRejectsAnUnmatchedPrefix() {
        val inputs = listOf(temp.root)
        val name = "org/example/app/models/Item"
        for (type in listOf(name, "org/example/application/Other")) {
            val writer = ClassWriter(0)
            writer.visit(Opcodes.V17, Opcodes.ACC_PUBLIC, type, null, "java/lang/Object", null)
            writer.visitEnd()
            val file = temp.root.resolve("$type.class")
            file.parentFile.mkdirs()
            file.writeBytes(writer.toByteArray())
        }
        val scope = AuditScope(packages, retrofitGson = true)
        assertEquals(setOf(name), projectClasses(inputs, scope).keys)
        val extra = scope.copy(packages = packages + "org.example.absent")
        val error = assertThrows(IllegalStateException::class.java) {
            verifyR8(inputs, emptySet(), extra)
        }
        assertTrue(error.message.orEmpty().contains("org.example.absent"))
    }
}
