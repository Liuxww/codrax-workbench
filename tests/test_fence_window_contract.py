from copy import deepcopy
from pathlib import Path
import pytest

from perfsage.analysis.fence_chain import resolve,select_window,explanation_coverage
from perfsage.vnext.window_fence_chain import select,rank
from perfsage.vnext.window_pipeline import WindowRequest,WindowTrace,TraceBounds
from test_reverse_fence_chain import fixture


def population(platform='guest',short=False):
    raw=fixture(platform)
    # Build this population's own predecessor, omitting the helper's lead-in.
    for tid in ('32','33'):raw['functions'][tid]=[row for row in raw['functions'][tid] if row['end_ns']>5]
    if short:
        bounds={10:[(10,20),(15,18)],11:[(15,25),(20,25)],20:[(30,35)],
                30:[(40,50),(45,48)],31:[(60,70)],32:[(80,90),(85,86)],33:[(88,100)]}
        for tid,rows in raw['functions'].items():
            for row,(a,b) in zip(rows,bounds[int(tid)]):row.update(start_ns=a,end_ns=b)
    for rows in raw['functions'].values():
        for row in rows:row['start_ns']*=1_000_000;row['end_ns']*=1_000_000
    second=deepcopy(raw['functions'])
    for tid,rows in second.items():
        for row in rows:
            row['id']+=100
            if row.get('parent_id') is not None:row['parent_id']+=100
            row['start_ns']+=100_000_000;row['end_ns']+=100_000_000
            row['name']=row['name'].replace('45','46').replace('99','100').replace('50','51').replace('[10,6]','[10,7]')
        raw['functions'][tid].extend(rows)
    raw['_analysis_platform']=platform
    return raw


@pytest.mark.parametrize('platform',['guest','harmony'])
def test_cpp_inventory_uses_completion_and_retains_outside_predecessor(platform):
    raw=population(platform)
    result=resolve(raw,330_000_000,331_000_000,platform)
    assert len(result['composition_inventory'])==1
    assert result['chains'][0]['fence_gap']['start_ns']==250_000_000
    assert result['chains'][0]['fence_gap']['end_ns']==350_000_000
    assert not resolve(raw,320_000_000,330_000_000,platform)['composition_inventory']
    assert not resolve(raw,331_000_000,360_000_000,platform)['composition_inventory']


@pytest.mark.parametrize('short,mode',[(False,'typical_long_frame'),(True,'multi_frame')])
def test_cpp_selects_long_or_multi_path_from_real_frame_work(short,mode):
    raw=population(short=short)
    result=resolve(raw,0,500_000_000,'guest')
    plan=select_window(result,33_333_334)
    assert plan['selection_mode']==mode
    assert plan['anomalous_gap_count']==1
    assert plan['gap_duration_ns']==100_000_000
    assert len(plan['selected_chains'])==1
    request=WindowRequest(dict(row=2),'fence-gap','numpy','aosp',0,500_000_000,60,{})
    selection=select(request,WindowTrace(Path('synthetic'),{},raw,{},TraceBounds(0,500_000_000)),
        dict(refresh_period_ns=16_666_667,threshold_ns=33_333_334),50_000_000,[],lambda *a,**kw:{})
    assert selection.frame_decision['selection_mode']==mode
    assert selection.frame_decision['kind']==('short_frames' if short else 'fence_frame')
    assert len(selection.frame_decision['composition_inventory'])==2


def test_missing_link_does_not_erase_anomalous_gap():
    raw=population();raw['functions']['31'][-1]['name']='H:Render vsyncId:777'
    result=resolve(raw,330_000_000,331_000_000,'guest')
    assert not result['chains'] and result['diagnostics']
    plan=select_window(result,33_333_334)
    assert plan['gap_duration_ns']==100_000_000 and plan['selection_mode']=='multi_frame'
    assert plan['selected_chains']==[]


def test_exact_threshold_and_missing_predecessor_are_not_proven_gaps():
    threshold=33_333_334
    def plan(start,end,frame_start,frame_end):
        return select_window(dict(chains=[dict(hops=[dict(start_ns=frame_start,end_ns=frame_end)])],
            composition_inventory=[dict(chain_index=0,fence_gap=dict(start_ns=start,end_ns=end))]),threshold)
    assert plan(0,threshold,0,threshold)['selection_mode']=='unverified'
    assert plan(-1,100_000_000,0,100_000_000)['gap_duration_ns']==0
    assert plan(-1,100_000_000,0,100_000_000)['selected_chains']==[]
    # A long application slice outside the delayed presentation gap is context,
    # not proof that this is the typical long frame for that gap.
    assert plan(100_000_000,200_000_000,0,90_000_000)['selection_mode']=='multi_frame'


