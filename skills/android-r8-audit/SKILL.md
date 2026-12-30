---
name: android-r8-audit
description: Audit Android R8 and ProGuard rules, AndroidX @Keep, library consumer rules and Gson constructors. Compare minified builds, Retrofit enum JSON, WorkManager upgrades, Hilt bindings, Parcelable restoration, Kotlin metadata, resources and JNI signatures. Use for optimization, release-only failures, Retrace and adding automated R8 regression checks to Gradle builds.
---

# Android R8 audit

Start with the user's question. For an existing build, inspect its outputs first.
For a release-only failure, identify the first failing lookup and its caller.
For a size investigation, establish a reproducible baseline before proposing changes.

For focused checks of exception names, Hilt aggregation, APK resources, JNI or
Parcelable restoration, use the relevant section of the [verification guide](references/verified-checks.md).

## Establish the scope

- Identify the application module, full variant name, build directory, AGP and R8
  versions, minification settings and selected default rules. Check the real task
  and flavor wiring in this project. A debug build can skip R8 entirely.
- Keep variants separate. For a before/after comparison, hold sources, dependencies,
  tools, build inputs and variant constant apart from the change under test.
  Record results before another build overwrites the reports.
- If a build is needed, use the project's variant-specific R8 or build task.
  Inspect the exact Gradle task graph with `--dry-run` first. Even a minification
  task may trigger a mapping upload. For local measurements, exclude unrelated
  upload tasks and confirm the resulting graph before running the build.
- For repeated local R8 experiments with one-off inputs, check free space and
  the configured Gradle build cache directory. When results are unlikely to be
  reused, pass `--no-build-cache` on both the dry run and the measured build.
  This skips local and remote build cache reads and writes for that invocation.
  Gradle can still skip up-to-date tasks and write normal build outputs. The
  flag leaves existing cache entries intact. Keep normal development and CI
  settings unchanged unless the user requests a different policy.

## Automate regression checks

For repeatable build checks, follow the [Gradle guide](references/regression-tests.md).
Inspect existing verification first. The [plugin template](assets/r8-check/build.gradle.kts)
can check Retrofit with Gson, Parcelable creators, workers and reflective routes.
Select the contracts and variants used by the host. Prove detection with the
isolated sample before relying on a passing app build. Keep sample models and
experimental rules out of production.

## Measure a build

Run [scripts/measure.py](scripts/measure.py) with Python 3.9+ using the script's
absolute path. Resolve the example's `SKILL_DIR` to the directory containing this
file. Supply the application module's build directory and exact variant name.

```sh
python3 -B "$SKILL_DIR/scripts/measure.py" app/build demoRelease --package org.example.app --package org.example.shared
```

The script reads local artifacts and prints JSON to stdout. It uses only the
standard library. Without `--package`, the scope includes dependencies. Obtain
code packages from source declarations, since the application ID may differ.

- Use `--seed-prefix org.example.lib.` for literal seed counts and
  `--class-suffix Provider` for final DEX names. Repeat flags as needed.
- Use `--rule-prefix="-keep class org.example."` to compare matching directives
  in module consumer rules and the merged configuration. Inspect `sources` to
  identify rules contributed by dependencies. Counts normalize spaces and comments.
  They do not evaluate conditions or establish redundancy.
- The default DEX directory is under `intermediates/dex/<variant>/minify…WithR8`.
  Reports come from `outputs/mapping/<variant>`. With default paths the reader
  also checks the task's intermediate mapping. When the output mapping is stale,
  it selects an intermediate copy with a matching DEX marker. Explicit inputs
  take precedence. Use `--dex-dir`, `--reports-dir` and `--mapping`
  for other layouts. Point to one set of raw `classes*.dex` files.
  The reader supports standard little-endian DEX 035 and 037–040.
- Read `warnings` first. Missing reports limit the metrics. Resolve mismatched
  mapping IDs before interpreting names. If marker IDs are unavailable, verify
  the provenance of the artifacts independently.

## Interpret the results

Report uncompressed DEX bytes, class definitions, file count and deltas for
each variant. Use the same package filters across comparisons. APK download
size, installed size and startup time require their own measurements.

- `seeds.exact_names_in_dex` counts original seed class names also found in DEX.
  It cannot tell which rule retained a class or whether all members survived.
- `mapping.changed_entries` includes mappings to removed-class placeholders.
  Prefer `renamed_in_dex` for changed original names whose targets exist.
  Check `distinct_renamed_targets` for many-to-one mappings. The
  `without_external_synthetic` filter only excludes names containing
  `$$ExternalSynthetic`. Other generated classes can remain.
- Check `usage.txt` and mapped targets before claiming a class was removed.
  An original name can disappear when a class is renamed.

## Validate library consumer rules

Use [scripts/validate_consumer_rules.py](scripts/validate_consumer_rules.py) for
library rules exported to consuming apps. Check the module's `consumerProguardFiles`
declarations. App rules and rules used only to build a library have a different scope.

```sh
python3 -B "$SKILL_DIR/scripts/validate_consumer_rules.py" --agp-version 9.2.1 .
python3 -B "$SKILL_DIR/scripts/validate_consumer_rules.py" --r8-jar /path/to/r8.jar library/custom-consumer.pro
```

- Replace the example version with the project's exact Android Gradle Plugin version.
  The first form uses its cached builder JAR under `GRADLE_USER_HOME` or `~/.gradle`.
  For a custom R8 override, pass a trusted JAR containing the active R8 version.
  The script never downloads dependencies. Confirm `r8_version` against the build.
