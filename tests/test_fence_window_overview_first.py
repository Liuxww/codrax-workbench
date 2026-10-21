"""One final displayed head per Fence interval, including non-mechanism heads."""
from collections import Counter
from copy import deepcopy

from perfsage.vnext.problem_overview import aggregate, displayed_problem
from perfsage.vnext.window_report import build_fence_window_payload
from test_fence_overview_displayed import saved_window


def short_window(number, title, *, source='short', app='app'):
    return dict(window=dict(row=number,application_name=app,start_ms=1000,end_ms=1050,
        local_trace=source+'.ftrace'),window_id=source+'-'+str(number),window_source_id=source,
        status='analyzed',frame_count=3,frame_decision=dict(kind='short_frames'),details=[],
        native_window_conclusion=dict(source='window_observation',mechanism='window_presentation',
            summary=title,status='supported',causal_claim=False,presentation_claim=False))


def assert_visible_accounting(payload, expected_count):
    items=payload['frame']['items']
    counts=Counter(item['target']['analysis_results'][0]['root_cause'] for item in items)
    overview=payload['overview']
    assert len(items)==expected_count
    assert Counter({row['root_cause']:row['affected_frames'] for row in overview['core_issues']})==counts
    assert Counter({row['root_cause']:row['affected_frames'] for row in overview['root_cause_distribution']})==counts
    assert sum(row['affected_frames'] for row in overview['core_issues'])==expected_count
    assert sum(row['affected_frames'] for row in overview['root_cause_distribution'])==expected_count
    return counts


def test_mixed_short_long_and_execution_outcomes_count_visible_first(monkeypatch):
    from perfsage import native_unit
    def forbidden(*args,**kwargs):raise AssertionError('report must only project saved conclusions')
    monkeypatch.setattr(native_unit,'execute',forbidden)
    monkeypatch.setattr(native_unit,'reduce',forbidden)
    rows=[short_window(1,'应用未送显'),short_window(2,'前序帧未送显'),
          short_window(3,'应用未送显',app='other'),saved_window(4),saved_window(5,unknown=True)]
    for number,status in ((6,'failed'),(7,'outside_trace'),(8,'cancelled')):
        rows.append(dict(window=dict(row=number,application_name='app',start_ms=1000,end_ms=1050,
            local_trace='failed.ftrace'),status=status,details=[],frame_decision={}))
    original=deepcopy(rows)
    payload=build_fence_window_payload(dict(schema='native-analysis-unit-analysis/1',windows=rows,trace_count=3))
    counts=assert_visible_accounting(payload,8)
    assert counts['应用未送显']==2 and counts['前序帧未送显']==1
    assert counts['区间分析失败']==counts['时间区间不在 Trace 内']==counts['区间分析已取消']==1
    # The final long-frame head is IO, even though its original native primary
    # is SmallWork. The short-frame non-causal verdict is admitted as-is.
    assert payload['frame']['items'][3]['target']['analysis_results'][0]['root_cause_id']=='io_blocking'
    assert rows==original


def test_same_display_row_across_sources_is_two_independent_windows():
    rows=[short_window(2,'应用未送显',source='a'),short_window(2,'应用未送显',source='b')]
    payload=build_fence_window_payload(dict(schema='native-analysis-unit-analysis/1',windows=rows,trace_count=2))
    assert_visible_accounting(payload,2)
    assert len({item['frame_key'] for item in payload['frame']['items']})==2


def test_legacy_short_packet_without_explicit_conclusion_counts_its_display_fallback():
    row=short_window(1,'unused')
    row.pop('native_window_conclusion')
    original=deepcopy(row)
    payload=build_fence_window_payload(dict(schema='native-analysis-unit-analysis/1',windows=[row],trace_count=1))
    counts=assert_visible_accounting(payload,1)
    assert counts=={'原因未明确':1}
    assert row==original


def test_same_visible_head_does_not_split_by_internal_mechanism_or_scope():
    frames=[];findings={}
    for number,(mechanism,scope) in enumerate((('window_presentation','window'),('unknown','unresolved'))):
        identity=str(number)
        target=dict(analysis_results=[dict(root_cause='应用未送显',root_cause_id=mechanism,
            root_cause_scope=scope,rank=1)])
        target['displayed_primary_problem']=displayed_problem(target)
        frames.append(dict(frame_key=identity,target=target))
        findings[identity]=dict(observation_id=identity,scope=dict(application='app'))
    original=deepcopy(frames)
    core,distribution=aggregate(frames,findings,2,displayed_first=True)
    assert len(core)==len(distribution)==1
    assert core[0]['affected_frames']==distribution[0]['affected_frames']==2
    assert core[0]['root_cause']=='应用未送显'
    assert frames==original


def test_rendered_overview_explains_one_conclusion_per_window():
    from perfsage.reporting import ReportRenderer
    rows=[short_window(1,'应用未送显'),saved_window(2)]
    payload=build_fence_window_payload(dict(schema='native-analysis-unit-analysis/1',windows=rows,trace_count=2))
    assert_visible_accounting(payload,2)
    html=ReportRenderer().render(payload,report_title='controlled mixed Fence windows')
    assert '统计每个分析区间的首条结论，包含长帧与短帧，共 2 个区间；每个区间只计一次。' in html
