"""Resource background must not start another native query or change symptom attribution."""
from contextlib import nullcontext
from types import SimpleNamespace

import pytest

from perfsage import native_unit
from perfsage.vnext.operation_summary_tools import evidence_tools
from perfsage.vnext.operation_resources import _measure_windows
from test_native_parallel_1_sources_scopes import _config
from test_native_small_lock_wait import wait_trace


@pytest.mark.parametrize('platform,fmt,start',[('aosp','text_ftrace',10**9),('harmony','openharmony_sys',2*10**9)])
def test_native_grid_boundaries_and_identity(tmp_path,platform,fmt,start):
    path=wait_trace(tmp_path,fmt,8)
    if platform=='aosp':
        data=path.read_text(encoding='utf8')
        i=data.index('com.example.app-100 (100) [000] .... 1.000000000:')
        path.write_text(data[:i]+
            'com.example.app-100 (100) [000] .... 1.000000000: cpu_frequency: state=1600000 cpu_id=0\n'+
            'com.example.app-100 (100) [000] .... 1.000000000: cpu_frequency: state=1200000 cpu_id=1\n'+
            data[i:],encoding='utf8')
    src=dict(source_id='s',path=str(path),format=fmt,platform=platform)
    inputs=SimpleNamespace(configuration=dict(_config(),frame_platform=platform),
                           borrow=lambda ids,check:nullcontext({'s':src}))
    query=dict(id='full',start_ns=start,end_ns=start+105_000_000,trend_thread_id=100,frames=[],evidence_only=1)
    frame=dict(observation_id='main',thread_id=100,start_ns=start,end_ns=start+100_000_000,scheduler_only=1)
    win=[query,dict(query,id='wrong',trend_thread_id=200),dict(query,id='past',end_ns=start+130_000_000),
         dict(id='control',start_ns=start,end_ns=frame['end_ns'],evidence_only=1,frames=[frame])]
    measured,_=_measure_windows(inputs,'com.example.app',{'s':win},lambda:None)
    rows=measured['s']
    assert rows['wrong']['trend']['status']=='unverified_main_thread'
    assert rows['past']['trend']['status']=='incomplete_trace'
    grid=rows['full']['trend']
    assert grid['status']=='observed' and grid['step_ns']==100_000_000
    first,last=grid['bins']
    # The SYS fixture writes both initial switches to a single CPU page.
    # The first two ms are only present on CPU 0 in the two-CPU text trace.
    assert first[1]==rows['control']['frames'][0]['scheduler']['running_ns']
    assert first[1]==(17_000_000 if platform=='aosp' else 15_000_000)
    assert last[1]==5_000_000
    assert all(c['capacity'] is None for c in grid['cores'])
    if platform=='aosp':
        cpu=next(c for c in grid['cores'] if c['cpu']==0)
        assert cpu['bins'][1][4:]==[1600000*5000000,5000000,0,0]


@pytest.mark.parametrize('platform,shared,expected',[
    ('guest',True,'host_guest_identity_unverified'),('aosp',False,'shared_store_unavailable'),
    ('aosp',True,'available')])
