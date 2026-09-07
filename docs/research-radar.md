# Research Radar

Research Radar collection is a periodic, public-metadata-only task. It never
runs in the frame-analysis workflow and no `candidate` card can alter a
recommendation merely because of a keyword hit. Two small catalogs are
available at runtime: the manually reviewed
`src/perfsage/knowledge/research_inspirations.json`, the full-text-reviewed
`deep_read_research.json`, and the generated `auto_research_inspirations.json`.
The latter admits only configured top
venues/journals whose title and abstract pass an exact, category-specific
problem signature. PerfSage may attach at most one best-matched paper to a
recommendation. The attachment must name the technique, bind it to the current
evidence object (file/thread/function/caller), preserve a short abstract excerpt
and state that it is not device-side validation. Automatically admitted papers
are visibly marked as technology reserves.

Runtime display has a second, stricter gate: if a recommendation already has a
trusted code-level change, or the evidence points to application/product code,
the paper is hidden. Papers are reserved for Android-system problems with AOSP
mechanism evidence, no safe code edit and a sufficiently strong expert match.
A paper can appear on at most one (the highest-impact) recommendation in a
single report. Broad methodology papers and adjacent-domain analogies stay in
the library but do not pass this gate.

## Full-text reviewed layer

An abstract is sufficient for discovery, but not for claiming a transferable
system mechanism. Papers promoted to `deep_read_research.json` must be read in
full and record all of the following:

- the narrowly stated problem that the paper actually solves;
- the named mechanism and its concrete processing or scheduling steps;
- section identifiers where those steps are supported by the paper;
- a machine-checkable `required_evidence` signature;
- the transfer boundary that prevents the paper from being over-applied.

At runtime a deep-read card is still hidden unless its exact evidence signature
passes, the problem is owned by the Android/system layer, no trustworthy direct
code change is available, and the expert decision has a strong match. A
statistical blocker list is never treated as a directed wait-for graph. A long
GPU task is never treated as multi-context GPU contention unless the upstream
extractor explicitly provides `gpu_competing_context_count`.

The first curated batch covers wait-for-graph bottleneck attribution, CPU
inheritance across real blocking dependencies, thread-architecture structural
schedulability, and driver-level GPU command scheduling. Citation counts are
metadata, not a substitute for the evidence-signature and transfer-boundary
review; store the citation source and retrieval date before enforcing a
"highly cited" threshold.

Run the first historical scan manually or from Windows Task Scheduler:

```powershell
python scripts\update_research_radar.py --fetch --since 2023-01-01 --limit-per-query 100
```

The collector uses arXiv plus OpenAlex public metadata. OpenAlex first runs a
lightweight keyword-discovery pass, then directly paginates every configured
top venue/top journal (200 abstract-bearing works per venue by default); arXiv
remains a separate preprint discovery stream. It stores a raw snapshot, an
incremental cursor and failures under `data/research_radar/`. A later run
needs only:

```powershell
python scripts\update_research_radar.py --fetch
```

To first check network/source availability without writing data:

```powershell
python scripts\update_research_radar.py --fetch --dry-run
```

To use the configured model only during the scheduled scan (for precise Chinese
abstract annotation), add `--model-config config\perfsage.local.json`. Without
that option, the card retains the most relevant original abstract sentence and
does no model inference. PDFs are not downloaded.

Every card separates `primary_evidence.verbatim_quote` (which must occur in its
abstract), `technical_point` (abstract-grounded explanation), and
`perfsage_transfer_hypothesis` (always unverified). An engineer must explicitly
change the review state and add Trace/AOSP/code evidence before any idea is
promoted into a case library or expert playbook.

`data/research_radar/candidates.json` is therefore still review input only. A
paper reaches runtime either through explicit review, or through the deterministic
top-venue/exact-problem gate that writes the compact auto catalog. Never load all
collected candidates into a production prompt or report.
