package r8check

import com.android.tools.smali.dexlib2.Opcode
import com.android.tools.smali.dexlib2.iface.instruction.Instruction
import com.android.tools.smali.dexlib2.immutable.ImmutableClassDef
import com.android.tools.smali.dexlib2.immutable.ImmutableMethod
import com.android.tools.smali.dexlib2.immutable.ImmutableMethodImplementation
import com.android.tools.smali.dexlib2.immutable.instruction.ImmutableInstruction11n
import com.android.tools.smali.dexlib2.immutable.instruction.ImmutableInstruction12x
import com.android.tools.smali.dexlib2.immutable.instruction.ImmutableInstruction21c
import com.android.tools.smali.dexlib2.immutable.instruction.ImmutableInstruction35c
import com.android.tools.smali.dexlib2.immutable.instruction.ImmutableInstruction3rc
import com.android.tools.smali.dexlib2.immutable.reference.ImmutableMethodReference
import com.android.tools.smali.dexlib2.immutable.reference.ImmutableStringReference
import org.junit.Assert.assertEquals
import org.junit.Rule
import org.junit.Test
import org.junit.rules.TemporaryFolder

class WorkerBindingsTest {
    @get:Rule
    val temp = TemporaryFolder()

    private val names = R8Names()
    private val objectType = "Ljava/lang/Object;"
    private val singleton = ImmutableMethodReference(
        "Ljava/util/Collections;", "singletonMap", listOf(objectType, objectType), "Ljava/util/Map;"
    )

    private fun literal(register: Int, text: String) = ImmutableInstruction21c(
        Opcode.CONST_STRING, register, ImmutableStringReference(text)
    )

    private fun keys(vararg code: Instruction, method: String = "hiltWorkerFactory"): Set<String> {
        val body = ImmutableMethodImplementation(8, code.toList(), null, null)
        val binding = ImmutableMethod("La;", method, null, "V", 0, null, null, body)
        val cls = ImmutableClassDef("La;", 0, null, null, null, null, null, listOf(binding))
        return names.workerBindings.keys(listOf(cls))
    }

    @Test
    fun ignoresLogTextAndUnrelatedMaps() {
        val key = literal(0, "demo.Worker")
        val call = ImmutableInstruction35c(Opcode.INVOKE_STATIC, 2, 0, 1, 0, 0, 0, singleton)
        assertEquals(emptySet<String>(), keys(key))
        assertEquals(emptySet<String>(), keys(key, call, method = "debug"))
        assertEquals(setOf("demo.Worker"), keys(key, call))
    }

    @Test
    fun ignoresValueAndOverwrittenKeyRegister() {
        val call = ImmutableInstruction35c(Opcode.INVOKE_STATIC, 2, 0, 1, 0, 0, 0, singleton)
        assertEquals(setOf("demo.Other"), keys(
            literal(1, "demo.Worker"), literal(0, "demo.Other"), call
        ))
        assertEquals(emptySet<String>(), keys(
            literal(0, "demo.Worker"), ImmutableInstruction11n(Opcode.CONST_4, 0, 0), call
        ))
    }

    @Test
    fun followsMovedKeyIntoObfuscatedBuilderAfterInlining() {
        val builder = "com.google.common.collect.ImmutableMap\$Builder"
        names.readMapping(temp.newFile().apply {
            writeText(
                """
                # pg_map_id: test
                demo.App -> a:
                    10:17:java.util.Map demo.DaggerApp.mapOfWorkerAssistedFactory():4:4 -> z
                demo.Merged -> b:
                    1:6:void $builder.put(java.lang.Object,java.lang.Object):1:1 -> h
                """.trimIndent()
            )
        }, emptySet(), emptySet())
        val put = ImmutableMethodReference("Lb;", "h", listOf(objectType, objectType), "V")
        val found = keys(
            literal(0, "demo.Worker"),
            ImmutableInstruction12x(Opcode.MOVE_OBJECT, 1, 0),
            ImmutableInstruction35c(Opcode.INVOKE_VIRTUAL, 3, 5, 1, 3, 0, 0, put),
            method = "z",
        )
        assertEquals(setOf("demo.Worker"), found)
    }

    @Test
    fun checksEveryKeyInRangeInvocation() {
        val of = ImmutableMethodReference("Ljava/util/Map;", "of", List(6) { objectType }, "V")
        val found = keys(
            literal(1, "demo.A"), literal(2, "demo.Value"),
            literal(3, "demo.B"), literal(5, "demo.C"),
            ImmutableInstruction3rc(Opcode.INVOKE_STATIC_RANGE, 1, 6, of),
        )
        assertEquals(setOf("demo.A", "demo.B", "demo.C"), found)
    }
}
