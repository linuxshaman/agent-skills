# WorkManager and Hilt after shrinking

Use this check when a previously scheduled job must survive a change in build
rules, package name, worker implementation or dependency injection. Separate
class resolution, construction, scheduling, and the result of the work.

## Establish what must survive

1. Trace the request builder to the enqueue call. Record the class, unique work
   name, policy, tags, constraints and interval. Check the cancellation and
   progress observers too. A unique work name does not automatically become
   a tag. Check for an explicit tag before relying on cancellation by tag.
2. Start from the previous version's scheduled workers. Check what binary
   names were actually stored, including nested classes. A rename can break
   an update even if scheduling and running within the new APK succeeds.
3. Inspect the selected variant's merged rules for `ListenableWorker`,
   `HiltWorker` and the app's own classes. Check which dependency contributes
   each rule. A rule targeting only subclasses of `Worker` can miss a
   `CoroutineWorker`. Test removal of one overlapping protection at a time.
4. Trace the application's actual WorkManager initialization and factory.
   Check the two-argument constructor if the default factory uses reflection.
   For Hilt, follow the generated binding for the assisted factory, including
   which application configuration installs it. An assisted worker can have
   additional injected constructor arguments.

## Static check on each optimized variant

Run [check_workers.py](../scripts/check_workers.py) with original binary names
taken from call sites or an earlier build. Inputs are read locally.

```sh
python3 -B "$SKILL_DIR/scripts/check_workers.py" app/build demoRelease --class org.example.PlainWorker --hilt-class org.example.SyncWorker --component generated/DaggerAppComponent.java
```

- Repeat `--class` for a name and ancestry check. Use `--default-class`
  to also require a public `(Context, WorkerParameters)` constructor for
  the reflective factory. Use `--hilt-class` for injected workers
  and `--component` for the matching variant's generated Dagger Java sources.
  The default expectation is a stable original name. Pass
  `--previous-mapping old/mapping.txt` to compare against the prior final
  names for the **same original types**. Verify the old artifact separately.
  For a source rename or intentional factory alias, trace the old stored
  string through the migration explicitly.
- The script resolves the mapping, checks DEX marker IDs where available,
  walks superclasses and flags missing, abstract, ambiguous or renamed targets.
  In generated Java methods mentioning `WorkerAssistedFactory`, it checks
  literal key arguments to `put`, `singletonMap`, `Map.of` and `ImmutableMap.of`.
  A name inside a provider call or another map value does not count as a key.
  Inspect dynamic keys, unfamiliar generated formats and incomplete class
  hierarchies manually.
- Exit 0 means all requested static checks passed, 1 means at least one
  expectation was not confirmed, and 2 indicates invalid inputs. Review
  warnings. A generated key can exist even if the runtime factory is never
  installed. The script does not execute a constructor or check custom factories.

## Upgrade and queue comparison

On an authorized, disposable test device, enqueue representative work in the
old minified build. Use a real scheduling path where feasible. For a controlled
queue test keep a constraint unmet and prevent app startup from intentionally
cancelling or replacing the job. Keep the same test identity and settings.
Capture a consistent snapshot after enqueue completes. Update in place using
a compatible signing identity and retain app data. Capture again after startup
settles, before allowing work to run. A clean install is a separate check.

If authorized test snapshots are available, run
[compare_work.py](../scripts/compare_work.py) on **closed, checkpointed**
copies of the WorkManager SQLite database. Supply the literal stored class
names. Keep snapshots private. Never copy just the main file from a live WAL
database or run the comparison directly on an app's active database.

```sh
python3 -B "$SKILL_DIR/scripts/compare_work.py" old.db updated.db --worker org.example.SyncWorker
python3 -B "$SKILL_DIR/scripts/compare_work.py" updated.db after-run.db --worker org.example.SyncWorker --observe
```

- The script reads only scheduling metadata and reports counts without
  printing IDs, input data or outputs. It rejects nonempty WAL or journal
  sidecars. It cannot detect a WAL omitted during copying.
- The default check follows ENQUEUED and BLOCKED rows by ID. It flags missing
  or new IDs, changed class names, state, interval or attempt count. It also
  compares generation and period count when both schemas expose them.
  Use this mode only for a queue expected to remain unchanged. A deliberate
  replacement, cancellation or migration can explain a difference.
- `--observe` describes transitions after execution, including terminal states
  and counters. Exit 0 in this mode means the comparison ran with matching
  pending input rows. A changed queue is allowed. Both modes return 1 when
  a requested worker lacks pending input, and 2 for unusable snapshots.
  WorkManager's internal database schema can change. Use instrumentation
  and public WorkInfo queries if snapshots are unavailable.

## Verify construction and execution

Let the constraints be met under controlled conditions. If using an explicit
scheduler trigger, record which constraints and timing it bypasses. Correlate
the old request ID with the actual factory lookup, the instance returned and
entry into `doWork()` or `startWork()`. Check foreground events or progress
when relevant. With a test harness, exercise the configured factory with the
previously stored class string. Keep test-only references outside R8's inputs.

- A missing class, missing Hilt key or failed reflective construction requires
  investigation before the business logic runs.
- An observed worker returning failure or retry has already been created.
  Inspect input, session state, entitlement, connectivity and cancellation.
  A scheduler status alone cannot establish where a failure occurred.
- A periodic request can return to ENQUEUED. Check progress, the period
  counter and logs for the same ID. Re-run the same scenario on the baseline
  if the job cancels or takes a fallback path.

Report what was exercised in each variant. Distinguish synthetic requests,
real UI scheduling, in-place upgrades and actual network completion.