def test_shared_issue_scan_and_local_drilldown(tmp_path,platform,shared,expected):
    path=wait_trace(tmp_path,'text_ftrace',8)
    calls=[]
    def execute(request,**kwargs):
        calls.append([w['id'] for w in request['operation_resource_windows']])
        return native_unit.execute(request,**kwargs)
    src={s:dict(source_id=s,side=s,path=str(path),format='text_ftrace',platform=platform)
         for s in ('target','baseline')}
    inputs=SimpleNamespace(configuration=dict(_config(),frame_platform=platform),shared_store=shared,
                           borrow=lambda ids,check:nullcontext(src),execute=execute)
    saved={s:dict(side=s,source_id=s,execution='1',thread_id=100,vsync=42,platform=platform,
        metric_kind='jank',start_ns=1_000_000_000,end_ns=1_105_000_000,measurements=[]) for s in src}
    facts={}
    tools,_=evidence_tools(dict(app_name='com.example.app'),{},[],facts,lambda:None,inputs,
                           saved_frames=saved,discovery=True)
    read={t.__name__:t for t in tools}
    assert read['compare_resource_series']('1',platform)['status']=='not_scanned'
    response=read['scan_operation_issues']([])
    overview,=response['resource_overview']
    assert overview['status']==expected
    assert len(calls)==2
    if expected!='available':
        assert all(len(batch)==1 for batch in calls)
        return
    assert all(len(batch)==2 for batch in calls)
    f=overview['evidence']
    assert f['allowed_claims']==['measurement'] and f['range']=='saved_anchors_only'
    assert f['target']['bins']==2 and f['baseline']['duration_ms']==105
    assert 'cores' not in f['target']
    assert f['target']['busy_pct_series']['bins_per_group']==1
    assert f['target']['busy_pct_series']['overlapping_jank_counts']==[1]
    assert 'native_us' not in str(facts)
    detail=read['inspect_resource_window']('1',platform,'target',1)['evidence']
    assert detail['duration_ms']==5 and detail['overlapping_jank']==[42]
    assert detail['cores'][0]['cap_MHz'] is None
    assert read['inspect_resource_window']('1',platform,'target',2)['status']=='invalid_window'
    peaks=read['compare_resource_series']('1',platform,'app_cpu')['evidence']['target']['peaks']
    assert len(peaks)==1 and peaks[0]['index']==0
    assert len(calls)==2
    assert 'resource_overview' not in read['scan_operation_issues'](['draw'])
    assert len(calls)==4 and all(len(batch)==1 for batch in calls[2:])


def test_request_across_boundary_counted_once(tmp_path):
    trace=tmp_path/'requests.ftrace'
    trace.write_text(''.join(f'app-12 (12) [000] .... {time}: {event}\n' for time,event in [
        ('0.999','sched_switch: prev_comm=idle prev_pid=0 prev_prio=40 prev_state=R ==> next_comm=app next_pid=12 next_prio=40'),
        ('1.090','block_rq_issue: dev=8:0 sector=100 nr_sector=8 rwbs=R'),
        ('1.100','block_rq_complete: dev=8:0 sector=100 nr_sector=8 error=0'),
        ('1.150','sched_switch: prev_comm=app prev_pid=12 prev_prio=40 prev_state=S ==> next_comm=idle next_pid=0 next_prio=40')
    ]),encoding='utf8')
    source=dict(source_id='s',path=str(trace),format='text_ftrace',platform='aosp')
    inputs=SimpleNamespace(configuration=_config(),borrow=lambda ids,check:nullcontext({'s':source}))
    query=dict(id='io',start_ns=10**9,end_ns=1_120_000_000,trend_thread_id=12,frames=[],evidence_only=1)
    observed,_=_measure_windows(inputs,'app',{'s':[query]},lambda:None)
    first,second=observed['s']['io']['trend']['bins']
    assert first[9:14]==[0,0,0,0,10_000_000]
    assert second[9:14]==[1,4096,0,0,0]


def test_only_one_admitted_stage_and_no_extra_sources():
    from perfsage.vnext.operation_resource_trend import ResourceTrends

    sides=('target','baseline')
    stages={('1',i):{s:(s,a,b) for s in sides} for i,a,b in [(1,0,100),(2,200,500)]}
    group=[(s,dict(side=s,source_id=s,thread_id=3,start_ns=0,end_ns=600)) for s in sides]
    trends=ResourceTrends(stages,None)
    windows={s:[] for s in sides}
    inputs=SimpleNamespace(shared_store=True)
    trends.attach('1','aosp',group,windows,inputs,dict(status='comparable'))
    assert trends.records['1','aosp']['stage_index']==2
    for q, in windows.values():
        assert (q['start_ns'],q['end_ns'])==(200,500)
    for execution,flow,reason in [('2',dict(coverage_gaps=['gap']),'unverified_coverage'),
                                  ('3',{},'outside_window_budget')]:
        trends.attach(execution,'aosp',[(s,dict(f,end_ns=31*10**9)) for s,f in group],windows,inputs,flow)
        assert trends.records[execution,'aosp']['status']==reason
        assert all(len(q)==1 for q in windows.values())
