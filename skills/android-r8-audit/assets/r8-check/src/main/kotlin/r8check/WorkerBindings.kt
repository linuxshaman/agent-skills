package r8check

import com.android.tools.smali.dexlib2.Opcode
import com.android.tools.smali.dexlib2.iface.ClassDef
import com.android.tools.smali.dexlib2.iface.instruction.FiveRegisterInstruction
import com.android.tools.smali.dexlib2.iface.instruction.Instruction
import com.android.tools.smali.dexlib2.iface.instruction.OffsetInstruction
import com.android.tools.smali.dexlib2.iface.instruction.OneRegisterInstruction
import com.android.tools.smali.dexlib2.iface.instruction.ReferenceInstruction
import com.android.tools.smali.dexlib2.iface.instruction.RegisterRangeInstruction
import com.android.tools.smali.dexlib2.iface.instruction.TwoRegisterInstruction
import com.android.tools.smali.dexlib2.iface.reference.MethodReference
import com.android.tools.smali.dexlib2.iface.reference.StringReference

internal class WorkerBindings {
    private val factories = mutableSetOf<String>()
    private val puts = mutableSetOf<String>()
    private val creators = mutableSetOf<String>()

    fun record(owner: String, target: String, line: String) {
        val methods = when {
            "WorkerAssistedFactory" in line || "hiltWorkerFactory(" in line -> factories
            "ImmutableMap\$Builder.put(" in line ||
                "dagger.internal.MapBuilder.put(" in line -> puts
            "ImmutableMap.of(" in line -> creators
            owner in builders && " put(" in line -> puts
            owner == IMMUTABLE_MAP && " of(" in line -> creators
            else -> return
        }
        methods.add("L$target;->" + line.substringAfter(" -> "))
    }

    fun keys(classes: Collection<ClassDef>): Set<String> = buildSet {
        for (cls in classes) {
            for (method in cls.methods) {
                if ("WorkerAssistedFactory" !in method.name &&
                    method.name != "hiltWorkerFactory" &&
                    "${cls.type}->${method.name}" !in factories
                ) continue
                val code = method.implementation ?: continue
                collectKeys(code.instructions, this)
            }
        }
    }

    private fun collectKeys(code: Iterable<Instruction>, keys: MutableSet<String>) {
        val literals = mutableMapOf<Int, String>()
        for (insn in code) {
            val ref = (insn as? ReferenceInstruction)?.reference
            if (insn is OffsetInstruction || !insn.opcode.canContinue()) literals.clear()
            if (insn is OneRegisterInstruction && insn.opcode.setsRegister()) {
                val value = when (insn.opcode) {
                    Opcode.CONST_STRING, Opcode.CONST_STRING_JUMBO ->
                        (ref as StringReference).string
                    Opcode.MOVE_OBJECT, Opcode.MOVE_OBJECT_FROM16, Opcode.MOVE_OBJECT_16 ->
                        literals[(insn as TwoRegisterInstruction).registerB]
                    else -> null
                }
                literals.remove(insn.registerA)
                if (insn.opcode.setsWideRegister()) literals.remove(insn.registerA + 1)
                if (value != null) literals[insn.registerA] = value
            }
            if (ref !is MethodReference || literals.isEmpty()) continue
            val args = when (insn) {
                is FiveRegisterInstruction -> with(insn) {
                    listOf(registerC, registerD, registerE, registerF, registerG)
                        .take(registerCount)
                }
                is RegisterRangeInstruction ->
                    List(insn.registerCount) { insn.startRegister + it }
                else -> continue
            }
            val method = "${ref.definingClass}->${ref.name}"
            when {
                method in puts || ref.name == "put" && ref.definingClass in mapTypes -> {
                    if (args.size in 2..3) literals[args[args.size - 2]]?.let(keys::add)
                }
                method in creators || method == "Ljava/util/Collections;->singletonMap" ||
                    ref.name == "of" && ref.definingClass in mapTypes -> {
                    for (i in 0 until args.lastIndex step 2) literals[args[i]]?.let(keys::add)
                }
            }
        }
    }

    private companion object {
        const val IMMUTABLE_MAP = "com/google/common/collect/ImmutableMap"
        val builders = setOf("$IMMUTABLE_MAP\$Builder", "dagger/internal/MapBuilder")
        val mapTypes = setOf(
            "Ljava/util/Map;", "Ljava/util/HashMap;", "Ljava/util/LinkedHashMap;",
            "L$IMMUTABLE_MAP;",
        ) + builders.map { "L$it;" }
    }
}
