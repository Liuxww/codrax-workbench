import hashlib
import json

import pytest

from perfsage.vnext.version_comparison_scope import account


def test_account_hashes_header_and_skipped_records_in_original_encoding(tmp_path):
    path = tmp_path/'frames.jsonl'
    data = '{"title":"汇总"}\r\n{"metric_kind":"other"}\r\n{}'.encode('utf8')
    path.write_bytes(data)
    checksum = hashlib.sha256()
    overview = dict(target_frame_count=0, baseline_frame_count=0, frame_count_delta=0)
    account(path, dict(sources=[]), {}, overview, lambda: None, input_digest=checksum)
    assert checksum.hexdigest() == hashlib.sha256(data).hexdigest()


def test_ambiguous_baseline_catalog_is_not_a_missing_execution(tmp_path):
    path=tmp_path/'frames.jsonl'
    frame=dict(metric_kind='jank',side='target',source_id='t',operation_id='op',start_ns=1,end_ns=2)
    path.write_text('{}\n'+json.dumps(frame)+'\n',encoding='utf8')
    scope=dict(test_case_name='case',test_case_execution_id='run',operation_index=1)
    sources=[dict(scope,side='target',source_id='t')]
    scopes=[dict(scope,side='target',operation_name='open'),
            dict(scope,side='baseline',operation_name='open'),
            dict(scope,side='baseline',operation_name='close')]
    execution=dict(execution_id='run',observed_windows={'t':(0,10)},source_ids={'target':['t']})
    flow=dict(catalog_coverage=dict(target=True,baseline=True),executions=[execution])
    operation=dict(test_scene_name='case',atom_scene_operation='open',operation_evidence=dict(execution_flow=flow))
    overview=dict(target_frame_count=1,baseline_frame_count=0,frame_count_delta=1)
    for rows,missing in [(scopes,0),(scopes[:1],1)]:
        result,_=account(path,dict(sources=sources,local_scopes=rows),{'op':operation},overview,lambda:None)
        assert result['removed']['execution']['target']==missing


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
    assert bool(ranges)==baseline_covered
    if not baseline_covered or not count_available:assert result['comparable'] is None
    if not count_available:
        assert result['status'] == 'unverified' and result['remaining'] is None and not result['removed']
    elif baseline_covered:
        assert result['removed']['trace']['target'] == result['removed']['trace']['baseline'] == 0
        assert result['comparable'] == {'target': 1, 'baseline': 1, 'delta': 0}
    elif unchecked:
        assert result['removed']['trace']['target'] == 0 and result['unverified']['target'] == 1
    else:
        assert result['removed']['trace']['target'] == 1


@pytest.mark.parametrize('layer',['harmony','guest','aosp'])
@pytest.mark.parametrize('events',[{},dict(application_difference=True,order_difference=True)])
def test_operation_counts_do_not_depend_on_application_events(tmp_path,layer,events):
    windows={'t':(10,100),'b':(110,200)}
    execution=dict(execution_id='A',status='unverified',observed_windows=windows,
        paired_sources=dict(target='t',baseline='b'),behavior=events,
        stages=[dict(windows={'t':(10,20),'b':(110,120)})] if events else [])
    operation=dict(atom_scene_operation='打开',test_scene_name='case',
        operation_evidence=dict(execution_flow=dict(executions=[execution])))
    frames=[dict(metric_kind='jank',side=side,source_id=source,operation_id='open',
        start_ns=start,end_ns=start+10,count=count,scope=dict(platform=layer,test_case_execution_id='A'))
        for side,source,start,count in [('target','t',90,5),('baseline','b',190,3)]]
    path=tmp_path/'frames.jsonl'
    path.write_text('\n'.join(map(json.dumps,[{},*frames])),encoding='utf8')
    overview=dict(target_frame_count=5,baseline_frame_count=3,frame_count_delta=2)
    result,ranges=account(path,{},dict(open=operation),overview,lambda:None)
    assert result['comparable']==dict(target=5,baseline=3,delta=2)
    assert ranges['open','t']=={(10,100)}
    assert result['unverified']==result['behavior']==dict(target=0,baseline=0,delta=0)


def test_application_mismatch_does_not_turn_a_phase_into_a_whole_operation_difference(tmp_path):
    windows = {'target': (100, 200), 'baseline': (500, 600)}
    common = {'target': (150, 200), 'baseline': (550, 600)}
    actual = {'target': 'other.app', 'baseline': 'expected.app'}
    execution = dict(execution_id='run', status='comparable', observed_windows=windows, operation_windows=windows,
        paired_sources={side: side for side in windows}, stages=[dict(windows=common)], event_scope_complete=True,
        behavior=dict(application_difference=True, event_differences=[
            dict(position='whole', status='coverage_unverified', actual_applications=actual),
            dict(position='opening', status='coverage_unverified', actual_applications=actual,
                 application_mismatch=dict(windows={'target': (100, 150), 'baseline': (500, 550)})),
        ]))
    operation = dict(atom_scene_operation='打开', test_scene_name='Expected',
                     operation_evidence={'execution_flow': {'executions': [execution]}})
    manifest = dict(sources=[dict(source_id=side, side=side, test_case_execution_id='run') for side in windows])
    frames = [dict(metric_kind='jank', side=side, source_id=side, operation_id='op', start_ns=start, end_ns=start+10)
              for side, (lo, _) in windows.items() for start in (lo+10, lo+60)]
    path = tmp_path/'frames.jsonl'
    path.write_text('\n'.join(json.dumps(row) for row in [{}, *frames]), encoding='utf-8')
    overview = dict(count_comparison_available=True, target_frame_count=2, baseline_frame_count=2, frame_count_delta=0)

    result, _ = account(path, manifest, {'op': operation}, overview, lambda: None)

    assert result['comparable'] == {'target': 1, 'baseline': 1, 'delta': 0}
    assert result['behavior'] == {'target': 0, 'baseline': 0, 'delta': 0}
    assert result['unverified'] == {'target': 1, 'baseline': 1, 'delta': 0}
    [observation] = result['operation_behavior']
    assert not observation['application_difference'] and not observation['behavior_difference']
