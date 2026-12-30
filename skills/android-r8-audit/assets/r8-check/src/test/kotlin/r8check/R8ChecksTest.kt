package r8check

import com.android.tools.smali.dexlib2.AnnotationVisibility
import com.android.tools.smali.dexlib2.immutable.ImmutableAnnotation
import com.android.tools.smali.dexlib2.immutable.ImmutableAnnotationElement
import com.android.tools.smali.dexlib2.immutable.ImmutableClassDef
import com.android.tools.smali.dexlib2.immutable.ImmutableField
import com.android.tools.smali.dexlib2.immutable.ImmutableMethod
import com.android.tools.smali.dexlib2.immutable.ImmutableMethodParameter
import com.android.tools.smali.dexlib2.immutable.value.ImmutableArrayEncodedValue
import com.android.tools.smali.dexlib2.immutable.value.ImmutableStringEncodedValue
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Rule
import org.junit.Test
import org.junit.rules.TemporaryFolder
import org.objectweb.asm.Opcodes
import org.objectweb.asm.tree.AnnotationNode
import org.objectweb.asm.tree.ClassNode
import org.objectweb.asm.tree.FieldNode
import org.objectweb.asm.tree.MethodNode

class R8ChecksTest {
    @get:Rule
    val temp = TemporaryFolder()

    private val names = R8Names()
    private val android = AuditScope(
        setOf("app"),
        parcelables = true,
        workers = true,
        routeAnnotation = "app.Route",
        routeMethod = "parse",
    )
    private val errors = mutableSetOf<String>()
    private val api = ClassNode().apply {
        name = "app/Api"
        access = Opcodes.ACC_INTERFACE
        methods.add(
            MethodNode(0, "forecast", "()Lretrofit2/Call;", "()Lretrofit2/Call<Lapp/Data;>;", null)
                .apply {
                    visibleAnnotations = listOf(AnnotationNode("Lretrofit2/http/GET;").apply {
                        visit("value", "/forecast")
                    })
                }
        )
    }
    private val data = ClassNode().apply {
        name = "app/Data"
        val signature = "Ljava/util/List<Lapp/Level;>;"
        fields.add(FieldNode(0, "levels", "Ljava/util/List;", signature, null))
    }
    private val level = ClassNode().apply { name = "app/Level" }

    private fun signature(type: String) = ImmutableAnnotation(
        AnnotationVisibility.SYSTEM,
        "Ldalvik/annotation/Signature;",
        listOf(ImmutableAnnotationElement(
            "value", ImmutableArrayEncodedValue(listOf(ImmutableStringEncodedValue(type)))
        )),
    )

    private fun verify(
        element: String = "Lc;",
        key: String = "levels",
        levelAccess: Int = 0,
        includeApi: Boolean = true,
        pageSignature: String? = null,
        levelFields: List<ImmutableField> = emptyList(),
    ): RetrofitChecks {
        names.readMapping(temp.newFile().apply {
            writeText(
                """
                # pg_map_id: test
                app.Api -> a:
                    retrofit2.Call forecast() -> f
                app.Data -> b:
                app.Level -> c:
                app.Page -> d:
                """.trimIndent()
            )
        }, setOf(api.name), setOf(api.name, data.name, level.name))
        val get = ImmutableAnnotation(
            AnnotationVisibility.RUNTIME,
            "Lretrofit2/http/GET;",
            listOf(ImmutableAnnotationElement("value", ImmutableStringEncodedValue("/forecast"))),
        )
        val endpoint = ImmutableMethod(
            "La;", "f", null, "Lretrofit2/Call;", 0,
            setOf(get, signature("()Lretrofit2/Call<Lb;>;")), null, null,
        )
        val levels = ImmutableField(
            "Lb;", key, "Ljava/util/List;", 0, null,
            listOf(signature("Ljava/util/List<$element>;")), null,
        )
        val page = ClassNode().apply { name = "app/Page" }
        val annotations = pageSignature?.let { listOf(signature(it)) }
        val classes = listOf(
            ImmutableClassDef(
                "La;", Opcodes.ACC_INTERFACE, null, null, null, null, null,
                if (includeApi) listOf(endpoint) else emptyList(),
            ),
            ImmutableClassDef(
                "Lb;", 0, data.superName?.let { names.descriptor(it) }, null, null,
                annotations, if (data.fields.isEmpty()) emptyList() else listOf(levels), null,
            ),
            ImmutableClassDef("Lc;", levelAccess, null, null, null, null, levelFields, null),
            ImmutableClassDef("Ld;", 0, null, null, null, null, null, null),
        )
        return RetrofitChecks(
            listOf(api, data, level, page).associateBy { it.name },
            classes.associateBy { it.type }, names, errors,
        ).also { it.checkService(api) }
    }

