"""Behavior at run-stage boundaries, including durable interrupted runs."""
from time import perf_counter

from perfsage.vnext import run_publication as publication
from perfsage.vnext import report_publication
from perfsage.vnext.run_pipeline import AnalysisContext, ValidatedAnalysis


def test_persistence_accepts_catalog_contract_without_sqlite_or_inheritance(tmp_path, monkeypatch):
    events = []

    class Catalog:
        def stage(self, run_id, stage, status, artifact=None, error=None, elapsed_ms=None):
            events.append((stage, run_id, status))

        def save_groups(self, run_id, groups):
            events.append(('groups', run_id, groups))

        def annotate_history(self, run_id, groups, selected_run_ids=None):
            return groups

    result = dict(status='succeeded', elapsed_ms=1, groups=[dict(id='group')])
    context = AnalysisContext(tmp_path, dict(run_id='run'), {}, 1, 'python',
                              'fingerprint', Catalog(), perf_counter())
    monkeypatch.setattr(publication, 'append_event', lambda *args, **kwargs: None)
    def render(run, data, *, output, frame_scan):
        assert (output/'analysis.json').is_file() and not (run/'analysis.json').exists()
        events.append(('render_staged',))
        report=output/'report.html'
        report.write_text('rendered',encoding='utf8')
        return report
    monkeypatch.setattr(report_publication, 'render_trace_report', render)
    returned = publication.persist_analysis(context, ValidatedAnalysis(result, result['groups']))
    assert returned is result
    from perfsage.vnext.run_store import read_json
    assert read_json(tmp_path / 'analysis.json') == result
    assert not (tmp_path / 'reconciliation.json').exists()
    assert (tmp_path/'report.html').read_text(encoding='utf8')=='rendered'
    assert events == [('render_staged',), ('groups', 'run', result['groups']),
                      ('analyze','run','succeeded'), ('render','run','succeeded'), ('complete','run','succeeded')]
