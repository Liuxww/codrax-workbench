# Research Radar

Research Radar is a periodic, public-metadata-only task. It never runs in the
frame-analysis workflow and no `candidate` card can alter a recommendation.

Run manually or from Windows Task Scheduler:

```powershell
python scripts\update_research_radar.py --fetch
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
