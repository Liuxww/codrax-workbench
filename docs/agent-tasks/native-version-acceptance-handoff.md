# Native version comparison acceptance (2026-10-17)

## Scope and production boundary

The acceptance population uses two complete target test groups and two complete
baseline test groups, two cases and three execution IDs: 24 physical captures,
72 application frames, including normal operations and worse/improved/unchanged
jank populations. Identical frame IDs and capture bytes recur across independent
sources. A/B have distinct observed behavior markers; equal markers and offsets
across both baseline captures are deliberately ambiguous and must not be paired
by directory order alone.

`tests/test_native_version_acceptance.py` uses the real `tasks.submit_trace_task`
and `tasks.execute_task` path and the explicitly selected native DLL. It checks
source identity, all normal and anomalous operation frames, every execution,
actual frame-reference witnesses, case/execution correspondence, target-only
impact, completed-result reuse, and cancellation/stale-attempt/source-receipt
rejection at the result publication boundary. The late-result tests execute the
real native ABI before testing publication. A separate actual two-case task
cancels through `tasks.cancel_task` immediately after the first native receipt
is durable, then explicitly resumes. Only the remaining case invokes native
analysis; all 24 frames and both cases survive without duplication. This test
passed on R7 in 24.02 seconds (`outputs/parity-integration-version-r7-cancel-tests.log`).
It does not claim to simulate an operating-system process crash.

An additional eight-capture population has two Trace files per physical test
execution in each of four A/B groups. Each side has four captures, but only two
independent executions. Capture counts and physical execution counts are separate.
The version descriptor now freezes `acquisition_group` (dataset and selection)
before computing its plan identity. Native counting consumes this small business
identity; it must not parse the opaque download reference or count each relocated
`planned-version/<source-id>/case_execution` folder as an independent run. A
reducer test preserves the real string reference and distinct relocated paths.

The existing HTTP simulation now registers **both datasets as target data**, then
assigns the second dataset baseline using the analysis request's `dataset_roles`.
This exercises the actual user workflow. Source roles are already remapped by
`version_source_lifecycle`; `prepared_metadata.for_analysis` already remaps both
operation scopes and coverage. Original ingestion assets keep their original role.
No duplicate role-mapping implementation was added.

## Early warnings without Trace reads

`prepared_metadata.operation_execution_coverage` reports auxiliary operation-list
presence for each observed group/case/execution. Multiple Trace sources in that
same physical execution count once; records for another execution cannot fill a
gap. Missing case/execution identity remains unknown. The persisted summary has:

* `status`: complete, partial, unavailable, or unknown;
* `known_case_executions`, `with_operation_catalog`, `unidentified_sources`;
* `missing_case_executions` with side/case/execution and selection when available;
* `frame_alignment: not_checked` (catalog presence proves no frame correspondence).

The existing warning list now exposes `operation_execution_coverage_incomplete`
when only some executions have operations. Existing all-empty and unknown-case
warnings are preserved and refreshed when cached prepared metadata is reused.
The dataset remains usable for frame analysis. This is Python input metadata
validation, not a replacement for native clock alignment or operation binding.
The linear pass caches directory normalization; it does not parse Trace contents.
There are no new thresholds, settings, hard stops, cache versions, or causal rules.

Before downloads, existing `version_execution_units` can expose selected source
counts, final roles, common/unmatched case/execution directories and unknown
identities. This is a useful warning surface, not proof that frames are comparable.
Zero intersection should not silently become normal data or reject a legitimate
single-side analysis. Existing invalid provider contracts, conflicting identities,
unsafe paths and empty inputs remain validation errors. A new analysis-creation
gate or UI projection was not introduced in this change.

At the first actual native unit, existing `operation_alignment_execution` logs
already report observed/matched/unmatched frames, catalog/bound/eligible records,
clock status and reasons per source. These distinguish unavailable operations,
clock failure and legitimate trace-domain records before hours of investigation.

## R7 evidence and defects

Library: `outputs/parity-integration-20261016/build-r7/perfsage.dll`.

Initial metadata, late-result and unit run: 21 passed, one failed in 74.07 seconds,
log `outputs/parity-integration-version-r7-gate-tests.log`. The initial fixture's
indistinguishable A/B markers caused correct conservative frame-match refusal.
Distinct A/B behavior markers corrected the fixture; matching rules were unchanged.

The strengthened count/status run found two production defects, 2 failed in
30.32 seconds, log `outputs/parity-integration-version-r7-count-tests.log`:

