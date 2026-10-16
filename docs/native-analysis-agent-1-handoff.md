# Native Analysis Agent 1 Handoff

Date: 2026-10-16. This records the Agent 1 module work and its remaining limits. It is not
production acceptance or full native migration completion.

## Integrator follow-up (2026-10-16, current source)

Consolidated results: six real native smoke targets pass; Python regression is
134 passed / 1 failed. Complete workflow and full JSON equivalence are not yet
accepted. See [integration verification](native-source-integration-verification.md)
for exact remaining gates, commands, artifact identity and bounded timing/RSS.

The historical remaining-gap list below is not the current completion checklist.
The integrator has now added native `unit_clock.*`: source loading computes the
existing `filename-first-event/2` clock contract, preserving explicit sync conflicts
and uncertainty. The pre-`@` Beijing timestamp is used; the suffix never supplies
a clock. Operation Unix-microsecond boundaries use checked integer arithmetic and
conservative end bounds for uncertain anchors, across every source/execution.

Official-export preparation carries the tool/configuration identity and the exact
prepared original SYS supplement identity. A narrow native metadata scan retains
clock sync, lifecycle, interrupt/idle, raw async endpoints, instant markers, block IO
intervals and configured presentation events. It does not build a second full
scheduler/function store. The scan skips unrelated event payload decoding and polls
cancellation/budgets. Supplement families retain source-line reference domains,
separate from SQLite row IDs. Missing original SYS input remains explicitly
unavailable rather than fabricated; provided but invalid/foreign input fails the
source. The supplement is persisted in the same generation-4 fact asset.

Window resolution and Fence quality records now retain the frozen row/window.
The existing native application-window selector supplies the long/short-frame
decision; successful reverse and fallback discovery both remain found. Excel
startup selects a unique owned startup within the supplied interval and extends
investigation to its supplied end, preserving missing/ambiguous cases. All startup
platforms expose observed milestone intervals without claiming physical display.

Linux dynamic loading dependencies were already registered in CMake and
build_native.py. `unit_clock.*` has been added to the build/install lists. Focused
native and Python tests were authored for these additions; current consolidated
build/test results are recorded separately after verification. No previous build
or stubbed standalone test proves this integration equivalent or faster. Remaining
genuine data limitations (absent vendor facts, uncertain lifecycle generations and
unobserved physical presentation) are still represented explicitly.

## Implemented boundary

`perfsage::unit::load_sources` in `native/unit_sources.cpp` consumes source descriptors and
prepared `input_assets` by `source_id`, preserves source order and failures, and returns typed
`facts::Store` views with an owner whose lifetime covers the `SourceSet`. It does not fall back
to reopening the descriptor's logical path when a prepared asset is missing. A failed staging
asset remains failed. Paths containing NUL are rejected.

Supported native input forms are:

| Asset format/path | Current handling |
| --- | --- |
| `openharmony_sys`, `sys`, `.sys` | Native `sys_decoder.cpp` builder and HiTrace facts |
| `text_ftrace`, `ftrace`, `text_trace`, `.ftrace`, `.systrace`, `.trace`, `.txt` | Native line lexer and `facts::Builder` |
| `native_facts`, `perfsage_fact_store`, `.psfacts` | Checksummed native fact store reader |
| `openharmony_sys_export`, `trace_streamer_db`, `.db`, `.sqlite` | Read-only native SQLite import of core facts and selected supplemental tables; capability gaps remain explicit |
| Other formats | Explicit `unsupported` diagnostic |

External decompression and binary conversion remain input preparation responsibilities. The
resulting asset must be one of the supported native forms. The original `source_id` and asset
order are preserved. If the prepared asset has no `cache_directory`, analysis facts remain
available for the current call but recovery is reported unavailable.

Fresh SYS/text/TraceStreamer/native-fact inputs are persisted as `facts.psfacts` under the prepared asset's
`cache_directory`. The recovery asset records schema, source identity, parser generation, and
input preparation identity. Restore checks all three identities and the fact-store checksum
before accepting it. The fact store keeps its source-format metadata across recovery, so a
reused SYS asset is still reported as `openharmony_sys` and text input as `text_ftrace`; the
recovery asset itself remains encoded as `native_facts`. Save/load poll cancellation; failed
temporary writes are removed. The store remains compact typed columns plus bounded metadata
and does not serialize a raw Trace projection. All newly persisted assets use checksummed fact-store
generation 4, including stores with empty typed resource sections; generation 2/3 readers remain
supported. Official file-system/BIO rows use typed records with interned resource paths. The SQLite reader uses a read-only transaction,
checks the database and `-wal` byte budget and identity before/after import, polls cancellation,
and dynamically loads the platform SQLite runtime rather than embedding a machine-specific path.

