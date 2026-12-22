"""Desktop witnesses through the production native startup entry."""
import re
from copy import deepcopy
import pytest
from test_native_parallel_1_sources_scopes import _execute, _source, STARTUP_TRACE, HARMONY_STARTUP_TRACE
from perfsage.startup_native_report import project


def test_saved_response_witness_is_displayed_without_invented_relations():
    from perfsage.startup_native_report import _response_preview
    view=dict(start_ns=100,end_ns=200,tracks=[],relations=[],evidence_events=[])
    endpoint=dict(thread_id=10,start_ns=120,end_ns=150,name='eglSwapBuffers',source_call=3)
    before=deepcopy(view)
    projected=_response_preview(view,endpoint)
    assert projected['tracks'][0]['thread_id']==10
    assert projected['tracks'][0]['events'][0]['name']=='eglSwapBuffers'
    assert projected['selection_events'] and not projected['relations']
    assert view==before


def trace(tmp_path, base, extra):
    lines=base.read_text(encoding='utf-8').splitlines()+extra
    lines.sort(key=lambda line:float(re.search(r'(\d+\.\d+):',line)[1]))
    path=tmp_path/'response.ftrace'
    path.write_text('\n'.join(lines)+'\n',encoding='utf-8')
    return path


def span(tid,pid,name,start,end,label):
    prefix=lambda t:f'{name}-{tid} ( {pid}) [000] .... {t:.9f}: print: '
    return [prefix(start)+f'B|{pid}|{label}',prefix(end)+'E']


@pytest.mark.parametrize('packages,extra_application,expected',[
    (['org.com.example.app'],None,{'com.example.app':'matched'}),
    (['org.com.example.app','net.com.example.app'],None,{'com.example.app':'ambiguous'}),
    (['org.com.example.app','com.example.app'],None,{'com.example.app':'matched'}),
    (['org.com.example.app'],'com.example.app',None),
    (['org.com.example.app'],'org.com.example.app',
        {'com.example.app':'unmatched','org.com.example.app':'matched'}),
    (['org.example.app'],None,{'com.example.app':'unmatched'}),
])
def test_guest_desktop_package_comm_matching(tmp_path,packages,extra_application,expected):
    extra=[]
    for i,package in enumerate(packages):
        start=1.95+i*0.01
        extra+=span(10,10,'com.ohos.sceneboard',start,start+0.003,'H:DispatchTouchEvent type=1')
        prefix=lambda stamp:f'com.ohos.sceneboard-10 ( 10) [000] .... {stamp:.9f}: print: '
        label='H:startSceneFromIcon bundleName:'+package
        extra.extend([prefix(start+0.001)+f'S|10|{label}|{i}',prefix(start+0.002)+f'F|10|{label}|{i}'])
    extra+=span(100,100,'com.example.app',2.050,2.051,'MSG_WINDOW_FOCUS_CHANGED')
    if extra_application is not None:
        extra+=span(200,200,extra_application,2.001,2.002,'activityStart')
        extra+=span(200,200,extra_application,2.011,2.012,'activityResume')
        extra+=span(200,200,extra_application,2.051,2.052,'MSG_WINDOW_FOCUS_CHANGED')
    path=trace(tmp_path,STARTUP_TRACE,extra)
    result=_execute(tmp_path,[_source('response',path,platform='guest')],kind='startup')['analysis']
    observed=[(r['observation']['application_name'],r['observation']['desktop_association']['status'])
              for r in result['startup_calculations']['startups']]
    expected_rows=sorted(expected.items()) if expected is not None else [('com.example.app','ambiguous')]*2
    assert sorted(observed)==expected_rows
    for row in result['startup_calculations']['startups']:
        assert row['observation']['desktop_association']['desktop_clicks_observed']==len(packages)
    if packages==['org.com.example.app','com.example.app']:
        assert result['startup_calculations']['startups'][0]['observation']['start_ns']==1_960_000_000


@pytest.mark.parametrize('ambiguous,dispatcher_only',[(False,False),(True,False),(False,True)])
def test_android_desktop_owner_is_not_the_input_dispatcher(tmp_path,ambiguous,dispatcher_only):
    extra=['home-10 ( 10) [000] .... 1.975000000: print: C|10|QueuedBuffer - com.launcher/home|1']
    extra+=span(11 if not dispatcher_only else 2,10 if not dispatcher_only else 2,
        'RenderThread',1.98,1.995,'eglSwapBuffers')
    if ambiguous:extra+=['other-20 ( 20) [000] .... 1.976000000: print: C|20|QueuedBuffer - com.launcher/home|1']
    path=trace(tmp_path,STARTUP_TRACE,extra)
    result=_execute(tmp_path,[_source('response',path)],kind='startup')['analysis']['startup_calculations']
    row=result['startups'][0];observation=row['observation']
    if ambiguous or dispatcher_only:
        assert observation.get('response_ns') is None
        assert 'response' not in row['report_measurements']
    else:
        assert observation['desktop_click_process_id']==2
        assert observation['desktop_application_process_id']==10
        assert observation['response_ns']==1_995_000_000
        assert row['report_measurements']['response']==25_000_000
        assert observation['response_endpoint']['presentation_claim'] is False
        saved=deepcopy(result)
        converted=project(dict(result,native_startup_schema=result['schema'],findings=result.get('findings',[])))
        assert converted['startups'][0]['response_us']==1_995_000
        assert result==saved


