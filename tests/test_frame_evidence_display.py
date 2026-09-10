from examples.service_generate_e2e_fixture import build_service_generate_inputs
from examples.demo_frame_report_service import _report_data
from perfsage.frame_data import FrameDataAdapter
from perfsage.report_service import _select_key_evidence_contexts
from types import SimpleNamespace


def test_report_retains_frame_evidence_and_missing_baseline():
    inputs = build_service_generate_inputs()
    rows = inputs['frame_df']
    analysis = FrameDataAdapter().build(rows)
    result = _report_data(analysis, rows)
    first = result['frame']['items'][0]
    assert len(first['target']['metrics']) == 5
    assert first['baseline']['metrics'] == []
    assert first['key_evidence'][0]['evidence'] == analysis.frames[0].causes[0].evidence
    assert first['key_evidence'][0]['functions']


def test_original_links_are_retained():
    rows = build_service_generate_inputs()['frame_df']
    rows[0]['perfsage_context']['trace_url'] = 'https://trace.example/target'
    rows[0]['perfsage_context']['base_trace_url'] = 'https://trace.example/baseline'
    result = _report_data(FrameDataAdapter().build(rows), rows)
    assert result['frame']['items'][0]['target']['trace_url'] == 'https://trace.example/target'
    assert result['frame']['items'][0]['baseline']['trace_url'] == 'https://trace.example/baseline'


def test_conclusion_and_key_evidence_share_the_same_source():
    rows=build_service_generate_inputs(trace_gallery=True)['frame_df']
    analysis=FrameDataAdapter().build(rows)
    report=_report_data(analysis,rows)
    for frame in report['frame']['items']:
        conclusions=frame['difference_results'] if frame['baseline_match']['matched'] else frame['target']['analysis_results']
        assert len(conclusions)==len(frame['key_evidence'])
        for conclusion,facts in zip(conclusions,frame['key_evidence']):
            assert conclusion['root_cause_id']==facts['root_cause_id']
            assert conclusion['rank']==facts['rank']
            assert conclusion['root_cause']==facts['cause']
            assert conclusion['evidence']==facts['evidence']
        if frame['baseline_match']['matched']:
            assert '帧时长差' in frame['comparison_summary']
    resource=next(f for f in report['frame']['items'] if 'ResourceWorker' in f['target']['root_cause'])
    assert '21ms' in resource['difference_results'][0]['evidence']
    assert '6ms' in resource['difference_results'][0]['evidence']


def test_key_evidence_keeps_only_cause_relevant_top_facts():
    cause = SimpleNamespace(
        category='phase_high_load', name='Measure阶段高负载',
        evidence='UI_Measure耗时明显增加',
    )
    target = {
        'phase_name': 'Measure',
        'frame_func_info': [
            {'function_name': 'unrelated_%d' % index, 'running_time': index, 'total_time': index}
            for index in range(1, 8)
        ] + [{'function_name': 'UI_Measure', 'running_time': 5, 'total_time': 6}],
        'blocking_threads': [
            {'thread_name': 'worker-%d' % index, 'cost': index} for index in range(6)
        ],
        'io_file': [{'path': '/data/file-%d' % index, 'count': index} for index in range(6)],
    }
    baseline = {
        'frame_func_info': [
            {'function_name': 'UI_Measure', 'running_time': 2, 'total_time': 3},
            {'function_name': 'baseline_only', 'running_time': 20, 'total_time': 20},
        ]
    }
    shown_target, shown_baseline = _select_key_evidence_contexts(target, baseline, cause)

    assert [item['function_name'] for item in shown_target['frame_func_info']] == [
        'unrelated_7', 'UI_Measure'
    ]
    assert [item['function_name'] for item in shown_baseline['frame_func_info']] == [
        'UI_Measure', 'baseline_only'
    ]
    assert shown_target['blocking_threads'] == []
    assert shown_target['io_file'] == []
    assert len({item['function_name'] for item in shown_target['frame_func_info'] + shown_baseline['frame_func_info']}) <= 3
