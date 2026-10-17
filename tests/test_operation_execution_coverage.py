"""All executions survive report sampling; business identities stay isolated."""
from copy import deepcopy
import pytest
from perfsage.vnext.local_tools import apply_scopes
from perfsage.vnext.operation_report import project_frames,previews
from perfsage.vnext.operation_display import FrameDisplay,merge_payloads
from perfsage.vnext.case_checkpoint import operation_frames


def population(count=3):
    sources=[];scopes=[];raw={}
    for execution in range(count):
        for side in ('target','baseline'):
            sid=side+str(execution)
            sources.append(dict(source_id=sid,side=side,path='/audit/music_%d/hitrace/a.ftrace'%execution,
                business_identity_required=True,data_directory='/audit/'+sid))
            scopes.append(dict(side=side,data_directory='/audit/'+sid,test_case_name='music',
                test_case_execution_id=str(execution),operation_name='scroll',operation_index=1,
                start_us=1000000,end_us=1100000,time_domain='trace'))
            raw[sid]={'functions':{'42':[dict(name='Choreographer#doFrame 1',start_ns=1010000000,end_ns=1080000000)]}}
    return raw,sources,scopes


def test_same_execution_in_two_roots_never_creates_false_ambiguity():
    raw,sources,scopes=population(1)
    other=dict(sources[0],source_id='other',data_directory='/audit/other')
    records=[scopes[0],dict(scopes[0],data_directory='/audit/other',operation_name='open')]
    rows=[dict(source_id=s['source_id'],start_ns=1010000000,end_ns=1080000000) for s in [sources[0],other]]
    apply_scopes(rows,[sources[0],other],records)
    assert [r['scope']['operation_name'] for r in rows]==['scroll','open']
    assert all(r['operation_alignment']['status']=='matched' for r in rows)


def test_130_jank_observations_in_later_executions_are_all_matched(caplog):
    raw,sources,scopes=population(10)
    observations=[]
    for source in sources:
        for i in range(13):
            observations.append(dict(source_id=source['source_id'],metric_kind='jank',
                start_ns=1010000000+i*1000000,end_ns=1010500000+i*1000000))
    apply_scopes(observations,sources,scopes)
    targets=[r for r in observations if r['source_id'].startswith('target')]
    assert len(targets)==130
    assert all(r['scope']['operation_name']=='scroll' for r in targets)
    assert {r['scope']['test_case_execution_id'] for r in targets}=={str(i) for i in range(10)}
    assert any('stage=operation_alignment_execution' in r.message and 'execution=9 ' in r.message and 'matched=13 ' in r.message
               for r in caplog.records)


@pytest.mark.parametrize('limit',[0,2,6,20000])
def test_cap_keeps_execution_inventory_even_when_no_display_slots(limit):
    raw,sources,scopes=population()
    payload=project_frames(raw,sources,scopes,[],'present_fence',limit=limit,problem_operations=set())
    assert len(payload['rows'])<=limit
    assert sum(c['matched'] for c in payload['coverage'])==6
    assert payload['omitted']+len(payload['rows'])==6
    assert payload['unscoped']==0
    assert all(r['is_jank'] is None for r in payload['rows'])
    page=previews(dict(operation_frame_observations=payload,sources=sources))['pages']['operation']
    for execution in range(3):assert 'data-operation-capture="%d"'%execution in page
    if limit==0:assert '不能判断正常' in page


def test_all_receipts_and_behavior_findings_survive_aggregation():
    raw,sources,scopes=population()
    receipts=[]
    for execution in range(3):
        subset=[s for s in sources if s['source_id'].endswith(str(execution))]
        payload=project_frames(raw,subset,scopes,[],'frame_duration')
        payload['behavior_findings']=[dict(title='execution'+str(execution),scope=payload['rows'][0]['scope'],
            target_frame_count=1,baseline_frame_count=1,target_risk_count=0,baseline_risk_count=0)]
        receipts.append({'operation_frames':payload})
    before=deepcopy(receipts)
    merged=operation_frames(receipts,limit=3,sources=sources)
    assert len(merged['rows'])==3 and merged['omitted']==3
    assert {r['scope']['test_case_execution_id'] for r in merged['coverage']}=={'0','1','2'}
    page=previews(dict(operation_frame_observations=merged,sources=sources))['pages']['operation']
    assert all('data-operation-capture="%d"'%i in page for i in range(3))
    assert len(merged['behavior_findings'])==3
    assert sum(c['matched'] for c in merged['coverage'])==6
    assert receipts==before