def test_missing_fence_sequence_keeps_window_unverified():
    raw=population()
    for tid in ('32','33'):
        raw['functions'][tid][-1]['name']=raw['functions'][tid][-1]['name'].replace(' 51',' 57')
    result=resolve(raw,330_000_000,331_000_000,'guest')
    plan=select_window(result,33_333_334)
    assert len(result['composition_inventory'])==1
    assert result['chains'][0]['fence_gap']['start_ns']==-1
    assert plan['selection_mode']=='unverified' and plan['selected_chains']==[]


def test_coverage_excludes_unknown_duplicate_and_outside_gap_work():
    gap=dict(start_ns=100,end_ns=200)
    def detail(a,b,impact,status='supported'):
        return dict(frame=dict(start_ns=a,end_ns=b,fence_gap=gap),impact_ms=impact/1e6,evidence_status=status)
    details=[detail(0,100,100),detail(100,150,30),detail(100,150,50),detail(150,200,50,'insufficient')]
    assert explanation_coverage(details,100)==dict(basis='anomalous_fence_gap_union',
        total_ns=100,explained_ns=30,unexplained_ns=70,ratio=.3,status='measured')
    assert explanation_coverage(details,0)['ratio'] is None


def test_partial_scope_does_not_assign_outside_running_to_gap():
    detail=dict(frame=dict(start_ns=0,end_ns=100,fence_gap=dict(start_ns=50,end_ns=100)),
                evidence_status='supported',impact_ms=40/1e6)
    assert explanation_coverage([detail],50)['explained_ns']==0
    detail['impact_ms']=70/1e6
    assert explanation_coverage([detail],50)['explained_ns']==20
    detail['result']=dict(functions=[dict(thread_id=10),dict(thread_id=11)])
    assert explanation_coverage([detail],50)['explained_ns']==0


def test_one_window_remains_one_report_entry_with_nested_frames():
    from perfsage.vnext.window_report import _report_windows,_window_finding
    raw=population(short=True);result=resolve(raw,0,500_000_000,'guest')
    decision=dict(reverse_chains=result['chains'],kind='short_frames',representative=result['chains'][0]['application'],
        selection_mode='multi_frame',composition_inventory=result['composition_inventory'],
        explanation_coverage=dict(status='measured',ratio=0,total_ns=100,explained_ns=0,unexplained_ns=100))
    row=dict(window=dict(row=2,start_ms=0,end_ms=500,application_name='app'),status='analyzed',
        frame_decision=decision,details=[],frame_count=2,findings=[],renderthread_submission={})
    rows=list(_report_windows([row]));assert len(rows)==1
    finding,status=_window_finding(rows[0])
    assert finding['observation_id']=='window-2' and finding['count']==1
    assert finding['window_evidence']['frame_count']==2
    assert status=='insufficient'


def test_old_stage_support_without_gap_coverage_is_not_confirmed_window_impact():
    from perfsage.vnext.window_report import _window_finding
    chain=resolve(population(),0,500_000_000,'guest')['chains'][0]
    detail=dict(frame=chain['stages'][0],evidence_status='supported',impact_ms=10,conclusion='work高负载',
        hypothesis=dict(status='supported',mechanism='function_load',function='work'),result={})
    row=dict(window=dict(row=2,start_ms=0,end_ms=500,application_name='app'),status='analyzed',frame_count=2,
        frame_decision=dict(kind='fence_frame',reverse_chains=[chain],representative=chain['application']),details=[detail])
    _,status=_window_finding(row)
    assert status=='insufficient'


@pytest.mark.parametrize('platform,expected',[
    ('guest',['10','11','20','30','31','32','33']),('harmony',['10','30','31','32','33'])])
