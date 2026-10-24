"""Closed registry for result publication, archival and public visibility."""
FRAME_EXPLANATIONS='analysis-frame-explanations.json'
REPORT_INDEX='report-query.sqlite3'
RESULT_NAMES=frozenset(('report.html','analysis.json','result.json',FRAME_EXPLANATIONS,REPORT_INDEX))
INTERNAL_NAMES=frozenset(('analysis.json',FRAME_EXPLANATIONS,REPORT_INDEX))
