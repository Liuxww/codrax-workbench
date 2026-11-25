import json

import pytest

from perfsage.vnext.version_comparison_scope import account


@pytest.mark.parametrize('baseline_covered, count_available, unchecked', [
    (True, True, False), (False, True, False), (True, False, False), (False, True, True),
])
def test_other_segment_outside_trace_does_not_exclude_a_covered_execution(
        tmp_path, baseline_covered, count_available, unchecked):
    observed = {'t-head': (100, 200)}
    if baseline_covered:
        observed['b-tail'] = (900, 1000)
    execution = dict(execution_id='run', status='unverified', observed_windows=observed,
                     source_ids={'target': ['t-head'], 'baseline': ['b-tail', 'b-outside'] if baseline_covered else ['b-outside']},
                     coverage_gaps={'baseline': {'b-outside': 'operation_outside_trace'}})
    if unchecked:
        execution['source_ids']['baseline'].append('b-unchecked')
    operation = dict(atom_scene_operation='切换窗口', test_scene_name='case',
                     operation_evidence={'execution_flow': {'executions': [execution]}})
    manifest = dict(sources=[dict(source_id=sid, side=side, test_case_execution_id='run')
                             for side, identifiers in execution['source_ids'].items() for sid in identifiers])
    frames = [dict(metric_kind='jank', side='target', source_id='t-head', operation_id='op',
                   start_ns=115, end_ns=130)]
    if baseline_covered:
        frames.append(dict(frames[0], side='baseline', source_id='b-tail', start_ns=920, end_ns=940))
    path = tmp_path/'frames.jsonl'
    path.write_text('\n'.join(json.dumps(row) for row in [{}, *frames]), encoding='utf-8')
    overview = dict(count_comparison_available=count_available, target_frame_count=1,
                    baseline_frame_count=int(baseline_covered) if count_available else None,
                    frame_count_delta=(1-int(baseline_covered)) if count_available else None)
    result, ranges = account(path, manifest, {'op': operation}, overview, lambda: None)
    assert not ranges and result['comparable'] is None
    if not count_available:
        assert result['status'] == 'unverified' and result['remaining'] is None and not result['removed']
    elif baseline_covered:
        assert result['removed']['trace']['target'] == result['removed']['trace']['baseline'] == 0
        assert result['unverified'] == {'target': 1, 'baseline': 1, 'delta': 0}
    elif unchecked:
        assert result['removed']['trace']['target'] == 0 and result['unverified']['target'] == 1
    else:
        assert result['removed']['trace']['target'] == 1