`perfsage::unit::plan_scopes` in `native/unit_scopes.cpp` produces a compact full frame directory,
half-open nanosecond scopes, frame links, metric associations, and unresolved/quality records.
Implemented paths include:

- external metric locations, explicit local scopes, Excel/window rows, source resolution and
  missing/ambiguous association states;
- configured AOSP/Harmony frame-duration and frame-interval detectors;
- AOSP `jank_event_sync`, Harmony Radar and configured `trace_marker` scopes;
- present-fence intervals using explicit signal metadata or trace wait-return candidates, with
  the existing native fence reverse-range path and fixed lookback fallback;
- partial automatic AOSP startup and Harmony startup scopes; AOSP records the
  preceding `bindApplication`, nearest in-window `startActivityInner`, matching package
  `Start proc:`/`startProcess:` marker, application lifecycle markers, and first app-owned
  `QueuedBuffer` as separate milestones when observed. AOSP first-draw evidence is separately
  retained when a process-owned `DrawFrames` identity matches exactly one prior application
  `doFrame`; the application-thread `draw`/`performDraw` fallback is labelled separately. Neither
  is a presentation claim. The selected AOSP first-frame endpoint is an exact same-frame-id draw;
  a `swapBuffers` nested in that draw is the preferred fallback, then draw completion, then the
  observed `QueuedBuffer`. Native startup intervals also retain observed milestone boundaries in
  nanoseconds without reproducing Python's stage labels or projection schema. Android launcher UP
  and Harmony desktop
  UP candidates are associated only on the same source clock, within the configured bound, and
  with unique edges in both directions; repeated click facts with the same `(time, pid, tid)` are
  deduplicated. Harmony desktop UP has precedence when present, and an explicit target bundle
  match narrows candidates. Android input-channel package text is retained as desktop metadata,
  not treated as the target application's identity. The configured application filter is applied;
  native Harmony startup associates `DispatchTouchEvent type=1` with app lifecycle only through a
  unique exact `bundleName` edge in a three-second same-source window. Missing bundle identity and
  ambiguous edges remain explicit. Guest AOSP scopes retain owned RenderThread IDs and the same
  non-presentation first-draw observation when available;
  Harmony excludes recognized shell/Binder worker identities and retains an observed launch bundle
  when `HandleLaunchAbility##...` exists. For guest AOSP startup in Harmony traces, the planner
  links explicit `DispatchTouchEvent`/`startSceneFromIcon` evidence to lifecycle activation using
  the configured same-trace window, requires one-to-one uniqueness, and uses an explicit package
  match when available. Unmatched/ambiguous association stays visible; focus-only candidates are
  retained only after a unique desktop association. Owned RenderThread IDs are included when the
  process identity is available. Harmony automatic startup uses an app-owned node → Render
  `vsyncId` → `CommitLayers` ancestor → `PresentFence` ancestor → exact display/serial wait chain
  when all links exist. The selected boundary is the wait end and is retained with
  `presentation_claim=false`; it does not prove physical display or business completion.
  `stop_at_first_frame` remains a request for downstream correlated presentation evidence;
- Harmony frame-duration observations now preserve exact ReceiveVsync, transaction flag,
  RS command and containing DoComposition observations when those records exist.
- The Harmony startup application endpoint resolver and AOSP draw/swap fallbacks are covered by
  new synthetic fixtures; they are authored but still await this round's consolidated test run.

Duplicate frame identities are associated only when supplied interval evidence leaves one
overlapping candidate. Conflicting Harmony ReceiveVsync identities remain unknown. Missing
thread/process identity, malformed ranges, invalid metric objects, cancellation, and unresolved
source identities remain explicit statuses rather than zero-valued normal facts.

For the downstream native query/investigation module, `facts::Store::file_io_rows()` and
`bio_latency_rows()` expose the imported interval families without a JSON projection;
`resource_path(path_id)` resolves the shared immutable path dictionary while the owning
`SourceSet` remains alive. Existing state/function/timeline accessors remain unchanged.