- Use a compatible JDK, optionally via `--java /path/to/jdk/bin/java`. The
  [Java helper](scripts/ConsumerRules.java) runs R8's `ProcessKeepRules` with
  library validation enabled, once per file in a single JVM. Some R8 versions
  lack this API. A validator setup error leaves the audit incomplete.
- Directories are scanned for `consumer-rules.pro`, skipping common build and cache
  subdirectories. Pass other files explicitly. Overlapping paths are deduplicated.
  The scan includes inactive modules. Use `configuration.txt` to confirm which
  rules reach a particular build.
- JSON on stdout includes the input count, number of failing files and individual
  diagnostics. Exit codes are 0 for no validation errors, 1 for errors in rules,
  and 2 for an input or tooling failure. Check warnings separately.
- A successful app build can still contain invalid consumer rules. When a wildcard
  fails, identify the runtime lookup before narrowing the attributes. Check mixed
  lists and repeated directives. Validate again, compare merged rules and check
  the corresponding DEX or runtime behavior. Passing validation alone says
  nothing about overly broad but legal rules.

## Audit AndroidX @Keep

Use [check_keep.py](scripts/check_keep.py) on pre-R8 class files from the
same variant as the merged rules. Follow the [annotation audit and saved-data
checks](references/verified-checks.md#androidx-keep-and-duplicate-rules).
Report library annotations, full-class retention and direct rule overlaps
separately. Verify the caller before recommending removal.

## Check Retrofit and Gson models

Use [check_constructors.py](scripts/check_constructors.py) to compare the
pre-R8 JVM classes with the matching DEX. See the [constructor checks](references/verified-checks.md#retrofit-and-gson-constructors)
for discovery limits, reflective allocation, defaults and cache compatibility.
Confirm converter behavior before adding or removing constructor rules.

## Check enum contracts

Follow [enum reflection and serialization](references/verified-checks.md#enum-reflection-and-serialization).
Look for dependency rules that can mask a failure with
[check_enum_rules.py](scripts/check_enum_rules.py). Check constant lookup and
order with [EnumProbe.java](scripts/EnumProbe.java), then compare actual
wire values, map keys and unknown tokens with [EnumJsonProbe.java](scripts/EnumJsonProbe.java).
Treat enum initialization separately from DTO constructor retention.

## Verify scheduled workers

Follow [WorkManager and Hilt after shrinking](references/workmanager.md).
Check DEX names, ancestry and generated keys with
[check_workers.py](scripts/check_workers.py). For an upgrade, compare
authorized test snapshots with [compare_work.py](scripts/compare_work.py).
Verify factory construction and worker execution separately from business outcomes.

## Check reflective entry points

Use [scripts/inspect_dex.py](scripts/inspect_dex.py) to check specific classes.
Build the expected set from callers or a known-good build. Selecting classes only
by the annotations left in the optimized DEX would hide missing annotations.

For example, a Kotlin factory may read a class annotation, find the companion
object and call a method by its string name. Verify both halves of that lookup.

```sh
python3 -B "$SKILL_DIR/scripts/inspect_dex.py" app/build demoRelease --class org.example.Route --annotation org.example.Path --annotation kotlin.Metadata --field Companion
python3 -B "$SKILL_DIR/scripts/inspect_dex.py" app/build demoRelease --class 'org.example.Route$Companion' --annotation kotlin.Metadata --method parse
```

- Use original binary names for classes and annotation types. The script resolves
  both through the selected mapping. Use `--dex-names` to pass literal final names
  when inspecting raw DEX without a mapping. The path overrides match `measure.py`.
- Repeat `--class` to apply the same checks to each class. Repeat `--annotation`
  to require multiple runtime-visible annotations on the class. Omit it to list
  visible types. The check uses the class annotation set in the
  [DEX format](https://source.android.com/docs/core/runtime/dex-format).
- Use `--require-original-name` for types whose names must survive, such as
  exceptions reported by name. Use `--enum` to list final constant field names
  on an enum. This list is sorted and cannot establish declaration order.
- Use `--field` or `--method` for names that must survive literally on the declaring
  class. These checks do not validate signatures, overloads, member annotations,
  annotation values, or the contents of Kotlin metadata.
- Exit codes are 0 for success, 1 for unmet checks (including an absent class
  or ambiguous mapping), and 2 for invalid inputs. Inspect the JSON diagnostics
  and warnings. Run the real lookup on a minified build before claiming a fix.

## Investigate a rule or regression

1. Trace the effective rule in `configuration.txt` to its source. Check app rules,
   generated rules, local consumer rules and bundled dependency rules. Removing
   a duplicate may leave the same restriction active elsewhere.
2. Check what the caller needs at runtime. A field annotation inside
   `-keep class * { ... }` only narrows the member selection. Consider the
   actual class, member, name, constructor and attribute requirements separately.
   For an unexpected survivor, use a targeted `-whyareyoukeeping` query when a
   diagnostic build is appropriate.
3. For reflection, JNI, serializers or persisted names, follow the call through
   the mapping to the minified code. Check the actual annotations, generic
   signatures, Kotlin metadata or native entry points needed by that call.
   For class annotations and declared names, use the checks above.
4. When changes are requested, isolate one cause, rerun the same measurements
   and test the failing scenario on a minified build. For persisted state, include
   an upgrade with existing data. Retrace failures with the matching mapping.
   Distinguish static findings, device observations and untested behavior.

When sharing results, use aggregate metrics and public examples. Review variant
names, package filters and rule source paths for private identifiers. Keep project reports, mappings,
signing material and local filesystem paths out of reusable examples.
