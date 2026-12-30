# Verification guide

Use one variant per comparison. Read the actual caller first. Commands below
use `SKILL_DIR` for this skill's directory and example project paths. Replace
them with the relevant local paths. Python helpers use Python 3.9+.

## AndroidX Keep and duplicate rules

For `androidx.annotation.Keep`, inspect declaration annotations on the JVM
classes **before R8**. An annotation with binary retention can be absent from
the final runtime-visible DEX annotation set even though it affected shrinking.
Check the merged rules for the annotation and inspect the compiled target.
For example, a Kotlin use-site target may annotate a backing field or a getter.

```bash
python3 -B "$SKILL_DIR/scripts/check_keep.py" app/build demoRelease --list
```

Run from the project root after building that variant. The script reads the
app's AGP `transform*ClassesWithAsm` tree and looks for local runtime JARs
using the library variants named by `consumer_proguard_dir` sections in
`configuration.txt`. These paths depend on AGP. Compare the reported inputs
with the actual variant graph. Libraries without markers, other source sets,
and external dependencies require separate checks. Never combine stale
outputs or two copies of a class. To supply the complete input set yourself,
use repeatable `--app-input` and `--library-input` flags for directories of
classes, class files or JARs. Either flag disables all automatic discovery.
Use `--config` for an alternate merged configuration.

- Inspect `warnings` and `annotation_rule_sources` first. Review app and
  library counts separately. `--list` shows binary class names and individual
  field and method annotations with descriptors.
- `largest_class_keeps` ranks class annotations by declared fields and methods,
  including compiler-generated members. These counts prioritize investigation.
  Measure the size change with an isolated build.
- `gson_fields` counts directly declared fields with `@SerializedName` among
  non-static, non-transient, non-synthetic fields. Check inherited fields,
  alternate JSON keys, generic types, constructors and custom adapters separately.
  Even complete coverage leaves other reasons to retain the class possible.
- `whole_class_overlaps` reports candidates where a declaration also matches
  an unconditional `-keep class ... { *; }` by literal name or simple package
  wildcard. A standalone `*` in `-keep class * { *; }` includes packaged
  classes. In `org.example.*` it covers one segment, while `org.example.**`
  also covers subpackages. Check the reported source and the complete rule.
  The matcher skips conditions, modifiers, inheritance, negations and other
  complex specifications.
  An empty list does not establish that a rule is unique.
