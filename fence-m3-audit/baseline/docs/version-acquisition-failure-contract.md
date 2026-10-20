# Version acquisition failure contract

HTTP GET downloads and receipt-based HTTP downloads retain the public
`version_content_changed` classification. A response body ending before its
declared or frozen expected size, including `IncompleteRead`, has `retryable=True`.
Malformed GET length headers, a GET length header conflicting with the frozen object,
excess bytes, a completed body's digest mismatch, and receipt/snapshot identity
changes remain non-retryable content or identity failures.

`version_transfer.acquire_item` makes at most three attempts for explicitly
retryable content-change, timeout, provider-unavailable or rate-limit failures.
It preserves the selected snapshot, revision, size and digest on every attempt.
Each attempt owns a fresh sink and quota reservation; an unsuccessful sink is
aborted before the next attempt. Retries pause for 0.25 then 0.5 seconds with
cancellation checks every 0.1 seconds. Each attempt retains the provider's
existing download time budget. Existing published assets and previously observed
content are still validated strictly, without accepting changed bytes.

`VersionSourceLifecycle.acquire` preserves input order and one output per source.
Object-local transfer failures become `status=failed` source rows with the stable
error code, retryability and number of attempts. Missing objects and exhausted
transient failures do not cancel valid siblings. Cancellation, authorization,
frozen-plan/snapshot violations, resource capacity errors and unexpected internal
exceptions still propagate. Already failed source rows are not reopened or given
a replacement missing-file diagnostic during staging.

Preparation records failed Trace downloads in the manifest in selection order.
If a valid Trace remains and errors concern only selected Traces, the prepare job
is partial. Its dataset uses the existing ready-subset convention with
`error_code=partial_inputs` and a complete manifest containing explicit errors.
An entirely unusable Trace selection and required auxiliary failures still fail.
Retrying preparation reuses validated completed assets and attempts failed objects
again; it does not mark missing Trace data as analyzed or normal.

The native input adapter forwards failed assets and isolates per-file converter
failures before the existing C++ analysis call. C++ retains responsibility for
source coverage, analysis status, root decisions and statistics. This changes no
native ABI or fact schema and adds no Python fact construction or computation.
The synthetic tests in `tests/test_version_acquisition_retry.py` exercise transport,
owned files/reservations, retry limits, cancellation, partial preparation and the
existing native-dispatch boundary. The input test fixture supplies a fixed kernel
artifact identity for application initialization. It can be loaded explicitly as
a pytest plugin for the related input regressions. Dispatch tests separately stub
native computation; these checks are not evidence of complete native analysis or
production acceptance.

## Verification (2026-10-16)

The synthetic input/IO regression batch passed 135 tests, with one existing
replay test explicitly deselected. The batch includes
`test_version_acquisition_retry.py`, `test_version_body_idle.py`,
`test_workbench_version_paths.py`, `test_workbench_version_flow.py`,
`test_workbench_version_source_contract.py` and `test_workbench_version_local.py`,
using the explicit `-p test_version_acquisition_retry` IO identity fixture.

The full initial batch also exposed
`test_four_groups_real_http_download_prepare_and_idempotent_replay`: its
`run_prepare` fixture inserts a legacy prepare job, but the later assertion
expects replay's `job_id` to be null. The unchanged
`version_registration.replay_registration` returns that existing prepare job.
This unrelated assertion remains unresolved; no baseline or registration behavior
was changed to make it pass. The three acquisition failures found in the first
batch were fixed and passed in the final batch, including preservation of the
original error and failure manifest when every transfer fails.

Dependencies were isolated under the temporary directory; no real Trace or
production analysis artifact was used. Complete native analysis, reduction and
report publication were not exercised by this input/IO regression batch.
