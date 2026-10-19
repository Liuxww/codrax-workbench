# RS2-4: lossless runtime recovery identity

Latest: implementation and 18 developer checks passed; separate A16 acceptance
is pending. Earlier design/freeze states below are retained as history.

## State and ownership

Proposed, not applied. A00 holds production source freeze while A16 completes
mode acceptance. This continuation owns only identity-related narrow functions
in `native/unit_sources.cpp`, independent `tests/test_native_recovery_identity_rs2.py`,
this handoff and `outputs/sprint-20261018-rs2-4/recovery-identity/`.
It does not take over V03/V04, fact_store, unit_json, public headers, registration,
versions, other tests, ledger or shared architecture documents.

## Actual path and defect

`source_identity.fingerprint` is supplied by input preparation as
`case_working_set.local_copy_identity`, carried into the prepared asset and then
`input_identity()` / `recovery_identity()` in unit_sources. `persist_recovery()`
stores that entire object under `Store.metadata.native_recovery_identity`.
`Store::save()` recursively rejects `IdentityInteger` before writing a durable
file. The boundary JSON parser preserves these values only inside
file_identity/local_copy_identity. A valid external unsigned device identifier
above INT64_MAX therefore prevents recovery caching while cold parsing succeeds.
This is not a Trace fact and must not widen the generic fact scalar codec.

Evidence: G01 `auto-refresh/attempt-1/recovery-gap.json` and `receipt.json`,
A16 `auto-n01/result-inspection.json`. Original prepared asset was not captured;
current stat plus static dataflow locates the mechanism but is NOT claimed to be
a dynamic capture of the original request. Existing source SHA and proposed
patch SHA are bound by outputs `design-receipt.json`.

## Proposed implementation and contract

Only private helpers are added:

```cpp
Value durable_recovery_identity(const Value& identity);
bool recovery_identity_matches(const Value& stored,const Value& expected);
```

New writes use exactly:

```json
{"schema":"native-recovery-identity-envelope/1","canonical_json":"<identity.json() bytes>"}
```

The payload is an opaque canonical JSON string; no decode, arithmetic, float
coercion, truncation or reconstruction of external identity is performed.
All original source, parser and input identity fields remain bound in those
bytes. The outgoing `native-fact-asset/1.identity` object is unchanged.
`validate_recovery_context` still validates source and parser before load;
`validate_recovery_asset` additionally requires the metadata envelope to match
`expected.json()` byte-for-byte. The new envelope accepts exactly two fields,
known schema, and string payload. Unknown schema, extra fields, wrong payload
or corrupted asset rejects through the existing source failure path.

Backward reading: metadata without a schema is the old identity object and must
match expected canonical JSON exactly. Old small-integer assets remain usable;
old assets containing large boundary integers could never be saved. New writer
uses the envelope uniformly even for small identities. Older binaries cannot
consume new envelope caches and will reject them under their existing explicit
reprepare path; published analyses remain unchanged.

No fact/parser/cache semantic version or binary generation change is proposed:
this is a separately versioned runtime identity encoding inside existing v4
metadata, not a new fact family or analysis rule. Public fact asset and boundary
request schemas remain unchanged. A00 must confirm this metadata/version ruling
before application; any demanded public contract change goes to A00/A01.

## Validation design (not yet run)

Use generic synthetic identities (0, INT64_MAX, 2^63+n, UINT64_MAX), never host
identifiers as constants. Both file_identity and local_copy_identity must pass
real native execute to durable fact file, then recover in a fresh process with
the raw source unavailable. This excludes checkpoint/session reuse. Compare
cold/recovered facts, complete analysis, primary conclusion and unknown/null
semantics after excluding explicitly nonpersistent diagnostics.

Also verify legacy small-object cache, mismatched descriptor/input, malformed
metadata envelope, cancellation and generic fact IdentityInteger rejection.
Legacy/corrupt cache mutation must be produced by a minimal isolated test-only
C++ helper linked to actual production fact_store (no production codec changes).
The helper is not used to construct final findings or analysis JSON.

