# G02-ART-JIT-REVIEW — independent review

Disposition: **revise**. Root assigns the original author a narrow R2; this reviewer makes no product repair or integration change. Scope remains approved RP28.P06, jank/startup only, no cross-thread inference or TrimMaps root.

## Fixed inputs / independent execution

Author `outputs/external-cooperation/R12-ART-JIT/delivery.json` SHA `0b633e059689e6e36c410007c358b172ca8c0996edd38e4cd424cc2fbeb99f1c`; handoff `59f8212219e605b9d1a56329814eab6f0cb23d02d9894cdd112c83fdd20d4feb`; 117 files and stopped double binding independently checked. RG7/P06 and original producer/consumers were read. Existing ledger/RS2 ownership retained. Product, original author bundle, candidate 3 and all frozen expectations remain untouched.

All outputs: `outputs/external-cooperation/G02-ART-JIT-REVIEW/`.

Actual commands:

1. `runtime/venv/Scripts/python.exe -B outputs/external-cooperation/G02-ART-JIT-REVIEW/build_review.py` — independent frozen snapshot, 15 minimal TU compiles using clang `-std=c++17 -O3 -Wall -Wextra -Werror`, two linked new executables, both independently designed counterexample runs, three same-input local-cost repetitions per variant. Full commands, exact inputs, binary hashes, returns and timings: `build/compile-receipt.json`; full logs alongside it.
2. `runtime/venv/Scripts/python.exe -B outputs/external-cooperation/G02-ART-JIT-REVIEW/evaluate.py` — own expectations on actual output; `independent-checks.json`: **19 passed / 2 failed**. This is not the author's 19-pass claim. Native output/input retained in `build/{preimage,patched}-review.jsonl`.
3. Actual git apply of the three immutable author patches into this review's private tree: all three complete file hashes match the declared staged postimages (`patch-replay.json`). No fuzz or product write.
4. Actual `result_store.write_result`/indexed `ResultReader` reopen preserves all 17 native-produced finding carriers, including the failing cases (`save-readback.json`). This is transport-only assembly; the full analysis-unit/publisher/resume/report chain was not executed.

No compile/link/execution environment failure occurred in this review. No old/default DLL, Python cause implementation, whole-product build, real trace, deployed service or external model was used. Test substitutes abort on the four unreachable product symbols; none was reached. The authored harness helpers were reused, but independent cases and expected results are in this review's `src/tests/review.cpp` and `evaluate.py`. Authored fixture replay is labeled cost/contrast evidence and is not recounted as 19 correctness passes.

## Accepted staged subset

- Shared helper's 187-name boundary matrix has zero acceptance differences from old strict public recognition. Spaces, parentheses, from/kind and malformed cases are included; string_views remain borrowed/allocation-free.
- Real same-thread Running union, duplicate/overlapping interval union, cross-frame clipping, both half-open endpoints, foreign-thread and missing-Running negatives, explicit incomplete/async negatives, 3ms and 10% exact thresholds, strict public contribution below supplementary 3ms, startup, one cause from two entries, initial cancellation and capacity/no-partial-write checks pass.
- First input primary name/order/count remain. Reused actual fixture contrast preserves the first image_decode cause and 55ms contribution, withdraws bare CompileMethod/JitCompiler, leaves missing kind/from unreported and retains one strict JIT cause (`reused-fixture-observations.json`).
- Public-header namespace/name and no-state borrowed helper fit the existing pattern; A00/A01 still owns public naming and registration approval.

## Required corrections / precise ownership

**JIT-IR01, original A11 author, revise:** staged `unit_supplementary_explanations.cpp::slices` lines 173-174 default absent completeness to true, 180-181 omit tid comparison for absent field, 196 synthesizes tid from finding. New `art_jit_candidates` at 523 and call at 560 consume this inferred proof. Independent cases `missing_tid` and `missing_complete` each actually produce 15ms JIT instead of withholding an unproven candidate. Exact inputs/outputs are in native JSONL and checks. Fresh `unit_frame_work_facts.cpp:114-120` normally fills these fields explicitly; this is a missing internal-payload/legacy boundary defect, not proof of a widespread fresh-producer failure. Narrow repair: require explicit known matching identity and complete/marker-complete stack proof only for new JIT admission; retain raw evidence when missing; keep unrelated old Slice defaults/rules unchanged. Recheck both negatives and valid Running/strict cases. Do not broaden parser/roots or alter frozen expectations.

**JIT-IR02, original A11 author, revise documentation:** actual independent three-repeat counts are 26,538 -> 33,398 allocations (+6,860), requested bytes 1,673,726 -> 2,318,823 (+645,097). The author's sealed original JSONL contains these same byte values, contradicting its handoff's 2.16MB -> 2.64MB/+0.48MB. Correct the handoff and distinguish intermediate candidate/span/merge allocation from final cause count and RSS. Producer medians 10.6802ms -> 13.0849ms are noisy shared-host tiny samples, not throughput validation. See `independent-cost.json`.

**JIT-IR03, A01 public consumer alignment:** `pyproject.toml:56` explicitly enumerates installed `share/perfsage/native` sources and lacks `native/art_jit_marker.h`, although both modified TUs include it. `build_native.py` header glob alone does not package it. Minimal A01 change: add that header adjacent to ffrt_markers in the existing data-file list, preserve other entries, refresh source snapshot/generation and verify installed header presence. No new .cpp/ABI/endpoint/registry is necessary. This is a source/package inspection finding; installed-wheel compilation was not run here.

## Explicit limits and remaining checks

Full production chain statically traced through EvidencePacket/public mechanisms, supplementary candidates/investigated causes, real merge kernels, unit_business frame-explanation assignment, unit result and existing persistence. The independent minimal executable actually exercises public/supplementary/merge implementations, not the full EvidencePacket or complete-unit CABI. After R2, new-library integration, installed build, full native-unit publish/resume/report and real business effects remain unverified here. No author artifact or older candidate is a substitute for those checks.

Public CABI output-capacity rejection performs seven allocations in both versions before status 3 and leaves the buffer unchanged. This is preserved existing behavior and not host memory prepayment; no budget-framework expansion is requested. Candidate measurement tag propagation is recorded as existing consumer context in `review.md`, not a new all-projection rewrite task.

Final input guards recheck the original 117 author files and product preimages, compile snapshot input hashes, and public package-file input. No native or guard process remains active. Delivery/files and stopped double SHA bind this handoff. Reviewer stops without starting another task.
