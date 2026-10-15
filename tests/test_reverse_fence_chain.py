import pytest
from perfsage.analysis.fence_chain import resolve
from perfsage.vnext.window_fence_chain import rank,findings


def fixture(platform='guest'):
    raw=dict(thread_names={'10':'com.test.app','11':'RenderThread','20':'surfaceflinger',
        '30':'render_service','31':'RSUniRenderThre','32':'CompThread_0','33':'PresentFence_0'},
        thread_process_ids={'10':10,'11':10,'20':20,'30':30,'31':30,'32':30,'33':30},functions={})
    def add(tid,name,a,b,parent=None):
        rows=raw['functions'].setdefault(str(tid),[])
        identity=sum(map(len,raw['functions'].values()))
        rows.append(dict(id=identity,parent_id=parent,name=name,start_ns=a,end_ns=b))
        return identity
    if platform=='guest':
        add(10,'Choreographer#doFrame 45',10,80)
        draw=add(11,'DrawFrames 45',40,90)
        add(11,'eglSwapBuffersWithDamageKHR',70,90,draw)
        add(20,'postComposition',100,110)
    else:
        app=add(10,'H:ReceiveVsync name:WM_1 vsyncId:45',10,90)
        add(10,'H:MarshRSTransactionData cmdCount:4, transactionFlag:[10,6]',60,70,app)
    main=add(30,'H:ReceiveVsync name:rs vsyncId:99',120,150)
    if platform=='harmony':add(30,'H:RSMainThread::ProcessCommandUni [10,6]',130,140,main)
    add(31,'H:Render vsyncId:99',160,200)
    comp=add(32,'H:CommitLayers rate:60,vsyncId:99,size:1',210,230)
    add(32,'H:PresentFence_0 50',215,220,comp)
    add(33,'H:Waiting for PresentFence_0 50',225,250)
    prior=add(32,'H:CommitLayers vsyncId:98',0,1)
    add(32,'H:PresentFence_0 49',0,1,prior)
    add(33,'H:Waiting for PresentFence_0 49',0,5)
    return raw


@pytest.mark.parametrize('platform',['guest','harmony'])
def test_reverse_chain_membership_and_exact_frame_identity(platform):
    raw=fixture(platform)
    result=resolve(raw,220,231,platform)
    assert not result['diagnostics']
    chain=result['chains'][0]
    assert str(chain['application']['frame_id'])=='45'
    assert chain['start_ns']==10 and chain['end_ns']==250
    assert [s['role'] for s in chain['stages']]==(['application','aosp_composition','rs_composition'] if platform=='guest'
        else ['application','rs_main','rs_render','rs_composition'])
    assert all(a['end_ns']<=b['start_ns'] for a,b in zip(chain['stages'],chain['stages'][1:]))
    assert sum(s['end_ns']-s['start_ns'] for s in chain['stages'])==240
    assert resolve(raw,231,250,platform)['chains']==[]  # completion lies before window
    assert resolve(raw,10,100,platform)['chains']==[]  # application alone is not coverage
    assert not resolve(raw,210,211,platform)['chains']  # start overlap alone is not inventory


def test_wrong_draw_number_does_not_match_by_nearest_time():
    raw=fixture();raw['functions']['11'][0]['name']='DrawFrames 46'
    result=resolve(raw,220,231,'guest')
    assert not result['chains']
    assert result['diagnostics'][0]['status']=='application_chain_unresolved'


def test_harmony_does_not_fall_back_to_android():
    result=resolve(fixture(),220,231,'harmony')
    assert not result['chains']


def test_harmony_command_uses_all_flags_not_just_the_first():
    raw=fixture('harmony');raw['functions']['30'][1]['name']='H:RSMainThread::ProcessCommandUni [88,9] [10,6]'
    assert resolve(raw,220,231,'harmony')['chains'][0]['application']['frame_id']=='45'


