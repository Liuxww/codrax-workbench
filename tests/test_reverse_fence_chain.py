import pytest
from perfsage.analysis.fence_chain import resolve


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




def test_guest_comp_does_not_depend_on_rs_render_vsync():
    raw=fixture();raw['functions']['31'][0]['name']='H:Render vsyncId:100'
    assert resolve(raw,220,231,'guest')['chains']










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