After source release: official build_vnext_native.py, C++17/O3/Wall/Wextra/Werror,
14 smoke tests, isolated candidate and source/library SHA manifest. Candidate
must match the applied source; default DLL is neither used as proof nor replaced.
Measure bounded cold parse and fresh-process disk recovery separately, plus
metadata bytes; no large-scale throughput or business-benefit claim.

## Checks so far and waiting items

Read AGENTS, architecture README/contracts/migration relevant boundaries, RS2
README/contracts/interface and final integration evidence. Git worktree already
contains extensive uncommitted RS2/sprint work; preserved. Verified all metadata
identity uses occur at the single writer and recovery validator in unit_sources.
Only review patch/proposed copy and receipt were written under exclusive outputs.
Waiting: A00 encoding approval and exact source-freeze release; then apply,
formal build, execute new tests, compare results/cost and append final receipts.

## A00 design approval (source freeze remains)

A00 approved the exact two-field envelope, strict schema/string matching,
legacy small-object reading, and unchanged public ABI/parser/fact generations.
Source application remains forbidden until explicit mode-acceptance freeze
release. Current old validator already used
`store.metadata.at("native_recovery_identity").json()!=expected.json()`;
legacy comparison therefore preserves exact canonical bytes, not new numeric
equivalence. Old binaries compare the new two-key envelope against the original
source/parser/input object and safely reject it as identity mismatch.


The parser_generation=5 above is the existing native-fact-parser/2 internal
identity generation; TRACE_PARSER_VERSION remains /22. No version upgrade is
claimed. New independent test source is prepared (17 cases), syntax-checked,
not executed against an old DLL. It includes a test-only Store API editor linked
to verified current production objects for legacy/tamper/generic-scalar checks.


## Final implementation and developer verification

A00 explicitly released the mode-acceptance source freeze. The approved patch
was applied using the original raw source SHA compare-and-swap and retained
CRLF. Only `native/unit_sources.cpp` production code changed in this task:
`persist_recovery` now writes `durable_recovery_identity(identity)`;
`validate_recovery_asset` calls the strict private `recovery_identity_matches`.
Actual path: `perfsage_execute_analysis_unit` -> `unit::load_sources` -> cold
builder / `Store::save`; a new OS process calls that same production boundary,
`Store::load` and the recovery validator before the original investigation.
There are no Python analysis decisions or fallback paths in this change.

Source before: `9e10a50942ddd289eb11b84932dcf7a64f18c7579c072a0ff286a165f7cd3a26`.
Source after: `88fece641acb2837d59516d75f3b7e69d44495954c2059661d7d5847fee7d93c`.
Candidate: `outputs/sprint-20261018-rs2-4/recovery-identity/candidate/perfsage-recovery.dll`.
Artifact SHA256: `41c2952317eceac9d809a7ba9821e6cad39e7d340aa023b8cdd816041ed5d433`.
Test SHA256: `7c5f1a852eb381d1f3b9f7434bd7dd19e50ddc716ce5fe86be8875342a02bdd5`.

Official `scripts/build_vnext_native.py --incremental --smoke-tests --jobs 4`
completed in 226.972s, retaining C++17/O3/Wall/Wextra/Werror production flags.
All 14 native smoke executables were linked and actually executed. Of 67
production modules, one compiled and 66 reused verified cached objects. Current
native sources match the accepted build manifest, and protected fact_store,
unit_json and build_native hashes stayed unchanged. ABI, parser/fact versions,
generation 4, public recovery asset identity, analysis rules and frozen baselines
were not changed. The default library and service were not replaced/restarted.

