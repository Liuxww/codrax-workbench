# G02-CANDIDATE3-VERSION-SUPPLEMENT

Independent engineering evidence only. No product, sealed verifier, original fixture/expectation, registry, ACL, default library, or existing `verification-rev2/r/` artifact was modified. Only the two assigned questions were investigated. All new runtime outputs are in `outputs/c3vs/`.

## Bound inputs and actual calls

Formal integration remains `6612914c8053d7f1e94e4a14a3ffd3a162148e6bdbb29578171ee30787cf6315`; actual candidate DLL `1070a2758d7cb9d8de8180befb23f071b61264fe19216e24adb89b1a48ddf080`, build sidecar `b273c7d9dda1b92adaa62fd2c398250bd7d5d6d1405da9b81b5471f805292394`. Existing exact execution binding `4de1969031cbaaa33a8bb4460d067bd1156815586c36bfe35bb519dd85807e22` and sealed tools `e8eb198171f780861281629dda9a98618d41ff91e714fa964f24331fd64022f6` were consumed unchanged.

`outputs/c3vs/preflight.json` fixes the six relevant raw path/SHA inputs, tool SHAs and local design. One preflight read initially failed before any native call because Windows' default GBK decoder was applied to UTF-8 cases metadata; it is recorded there. Explicit UTF-8 repaired only that IO invocation. It did not change data or code.

## Recovery: actual full original group passed

Command used the same sealed `run_chain.py`, explicit DLL/build/binding, `--groups recovery_duplicate_order`; the only execution-parameter change was `--output outputs/c3vs/r`. Its original complete assertions ran without modification. `outputs/c3vs/r/chain-receipt.json` records **1 passed / 0 failed**, group elapsed 6.241 seconds (tiny synthetic group, not an end-to-end performance baseline).

The actual run produced two committed checkpoints. It verified duplicate-receipt reduction kept the population unchanged, deleted only its own four copied synthetic raw files, replayed the committed checkpoints without raw files, then verified the full facade returned a failed analysis with exactly the four expected source errors and no dropped/duplicate identities. Input-order identity change and indexed ResultReader readback also passed. No broad exception was accepted as success.

`supplement-evidence.json` and `final-checks.json` verify the new import manifest's **four-SHA multiset**, not merely its set, equals the original four raw files; all original six raw source files remain byte-identical. Only the recovery run's copies were deleted.

The actual committed checkpoint reference paths plus `atomic_json`/CPython mkstemp's dot + eight-character token + `.tmp` contract yield a maximum transient path length of **185 characters**, below 260. The transient filenames had already been removed by atomic commit, so this is a length derived from the actual committed paths and actual naming implementation, not a claim to have captured an erased temporary basename. Read-only registry inspection reports `LongPathsEnabled=0`; it was not changed. The previous 262-character-path failure is retained unchanged. The new result distinguishes a verified short-path execution from a product repair or a general long-path-support claim.

## Correspondence: complete outcome saved; original assertion still fails

Read-only inspection first found only the previous raw files and `facts.psfacts`; no complete saved outcome or matching candidate rows existed. Therefore one separately authorized minimal diagnostic was run, **one actual `perfsage_execute_analysis_unit` call**, using the unmodified sealed `native_chain.execute_unit` and V05 inputs. The new diagnostic tool SHA is `248f3a57b457a3ebd63b8f043330929a6a6b13bdff2961b0c632fd4d05366c67`. A call/return profiler observed and saved the real request and full native outcome before the original denominator/cardinality/ambiguity assertions. It did not monkeypatch any production function, replace data or compute a correspondence in Python. Native/source/library guards passed before and after.

- Actual request: `outputs/c3vs/d/request.json`, SHA `764e5387a4a89ff147d5b116439855376172d91b9a32eb10c53330836081ff1e`.
- Complete actual native outcome/audit: `outputs/c3vs/d/outcome.json`, SHA `13beee321cc686ee78961618347925c511b6c862ac60aa5a3a249b016eddb2f1`.
- Exact result and original assertion failure: `outputs/c3vs/d/receipt.json`.

Request identity erratum: `d/receipt.json` initially describes the request delta too narrowly as only `cache_directory`. `src/perfsage/vnext/native_execution.py::_request` generates a fresh attempt UUID on every call. The diagnostic preserves the same semantic request construction, original source paths/bytes, run ID, configuration, scopes, unit and fingerprint; both attempt and self-owned cache directory are new. The prior request was not saved, so byte-identical prior request equality cannot be claimed. `outputs/c3vs/request-identity-erratum.json` explicitly corrects that wording without rewriting the original observed artifacts or rerunning native code.

Observed row: baseline frame 906, score 1.0, quality medium, `ambiguous=false`, `near_candidate_count=1`, `equivalent_baseline_frame_keys=[]`. Thus the frozen V05 ambiguity assertion **still fails** and is not converted to a pass.

Independent raw-frame parsing establishes target frame 81 at 5.000s for 44ms; baseline frame 906 at 5.000s for 8ms; baseline frame 907 at 5.040s for 8.4ms. Both baseline frames contain `BusinessPaint`, but their offsets and durations differ. Actual `native/unit_frame_matching.cpp::similarity` lines 97/113 use relative-time Gaussian evidence; `match_frame_population_impl` line 363 requires both leading score and time values to tie before setting `ambiguous`. Marker-name equality does not establish an equal candidate pair under this contract. The native result does not export the second-ranked numeric score, so no inferred score is presented as observed.

Disposition: **needs_evidence / frozen ambiguity premise not established by same label alone**, rather than a demonstrated matcher defect. Root decides any future fixture/expectation revision. This task changes neither the expectation nor the algorithm and makes no general causal/correspondence-accuracy claim.

## Preservation, unresolved items, stop

Final pure-IO verification rehashed all **289** files from the old runtime delivery and its delivery/handoff/stop records: unchanged. The original source/library/fixture/tool binding still passes. This final check loaded no native library. The old overall 2-pass/4-fail VERSION and 6-pass/2-fail PLATFORM receipts remain untouched; this supplement does not retroactively rewrite them. Other version/Fence failures, installed-state checks and real business results remain with their assigned owners.

No native execution or source-guard process remains. Final delivery and writer status in `outputs/c3vs/` bind this handoff and all new artifacts. Writer stopped; no next task self-assigned.