def test_kernel_batch_roots_and_report_keep_application_id(monkeypatch):
    from perfsage.vnext import window_analysis
    from perfsage.vnext.window_pipeline import WindowRequest,WindowTrace,TraceBounds
    from perfsage.vnext.window_fence_chain import select
    from perfsage.vnext.window_report import _window_finding
    from perfsage.analysis import pipeline
    raw=fixture();raw['_analysis_platform']='guest'
    request=WindowRequest(dict(row=1),'fence-gap','numpy','aosp',220,231,60,{})
    trace=WindowTrace('unused',{},raw,{},TraceBounds(0,1000))
    selection=select(request,trace,dict(refresh_period_ns=16,threshold_ns=32),100,[],lambda *a,**kw:{})
    batches=[]
    def analyze(inputs):
        batches.append(len(inputs))
        return [dict(hypotheses=[dict(status='insufficient',mechanism='unknown')]) for item in inputs]
    monkeypatch.setattr(pipeline,'observation_hypotheses_many',analyze)
    analyzed=window_analysis._analyze_window_candidates(request,selection,
        lambda raw,queries,backend:[{} for query in queries],window_analysis.analyze_observation,trace,lambda *args:None)
    assert batches==[3] and len(analyzed.details)==3


def test_guest_comp_does_not_depend_on_rs_render_vsync():
    raw=fixture();raw['functions']['31'][0]['name']='H:Render vsyncId:100'
    assert resolve(raw,220,231,'guest')['chains']


def test_guest_direct_chain_queries_no_rs_threads_when_rs_is_absent():
    from perfsage.vnext.window_fence_chain import select
    from perfsage.vnext.window_pipeline import WindowRequest,WindowTrace,TraceBounds
    raw=fixture();raw['_analysis_platform']='guest'
    raw['functions'].pop('30');raw['functions'].pop('31')
    result=resolve(raw,220,231,'guest')
    assert result['chains'][0]['association']=='comp_aosp_presentation_order_exact_frame_id'
    assert not result['diagnostics']
    request=WindowRequest({},'fence-gap','numpy','aosp',220,231,60,{})
    selection=select(request,WindowTrace('unused',{},raw,{},TraceBounds(0,1000)),
        dict(refresh_period_ns=16,threshold_ns=32),100,[],lambda *a,**kw:{})
    assert {q['thread_id'] for q in selection.queries}=={10,20,32}
    assert all(s['role'] not in ('rs_main','rs_render') for s in result['chains'][0]['stages'])


def test_full_chain_ranking_includes_rs_and_caps_stage_budget():
    details=[]
    for role,a,b,impact in [('application',0,20_000_000,20),('rs_render',20_000_000,70_000_000,100)]:
        details.append(dict(frame=dict(role=role,start_ns=a,end_ns=b,chain_start_ns=0,chain_end_ns=70_000_000,chain_index=0),
            evidence_status='supported',impact_ms=impact,conclusion=role))
    result=rank(details)
    assert result[0]['conclusion']=='rs_render' and result[0]['impact_ms']==50
    assert findings(result)[0]==dict(conclusion='rs_render',affected_frames=1,impact_ms=50)


def test_window_queries_all_stages_without_joint_renderer_double_count():
    from perfsage.vnext.window_fence_chain import select
    from perfsage.vnext.window_pipeline import WindowRequest,WindowTrace,TraceBounds
    raw=fixture();raw['_analysis_platform']='guest'
    request=WindowRequest({},'fence-gap','numpy','aosp',220,231,60,{})
    trace=WindowTrace('unused',{},raw,{},TraceBounds(0,1000))
    selection=select(request,trace,dict(refresh_period_ns=16,threshold_ns=32),100,[],lambda *a,**kw:{})
    assert selection.frame_ids==['45']
    assert len(selection.queries)==3
    assert selection.queries[0]['frame_vsync_id']==45 and not selection.queries[0]['_single_thread_scope']
    assert all(query['_single_thread_scope'] for query in selection.queries[1:])
    assert selection.bounds==[(10,100),(100,210),(210,250)]


def test_legacy_fallback_does_not_replace_reverse_chain_conclusion(tmp_path):
    from perfsage.vnext.window_fallback import apply_fallbacks
    row=dict(status='analyzed',conclusion='RS渲染高负载',frame_decision=dict(kind='fence_frame',reverse_chains=[{}]),
        findings=[dict(conclusion='RS渲染高负载')],window=dict(row=1))
    apply_fallbacks([row],{},tmp_path)
    assert row['conclusion']=='RS渲染高负载'


