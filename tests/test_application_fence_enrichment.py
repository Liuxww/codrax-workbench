from copy import deepcopy
from pathlib import Path
import pytest

from perfsage.analysis.fence_chain import resolve,match_application_frames
from perfsage.vnext.window_analysis import _analyze_one_trace
from perfsage.vnext.window_pipeline import WindowTrace,TraceBounds
from perfsage.vnext.window_report import build_fence_window_payload
from test_reverse_fence_chain import fixture


def trace_raw():
    raw=fixture()
    for rows in raw['functions'].values():
        for row in rows:
            row['start_ns']*=1_000_000;row['end_ns']*=1_000_000
    return raw


def query(raw,requests,backend):
    results=[]
    for q in requests:
        a=q['frame_start_ns'] if 'frame_start_ns' in q else q['start_time_us']*1000
        b=q['frame_end_ns'] if 'frame_end_ns' in q else q['end_time_us']*1000
        tids=[q['thread_id']]+([11] if q['thread_id']==10 and q.get('include_frame_trace') else [])
        results.append(dict(states_ns={'running':b-a},unknown_ns=0,functions=[],
            frame_trace_window=dict(start_ns=a,end_ns=b,tracks=[dict(thread_key=str(t),kind='state',
                events=[dict(id='s:%s:%s'%(t,a),name='Running',start_ms=0,end_ms=(b-a)/1e6,
                    duration_ms=(b-a)/1e6,depth=0)]) for t in tids])))
    return results


def run(raw,analyzer,queries=None):
    trace=WindowTrace(Path('synthetic'),{},raw,{},TraceBounds(0,500_000_000))
    def facts(raw,requests,backend):
        if queries is not None:queries.extend(requests)
        return query(raw,requests,backend)
    row=dict(row=2,start_ms=60,end_ms=75,local_trace='synthetic',application_name='com.test.app')
    result,=_analyze_one_trace('synthetic',[row],'fence-gap',{'_scheduler_platform':'guest'},'numpy','aosp',
        trace_loader=lambda *a:trace,facts_query=facts,frame_analyzer=analyzer,
        chart_projector=lambda obs,h:obs['result'].get('frame_trace_window'))
    return result,build_fence_window_payload(dict(windows=[result],trace_count=1))


@pytest.mark.parametrize('supported',[True,False])
def test_rollback_retains_primary_and_confirmed_statistics_without_related_threads(supported):
    raw=trace_raw();baseline=deepcopy(raw)
    baseline['functions'].pop('32');baseline['functions'].pop('33')
    def analyzer(obs,fact,**kw):
        primary=obs['thread_id']==10
        return [dict(status='supported' if supported or not primary else 'insufficient',
            mechanism='function_load' if supported or not primary else 'unknown',
            function='OriginalPaint' if primary else 'RelatedWork',candidate_impact_ns=50_000_000)],[],None
    before,before_payload=run(baseline,analyzer)
    calls=[];after,payload=run(raw,analyzer,calls)
    assert after['frame_decision']['kind']==before['frame_decision']['kind']=='long_frame'
    assert after['details'][0]['conclusion']==before['details'][0]['conclusion']
    assert after['findings']==before['findings']
    target=payload['frame']['items'][0]['target'];original=before_payload['frame']['items'][0]['target']
    assert target['analysis_results'][0]==original['analysis_results'][0]
    assert target['root_cause']==original['root_cause']
    extras=[r for r in target['analysis_results'] if r.get('source')=='associated_thread']
    assert not extras
    assert not after.get('related_thread_analysis')
    main=next(q for q in calls if q['thread_id']==10 and q.get('analysis_depth')=='deep')
    assert main['frame_vsync_id']==45 and not main.get('_single_thread_scope')
    assert len(payload['frame']['items'])==len(before_payload['frame']['items'])==1
    assert not {30,31,32}.intersection(q['thread_id'] for q in calls)
    repeated=build_fence_window_payload(dict(windows=[after],trace_count=1))
    assert repeated['frame']['items'][0]['target']['analysis_results']==target['analysis_results']


def test_native_match_requires_same_thread_and_exact_selected_frame():
    chains=resolve(trace_raw(),220_000_000,231_000_000,'guest')['chains']
    app=chains[0]['application']
    assert match_application_frames([app],chains)==[(0,0)]
    assert not match_application_frames([dict(app,thread_id=99)],chains)
    assert not match_application_frames([dict(app,start_ns=app['start_ns']+1)],chains)
    assert not match_application_frames([app,app],chains)


def test_unmatched_chain_keeps_application_analysis_and_has_no_related_threads():
    raw=trace_raw();raw['functions']['11'][0]['name']='DrawFrames 777'
    def analyzer(*a,**kw):return [dict(status='supported',mechanism='function_load',function='OriginalPaint')],[],None
    result,payload=run(raw,analyzer)
    assert result['frame_decision']['kind']=='long_frame'
    assert result['frame_decision']['frame_search_status']=='found'
    assert not result['frame_decision'].get('associated_chains')
    assert not result.get('related_thread_analysis')
    assert result['details'][0]['conclusion']=='OriginalPaint高负载'


def test_short_frame_chain_does_not_enter_single_frame_root_analysis():
    raw=trace_raw()
    raw['functions']['10'][0]['end_ns']=20_000_000
    def forbidden(*a,**kw):raise AssertionError('short frames use the original interval pipeline')
    result,payload=run(raw,forbidden)
    assert result['frame_decision']['kind']=='short_frames'
    assert all(d['evidence_status']=='insufficient' for d in result['details'])
    assert not result.get('related_thread_analysis')
    assert len(payload['frame']['items'])==1


def test_actual_fact_pipeline_keeps_joint_main_renderer_and_adds_related_threads():
    from test_android_joint_frame import raw_fixture
    raw=raw_fixture();markers=trace_raw();raw.update(markers)
    raw['states']={tid:[[0,500_000_000,'running',1,2,int(tid)%4]] for tid in raw['thread_names']}
    raw['wakes']={};raw['last_ns']=500_000_000
    raw['functions']['10'].append(dict(id=900,parent_id=raw['functions']['10'][0]['id'],
        name='MainBusiness',start_ns=12_000_000,end_ns=70_000_000))
    raw['functions']['11'].append(dict(id=901,parent_id=raw['functions']['11'][0]['id'],
        name='RenderBusiness',start_ns=42_000_000,end_ns=85_000_000))
    trace=WindowTrace(Path('synthetic'),{},raw,{},TraceBounds(0,500_000_000))
    result,=_analyze_one_trace('synthetic',[dict(row=2,start_ms=60,end_ms=75,local_trace='synthetic',
        application_name='com.test.app')],'fence-gap',{'_scheduler_platform':'guest'},'numpy','aosp',
        trace_loader=lambda *a:trace)
    assert result['frame_decision']['kind']=='long_frame'
    assert len(result['details'])==1
    primary=result['details'][0]['result']
    assert 'android_frame_scope' in primary
    assert {f['thread_id'] for f in primary['functions']}=={10,11,32}
    assert primary['frame_composition_scopes']==[dict(thread_id=32,start_ns=210_000_000,end_ns=230_000_000,
        role='composition',association='exact_application_reverse_chain')]
    assert not result.get('related_thread_analysis')
    payload=build_fence_window_payload(dict(windows=[result],trace_count=1))
    assert len(payload['frame']['items'])==1
    assert set(payload['frame']['items'][0]['trace_evidence']['target'].get('thread_order',
        [t['thread_key'] for t in payload['frame']['items'][0]['trace_evidence']['target']['tracks']]))=={'10','11','32'}
