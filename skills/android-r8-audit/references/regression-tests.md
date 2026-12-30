# Gradle regression checks for minified Android apps

Choose the scope from the user's request.

- **Audit an existing build.** Inspect its outputs and the project's current
  checks. Leave build files unchanged.
- **Evaluate the checker.** Run the [sample](#try-the-checker-in-isolation)
  in a disposable directory outside the app. It needs no production data.
- **Integrate checks.** Only when the user asks for build changes, extend
  existing verification or [add the plugin](#install-in-an-application)
  for the requested variants. Keep sample models and rules out of the app.

Apply the [local Gradle checks](../SKILL.md#local-gradle-checks) to every
Gradle invocation below. The checker reads local inputs and runs without
an AI service or emulator. Other plugins can add tasks to the same build.

## Choose the contracts

Read the app's Android configuration, build commands, service declarations,
converter registration, reflective callers and rules. Identify the exact enabled
minified variants and **code packages** across modules, including shared models.
The application ID alone can miss all service and model classes.

Enable only checks that fit every selected variant. Each enabled category must
match something. The template rejects unknown variants, empty package matches
and empty enabled categories to prevent a false pass. If a contract or package
exists only in one flavor, specialize the per-variant configuration first.

| Setting | What the template checks | When to adapt |
| --- | --- | --- |
| `retrofitGson` | Annotated Retrofit interfaces, retained methods and parameters, response and body types, JSON fields, enums and constructors | For mixed converters, scope the service selection first. For other serializers, implement checks based on their adapters and generated code. |
| `parcelables` | Stable names and public static final `CREATOR` on concrete surviving Parcelables, enclosing class for generated creators | Enable the name check when the original class name is part of the saved contract. Test actual restoration across versions. |
| `workers` | Stable names and public WorkManager constructors for surviving plain workers, or a concrete Hilt worker with its name used as a factory map key | Adapt custom factories and unfamiliar generated code. Verify queued work across upgrades. |
| `routeAnnotation` and `routeMethod` | Runtime class annotation, Kotlin metadata, `Companion` field and a named method taking one Android `Uri` | Set both only for that reflection pattern. Replace this check for generated routing or a different signature. |

The input set comes from the variant's class directories and JARs. After R8,
the checker reads DEX, mapping and, for Retrofit, usage from the producing task.
It compares DEX mapping IDs and ignores classfile markers from dependencies.
Investigate absent or inconsistent inputs before adjusting keep rules.

[RetrofitChecks](../assets/r8-check/src/main/kotlin/r8check/RetrofitChecks.kt)
starts from pre-R8 method annotations. It matches overloads by signature and
skips methods recorded as removed in usage. Review unexpected removals against
the caller. It follows return types, Kotlin continuations, nested generic
arguments and models passed in `@Body`, `@Part` and `@PartMap`. Raw OkHttp
bodies and file parts outside the configured packages are skipped. Check
which converter handles each part.

For `Catalog extends Page<Product>`, the checker verifies the generic superclass
signature and visits both `Page` and `Product`, even when `Catalog` declares no
fields. It compares mapped signatures, JSON names and aliases, and checks
whether a concrete model became abstract or lost a no-argument constructor.
New reachable models in the configured packages need no manual registration.

For each JSON key, the checker uses the original declaring class, field type
and field name to find the expected DEX field in the mapping. If R8 swaps two
`int` fields named `x` and `y`, both keys still exist but Gson can assign each
value to the wrong field. Stable `@SerializedName` annotations let both fields
change names safely when each key still points to the intended field.

[WorkerBindings](../assets/r8-check/src/main/kotlin/r8check/WorkerBindings.kt)
uses method names and R8 mapping entries to locate worker factory code,
including inlined bindings. It tracks string literals passed as keys to
recognized map calls such as `put`, `singletonMap` and `ImmutableMap.of`.
Check the generated code and DEX if the compiler uses a different pattern.
A static match cannot prove that the correct factory runs. For workers that
must survive an update, [check the persisted names](workmanager.md) explicitly.

The scan covers structural changes to the current build. It cannot prove
compatibility with old data, adapter behavior, dynamic types, the intent of an
endpoint removal, or the correctness of a server payload. For cache-only models
and custom adapters, use [runtime fixtures](verified-checks.md#saved-data-across-versions).
Test a populated collection with the production converter and assert the element
class, non-default values and defaults for missing fields.

## Try the checker in isolation

Use a disposable workspace with a trusted Gradle wrapper. Copy the entire
`assets/r8-check` directory to `build-logic/r8-check` in that workspace and
run the commands from its root. Keep generated files out of the skill and
the app. Tested with Gradle 9.4.1 and AGP 9.2.1.
The [sample](../assets/r8-check/sample/build.gradle.kts) needs Android SDK 36
and cached dependencies. Use the existing SDK environment or the sample's
own `local.properties`.

Preview each command separately with `--dry-run` before executing it.

```sh
./gradlew -p build-logic/r8-check test validatePlugins --offline --no-build-cache
./gradlew -p build-logic/r8-check/sample assembleRelease --offline --no-build-cache
./gradlew -p build-logic/r8-check/sample assembleRelease -PdropProductRule --offline --no-build-cache
./gradlew -p build-logic/r8-check/sample bundleRelease --offline --no-build-cache
```

The third command **should fail** in `checkReleaseR8`. The sample's
[service](../assets/r8-check/sample/src/main/java/org/example/inventory/StoreApi.java)
returns a catalog with a list of products. Only the sample reads
`-PdropProductRule`. It omits [one rule](../assets/r8-check/sample/product.pro)
so the tested shrinker can discard the type used only as a list element.

```text
org.example.inventory.StoreApi.list -> org.example.inventory.Catalog.products: expected java.util.List<org.example.inventory.Product>, found java.util.List<java.lang.Object> in DEX
```

Check the failed task, field path and types. A dependency or packaging failure
does not demonstrate detection. The other builds should find one endpoint and
two models with zero violations. Recheck the DEX if a different shrinker keeps
the type. The sample rules isolate a failure and belong only to the fixture.

## Install in an application

Limit changes to the requested checks, their tests and the build files that
connect them to the selected variants. Preserve signing, distribution and CI
settings. If the project has a checker, reuse it and add only missing
coverage. Skip the plugin setup in that case.

For a new included build, copy only `settings.gradle.kts`, `build.gradle.kts`
and `src/` from the [template](../assets/r8-check/build.gradle.kts). Match the
compile-only AGP API version and repository policy to the host. Use its
dependency catalog if appropriate.

In the root `settings.gradle.kts`, add the included build to `pluginManagement`.

```kotlin
pluginManagement {
    includeBuild("build-logic/r8-check")
}
```

Apply the plugin after the Android application plugin. In the app's
`build.gradle.kts`, replace the example variants, packages and choices with
values discovered from the app.

```kotlin
plugins {
    id("com.android.application")
    id("local.r8-check")
}

r8Check {
    variants.set(setOf("demoRelease"))
    packages.set(setOf("org.example.app", "org.example.shared"))
    retrofitGson.set(true)
    // Enable only the contracts used by this application.
    // parcelables.set(true)
    // workers.set(true)
    // routeAnnotation.set("org.example.app.Route")
    // routeMethod.set("parse")
}
```

### Verify the integration locally

Inspect [task wiring](../assets/r8-check/src/main/kotlin/r8check/R8CheckPlugin.kt)
against the project's AGP version. Confirm the minifier task name and its
declared outputs. Preview the check, assemble and bundle tasks separately.
For `demoRelease`, expect `minifyDemoReleaseWithR8` before `checkDemoReleaseR8`.
Both `assembleDemoRelease` and `bundleDemoRelease` should depend on the check.
Unselected debug builds should skip it.

The first example previews the check. Use the second only if the graph
contains a separate Crashlytics upload, substituting its exact task path.

```sh
./gradlew :app:checkDemoReleaseR8 --offline --no-build-cache --dry-run
./gradlew :app:checkDemoReleaseR8 --offline --no-build-cache --dry-run -x :app:uploadCrashlyticsMappingFileDemoRelease
```

Before running the check, verify that the upload is absent and both R8
and the check remain in the graph. If any external action remains, follow
the [local Gradle checks](../SKILL.md#local-gradle-checks) or stop. After
the run, confirm that the DEX and mapping IDs match.
Keep verification strict. A failed build can leave an APK or bundle on disk,
so use the Gradle result to determine success.

## Maintain the tests

[Checker tests](../assets/r8-check/src/test/kotlin/r8check/R8ChecksTest.kt)
use synthetic class and DEX definitions to exercise these decisions.

| Fixture | Expected decision |
| --- | --- |
| Obfuscated model with only parameterized constructors removed | Allow when the adapter does not require them |
| Typed list erased to a list of objects | Report the path and both types |
| Mapped generic superclass with nested types | Visit the base model and its type arguments |
| Erased or missing generic superclass signature | Report the affected subclass and expected type |
| Lost field in a model reached only through a superclass argument | Report its JSON key |
| Multipart request with a named part, part map, file and query | Follow both JSON models and skip unrelated parameters |
| Suspend method with a body and a response | Discover both missing models |
| Renamed field without a stable JSON key | Report the original key |
| Two same-type fields exchange DEX names | Reject swapped JSON assignments and accept stable annotated keys |
| Lost no-argument constructor | Flag the risk to defaults |
| Concrete response made abstract | Fail |
| Exact API overload removed in usage | Skip it |
| Missing endpoint without removal evidence | Fail |
| Lost `@SerializedName` with field name intact | Fail |
| Parcelable missing its creator | Fail |
| Hilt worker with and without its key | Require the key, allow assisted construction |
| Lost annotated route | Discover the missing contract from the input class |
| Dependency classfile marker next to an R8 DEX marker | Match only the DEX ID |

[Worker binding tests](../assets/r8-check/src/test/kotlin/r8check/WorkerBindingsTest.kt)
cover inlining, register moves, overwritten keys, range calls and unrelated
strings in logs and map values.

[Configuration tests](../assets/r8-check/src/test/kotlin/r8check/AuditScopeTest.kt)
cover empty or malformed settings, route options, independent checks, package
boundaries and missing matches. When adapting the checker, add a passing and
a failing case for each new contract. Re-run the isolated sample and the
selected production variants before claiming coverage.

Run the [class scanner tests](../scripts/tests/test_class_scans.py) and
[worker and Parcelable tests](../scripts/tests/test_android_checks.py) together.
The class scanner tests compile small Java fixtures in a temporary directory
and require `javac` on PATH.

```sh
python3 -B -m unittest discover -s "$SKILL_DIR/scripts/tests" -p 'test_*.py'
```
