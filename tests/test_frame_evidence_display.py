from examples.service_generate_e2e_fixture import build_service_generate_inputs
from examples.demo_frame_report_service import _report_data
from perfsage.frame_data import FrameDataAdapter
from perfsage.report_service import _select_key_evidence_contexts, compare_fact_tables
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
    assert first['key_evidence'][0]['io_file'] == []
    assert first['key_evidence'][0]['functions'] == []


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
        ] + [
            {'function_name': 'unknown_hot', 'func_tag': 'Unknown', 'running_time': 99, 'total_time': 100},
            {'function_name': 'UI_Measure', 'running_time': 5, 'total_time': 6},
        ],
        'blocking_threads': [
            {'thread_name': 'worker-%d' % index, 'cost': index} for index in range(6)
        ],
        'io_file': [{'path': '/data/file-%d' % index, 'count': index} for index in range(6)],
    }
    baseline = {
        'frame_func_info': [
            {'function_name': 'UI_Measure', 'running_time': 2, 'total_time': 3},
            {'function_name': 'baseline_only', 'running_time': 20, 'total_time': 20},
            {'function_name': 'unknown_baseline', 'func_tag': 'UNKNOWN', 'running_time': 200, 'total_time': 200},
        ]
    }
    shown_target, shown_baseline = _select_key_evidence_contexts(target, baseline, cause)

    assert [item['function_name'] for item in shown_target['frame_func_info']] == [
        'unrelated_7', 'unrelated_6', 'UI_Measure', 'unrelated_5', 'unrelated_4'
    ]
    assert [item['function_name'] for item in shown_baseline['frame_func_info']] == [
        'UI_Measure'
    ]
    assert shown_target['blocking_threads'] == []
    assert shown_target['io_file'] == []
    assert all(str(item.get('func_tag', '')).lower() != 'unknown'
               for item in shown_target['frame_func_info'] + shown_baseline['frame_func_info'])
    assert len({item['function_name'] for item in shown_target['frame_func_info'] + shown_baseline['frame_func_info']}) <= 5


def test_scheduling_evidence_only_keeps_top_cpu_load_threads():
    target = {
        'frame_func_info': [{'function_name': 'UI_Measure', 'total_time': 12}],
        'blocking_threads': [{'thread_name': 'owner', 'cost': 9}],
        'io_file': [{'path': '/data/noise', 'count': 8}],
        'high_load_threads': [
            {'thread_name': 'worker-low', 'cpu_load': 1.5},
            {'thread_name': 'worker-top', 'cpu_load': 9.0},
            {'thread_name': 'worker-mid', 'cpu_load': 4.5},
            {'thread_name': 'worker-fourth', 'cpu_load': 1.0},
            {'thread_name': 'worker-fifth', 'cpu_load': 0.8},
            {'thread_name': 'worker-sixth', 'cpu_load': 0.2},
        ],
    }
    baseline = {
        'high_load_threads': [
            {'thread_name': 'worker-mid', 'cpu_load': 2.0},
            {'thread_name': 'worker-top', 'cpu_load': 3.0},
            {'thread_name': 'baseline-only', 'cpu_load': 99.0},
        ]
    }
    for category in ('priority_inversion', 'cpu_scheduling_delay', 'compute_supply_shortage'):
        cause = SimpleNamespace(category=category, name='调度问题', evidence='')
        shown_target, shown_baseline = _select_key_evidence_contexts(
            target, baseline, cause
        )
        assert [row['thread_name'] for row in shown_target['high_load_threads']] == [
            'worker-top', 'worker-mid', 'worker-low', 'worker-fourth', 'worker-fifth'
        ]
        assert [row['thread_name'] for row in shown_baseline['high_load_threads']] == [
            'worker-top', 'worker-mid'
        ]
        assert shown_target['frame_func_info'] == []
        assert shown_target['blocking_threads'] == []
        assert shown_target['io_file'] == []


