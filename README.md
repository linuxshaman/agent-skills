# Agent Skills

Practical skills for AI coding agents. Each skill lives in its own directory
under [skills/](skills/) and can be installed independently.

## Android

### [android-r8-audit](skills/android-r8-audit/SKILL.md)

Find out why a class survived shrinking, why a release build lost a JSON
field, or how much a keep rule costs in DEX bytes. The skill traces rules
back to the app, its modules, or its dependencies and checks what R8
kept in the selected variant.

#### Install

From your Android project, run the [Skills CLI](https://github.com/vercel-labs/skills)
and select your coding agent.

```sh
npx skills add linuxshaman/agent-skills --skill android-r8-audit
```

#### Try it

Start with an existing minified build. Replace `demoRelease` with your variant.

> Audit the R8 rules for demoRelease. Trace broad keep rules and duplicate
> consumer rules to their sources. Show me which ones to investigate first
> and what could break if I remove them. Leave the project unchanged.

> After minification, Gson returns maps instead of Product objects in
> Catalog.products. Trace the Retrofit response type from the service
> declaration to the final DEX and show where the type is lost.

> Add a Gradle check for our release variants that catches erased Retrofit
> response types. Demonstrate a failing case in the sample before changing
> the app.

#### What you can check

- [Build measurements and rule audits](skills/android-r8-audit/SKILL.md#measure-a-build)
  cover DEX size, class counts, consumer rules, and AndroidX `@Keep`.
- [Runtime contracts](skills/android-r8-audit/references/verified-checks.md)
  cover Gson constructors, enum values, Parcelable restoration, JNI, and Retrace.
- [WorkManager upgrades](skills/android-r8-audit/references/workmanager.md)
  cover persisted worker names, Hilt keys, and queued work across app updates.
- [Gradle regression checks](skills/android-r8-audit/references/regression-tests.md)
  include a plugin template and a sample that deliberately loses a generic type.

The inspection scripts use Python 3.9+ and the standard library. Some checks
also need a JDK, the Android SDK, or the project's Gradle dependencies.
Use DEX files and mapping reports from the same build. Verify runtime behavior
on a minified build, especially when an upgrade must read existing data.

#### Update

```sh
npx skills update android-r8-audit
```

If you copied the Gradle plugin into your project, review and merge template
changes separately.

## License

[MIT](LICENSE) © 2026 linuxshaman
