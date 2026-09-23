from copy import deepcopy

from perfsage.analysis_review import build_review
from perfsage.finding_links import organize_findings, presentation_priority
from perfsage.problem_impact import estimate_impact
from perfsage import scoped_preview


def findings():
    resources = [dict(problem_id='io-'+str(i), title='IO-'+str(i), scope={},
        observation_kind='resource_difference', resource_comparison={'metric': 'io'},
        impact=estimate_impact(['io-'+str(i)+'-'+str(j) for j in range(100+i)], []))
        for i in range(6)]
    frames = [dict(problem_id=kind, title=kind, scope={},
        change_evidence={'kind': 'slower_calls'} if kind == 'call' else {},
        wait_change_evidence={'kind': 'more_waits'} if kind == 'wait' else {},
        evidence=[dict(frame_key=kind, signature=[kind, 'main', ['work']] if kind == 'call'
                       else [kind, 'main', 'worker'])],
        impact=estimate_impact([kind], [])) for kind in ('call', 'wait')]
    return resources + frames


def test_frame_findings_precede_larger_resources_without_changing_impact():
    rows = findings()
    original = deepcopy(rows)
    ordered = organize_findings(rows)['problems']
    assert [p['problem_id'] for p in ordered] == ['call', 'wait'] + ['io-'+str(i) for i in range(5, -1, -1)]
    review = build_review(rows, {k for p in rows for k in p['impact']['affected_frame_keys']})
    assert set(review['ranked_problem_ids'][:2]) == {'call', 'wait'}
    assert rows == original
    # An IO mechanism backed by a measured wakeup edge remains frame evidence.
    assert presentation_priority(dict(rows[-1], resource_comparison={'metric': 'io'})) == 0


def test_focus_and_top_five_keep_frame_evidence_visible(monkeypatch):
    from test_focus_presentation import ProblemVisibility
    monkeypatch.setattr(scoped_preview, 'compact_evidence', lambda *a, **kw: '')
    monkeypatch.setattr(scoped_preview, 'evidence_tables', lambda *a, **kw: '')
    rows = findings()
    focus = scoped_preview.problem_focus(rows)
    assert focus.index('>call</a>') < focus.index('>wait</a>') < focus.index('>IO-5</a>')
    for render in (lambda: scoped_preview.organized_issues(rows, 'difference'),
                   lambda: scoped_preview.issues(rows, 'difference', limit=5)):
        parsed = ProblemVisibility()
        parsed.feed(render())
        assert parsed.visible == ['call', 'wait', 'IO-5', 'IO-4', 'IO-3']
