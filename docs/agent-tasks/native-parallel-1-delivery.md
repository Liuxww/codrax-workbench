# Native parallel task 1 delivery

Date: 2026-10-16. Scope: native fact ingestion, source scope discovery, detector
identity, frame inventory, and source quality. This delivery records the work
present in the task-owned files; it does not claim full parity with every
Trace Streamer export schema or validation on customer traces.

## Files

Production files changed:

- `native/unit_sources.cpp`
- `native/unit_scopes.cpp`
- `native/fact_store.cpp`
- `native/fact_store.h`
- `native/sys_decoder.cpp`

`native/trace_lexer.cpp` was not changed in this task. Its existing `X` token
mapping is consumed by the scheduler-fact path.

Tests and synthetic inputs added:

- `tests/test_native_parallel_1_sources_scopes.py`
- `tests/fixtures/native_parallel/1/fact-scope-complete.ftrace`
- `tests/fixtures/native_parallel/1/startup-aosp.ftrace`
- `tests/fixtures/native_parallel/1/startup-harmony.ftrace`

The test creates its small Trace Streamer SQLite export and binary SYS page in a
temporary directory; neither is a customer Trace or committed binary fixture.

## Implemented behavior

### Fact-family coverage and source outcomes

Every admitted source reports `fact_family_coverage` for scheduler,
functions/call stacks, async markers, thread lifecycle, clock sync, priorities,
CPU frequency and limits, wakeup, blocked reasons, Binder, IO intervals,
filemap, file IO, BIO latency, interrupts, CPU idle, present signals, and
non-quantitative scheduler states. Each family carries `status`, `row_count`,
`complete`, and a reason. In particular, `available_empty` means it was scanned
and no rows were observed; it is not the same as `unavailable`, `failed`, or
`not_attempted`.

Example:

```json
{
  "scheduler": {
    "status": "partial",
    "row_count": 1,
    "complete": false,
    "reason": "unknown_scheduler_state_rows_retained_without_durations"
  },
  "nonquantitative_states": {
    "status": "available",
    "row_count": 2,
    "complete": true,
    "reason": "complete_state_counts_only_no_scheduler_durations"
  }
}
```

Unknown scheduler labels are retained as counts and reduce scheduler-duration
coverage. `X`/exited state rows are also counted, but never added to Running,
Runnable, Sleep, D-state, or IO duration. Malformed recognized binary SYS event
payloads are skipped with a quality diagnostic, and affected fact families are
marked partial rather than silently complete.

Direct ftrace/SYS ingestion, official Trace Streamer SQLite export ingestion,
and prepared fact-asset reuse preserve distinct capabilities. Unsupported
formats are reported as unsupported with unavailable fact families; parser or
identity errors are failed; sources excluded by the frozen descriptor are
not_attempted. No unsupported family is represented as a measured zero.

### Identity, prepared assets, and bounds

Source identity retains the descriptor's source ID, path, SHA-256, side,
filesystem/local-copy identities, plan identity, test-case name, and execution
ID when provided. Recovery identity also binds parser generation, fact-store
generation, configured limits, present-fence adapter, conversion identity,
Trace Streamer identity, and source supplement identity.

New persisted recovery assets use `native-fact-asset/1`, fact generation 4,
and atomically commit `facts.psfacts`. A recovery asset whose source/parser
identity or generation does not match is rejected as failed; it is not silently
replaced by reparsing a different input. Fact-store v4 is written; checksummed
v3 and legacy v2 reads remain supported. Cancellation is checked during source
parsing, SQLite queries, persistence, and asset loading/saving. Existing byte,
event, record-size and SQLite row budgets remain enforced.

Ranges continue to use half-open `[start_ns, end_ns)` overlap/point semantics.
The unit consumes the existing `source_clock_alignment` result and preserves it
on source identity: capture time is taken from the 14-digit filename timestamp
before `@`, anchored to the first observed event under the existing contract.
The `@` suffix is not interpreted as a timestamp. This task does not add a
second clock conversion implementation.

### Detector identity and frame inventory

The AOSP `jank_event_sync` detector keeps the existing `jank_frames > 6`
threshold, last duplicate `jank_frames` field wins, excludes `android.anim`,
associates the marker with its enclosing `doFrame`, and keeps record/metric
identity tied to source, frame identity, declared count, and detector revision.
The Harmony radar detector keeps `filterType == 0` and
`skippedFrameTime > 100 ms`; it associates the event through the enclosing
`ReceiveVsync`, and retains page/window, vsync, and event details. Repeated
radar events in one receive-vsync interval are retained under one frame metric.
Detector thresholds and rule revisions are explicit in output; the old
statistics are not replaced with the `native-scope/1` identity.

`frame_inventory` is derived from the full discovered frame directory, not the
problem-operation list. It includes normal, anomalous, and unmeasured frames
across admitted sources and execution IDs, with total, measured-normal,
observed-anomaly, and unmeasured counts. A no-jank/deep-investigation pruning
decision does not remove rows from this base inventory.

### Fence and startup scope discovery