def test_blocking_thread_high_load_does_not_show_frame_thread_functions():
    context = {
        'frame_func_info': [
            {'function_name': 'UI_Measure', 'running_time': 7, 'total_time': 12},
        ],
        'high_load_threads': [
            {'thread_name': 'worker', 'cpu_load': 9},
        ],
        'blocking_threads': [
            {'thread_name': 'worker', 'cost': 10, 'running_time': 8, 'runnable_time': 1},
        ],
    }
    cause = SimpleNamespace(
        category='phase_high_load',
        name='主线程被worker线程阻塞，高负载',
        evidence='worker线程在阻塞窗口内高负载',
    )

    shown, _ = _select_key_evidence_contexts(context, {}, cause)

    assert shown['frame_func_info'] == []
    assert shown['high_load_threads'] == []
    assert [row['thread_name'] for row in shown['blocking_threads']] == ['worker']


def test_frame_thread_high_load_shows_frame_function_top():
    context = {
        'frame_func_info': [
            {'function_name': 'UI_Measure', 'running_time': 7, 'total_time': 12},
            {'function_name': 'UI_Layout', 'running_time': 3, 'total_time': 4},
        ],
        'high_load_threads': [{'thread_name': 'worker', 'cpu_load': 9}],
    }
    cause = SimpleNamespace(
        category='phase_high_load', name='Measure阶段高负载', evidence='Measure耗时12ms'
    )

    shown, _ = _select_key_evidence_contexts(context, {}, cause)

    assert [row['function_name'] for row in shown['frame_func_info']] == [
        'UI_Measure', 'UI_Layout'
    ]
    assert shown['high_load_threads'] == []


def test_function_evidence_preserves_running_top5_order_and_count_column():
    cause = SimpleNamespace(
        category='phase_high_load', name='Measure阶段高负载', evidence=''
    )
    target = {'frame_func_info': [
        {'function_name': 'func-%d' % index, 'cnt': index + 1,
         'running_time': running, 'total_time': running + 1}
        for index, running in enumerate((2, 9, 4, 7, 5, 8, 1))
    ]}
    baseline = {'frame_func_info': [
        {'function_name': 'func-%d' % index, 'cnt': 1,
         'running_time': 1, 'total_time': 2}
        for index in range(7)
    ]}

    shown_target, shown_baseline = _select_key_evidence_contexts(
        target, baseline, cause
    )
    assert [row['function_name'] for row in shown_target['frame_func_info']] == [
        'func-1', 'func-5', 'func-3', 'func-4', 'func-2'
    ]
    table = compare_fact_tables(shown_target, shown_baseline)[0]
    assert [row['name'] for row in table['rows'][::3]] == [
        'func-1', 'func-5', 'func-3', 'func-4', 'func-2'
    ]
    count_rows = [row for row in table['rows'] if row['metric'] == 'cnt']
    assert len(count_rows) == 5
    assert all(row['unit'] == '次' for row in count_rows)


def test_other_categories_do_not_generate_key_evidence():
    context = {
        'frame_func_info': [{'function_name': 'GpuTask', 'total_time': 18}],
        'blocking_threads': [{'thread_name': 'worker', 'cost': 8}],
        'io_file': [{'path': '/data/file', 'count': 3}],
        'high_load_threads': [{'thread_name': 'hog', 'cpu_load': 7}],
    }
    for category in (
        'gpu_long_task', 'io_blocking', 'sleep_blocking', 'lock_contention',
        'synchronous_binder', 'gc_long_pause',
        'jit_compilation', 'shader_compilation',
    ):
        cause = SimpleNamespace(category=category, name='其他问题', evidence='')
        shown, _ = _select_key_evidence_contexts(context, {}, cause)
        assert shown['frame_func_info'] == []
        assert shown['blocking_threads'] == []
        assert shown['io_file'] == []
        assert shown['high_load_threads'] == []