1. `unit_population.cpp` used `source_id | execution_id` for physical execution
   counts. The eight-capture example reported four executions per side instead
   of two. Different A/B runs must remain separate, while multiple captures in
   one known case-execution directory must share a physical execution identity.
2. Per-unit operation directories included source-unresolved placeholders for
   other units. The reducer retained the first placeholder even after that
   source's real observed row arrived. The 24-capture result had all 72 bound
   frames and correct frame references, but later execution rows incorrectly
   remained `source_unresolved`. Receipt-local ownership must govern reduction.

Both failures retain strict assertions and were reported to the integration
owner for a single native correction/build. They are not waived by task status
`completed`. HTTP small and 100-versus-100 results are recorded below once run.

The first two HTTP runs failed before parsing because Windows paths ending in
`.ftrace.copying` exceeded MAX_PATH. `case_working_set` now uses the existing
extended-path adapter for actual I/O and cleanup, preserving logical source
identity paths. The ownership helper normalizes extended and resolved path
representations before equality/ancestry checks, retaining symlink rejection.
The actual >400-character copy/cleanup test, existing identity/mutation and batch
copy checks, and genuinely unknown reducer-source test passed: 4 passed, 2
symlink tests skipped because Windows link creation is unavailable, in 2.52
seconds (`outputs/parity-integration-version-r7-path-fixed-tests.log`). No test
directory was shortened to bypass this failure.

With copy I/O fixed, R7's `MappedInput` still rejected the same long logical
path at `CreateFileW` (`source open failed`). A direct actual-ABI regression
isolates this from HTTP, staging and cache depth: the Trace is physically
present, and only its logical path exceeds 260 characters. This test failed in
1.00 second (`outputs/parity-integration-version-r7-native-path-tests.log`). The
known-failing bulk HTTP attempt was cancelled rather than completing 200 failed
parses; final HTTP acceptance must use the integration owner's rebuilt library.

The full preparation/retention regression passed 32 tests with one unavailable
Windows-symlink skip in 37.43 seconds
(`outputs/parity-integration-version-r7-preparation-retention-tests.log`).

## Reproduction

From the repository root in PowerShell:

```powershell
$env:PYTHONPATH = "$PWD/src"
$env:PERFSAGE_NATIVE_LIBRARY = "$PWD/outputs/parity-integration-20261016/build-r8/perfsage.dll"
outputs/workbench-local/venv/Scripts/python.exe -m pytest tests/test_native_version_acceptance.py tests/test_prepared_metadata.py tests/test_workbench_version_units.py tests/test_native_version_reducer_parity.py -q --basetemp outputs/parity-integration-20261016/version-r8-gate-tests
outputs/workbench-local/venv/Scripts/python.exe -m pytest tests/test_workbench_version_comparison_simulation.py -q --basetemp outputs/parity-integration-20261016/version-r8-http-tests
```

Use a new basetemp for each repeated HTTP simulation: its neighboring synthetic
download roots deliberately reject accidental reuse. No real Trace or private
configuration is part of these tests. No frozen analysis baseline was regenerated.

## Final R8 gate

The four-file version gate above passed **32 tests in 88.06 seconds**, with no
skips (`outputs/parity-integration-version-r8-gate-tests.log`). This includes all
eight target-to-baseline references (four normal, four jank), 72 operation frames,
later-execution observed statuses, independent A/B execution identity, multiple
captures per physical execution, real opaque download references with explicit
frozen acquisition groups, genuinely unknown sources, actual long-path native
opens and owned copies, task cancellation/resume, and late-result rejection.
The build is the integration owner's seven-smoke-verified R8 library.

The separate real HTTP full-flow suite passed **3 tests in 454.55 seconds**,
with no skips (`outputs/parity-integration-version-r8-http-tests.log`). Its third
population downloads 100 target and 100 baseline captures across four complete
groups, ten cases and five execution IDs, retaining all **600 operation frames**.
The first two populations cover normal and anomalous baseline captures. Each
passes product/version lookup, independent raw-target dataset registration,
final target/baseline role assignment, deferred download, native analysis,
global reduction, report artifact HTTP downloads, idempotent resubmission,
owned-raw cleanup and preserved conclusions. The original long test paths were
retained. Evidence and report locations are in
`outputs/parity-integration-20261016/version-r8-http-tests/v100/analysis-summary.json`.
The synthetic bulk analysis event measured 240027.187 ms; the suite wall time
also includes both smaller cases, adapter subprocesses, HTTP downloads and report
checks. These tiny synthetic captures do not establish real 200 MB Trace
throughput or peak-memory performance.

All test/download processes owned by this acceptance run exited after the final
suite, leaving the integration owner's real-Trace timing and RSS run uncontended.