## Verification performed

Added `tests/native_analysis_unit_agent1_contract.cpp` with synthetic text ftrace, synthetic SYS,
synthetic TraceStreamer SQLite, and synthetic native fact-store inputs. It covers nanosecond parsing, marker damage and open
markers, malformed text UTF-8, process-ID conflict, timestamp overflow/order, frame identity
ambiguity, duration metrics, explicit and fallback fence bounds, half-open scope behavior,
startup unknown milestones, startup application filtering and bind origin, Harmony RS associations,
Android request/process milestones, duplicate launcher-click deduplication, click-to-launch
ambiguity preserved under application filtering, guest desktop click/package association and
focus-only rejection, AOSP doFrame/DrawFrames identity matching, main-thread fallback, nested
swapBuffers selection and upper-bound refusal, native startup milestone intervals, Harmony
exact-bundle click association plus missing/ambiguous bundle handling and exact PresentFence wait
identity association,
recovery identity and generation mismatch, store checksum,
cancellation, owner release, source-format preservation through SYS recovery, and a legitimate
same-frame-ID observation on two render-thread contexts selected by exact location evidence. It
also verifies that an explicit ftrace-header TGID remains authoritative when a RenderThread marker
PID differs. The
SQLite cases cover read-only import, row-reference domains, repeated TID/process ambiguity,
materialized async spans, overlap clipping, exact `thread_state`-row caller linkage, wakeup
without a unique prior state, Binder send/receive facts and explicit destination-slice pairing,
ambiguous Binder destination refusal, descriptor-history path resolution, BIO path facts,
selected priority/frequency/filemap families, malformed UTF-8,
fractional timestamps, transaction and flags overflow, invalid path UTF-8, persistence/reload of
typed resource facts, cancellation, and database handle release.

The current Agent 1 contract executable compiled with the workspace Clang compiler using C++17,
`-O0 -Wall -Wextra -Werror -UNDEBUG`, linked and ran the synthetic fixtures, printing:
`native Agent 1 source/scope contract tests passed`. The standalone test uses local stubs for the
fence range, thread registration, state source, and file-descriptor path kernels; it validates
Agent 1's boundary and fallback handoff, not those kernels' production algorithms. The latest full
`build_native.py` composition
did not pass: Clang stopped in the out-of-scope `native/analysis_evidence.cpp:404` with
`use of undeclared identifier 'make_trace_marker'`. This module did not edit that file, so a
current complete DLL build is not verified. An earlier full build had succeeded before the
latest shared-workspace edits; it does not supersede the current failure.

The fence-query and file-descriptor-history ABIs are stubbed in this standalone test. This verifies
Agent 1's range handoff/fallback and SQLite typed-row contract, not those production kernels'
algorithms. No Python-versus-C++ output
differential, frozen report comparison, Windows wheel build, or complete analysis-unit run was
performed. `analysis_unit.cpp` already calls `load_sources` and
`plan_scopes`; no shared controller, Python entrypoint, or build manifest was changed here.
The shared build files were only inspected: `native/CMakeLists.txt` includes
`unit_sources.cpp` and `unit_scopes.cpp` in `PERFSAGE_UNIT_SOURCES`, and
`src/perfsage/vnext/build_native.py` lists those same two files in `unit_names`. The existing
native source lists also contain `fact_store.cpp`, `trace_lexer.cpp`, and `sys_decoder.cpp`.
No additional Agent 1 filename is missing from those two checked lists; these registrations
pre-existed this work and were not edited by Agent 1.

## Remaining gaps

1. **Official TraceStreamer SQLite import is partial.** `load_sources` now opens an export in a
   read-only transaction and imports trace bounds, process/thread identities, callstack spans,
   quantifiable thread states, wakeups, sched-slice priorities, CPU frequency/limits, blocked
   caller payloads tied to their exact `thread_state` row, typed Binder transaction facts from
   exported callstack arguments (including a receive endpoint only when the destination slice is
   unique), file-system and BIO interval samples (descriptor path history delegates to the existing
   `perfsage_file_descriptor_paths` kernel), and `perfsage_filemap` supplements.
   TraceStreamer `X` rows and unsupported state labels retain coalesced `exited`/`unknown` counts
   because the shared `State` contract has no non-quantitative state row representation. Other resource tables, raw async
   endpoints, and exported clock sync/interrupt payloads are not
   imported. Binder receives without one unambiguous exported destination slice remain unpaired;
   malformed or out-of-range transaction integers fail that source rather than being narrowed.
   `fact_capabilities` marks gaps; a complete Python-vs-C++ equivalence claim is not supported.
