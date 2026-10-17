# Saved report retirement boundary, 2026-10-17

## Production changes ready for centralized validation

`frame_explanation_assets.prepare` and `legacy_report_adapter.adapt` no longer
import or call `analysis.pipeline.frame_mechanism_results`, mechanism context
construction, phase-work collection, or marker-history queries. They consume
existing persisted native explanations or existing version 1/2 explanation
sidecars. The sidecar schema and result/cache versions are unchanged.

The shared `_saved_frame_explanations` accessor distinguishes:

* Explicit native result: a missing/non-list `native_frame_explanations` is an
  error. An explicitly saved empty list is valid and is not called missing.
* Legacy result with saved native-shaped explanations: preserve the saved list
  and quality audit. Existing interval explanations remain in their established
  window projection and are not duplicated.
* Legacy result without saved supplementary decisions: retain its original
  primary and record `saved_supplementary_explanations_unavailable`, status
  `not_checked`. No new cause, normal verdict or confirmed impact is produced.

Report preparation and direct adaptation do not reopen a Trace to recover names.
`recover_application_labels` has the narrow optional `allow_recovery` parameter;
both report callers pass false. Saved labels/preview tracks and sidecar names are
retained; otherwise the report displays an explicit TID placeholder. The helper's
default remains compatible for explicit non-report name-recovery callers.

No engine path, C++ source, running service, R8 deployment or analysis result was
changed. A new `tests/test_saved_report_projection.py` covers saved primary and
supplement preservation, missing legacy receipts, strict native receipts,
unknown labels, immutability and forbidden investigation/Trace I/O. Existing
asset/report tests now provide saved phase-work/name facts or inject publication
failure rather than requiring report preparation to execute the old solver.
Final tests are delegated to the integration owner's centralized run; an initial
attempted run was interrupted when centralized-only validation was requested.

## Frozen golden provenance and unresolved audit

The original `tests/fixtures/report_adapter_refactor_golden.json` has not been
modified. Git provenance is commit
`4539b291f6f0d2344a8589b9d86b1337cb37cbf9`, 2026-10-05 16:00:41 +0800.
The synthetic `input_cases` constructor is unchanged from that commit.

An isolated subprocess using the previously installed R8 Python package and the
fixed R8 DLL reproduced only 4/11 original hashes: empty, single,
inferred_and_duplicate and pattern_deduplication. Its other seven differences
are recorded in `outputs/r8-saved-report-export-audit.json`.

Read-only historical-source audits used the exact original Python source and
original fixtures extracted under `outputs/report-oracle-4539b29`. No executable
oracle was copied into src/tests. Both fixed-R8-native and fully native-disabled
subprocesses reproduced the same 7/11 hashes. The four remaining mismatches are
formal, comparison, startup and mixed. Thus these four cannot presently be
attributed to the new saved-only implementation or to substituting the R8 native
numeric library. They remain unresolved historical-baseline provenance issues,
not waived tests and not authorization to regenerate the baseline.

The R8-versus-original-adapter audit classifies existing changes such as
conclusion mode, comparison measurements, differential investigation metadata,
primary-function evidence, scope identity and frame display names. Its complete
field paths are in `outputs/pinned-report-adapter-audit.json`. The full-original
source and native-disabled audit are in
`outputs/pinned-report-full-source-audit.json` and
`outputs/export-pinned-python-saved-report-fixture.log`.

The export scripts deliberately write no tests fixture unless **every** original
hash matches first. That prerequisite was not met, so no newly generated
`report_saved_explanations_4539b29.json` was committed or accepted. Existing
`outputs/report-adapter-refactor/equivalence.json` contains real-report equivalence
booleans but no complete synthetic payload from which to restore these hashes.

## Probe retirement follow-up

Keep Python scan/configuration/provider/conversion and public probe-schema
projection. A narrow internal `source_probe` planning mode on the existing
native execute ABI can return Store source diagnostics immediately after source
acquisition: quality/event counts, bounds, lifecycles, capability coverage,
conversion provenance, budget and cancellation status. It must not produce
causes/groups/impact or serialize a whole Trace. Explicit metric locations can
reuse the native scope locator before returning; Python must not duplicate that
mapping. Missing capability coverage stays unknown. This would remove the
probe's remaining `_snapshot_source`/Python facts dependency. The subsequent
development is recorded in [native-source-probe-handoff.md](native-source-probe-handoff.md);
its new code is awaiting the parent integration build/test, not claimed accepted here.

