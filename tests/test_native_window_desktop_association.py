"""Window-owned guest work must retain native desktop association evidence."""
import pytest
from perfsage.startup_report import render_startup_report
from test_native_startup_desktop_response import span,trace
from test_native_parallel_1_sources_scopes import _execute,_source,STARTUP_TRACE


def window_trace(tmp_path,*,desktop=True,duplicate=False,package='com.example.app',automatic=False,response=True):
    base=tmp_path/'base.ftrace'
    text=STARTUP_TRACE.read_text(encoding='utf-8')
    if not automatic:
        lines=text.splitlines();kept=[];skip_end=False
        for line in lines:
            if any(name in line for name in ('bindApplication','activityStart','activityResume')):
                skip_end=True;continue
            if skip_end and ': print: E' in line:skip_end=False;continue
            kept.append(line)
        text='\n'.join(kept)+'\n'
    base.write_text(text,encoding='utf-8')
    extra=[]
    if desktop:
        for tid in ([1,11] if duplicate else [1]):
            extra+=span(tid,tid,'com.ohos.sceneboard',1.970,1.973,'H:DispatchTouchEvent type=1')
            extra+=span(tid,tid,'com.ohos.sceneboard',1.971,1.972,'H:startSceneFromIcon bundleName:'+package)
    if response:
        extra+=span(1,1,'com.ohos.sceneboard',1.974,1.982,'H:ReceiveVsync name:WM now:1 vsyncId:10')
        extra+=span(1,1,'com.ohos.sceneboard',1.976,1.977,'H:MarshRSTransactionData transactionFlag:[1,10] timestamp:1')
        extra+=span(300,300,'RSMain',1.983,2.01,'H:ReceiveVsync name:rs now:2 vsyncId:20')
        extra+=span(300,300,'RSMain',1.984,1.986,'H:RSMainThread::ProcessCommandUni [1,10]')
        extra+=span(301,300,'RSUniRender',1.987,1.993,'H:Render vsyncId:20')
        extra+=span(302,300,'HardwareThread',1.994,1.998,'H:CommitLayers vsyncId:20')
        extra+=span(302,300,'HardwareThread',1.995,1.996,'H:PresentFence_0 9')
        extra+=span(303,300,'FenceTracker',2.00,2.005,'H:Waiting for PresentFence_0 9')
    return trace(tmp_path,base,extra)


def analyze(tmp_path,path,*,start=1960,duplicate_windows=False,explicit=False):
    row=dict(row=2,source_id='window',kind='startup',start_ms=start,end_ms=2050,
        application_name='com.example.app',platform='guest')
    if explicit:
        row.pop('row');row.pop('start_ms');row.pop('end_ms')
        row.update(thread_id=100,start_ns=start*1_000_000,end_ns=2_050_000_000)
    rows=[row]
    if duplicate_windows:rows.append(dict(row,row=3))
    analysis=_execute(tmp_path,[_source('window',path,platform='guest')],kind='startup',rows=rows)['analysis']
    return analysis['startup_calculations']


@pytest.mark.parametrize('duplicate_windows,explicit',[(False,False),(True,False),(False,True)])
def test_window_work_fallback_associates_harmony_desktop_and_response(tmp_path,duplicate_windows,explicit):
    result=analyze(tmp_path,window_trace(tmp_path),duplicate_windows=duplicate_windows,explicit=explicit)
    assert result['startups']
    for row in result['startups']:
        observation=row['observation']
        assert observation['desktop_association']['status']=='matched'
        assert observation['desktop_click_process_id']==1
        assert observation['response_ns']==2_005_000_000
        assert row['report_measurements']['response']==45_000_000


@pytest.mark.parametrize('options,status',[(dict(desktop=False),'unmatched'),
    (dict(duplicate=True),'ambiguous'),(dict(package='com.other.app'),'unmatched')])
def test_window_association_has_explicit_negative_and_ambiguous_states(tmp_path,options,status):
    result=analyze(tmp_path,window_trace(tmp_path,**options))
    observation=result['startups'][0]['observation']
    assert observation['desktop_association']['status']==status
    assert observation.get('response_ns') is None
    html=render_startup_report(dict(result,native_startup_schema=result['schema']))
    assert '当前应用候选' in html and '记录未提供，无法判断是否关联成功' not in html


def test_matched_desktop_without_response_proof_does_not_invent_response(tmp_path):
    result=analyze(tmp_path,window_trace(tmp_path,response=False))
    observation=result['startups'][0]['observation']
    assert observation['desktop_association']['status']=='matched'
    assert observation.get('response_ns') is None


def test_window_after_activation_preserves_automatic_desktop_and_half_open_range(tmp_path):
    result=analyze(tmp_path,window_trace(tmp_path,automatic=True),start=2010)
    row=result['startups'][0];observation=row['observation']
    assert observation['desktop_association']['status']=='matched'
    assert row['start_ns']==2_010_000_000 and row['end_ns']==2_050_000_000
    assert observation.get('response_ns') is None
    assert observation['response_evidence']=='desktop_response_before_user_window'
    assert 'response' not in row['report_measurements']