Fence range discovery keeps the reverse presentation-to-application evidence
path and emits an `application_match_proof`: matched frame, predecessor,
composition/presentation anchors, selected present gap, and the original
half-open user window. If reverse matching cannot establish a qualifying
chain, the legacy fixed-lookback candidate path is retained and explicitly
reported as `association_unresolved`; it is not promoted to a proven
application association. A fallback cannot create presentation evidence or
claim an app frame was presented.

Automatic startup discovery emits source-bounded scopes and milestones rather
than a startup conclusion. AOSP lifecycle/startActivity, app/guest focus and
owned submission evidence are considered; ambiguous desktop association stays
ambiguous. Harmony startup uses native lifecycle evidence, package-qualified
desktop UP association when unique, and application RS transaction evidence.
An RS submission is not labeled a display/presentation endpoint. A correlated
present-fence wait end is the presentation endpoint; otherwise the endpoint is
reported as requiring correlated presentation evidence or not observed.
`stop_at_first_frame` is preserved in the observation and does not upgrade a
submission to a presentation claim.

## Frozen interface usage and result examples

No `interface_requests` were required. This implementation uses the frozen
`SourceSet`/`ScopePlan` boundary, borrowed `Store` lifetime owned by each source
entry, half-open nanosecond ranges, source descriptor identities, and the
existing `source_clock_alignment` contract. It does not modify shared headers,
controllers, Python production rules, or build registration.

Representative detector identity fields:

```json
{
  "record_id": "<stable legacy-compatible identity>",
  "metric_id": "<stable metric identity>",
  "definition_revision": "harmony-radar/filter-zero-skipped-gt100/1",
  "scope": {
    "platform": "openharmony",
    "vsync_id": 3762,
    "page_name": "Photos Home Page",
    "skipped_frame_time_ms": 125.0
  }
}
```

Representative unresolved Fence proof:

```json
{
  "status": "association_unresolved",
  "method": "fixed_lookback_fallback",
  "half_open_window": {"start_ns": 100, "end_ns": 200},
  "candidate_frame_count": 2
}
```

Errors, missing evidence, partial coverage, cancellation, and budget exhaustion
remain distinct. A source parse error is not converted into an observed source;
an unsupported format is not a parse success; cancellation aborts the native
unit rather than returning an apparently complete result.

## Remaining limitations

- The direct parsers do not synthesize Trace Streamer-specific file-system
  samples or BIO latency. Those families remain explicitly unavailable for
  direct ftrace/SYS. Some official SQLite exports also do not expose raw async
  endpoints, lifecycle events, IO, presentation, idle, or interrupt payloads;
  coverage follows the observed export schema and remains unavailable/partial
  where evidence is absent. This is not full event-for-event equivalence with
  every Trace Streamer build/schema.
- A malformed SYS payload is skipped and marks parser quality partial, but the
  affected event's semantic contents cannot be recovered from that payload.
- Fence fallback candidates are diagnostic only when the reverse chain is
  unresolved. This task does not invent cross-source frame links or infer that
  a candidate was presented.
- The startup milestones and endpoints are validated only with synthetic
  fixtures here. New vendor-specific lifecycle names and uncorrelated display
  signals remain unknown until their event semantics are supplied and mapped.
- No real customer Trace performance/result equivalence was measured in this
  task; no private Trace was accessed.

## Tests and final validation

The added test file covers source-family coverage, SYS X/unknown states and
malformed payloads, old detector thresholds/identity, complete frame inventory,
recovery identity, multiple execution IDs and partial failures, clock
alignment, half-open Fence fallback proof, and AOSP/Harmony startup milestones.

Final validation was performed after the task-owned implementation and tests
were complete, using the repository's full native build in an isolated output
directory. MSVC was invoked in UTF-8 source mode; process-local warning
suppression was used for existing MSVC warning classes in the shared codebase
because the default `/W4 /WX` otherwise rejects unrelated legacy diagnostics.
No project build settings or out-of-scope source files were changed.

```powershell
$env:PYTHONPATH = "<repo>\src"
$env:CL = "/utf-8 /wd4456 /wd4457 /wd4458 /wd4459 /wd4310 /wd4244 /wd4834 /wd4819 /wd4267"
<venv>\python.exe -m perfsage.vnext.build_native --compiler <MSVC-cl.exe> --output <isolated-dir>\perfsage-vnext-verified.dll --incremental
$env:PERFSAGE_NATIVE_LIBRARY = (Resolve-Path <isolated-dir>\perfsage-vnext-verified.dll).Path
<venv>\python.exe -m pytest -q tests\test_native_parallel_1_sources_scopes.py
```

Per the latest user instruction, the implementation, fixtures, tests, and this
delivery were completed before starting validation; no tests or builds were
run during edits. The full native DLL built successfully, and the test result
was `14 passed in 1.54s`. Pytest also emitted a non-failing atexit
`PermissionError [WinError 5]` while resolving its temporary test directory;
all 14 tests had already passed. The build snapshot was retried after another
workspace window changed native sources during earlier link attempts; the
accepted build passed the source/header snapshot guard.