def test_sampler_bounds_memory_and_prevents_early_large_source_monopoly():
    display=FrameDisplay(20)
    for group in range(12):
        for i in range(500):
            display.add({'source_id':str(group),'side':'target','scope':{'test_case_execution_id':str(group)},'position':i})
    rows,coverage=display.finish()
    assert len(rows)==20 and {r['source_id'] for r in rows}=={str(i) for i in range(12)}
    assert sum(c['matched'] for c in coverage)==6000
    assert sum(map(len,display.buckets.values()))==20
    assert len(display.heap)<=display.limit+2*len(display.groups)
    assert [r['position'] for r in rows if r['source_id']=='0']==list(range(sum(r['source_id']=='0' for r in rows)))


def test_normal_targets_keep_operations_without_root_queries(tmp_path,monkeypatch):
    from test_case_execution_pipeline import make_run
    from test_target_admission import normal
    from perfsage.vnext import engine
    _,traces=make_run(tmp_path)
    for path in traces:normal(path)
    run=engine.create_run([tmp_path/'target'],tmp_path/'normal-ops',baseline=[tmp_path/'baseline'],
        workers=1,backend='python',jank_mode='frame_duration')
    manifest=engine.read_json(run/'import.json')
    manifest['local_scopes']=[dict(source_id=s['source_id'],side=s['side'],test_case_name='启动',
        test_case_execution_id=s['test_case_execution_id'],operation_index=1,operation_name='open',
        start_us=0,end_us=10000000,time_domain='trace') for s in manifest['sources']]
    engine.write_json(run/'import.json',manifest)
    from perfsage.vnext import operation_report
    project=operation_report.project_frames;calls=[]
    def record_projection(raw,sources,*args,**kwargs):
        calls.append(({s['source_id'] for s in sources},set(raw)))
        return project(raw,sources,*args,**kwargs)
    monkeypatch.setattr(operation_report,'project_frames',record_projection)
    monkeypatch.setattr(engine,'query_snapshot',lambda *a,**k:pytest.fail('normal targets must not trigger root queries'))
    result=engine.analyze_run(run,workers=1,backend='python')
    rows=list(result['operation_frame_observations']['rows'])
    assert {r['scope']['test_case_execution_id'] for r in rows}=={'101','102'}
    assert {r['side'] for r in rows}=={'target','baseline'}
    assert not list(result['findings'])
    assert result['case_batch_execution']['completed']==2
    # Frame construction is now native. The operation population still covers
    # every source, including normal targets, without Python frame projection.
    assert calls==[]
    assert {row['source_id'] for row in rows}=={row['source_id'] for row in manifest['sources']}
    assert result['operation_frame_observations']['unscoped']==0
    assert len([row for row in result['stage_metrics'] if row['stage']=='native_unit'])==2


def test_real_case_batches_match_janks_beyond_first_execution(tmp_path):
    from test_case_execution_pipeline import make_run
    from perfsage.vnext import engine
    run,_=make_run(tmp_path)
    manifest=engine.read_json(run/'import.json')
    manifest['local_scopes']=[dict(source_id=s['source_id'],side=s['side'],test_case_name='启动',
        test_case_execution_id=s['test_case_execution_id'],operation_index=1,operation_name='open',
        start_us=0,end_us=10000000,time_domain='trace') for s in manifest['sources']]
    engine.write_json(run/'import.json',manifest)
    result=engine.analyze_run(run,workers=1,backend='python')
    janks=[r for r in result['findings'] if r['side']=='target' and r.get('metric_kind')=='jank']
    assert janks and {r['scope']['test_case_execution_id'] for r in janks}=={'101','102'}
    assert all(r['scope']['operation_name']=='open' for r in janks)
    assert {r['scope']['test_case_execution_id'] for r in result['operation_frame_observations']['rows']}=={'101','102'}