def test_reused_presentation_is_not_assigned_to_every_rs_frame():
    raw=fixture()
    raw['functions']['30'].append(dict(id=100,name='H:ReceiveVsync name:rs vsyncId:100',start_ns=260,end_ns=280))
    raw['functions']['31'].append(dict(id=101,name='H:Render vsyncId:100',start_ns=290,end_ns=300))
    raw['functions']['32'].append(dict(id=102,name='H:CommitLayers vsyncId:100',start_ns=310,end_ns=320))
    result=resolve(raw,210,321,'guest')
    assert len(result['chains'])==1
    assert result['diagnostics'][0]['status']=='application_presentation_reused'
    # A narrow window must also detect the earlier consumption outside it.
    narrow=resolve(raw,310,321,'guest')
    assert not narrow['chains']
    assert narrow['diagnostics'][0]['status']=='application_presentation_reused'


@pytest.mark.parametrize('state,active,blocking,expected',[
    ('running',2_000_000,False,1_000_000),
    ('runnable',2_000_000,False,1_000_000),
    ('io',2_000_000,False,1_000_000),
    ('running',0,True,1_000_000),
    ('running',0,False,10_000_000),
])
def test_busy_work_before_doframe_is_admitted_but_pure_sleep_is_not(state,active,blocking,expected):
    from perfsage.vnext.window_fence_chain import select
    from perfsage.vnext.window_pipeline import WindowRequest,WindowTrace,TraceBounds
    raw=fixture()
    for spans in raw['functions'].values():
        for row in spans:
            row['start_ns']*=1_000_000;row['end_ns']*=1_000_000
    raw['functions']['10'].insert(0,dict(id=200,name='Choreographer#doFrame 44',start_ns=0,end_ns=1_000_000))
    raw['_analysis_platform']='guest'
    request=WindowRequest({},'fence-gap','numpy','aosp',220_000_000,231_000_000,60,{})
    trace=WindowTrace('unused',{},raw,{},TraceBounds(0,1_000_000_000))
    def query(raw,queries,backend):
        functions=[dict(name='binder transaction',start_ns=2_000_000,end_ns=5_000_000)] if blocking else []
        return [dict(states_ns={state:active,'sleep':9_000_000-active},functions=functions) for q in queries]
    selection=select(request,trace,dict(refresh_period_ns=16_666_667,threshold_ns=33_333_334),100,[],lambda *a,**kw:{},query)
    assert selection.bounds[0][0]==expected
    assert selection.frame_ids==['45']
    # The enlarged scope must reach the shared root engine, not only the UI.
    assert selection.queries[0]['frame_start_ns']==expected
    assert selection.queries[0]['frame_end_ns']==100_000_000
    assert selection.queries[0]['frame_vsync_id']==45
    assert not selection.queries[0]['_single_thread_scope']
    assert selection.frame_decision['reverse_chains'][0]['start_ns']==expected


def test_optional_rate_does_not_drop_predecessor_fence_or_reuse_inventory():
    raw=fixture()
    for rows in raw['functions'].values():
        for row in rows:row['name']=row['name'].replace('rate:60,','')
    linked=resolve(raw,220,231,'guest')
    assert linked['chains'][0]['fence_gap']['start_ns']==5
    assert linked['chains'][0]['fence_gap']['end_ns']==250
    assert linked['composition_inventory'][0]['composition']['name'].startswith('H:CommitLayers vsyncId:')


@pytest.mark.parametrize('name',['H:NotCommitLayers vsyncId:98','H:CommitLayers duration:98',
    'H:CommitLayers rate:60','H:CommitLayersExtra vsyncId:98'])
def test_unrelated_or_unidentified_marker_is_not_a_predecessor(name):
    raw=fixture();raw['functions']['32'][-2]['name']=name
    linked=resolve(raw,220,231,'guest')
    assert linked['chains'][0]['fence_gap']['start_ns']==-1