- The [AndroidX Keep reference](https://developer.android.com/reference/androidx/annotation/Keep)
  advises against using this annotation in library code. Locate the reflective
  caller before moving protection into consumer rules. A library that uses
  reflection can ship narrow, conditional rules for that use. If only the app
  performs the lookup, evaluate an app rule. Avoid replacing a class annotation
  with an equally broad rule by default.
- Identify the precise dependency on a name, member, constructor or metadata.
  A targeted annotation matcher can cover an entire family of lookups. Follow
  [Android's guidance](https://developer.android.com/topic/performance/app-optimization/keep-rules-best-practices)
  and preserve only what the caller needs. Change one source of retention at a
  time. Compare the original binary names, mapping, usage and final DEX.

### Saved data across versions

Generate fixtures with a known-good minified version predating the rule
change. Read them through the new serializer, then write and read them again.
Use populated nested lists, verify element types, IDs, optional fields and
values that differ from defaults. Check the discriminator when an adapter
uses a subclass's simple name. Keeping a sealed base alone does not cover
the concrete subclasses. For a Serializable enum in a Bundle, test both the
old binary class name and the constant names across versions. Same-build
round trips can hide a rename. Distinguish isolated serializer and Parcel
tests from an actual install upgrade or a restored screen.

## Retrofit and Gson constructors

Trace the service method, its return or continuation type, the chosen converter,
and the actual object adapter. Verify each nested model used by the mapper,
including list elements. Check disk caches separately. Retrofit's interface
and signature rules can coexist with a broken DTO constructor.

Run [check_constructors.py](../scripts/check_constructors.py) on a pre-R8 input
from the same build as the DEX and mapping. Supply one or more JARs, class
directories or class files. Save a separate baseline before changing the build.

```bash
python3 -B "$SKILL_DIR/scripts/check_constructors.py" app/build demoRelease --input library/classes.jar --package org.example.data --list
```

Discovery selects concrete, non-enum classes that declare at least one
`@SerializedName` field, including classes without `@Keep`. It excludes static,
transient and synthetic fields. Use repeated `--class` instead of `--package`
for explicit binary names, including unannotated or inherited models.
Discovery alone cannot identify every response, distinguish request bodies,
or tell whether a model is reached. Use the service signatures to set scope.

Each `--input` must exist and contain at least one class file. Every explicit
`--package` must select at least one eligible model across those inputs.
Missing or empty inputs and unmatched packages exit with code 2, even when
other inputs match. Use the model package from the compiled code. An Android
namespace can differ from the package used by the models.

- Check `warnings` first. `absent` means the target was missing from DEX.
  Check `listed_in_usage`, reachability and mapped targets. Inspect merged
  or ambiguous targets separately. A shared target can belong to another class.
- Investigate `no_arg_lost` and `became_abstract` before removing more rules.
  Compare the exact input and output class files, the mapped name and the
  configured constructor policy. Retain the constructor actually used.
  A keep rule cannot create a missing constructor.
- `all_parameterized_removed` means the input had constructors but no
  `<init>()V`, and the target has none. Constructor counts and zero-argument
  presence say nothing about parameter types or visibility. A Kotlin synthetic
  default-arguments constructor with masks is still parameterized.
- Run the production converter in a minified build with full, missing and
  explicit-null fields where the contract permits. Check field values, list
  types, alternate names, the mapped domain result and previous cache data.
  Compare an empty object with a normally initialized object for models that
  rely on defaults. A separate [Gson diagnostic](https://github.com/google/gson/blob/main/Troubleshooting.md)
  with `disableJdkUnsafe()` can expose reliance on allocation without
  initialization. Test the original build too. A dependency on this fallback
  may predate shrinking. Keep the production Gson settings unchanged during
  that comparison.

This diagnostic reports evidence for review. Exit 0 means the scan completed,
including when it found classes to investigate.

## Exception names and Retrace

Follow an error from its creation to every name-based consumer. A type check,
a log label and a crash dashboard can have different requirements. Removing
a blanket rule can allow several exception classes to share one output class.
The retraced frame can look right while the exception header names a different type.

1. Choose representative exceptions and trigger known failures locally. Compare
   the raw type and the reported type, method, file and line against the caller.
2. Check original names when they are part of the desired behavior.

```sh
python3 -B "$SKILL_DIR/scripts/inspect_dex.py" app/build demoRelease --class org.example.ParseFailure --require-original-name
python3 -B "$SKILL_DIR/scripts/retrace.py" app/build demoRelease --agp-version 9.2.1 --trace trace.txt
```

[retrace.py](../scripts/retrace.py) reads an existing trace or stdin and prints
Retrace output. Use the project's AGP version or `--r8-jar` with a trusted local
JAR. Supply `--java` to select the JDK. Mismatched mapping IDs fail. If there
is no reliable ID, verify the build independently and supply `--mapping`.
An exit code of zero only confirms that the tool ran. Label synthetic frames
as synthetic, especially when testing an inlined or merged class.

When a type disappears, check `usage.txt` for a whole-class entry. Also look
for the original constructor inside another class section in `mapping.txt`.
Inspect the actual thrown object or allocation site to confirm a suspected merge.

If original names matter, compare the current build, a build without the broad
rule and a narrowly scoped alternative. For example, test
`-keep,allowshrinking class org.example.errors.** extends java.lang.Exception`
against the actual reporter. Verify that unused types can disappear. Keep
stack-trace policy in the app. Avoid forcing every library consumer to keep
every exception. Record whether remote crash processing was tested.

## Hilt aggregation

Use [check_hilt.py](../scripts/check_hilt.py) when a rule retains
`hilt_aggregated_deps`. Locate the generated Java tree and Dagger component
for the exact variant. Compare the same two source files before and after.

```sh
python3 -B "$SKILL_DIR/scripts/check_hilt.py" app/build demoRelease --tree generated/App_ComponentTreeDeps.java --component generated/DaggerApp_HiltComponents_SingletonC.java
```

- The expected set comes from individual Java imports in the tree. Other
  layouts, wildcard imports and missing inputs need manual review. A generated
  component fingerprint is optional. A changed fingerprint calls for a source diff.
- Review `remaining` for literal DEX classes and mapped survivors. A removal
  requires agreement with a whole-class entry in `usage.txt`. Member headings
  ending in a colon are insufficient. Entries lacking evidence are `unconfirmed`.
- Exit 1 flags survivors or unconfirmed removals, which may be expected in a
  baseline. Exit 2 indicates unusable inputs. Review warnings even on success.
- Trace a real injection path through the generated component. Test startup
  and one affected entry point, such as a service or worker, on a minified build.
  Distinguish a local test event from remote delivery.

## APK resources and native calls

Use [compare_apks.py](../scripts/compare_apks.py) with two existing APKs of
the same variant, ABI coverage and packaging. Provide a trusted SDK `aapt2`
for resource-name comparisons. Omitting it skips only the name comparison.

```sh
python3 -B "$SKILL_DIR/scripts/compare_apks.py" before.apk after.apk --aapt2 /path/to/aapt2 --check-jni
```

- Deltas are after minus before. APK bytes include compression, alignment and
  signing. Packaged DEX bytes include every top-level DEX, potentially including
  extra desugared library code. Compare the R8 task separately with `measure.py`.
- Check resource table fingerprints, file changes under `res/`, and added and
  removed type/name pairs. A changed table digest alone cannot identify lost
  resources. Samples are capped by `--limit` (default 10). Inspect suspected
  dynamic lookups with realistic names and configurations. Test inflation, theme
  resolution and drawing if the caller is a view.
- Distinguish reflection on generated R fields from resource-table lookup through
  `Resources.getIdentifier`. A global rule on R fields can also affect resource
  shrinking. Check the names and values actually used by the app and its SDKs.
- JNI comparison checks the final declaring class, dispatch kind, method name,
  parameter and return descriptors in all packaged DEX. Check per-ABI `.so`
  changes too. With `--check-jni`, a signature difference returns 1. Input
  errors return 2. An unchanged signature list cannot prove native linkage.
- Check the effective native rules, including `includedescriptorclasses`.
  Check exported JNI names or registration code and any native-to-Java lookups.
  Exercise the real call on a supported ABI with valid arguments. Distinguish
  successful data transfer from a visually verified rendering result.

## Parcelable restoration

Check how the app actually reads each value. Match a sender in a router, activity
result or saved state to its reader and class loader. Look for polymorphic values,
Kotlin objects, annotations and separate JSON serializers. Confirm which rules for
`CREATOR` originate in the default configuration, the app and each dependency.

```sh
python3 -B "$SKILL_DIR/scripts/check_parcelables.py" app/build demoRelease --package org.example --list
python3 -B "$SKILL_DIR/scripts/check_parcelables.py" app/build demoRelease --class 'org.example.Place$Station' --require-original-name
```

[check_parcelables.py](../scripts/check_parcelables.py) inspects concrete subtypes
reachable through the DEX class and interface hierarchy. It checks declared
`public static final CREATOR` fields and their descriptor types. External supertypes
can make the hierarchy incomplete. Run the same package inventory on both builds
and pass expected names explicitly with repeated `--class` to catch vanished types.
Require original binary names when existing callers or saved data depend on them.
Each `--package` must match at least one concrete Parcelable in that package
or a subpackage, even when other packages or explicit classes match. Exit 1
reports missing classes or invalid declarations. Exit 2 indicates unusable
input and lists any package prefixes that matched no concrete Parcelables.

### Test the actual read

Compile [ParcelProbe.java](../scripts/ParcelProbe.java) in a separate Android test
harness with an Android SDK of API 33 or higher. Keep fixture construction outside
the target's R8 inputs. It can otherwise keep the very classes being tested.

```java
Place result = ParcelProbe.bundle(station, Place.class, true);
Place extra = ParcelProbe.intent(station, Place.class, true);
```

- Supply real instances and the type the reader expects. Both paths force a
  write and read through a fresh Parcel. An in-memory Bundle alone can hand back
  the original instance. Pass `true` for the typed platform overload on API 33+
  and `false` for the legacy overload. Test the actual app wrapper separately
  if its API gates, array handling or class loaders differ.
- Repeat reads to exercise cached creators. For the typed platform path, check
  `ParcelProbe.creatorEnclosedBy(station.getClass())`. The
  [Android Bundle reference](https://developer.android.com/reference/android/os/Bundle)
  warns that a creator without the correct enclosing class can cause an exception.
  A field may be present even if R8 merged or detached its implementation.
  Test the affected API level before claiming a platform-specific fix.
- Compare meaningful fields explicitly, including inherited mutable properties.
  Set non-default values. A successful read, matching parcel bytes or generated
  equality can all miss a field omitted by both the writer and reader.
- To compare builds, load the old and new artifacts with separate app class
  loaders sharing only platform and test classes. Pass an old instance as input
  and the new expected class as the second argument. Check nested values and
  singleton identity with the reader's loader. This is a compatibility probe.
  Verify process recreation in the app separately. Never use Parcel as a durable
  storage format.
- Scope fixes to the requirement. Preserving a field, its owner's binary name,
  the creator's enclosing class and a sealed hierarchy's Kotlin metadata are
  distinct checks. A second flavor may pull in a rule that masks a failure.

## Enum reflection and serialization

Start with enum types used in network calls, saved settings, database conversion
or reflective UI lists. Keep an ordered set of original types across builds.
An enum's constants are initialized by its class initializer. R8 can inline
the constructor and remove synthetic helpers while preserving all entries.
Check the constants and the actual caller. Apply the separate DTO constructor
audit to the containing classes.

```sh
python3 -B "$SKILL_DIR/scripts/inspect_dex.py" app/build demoRelease --class org.example.Sort --enum --field Distance
python3 -B "$SKILL_DIR/scripts/measure.py" app/build demoRelease --rule-prefix="-keepclassmembers class * extends java.lang.Enum"
python3 -B "$SKILL_DIR/scripts/check_enum_rules.py" app/build/outputs/mapping/demoRelease/configuration.txt --class org.example.Sort
```

[check_enum_rules.py](../scripts/check_enum_rules.py) lists candidate field-name
protections and their sources. `possible_dependency_masking` highlights
matches from Maven coordinates in AGP section headers. Repeat `--class` for
multiple enum types. The default includes unqualified field rules and rules
for Gson's `SerializedName`. Repeat `--field-annotation` to supply your own
annotation set. Verify that the relevant fields carry those annotations.

This is a conservative text scan of simple positive patterns, including
`enum *` and `class * extends java.lang.Enum`. It skips conditional rules,
rules allowing obfuscation, complex member specifications and negations.
Local files and unrecognized dependency formats need manual attribution.
Exit 0 means the scan ran. A match alone cannot prove which rule mattered.

Check the owners of the merged rules. An unrelated dependency may preserve all
fields and hide a broken lookup. For a shared library, reproduce the call with
its real enum bytecode, the active serializer's rules and the same R8 version
without the unrelated SDK. If code uses `getField(entry.name)`, renaming the
field can break the lookup even when a JSON annotation remains. Test a fallback
path too. It may send the enum name instead of the server key.

[EnumProbe.java](../scripts/EnumProbe.java) is a small Java 8 helper for a trusted
test environment. Compile it separately from the optimized target. Use final
binary names from that build's mapping. Class names, including the annotation
class, can change between builds. Quote nested names containing a dollar sign.

```sh
javac --release 8 -d scratch "$SKILL_DIR/scripts/EnumProbe.java"
java -cp "scratch:optimized.jar" EnumProbe org.example.Status
java -cp "scratch:optimized.jar" EnumProbe --serialized-name com.google.gson.annotations.SerializedName org.example.Sort
```

The example requires an existing scratch directory and JVM class files with
runtime dependencies on the classpath. Use the platform classpath separator.
For Android, compile the helper class with D8 and run it in an isolated test
process with the minified DEX available to the same class loader.

```sh
d8 --min-api 24 --output scratch/probe.jar scratch/EnumProbe.class
```

Choose the target API for the test. Use `inspect_dex.py --class` for each enum
and the annotation type to find their `dex_name` in the matching build. Pass these
names to the probe in the same logical order in each build. Only run code from
trusted inputs on an authorized device. Class initialization runs code. Keep the
probe independent of the app build so no test references influence shrinking.

The probe fails on lookup errors and emits ordered rows for `enumConstants`,
`name`, `ordinal` and `Enum.valueOf`. The optional annotation mode also checks
`getField(name)`, field identity and a string-valued `value()` annotation on
every entry. Compare rows across builds using the same input order. For mixed
annotation coverage use a focused app test. Invoke the actual converter for
wire values and test upgrades with existing data before claiming compatibility.

### Compare Retrofit JSON and map keys

[EnumJsonProbe.java](../scripts/EnumJsonProbe.java) compares two trusted JVM
class-file builds offline. It exercises Retrofit request and response body
converters without executing a network request. Its CLI uses the default Gson
converter. Supply local test dependencies for Retrofit, converter-gson, Gson,
OkHttp, Okio, and any required Kotlin runtime on `TEST_CP`. Keep the target
enum classes off that parent classpath. Use matching final names from each
mapping, in old/new pairs. The input JARs must contain JVM classes, not DEX.

```sh
javac --release 8 -cp "$TEST_CP" -d scratch "$SKILL_DIR/scripts/EnumJsonProbe.java"
java -cp "scratch:$TEST_CP" EnumJsonProbe --map old.jar new.jar org.example.Status a.b
```

- The helper compares names, order, outgoing JSON values, old JSON read by
  the new converter, and the behavior of an unknown token. Use `--map` when
  the enum appears as a key. It tests each constant as a key in a singleton
  `Map<EnumType, String>`. Keys can depend on `toString()` even if ordinary
  enum values use an annotation.
- Unknown values may decode to null, a null key, a fallback entry, a dropped
  key or an exception. Compare with the intended contract. Unchanged behavior
  alone does not show that downstream code tolerates null. Exercise multiple
  keys together and test older aliases in a real payload.
- For configured clients call `EnumJsonProbe.compare(oldClient, oldClass,
  newClient, newClass, map, unknownToken)` with a genuinely unknown token.
  The helper passes empty annotation arrays. For method-specific converters,
  custom key types, different library versions or minified Android DEX,
  use an isolated integration test with each build's actual converter stack.
  Keep JSON values private. Compare parsed keys, types and values, and check
  raw bytes separately if the protocol requires byte equality.
- Read an old response, inspect the typed result, serialize a request and
  verify the actual request body. Check map keys, optional fields, lists,
  and nested containers. Retrofit's string converter for query or path
  parameters is a separate code path. Invoke it explicitly when applicable.