## Historical golden audit resolved with the existing business gate

The prior 7/11 direct-hash result was accurate but incomplete as a provenance
audit. `test_agentic_trust_boundaries` already isolates the intentional
confirmed-membership versus predicted-repair-benefit business change: restoring
only `exact` affected counts to predicted-benefit fields **in memory** recovers
the original frozen hash. No production benefit inference is restored.

On 2026-10-17 the complete pinned 4539b29 Python source, with native disabled and
all library environment overrides removed, passed **11/11 original hashes**
under that exact existing reconciliation. The single export wrote
`tests/fixtures/report_saved_explanations_4539b29.json` (4,969 bytes), containing
only the captured saved causes/audit and provenance. It contains no executable
solver, no original Trace and no regenerated original golden. Evidence:
`outputs/export-pinned-python-saved-report-fixture-reconciled.log` and the
reproducible export script `outputs/export-pinned-python-saved-report-fixture.py`.

The 11 report fixtures now inject those stored explanation results. The direct
complete-report test checks the exact pinned current-business hashes recorded
by that export. The existing independent benefit-only reconciliation still
checks every original frozen golden hash, and the fixture's verified hashes
must equal that unchanged original file. This separates an already approved
business delta without waiving any other report difference. The current
saved-only adapter and full regression remain subject to central validation;
the successful historical export alone does not establish their acceptance.

## R9 report contract separation

The initial central R9 run exposed additional **existing report presentation
changes** after 4539b29; these must not be disguised as the benefit-only delta.
Exact paths and values are preserved in `outputs/r9-saved-projection-diff.json`.

| Delta from the historically saved report | Git introduction | Classification |
| --- | --- | --- |
| `frame_display_name` (`doFrame` / `ReceiveVsync` with unassociated ID made explicit) | `f2776b8`, 2026-10-12 01:44 +08 | Display identity; no root/range/count change |
| `conclusion_mode`, `comparison_measurements`, `difference_investigation` | `1af7200`, 2026-10-12 04:20 +08 | Causal-status audit; pair measurements kept outside confirmed causes |
| `primary_function`, `primary_function_markers` | `1af7200` | Saved root evidence projection; original root label/rank/evidence/impact preserved |
| Chinese baseline match-reason wording | `1af7200` | Display wording only; no rematching |
| `root_cause_scope`, participant thread identity and key-evidence scope | `38be68b`, 2026-10-15 11:06 +08, later `e8db627` | Explicit participant/dependency provenance |

For the comparison fixture specifically, the former `paired_duration`
non-causal measurement leaves `difference_results` and appears under
`comparison_measurements` with `causal_claim=False`. It is not a changed target
root or a new confirmed impact. No original analysis-result name, rank, evidence
or impact changed in the 11 saved-report cases reviewed here.

No runtime legacy protocol branch was added, and no new production field was
removed for hash equality. The fixed fixture now additionally contains the
complete historical `frame_items`, extracted from the pinned original report
only **after** checking all 11 original-business hashes and the existing
benefit-only reconciliation against all 11 unchanged golden hashes again.
The fixture is now 21,440 bytes; these are immutable saved report values, not
solver code. The historical complete-report gate consumes them through the
already existing `frame_projector` interface. The independent historical
benefit test still compares the original golden directly after its narrowly
defined in-memory benefit restoration.

A separate default saved-only projector test compares every original cause
field and append order against the verified saved values for every case,
then checks the new scope/display/audit contracts and non-causal measurements.
Thus the historical projector does not substitute for testing the current
production projection. Actual native frame/supplementary tests remain intact.

The R9 CLI failure was a real diagnostic formatting bug: `cli.main` attempted
to format the probe inventory summary using frame-analysis completion fields.
It now formats only summaries declaring an analysis `unit`. The three missing-
receipt tests now explicitly remove fixture-injected saved receipts, preserving
their original conservative/fail-fast assertions.

The single focused R9 rerun of `test_native_source_probe.py`,
`test_report_adapter_contracts.py`, `test_agentic_trust_boundaries.py` and
`test_saved_report_projection.py` passed **29/29 in 9.15 seconds**, using the
fixed `outputs/parity-integration-20261017-r9/build/perfsage.dll`.
Log: `outputs/r9-probe-report-fix-tests.log`; owned pytest data:
`outputs/r9-probe-report-fix-tests`. No native rebuild or service restart was
performed for these Python projection/test-input corrections.