    @Test
    fun allowsObfuscationAndRemovalOfParameterizedConstructor() {
        level.methods.add(MethodNode(0, "<init>", "(I)V", null, null))
        val checks = verify()
        assertEquals(1, checks.endpoints)
        assertEquals(2, checks.models)
        assertTrue(errors.toString(), errors.isEmpty())
    }

    @Test
    fun detectsErasedListElementAndReportsPathFromApi() {
        verify(element = "Ljava/lang/Object;")
        val error = errors.single()
        assertTrue(error.contains("app.Api.forecast -> app.Data.levels"))
        assertTrue(error.contains("java.util.List<app.Level>"))
        assertTrue(error.contains("java.util.List<java.lang.Object>"))
    }

    private fun usePageSuperclass(signature: String = "Lapp/Page<Lapp/Level;>;") {
        data.fields.clear()
        data.superName = "app/Page"
        data.signature = signature
    }

    @Test
    fun followsMappedSuperclassArgumentsWithoutFollowingBoundsOrInterfaces() {
        usePageSuperclass(
            "<T:Ljava/lang/Object;>Lapp/Page<Ljava/util/List<Lapp/Level;>;>;" +
                "Ljava/lang/Comparable<Lapp/Data;>;"
        )
        val checks = verify(pageSignature = "Ld<Ljava/util/List<Lc;>;>;")
        assertTrue(errors.toString(), errors.isEmpty())
        assertEquals(3, checks.models)
    }

    @Test
    fun detectsSuperclassArgumentReplacedWithObject() {
        usePageSuperclass()
        verify(pageSignature = "Ld<Ljava/lang/Object;>;")
        val error = errors.single()
        assertTrue(error.contains("app.Api.forecast -> app.Data"))
        assertTrue(error.contains("app.Page<app.Level>"))
        assertTrue(error.contains("java.lang.Object"))
    }

    @Test
    fun detectsRemovalOfGenericSuperclassSignature() {
        usePageSuperclass()
        verify()
        assertTrue(errors.single().contains("app.Page<app.Level>"))
    }

    @Test
    fun checksFieldsReachedOnlyThroughASuperclassArgument() {
        usePageSuperclass()
        level.fields.add(FieldNode(0, "height", "I", null, null))
        verify(pageSignature = "Ld<Lc;>;")
        assertTrue(errors.single().contains("app.Level.height: missing JSON field"))
    }

