"""Target-driven pruning must not turn unknown data into healthy evidence."""
import re
import pytest
from perfsage.vnext import engine
from perfsage.vnext.target_admission import plan, enabled


def normal(path):
    text=path.read_text(encoding='utf-8')
    text=re.sub(r'1\.(\d{6}):',lambda m:'1.%06d:'%(int(m.group(1))//1000),text)
    path.write_text(text,encoding='utf-8')


def source(identity,side):
    return dict(source_id=identity,side=side,path='/'+side+'/case_1/hitrace/'+identity+'.ftrace',status='observed')


def scope(identity,side,index,start,end):
    return dict(source_id=identity,side=side,test_case_name='case',test_case_execution_id='1',
                operation_index=index,operation_name='scroll',start_us=start,end_us=end,time_domain='trace')


def test_all_baselines_are_admitted_even_without_target_problem_operations():
    target=source('t','target');a=source('a','baseline');b=source('b','baseline')
    metrics=[dict(source_id='t',side='target',metric_kind='jank',scope={},
                  locations=[dict(unit='ns',start=110000,end=120000)])]
    scopes=[scope('t','target',1,0,100),scope('t','target',2,100,200),
            scope('a','baseline',1,0,100),scope('b','baseline',2,0,100)]
    result=plan([(target,{}, {})],metrics,[target,a,b],scopes,'frame_duration')
    assert result['needed_baselines']==[a,b]
    assert result['skipped_baselines']==[]
    # Directory-wide operations are not proof of a file's coverage.
    for row in scopes[2:]:row.pop('source_id')
    assert plan([(target,{}, {})],metrics,[target,a,b],scopes,'frame_duration')['needed_baselines']==[a,b]


def test_partial_baseline_policy_checkpoint_is_not_reused(monkeypatch):
    from perfsage.vnext import target_admission
    manifest=dict(sources=[],metrics=[])
    current=engine._analysis_fingerprint(manifest,'python')
    monkeypatch.setattr(target_admission,'VERSION','target-demand/1')
    assert engine._analysis_fingerprint(manifest,'python')!=current


def test_missing_clock_or_unscoped_jank_retains_baseline_and_external_startup_is_unchanged():
    target=source('t','target');baseline=source('b','baseline')
    metric=dict(source_id='t',side='target',metric_kind='jank',scope={},
                locations=[dict(unit='ns',start=1,end=2)])
    result=plan([(target,{}, {})],[metric],[target,baseline],[],'frame_duration')
    assert result['needed_baselines']==[baseline]
    assert not enabled(dict(jank_detection=dict(mode='external')),[])
    assert not enabled(dict(jank_detection=dict(mode='frame_duration')),[dict(metric_kind='startup')])


def test_malformed_radar_and_platform_mismatch_are_not_proven_empty():
    from perfsage.vnext.target_admission import detection_complete
    target=source('t','target')
    raw=dict(thread_names={'10':'com.example.app'},functions={'10':[dict(id=1,name='Choreographer#doFrame 42',
        start_ns=0,end_ns=1000,parent_id=None)]})
    assert detection_complete(target,raw,'frame_duration')
    target['jank_detection']=dict(invalid_fields=1)
    assert not detection_complete(target,raw,'jank_event_sync')
    target['jank_detection']={};target['analysis_platform']='harmony'
    assert not detection_complete(target,raw,'frame_duration')
    target['analysis_platform']='aosp';target['jank_detection']=dict(detected_frames=1)
    raw['functions']['10'][0]['marker_complete']=False
    assert not detection_complete(target,raw,'frame_duration')


def test_operation_projection_keeps_operations_outside_root_investigation():
    from test_vnext_operation_report import fixture
    from perfsage.vnext.operation_report import project_frames
    from perfsage.vnext.target_admission import operation_key
    raw,sources,scopes,metrics=fixture()
    second=[]
    for row in scopes:
        row['end_us']=1100000
        second.append(dict(row,operation_index=2,operation_name='next',start_us=1100000,end_us=1300000))
    projected=project_frames(raw,sources,scopes+second,metrics,'frame_duration',
                             problem_operations={operation_key(scopes[0])})
    assert len(projected['rows'])==6
    assert {r['scope']['operation_index'] for r in projected['rows']}=={1,2}


def test_normal_baseline_operation_pair_requires_exact_clock_alignment():
    from perfsage.vnext.frame_comparison_scope import operation_source_pairs
    offset=1700000000000000
    scope=dict(source_id='b',side='baseline',test_case_name='case',test_case_execution_id='1',
        operation_index=1,operation_name='open',start_us=offset+10,end_us=offset+20,time_domain='unix')
    target=dict(source_id='t',side='target',metric_kind='jank',scope=scope)
    baseline=source('b','baseline')
    baseline['clock_alignment']=dict(status='aligned',offset_ns=offset*1000,uncertainty_ns=0)
    pairs=operation_source_pairs([baseline],[scope],[target])
    assert len(pairs)==1
    assert pairs[0]['baseline_scope']['operation_start_us']==10
    assert pairs[0]['baseline_scope']['operation_end_us']==20
    baseline['clock_alignment']['uncertainty_ns']=1000
    assert not operation_source_pairs([baseline],[scope],[target])