@pytest.mark.parametrize('selected',[True,False])
@pytest.mark.parametrize('platform',['openharmony','guest'])
def test_harmony_response_requires_first_desktop_transaction_consumption_cycle(tmp_path,selected,platform):
    _harmony_response_case(tmp_path,selected,platform)


def test_guest_response_ignores_earlier_vsync_on_another_desktop_thread(tmp_path):
    _harmony_response_case(tmp_path,True,'guest',click_start=2.980,
        extra=span(11,1,'DesktopWorker',2.987,2.993,'H:ReceiveVsync name:worker vsyncId:9'))


@pytest.mark.parametrize('platform',['guest','openharmony'])
@pytest.mark.parametrize('consumed',[True,False])
def test_up_transaction_precedes_vsync_and_cannot_be_replaced(tmp_path,platform,consumed):
    extra=span(1,1,'com.ohos.sceneboard',3.0001,3.0002,'H:MarshRSTransactionData transactionFlag:[1,8]')
    extra+=span(1,1,'com.ohos.sceneboard',3.0021,3.0022,'H:MarshRSTransactionData transactionFlag:[1,9]')
    extra+=span(300,300,'RSMain',3.0003,3.0039,'H:ReceiveVsync name:rs vsyncId:8')
    extra+=span(300,300,'RSMain',3.0004,3.0005,
                'H:RSMainThread::ProcessCommandUni '+('[1,8]' if consumed else 'cache [1,8]'))
    extra+=span(301,300,'RSUniRender',3.0006,3.0011,'H:Render vsyncId:8')
    extra+=span(302,300,'HardwareThread',3.0012,3.0019,'H:CommitLayers vsyncId:8')
    extra+=span(302,300,'HardwareThread',3.0013,3.0014,'H:PresentFence_0 7')
    extra+=span(303,300,'FenceTracker',3.002,3.0035,'H:Waiting for PresentFence_0 7')
    row=_harmony_response_case(tmp_path,True,platform,extra=extra,direct=True)['startups'][0]
    if consumed:
        assert row['observation']['response_ns']==3_003_500_000
        assert row['report_measurements']['response']==3_500_000
        assert '[1,8]' in row['response_endpoint']['desktop_transaction']['name']
        assert 'desktop_receive' not in row['response_endpoint']
    else:
        assert row['observation'].get('response_ns') is None


def _harmony_response_case(tmp_path,selected,platform,base_override=None,*,click_start=3.0,extra=(),direct=False):
    extra=list(extra)
    extra+=span(1,1,'com.ohos.sceneboard',3.004,3.012,'H:ReceiveVsync name:WM now:1 vsyncId:10')
    extra+=span(1,1,'com.ohos.sceneboard',3.006,3.007,'H:MarshRSTransactionData transactionFlag:[1,10] timestamp:1')
    extra+=span(300,300,'RSMain',3.013,3.04,'H:ReceiveVsync name:rs now:2 vsyncId:20')
    extra+=span(300,300,'RSMain',3.014,3.016,'H:RSMainThread::ProcessCommandUni '+('[1,10]' if selected else 'cache [1,10]'))
    extra+=span(301,300,'RSUniRender',3.017,3.023,'H:Render vsyncId:20')
    extra+=span(302,300,'HardwareThread',3.024,3.028,'H:CommitLayers vsyncId:20')
    extra+=span(302,300,'HardwareThread',3.025,3.026,'H:PresentFence_0 9')
    extra+=span(303,300,'FenceTracker',3.03,3.035,'H:Waiting for PresentFence_0 9')
    base=base_override or HARMONY_STARTUP_TRACE
    if platform=='guest':
        base=tmp_path/'guest-base.ftrace'
        aosp=re.sub(r'(\d+\.\d+):',lambda m:'%.9f:'%(float(m[1])+1.03),STARTUP_TRACE.read_text(encoding='utf-8'))
        desktop='\n'.join(HARMONY_STARTUP_TRACE.read_text(encoding='utf-8').splitlines()[:4]).replace(
            'bundleName:com.example.harmony','bundleName:com.example.app')
        desktop=re.sub(r'(\d+\.\d+):',lambda m:f'{float(m[1])+click_start-3.0:.9f}:',desktop)
        base.write_text(aosp+desktop+'\n',encoding='utf-8')
    path=trace(tmp_path,base,extra)
    result=_execute(tmp_path,[_source('response',path,platform=platform)],kind='startup')['analysis']['startup_calculations']
    row=result['startups'][0]
    assert row['observation']['desktop_association']['status']=='matched'
    assert row['observation']['desktop_association']['evidence_ref']['process_id']==1
    if direct:return result
    if selected:
        assert row['observation']['response_ns']==3_035_000_000
        assert row['report_measurements']['response']==3_035_000_000-round(click_start*1e9)
        assert row['response_endpoint']['desktop_receive']['thread_id']==1
        assert row['response_endpoint']['rs_command']['thread_id']==300
    else:assert row['observation'].get('response_ns') is None
    return result


def test_shared_lifecycle_transaction_keeps_one_launch_and_response(tmp_path):
    extra=span(200,200,'com.example.harmony',3.09,3.16,
        'H:UIAbilityThread::HandleAbilityTransaction##com.example.harmony.MainAbility')
    extra+=span(200,200,'com.example.harmony',3.12,3.13,'H:JsUIAbility::OnForeground')
    base=trace(tmp_path,HARMONY_STARTUP_TRACE,extra)
    result=_harmony_response_case(tmp_path,True,'openharmony',base)
    assert len(result['startups'])==1
    assert result['startups'][0]['report_measurements']['response']==35000000