    @Test
    fun checksMultipartPartsAndMapValuesButSkipsRawPartsAndQueryParameters() {
        val post = "Lretrofit2/http/POST;"
        val multipart = "Lretrofit2/http/Multipart;"
        val part = "Lretrofit2/http/Part;"
        val partMap = "Lretrofit2/http/PartMap;"
        val query = "Lretrofit2/http/Query;"
        val rawPart = "Lokhttp3/MultipartBody\$Part;"
        val params = "(Lapp/Data;Ljava/util/Map;${rawPart}Lapp/Filter;)"
        val generic = params.replace("Map;", "Map<Ljava/lang/String;Lapp/Level;>;") +
            "Lretrofit2/Call<Ljava/lang/Void;>;"
        val method = MethodNode(0, "upload", params + "Lretrofit2/Call;", generic, null)
        method.visitAnnotation(post, true)
        method.visitAnnotation(multipart, true)
        method.visitParameterAnnotation(0, part, true).visit("value", "metadata")
        method.visitParameterAnnotation(1, partMap, true)
        method.visitParameterAnnotation(2, part, true)
        method.visitParameterAnnotation(3, query, true).visit("value", "filter")
        api.methods.clear()
        api.methods.add(method)

        fun annotation(type: String, key: String? = null) = ImmutableAnnotation(
            AnnotationVisibility.RUNTIME, type, key?.let {
                listOf(ImmutableAnnotationElement("value", ImmutableStringEncodedValue(it)))
            },
        )
        val parameters = listOf(
            ImmutableMethodParameter("Lapp/Data;", setOf(annotation(part, "metadata")), null),
            ImmutableMethodParameter("Ljava/util/Map;", setOf(annotation(partMap)), null),
            ImmutableMethodParameter(rawPart, setOf(annotation(part)), null),
            ImmutableMethodParameter("Lapp/Filter;", setOf(annotation(query, "filter")), null),
        )
        val endpoint = ImmutableMethod(
            "Lapp/Api;", "upload", parameters, "Lretrofit2/Call;", 0,
            setOf(annotation(post), annotation(multipart), signature(generic)), null, null,
        )
        val service = ImmutableClassDef(
            "Lapp/Api;", Opcodes.ACC_INTERFACE, null, null, null, null, null, listOf(endpoint)
        )
        val filter = ClassNode().apply { name = "app/Filter" }
        val classes = listOf(api, data, level, filter).associateBy { it.name }
        RetrofitChecks(classes, mapOf(service.type to service), names, errors).checkService(api)
        assertEquals(
            setOf(
                "app.Api.upload -> app.Data: missing JSON type in DEX",
                "app.Api.upload -> app.Level: missing JSON type in DEX",
            ),
            errors,
        )
    }

    @Test
    fun discoversBothTheBodyAndTheResponseOfASuspendEndpoint() {
        val request = ClassNode().apply { name = "app/Request" }
        val response = ClassNode().apply { name = "app/Response" }
        val continuation = "Lkotlin/coroutines/Continuation"
        val descriptor = "(Lapp/Request;$continuation;)Ljava/lang/Object;"
        val generic = "(Lapp/Request;$continuation<-Lapp/Response;>;)Ljava/lang/Object;"
        val post = "Lretrofit2/http/POST;"
        val body = "Lretrofit2/http/Body;"
        val method = MethodNode(0, "send", descriptor, generic, null)
        method.visitAnnotation(post, true)
        method.visitParameterAnnotation(0, body, true)
        api.methods.clear()
        api.methods.add(method)

        val parameters = listOf(
            ImmutableMethodParameter("Lapp/Request;", setOf(
                ImmutableAnnotation(AnnotationVisibility.RUNTIME, body, null)
            ), null),
            ImmutableMethodParameter("$continuation;", null, null),
        )
        val annotations = setOf(
            ImmutableAnnotation(AnnotationVisibility.RUNTIME, post, null), signature(generic)
        )
        val endpoint = ImmutableMethod(
            "Lapp/Api;", "send", parameters, "Ljava/lang/Object;", 0, annotations, null, null
        )
        val service = ImmutableClassDef(
            "Lapp/Api;", Opcodes.ACC_INTERFACE, null, null, null, null, null, listOf(endpoint)
        )
        val classes = listOf(api, request, response).associateBy { it.name }
        RetrofitChecks(classes, mapOf(service.type to service), names, errors).checkService(api)
        assertEquals(
            setOf(
                "app.Api.send -> app.Request: missing JSON type in DEX",
                "app.Api.send -> app.Response: missing JSON type in DEX",
            ),
            errors,
        )
    }

    @Test
    fun detectsSwappedNamesEvenWhenBothKeysAndTypesSurvive() {
        verifySwappedFields(annotated = false)
        assertEquals(2, errors.size)
        assertTrue(errors.any { it.contains("app.Level.x") && it.contains("y") })
        assertTrue(errors.any { it.contains("app.Level.y") && it.contains("x") })
    }

    @Test
    fun allowsSwappedDexNamesWithStableJsonKeys() {
        verifySwappedFields(annotated = true)
        assertTrue(errors.toString(), errors.isEmpty())
    }