2. **SQLite runtime packaging needs integrator review.** The reader dynamically loads the Windows
   system `winsqlite3.dll` or a platform SQLite shared library (`libsqlite3.so.0`, `libsqlite3.so`,
   or `libsqlite3.dylib`) so the source does not link to a development-machine path. No build
   manifest or package configuration was changed. POSIX toolchains that still require an explicit
   `-ldl` need that link dependency added by the integrator. If the runtime is absent, the DB input
   is reported `unsupported`; malformed or incompatible DB content is `failed`.
3. **Automatic startup is a subset.** AOSP currently requires app-main-thread lifecycle markers
   and an owned `QueuedBuffer`; it records `startActivityInner` and matching package process start
   markers when present and attempts same-source one-to-one association with Android launcher UP.
   Its first-draw observation uses exact doFrame/DrawFrames identity, with a separately labelled
   main-thread draw fallback. First-frame fallback endpoints can be swapBuffers, draw completion,
   or QueuedBuffer; none proves physical presentation. Native startup intervals retain observed
   milestone boundaries in nanoseconds, but do not reproduce Python's stage labels and millisecond
   projection. Process/thread generation identity is also not represented. Guest AOSP startup uses
   Harmony icon/touch evidence and unique bidirectional activation matching, and records a first
   draw when available, and correlates a Harmony application endpoint only when the owned node,
   Render vsync, CommitLayers/Fence ancestry and exact fence wait identity are all observed.
   Harmony app startup associates desktop UP only with a unique exact bundle identity. Desktop
   response PresentFence, physical display confirmation, and full business completion remain
   uncorrelated. The
   `application` filter is applied. `stop_at_first_frame` reports the observed correlated wait-end
   proxy when available and otherwise remains a request for downstream evidence; it does not
   establish physical display or business completion. `synthetic`
   and `trace_cache` remain input-preparation/cache concerns not consumed by the range planner.
4. **Detailed detector parity is not complete.** Metrics are native detector records, not a
   byte-for-byte reproduction of the Python IDs/revisions/diagnostic counters. In particular,
   Python's exact duplicate trace-marker suppression and full Harmony radar diagnostic counters
   are not emitted here. Harmony transaction association is emitted for frame-duration metrics;
   it is not a proof of display presentation.
5. **Fence verification is module-local only.** The tests do not execute the production
   `perfsage_fence_application_range` kernel or compare every legacy selection/fallback detail.
   Absent Fence event families and uncertain refresh/clock coverage must remain unresolved.
6. **Input and environment coverage remains bounded.** No direct compressed/archive, arbitrary
   JSON, HTML, or unknown vendor format reader exists in this module. The tested
   Trace text subset is ftrace-style UTF-8; non-Trace text lines are retained as quality records,
   invalid UTF-8 is rejected. Binary SYS coverage is synthetic and does not replace representative
   AOSP/HiTrace corpus equivalence checks.
7. **Thread lifecycle and clock anchors are not fully represented in scope identities.** The
   Store preserves parsed lifecycle facts and bounded `clock_sync_points` from explicit
   `trace_event_clock_sync` events. `plan_scopes` does not use those anchors to map between source
   clocks; source-local timestamps remain nanoseconds, and filenames or `@` suffixes are not
   interpreted as time. For text ftrace, an explicit parenthesized header TGID takes precedence
   over PID tokens embedded in B/S/F markers; marker PID is a fallback only when the header did not
   provide process identity. Conflicting explicit header TGIDs make the process mapping ambiguous.
   The Store still indexes per-thread rows by TID and records at most one process ID per TID; it
   cannot split same-PID TID reuse into generations. Callers must retain external lifecycle/clock
   facts separately or accept an unknown relationship.
8. **Full-unit behavior remains pending.** Agent 2/3 modules, controller result completeness,
   recovery/release through the actual production entrypoints, cache compatibility, budget
   equivalence, and frozen output behavior require the integrator's combined verification.

Do not treat this handoff or the standalone test result as approval to switch production defaults
or delete the Python oracle.