Developer checks: **18 passed, 0 failed, 0 errors, 0 skipped**, outer elapsed
148.651s. Exact command, UUID-exclusive basetemp, XML, stdout, candidate/source
bindings are in `test-receipt.json`. Both identity keys across 0/INT64_MAX/
2^63+17/UINT64_MAX produced saved recovery assets, then restored from disk with
the raw synthetic Trace absent and a different process ID. Persisted facts are
exactly equal, and complete analysis is exactly equal after only four explicit
operational `recovery_status` fields change saved -> reused. Both statuses are
separately asserted. Primary conclusions, hypotheses, counts, coverage and all
other business fields remain exact. Missing scheduler evidence remains unknown
or insufficient, never normal/zero. Direct native C ABI precancellation returns
code 5 without committing a cache. Legacy small-object metadata is accepted;
unknown schema, wrong/missing/extra fields, altered canonical payload and input
identity mismatch all reject. Generic fact IdentityInteger remains rejected
before writing a file.

Legacy metadata was generated through the actual native Store load/save API by
a test-only editor linked to individually source/dependency/compiler/object-SHA
verified production objects. It is a shape-compatibility fixture, not a claim of
an original historical cache capture. The optional 18th test loads the precisely
bound pre-fix f05 artifact only as an old-reader negative: the new metadata is
safely rejected as identity mismatch. That old artifact was not used to validate
the new implementation. Its sidecar SHA/source identity is checked and the
purpose is recorded in `old-reader-negative.json`.

Earlier failures remain preserved:

- First run: 17 failed / 1 passed. New worker interpreters did not inherit
  pytest conftest's src import path, so `ModuleNotFoundError: perfsage` occurred
  before native calls. The test subprocess now explicitly imports project src;
  no product code or expected behavior was changed. See `test-first-receipt.json`
  and `test-d072a46aec704d55952be86991a15525/`.
- Second run: 10 failed / 8 passed. Actual cold/disk recovery and facts succeeded;
  equality included the expected saved/reused operational diagnostics. A00
  approved normalization of only fragment_inventory.sources[].source_diagnostics,
  frame_inventory.source_fact_inventory[].source_diagnostics,
  findings[].source_status.diagnostics and findings[].result.source_status.diagnostics
  recovery_status. Full field-level differences and hashes for all eight boundary
  cases remain in `test-second-difference-classification.json`; no business fields
  were excluded. See `test-9bef526f313044a4918047e8e1eae3d6/`.
- Final run: all 18 passed in `test-4d14a4d8889e4001a6dd5a786119aefe/`.

Local cost, eight tiny synthetic fixtures: median timed cold native call
0.114603s, fresh-process disk restore 0.100740s; cold range 0.101375-0.139119s,
restore 0.092205-0.320530s. Timer includes native-library availability, Python ABI wrapper/thread polling
and the C++ call; it excludes interpreter import/spawn. These are bounded regression observations,
not parser throughput or business-benefit estimates. For identical small-fixture
facts, envelope store is 7800 bytes versus legacy object's 7990 (-190 bytes).
See `performance.json`, `metadata-cost.json` and eight `cases/*.json` receipts.

Machine delivery: `outputs/sprint-20261018-rs2-4/recovery-identity/delivery.json`.
Reproduction: run the isolated `run_build.py`, then `run_tests.py` in that output
directory with the project venv interpreter. The runner checks source-application
approval and uses a new exclusive basetemp; it does not alter ACLs or test
expectations. Current-user test execution was used for the already-known sandbox
ACL boundary. No real Trace, credential or private host identity constant is
contained in the new test source.

## Remaining / handback

Implementation and author checks for this narrow defect are complete. A16's
separate independent current-candidate verification belongs to A00; these author
checks do not substitute for that acceptance. No real-device performance or
4000-Trace throughput claim, Linux/MSVC matrix, service deployment or release
approval is included. The test-only editor was executed with this Clang Windows
candidate. Original prepared asset was not captured; the initial static chain and
current stat limitation above remains. No V03/V04 ownership was assumed and no
follow-on task was started.