    private fun verifySwappedFields(annotated: Boolean) {
        val serialized = "Lcom/google/gson/annotations/SerializedName;"
        names.readMapping(temp.newFile().apply {
            writeText(
                """
                # pg_map_id: test
                app.Level -> c:
                    int x -> y
                    int y -> x
                """.trimIndent()
            )
        }, emptySet(), setOf(level.name))
        val fields = listOf("x" to "y", "y" to "x").map { (before, after) ->
            val input = FieldNode(0, before, "I", null, null)
            level.fields.add(input)
            val annotations = if (annotated) {
                input.visitAnnotation(serialized, true).visit("value", before)
                val value = ImmutableAnnotationElement("value", ImmutableStringEncodedValue(before))
                listOf(ImmutableAnnotation(AnnotationVisibility.RUNTIME, serialized, listOf(value)))
            } else {
                emptyList()
            }
            ImmutableField("Lc;", after, "I", 0, null, annotations, null)
        }
        verify(levelFields = fields)
    }

    @Test
    fun detectsRenamedFieldWithoutSerializedName() {
        verify(key = "z")
        assertTrue(errors.single().contains("levels: missing JSON field"))
    }

    @Test
    fun detectsLostDefaultConstructor() {
        level.methods.add(MethodNode(0, "<init>", "()V", null, null))
        verify()
        assertTrue(errors.single().contains("no-arg constructor"))
    }

    @Test
    fun detectsAbstractResponse() {
        verify(levelAccess = Opcodes.ACC_ABSTRACT)
        assertTrue(errors.single().contains("abstract"))
    }

    @Test
    fun skipsOnlyMethodsRemovedByR8() {
        names.readUsage(temp.newFile().apply {
            writeText("app.Api:\n    public abstract retrofit2.Call forecast()\n")
        }, setOf(api.name))
        assertEquals(0, verify(includeApi = false).endpoints)
        assertTrue(errors.isEmpty())
    }

    @Test
    fun detectsMissingApiMethod() {
        verify(includeApi = false)
        assertTrue(errors.single().contains("missing Retrofit method"))
    }

    @Test
    fun requiresSerializedNameEvenIfFieldNameSurvived() {
        data.fields.single().visibleAnnotations = listOf(
            AnnotationNode("Lcom/google/gson/annotations/SerializedName;").apply {
                visit("value", "levels")
            }
        )
        verify()
        assertTrue(errors.single().contains("@SerializedName"))
    }

    @Test
    fun detectsMissingParcelableCreator() {
        val value = ImmutableClassDef(
            "Lapp/Data;", 0, null, listOf("Landroid/os/Parcelable;"), null, null, null, null,
        )
        val dex = mapOf(value.type to value)
        val checks = AndroidChecks(
            mapOf(data.name to data), dex, names, emptySet(), errors, android
        )
        checks.checkClass(data)
        assertTrue(errors.single().contains("CREATOR"))
    }

    @Test
    fun checksHiltWorkerKeyInsteadOfRequiringAnOrdinaryConstructor() {
        data.invisibleAnnotations = listOf(AnnotationNode("Landroidx/hilt/work/HiltWorker;"))
        val worker = ImmutableClassDef(
            "Lapp/Data;", 0, "Landroidx/work/ListenableWorker;", null, null, null, null, null,
        )
        val dex = mapOf(worker.type to worker)
        val classes = mapOf(data.name to data)
        AndroidChecks(classes, dex, names, emptySet(), errors, android).checkClass(data)
        assertTrue(errors.single().contains("Hilt worker key"))
        errors.clear()
        AndroidChecks(classes, dex, names, setOf("app.Data"), errors, android)
            .checkClass(data)
        assertTrue(errors.isEmpty())
    }

    @Test
    fun findsLostLinkAnnotationFromOriginalClasses() {
        data.visibleAnnotations = listOf(
            AnnotationNode("Lapp/Route;")
        )
        val classes = mapOf(data.name to data)
        AndroidChecks(classes, emptyMap(), names, emptySet(), errors, android)
            .checkClass(data)
        assertTrue(errors.single().contains("app.Route"))
    }

    @Test
    fun ignoresDependencyClassfileMarkers() {
        assertNull(dexMapId("""~~R8{"backend":"cf","pg-map-id":"dependency"}"""))
        assertEquals("app", dexMapId("""~~R8{"backend":"dex","pg-map-id":"app"}"""))
    }
}