def test_chart_lanes_follow_pipeline_not_root_ranking(platform,expected):
    from perfsage.vnext.window_chain_projection import chart
    chain=resolve(population(platform),0,500_000_000,platform)['chains'][0]
    tracks=[dict(thread_key=tid,kind='slice',events=[]) for tid in reversed(expected)]
    detail=dict(frame=dict(start_ns=chain['start_ns'],end_ns=chain['end_ns']),result={'frame_trace_window':dict(tracks=tracks)})
    view=chart(chain,[detail])
    assert [track['thread_key'] for track in view['tracks']]==expected


@pytest.mark.parametrize('short',[False,True])
def test_actual_window_flow_and_single_report_entry(short):
    from perfsage.vnext import window_analysis as windows
    from perfsage.vnext.window_report import build_fence_window_payload
    raw=population(short=short);calls=[]
    def query(raw,queries,backend):
        calls.extend(queries);facts=[]
        for request in queries:
            a=request['start_time_us']*1000;b=request['end_time_us']*1000;tid=request['thread_id']
            function=dict(id=tid,name='businessWork',parent_id=None,thread_id=tid,
                start_ns=a,end_ns=b,complete=True,scheduler_coverage_complete=True,states_ns={'running':b-a})
            facts.append(dict(states_ns={'running':b-a},unknown_ns=0,functions=[function],
                resource_context=dict(target_running_intervals=[dict(start_ns=a,end_ns=b,thread_id=tid)]),
                frame_trace_window=dict(start_ns=a,end_ns=b,duration_ms=(b-a)/1e6,
                    tracks=[dict(thread_key=str(tid),thread_name=raw['thread_names'][str(tid)],kind='state',
                        events=[dict(id='state:%s:%s'%(tid,a),name='Running',start_ms=0,end_ms=(b-a)/1e6,
                                     duration_ms=(b-a)/1e6,depth=0)])])))
        return facts
    trace=WindowTrace(Path('synthetic'),{},raw,{},TraceBounds(0,500_000_000))
    row=dict(row=2,local_trace='synthetic',start_ms=0,end_ms=500,application_name='app')
    result,=windows._analyze_one_trace(Path('synthetic'),[row],'fence-gap',{},'numpy','guest',
        trace_loader=lambda *a:trace,facts_query=query,chart_projector=lambda obs,h:obs['result'].get('frame_trace_window'))
    assert result['frame_count']==2
    assert result['frame_decision']['selection_mode']==('multi_frame' if short else 'typical_long_frame')
    assert bool(result['multi_frame_analysis'])==short
    assert any(q['thread_id']==33 and q.get('investigation_profile')=='none' for q in calls)
    if short:
        assert any(q.get('analysis_depth')=='shallow' and not q.get('include_frame_trace') for q in calls)
    assert 0<=result['explanation_coverage']['ratio']<=1
    payload=build_fence_window_payload(dict(windows=[result],trace_count=1))
    assert len(payload['frame']['items'])==1
    assert payload['frame']['items'][0]['target']['fence_explanation_coverage']==result['explanation_coverage']
    chart=payload['frame']['items'][0]['trace_evidence']['target']
    assert chart['thread_order']==['10','11','20','30','31','32','33']
    assert chart['focus']==dict(start_ms=0,end_ms=500)
    from perfsage.reporting import ReportRenderer
    assert 'html' in ReportRenderer().render(payload).lower()


def test_unlinked_composition_remains_visible_without_claiming_an_app_root():
    from perfsage.vnext.window_chain_projection import window_chart
    from perfsage.vnext.window_report import _window_finding
    result=resolve(population(),330_000_000,331_000_000,'harmony')
    assert not result['chains'] and result['composition_inventory']
    details=[]
    for item in result['composition_inventory']:
        for frame in item['observed_hops']:
            frame=dict(frame,start_ns=0,end_ns=400_000_000,chain_index=-1)
            details.append(dict(frame=frame,result=dict(frame_trace_window=dict(
                tracks=[dict(thread_key=str(frame['thread_id']),kind='slice',events=[])]))))
    chart=window_chart([],details)
    assert chart is not None and chart['main_thread_key']==''
    assert '32' in chart['thread_order'] and '33' in chart['thread_order']
    row=dict(window=dict(row=2,start_ms=330,end_ms=331,application_name='app'),status='analyzed',frame_count=1,
        frame_decision=dict(kind='no_frame',reverse_chains=[],composition_inventory=result['composition_inventory']),details=[])
    finding,status=_window_finding(row)
    assert status=='insufficient' and finding['count']==1
