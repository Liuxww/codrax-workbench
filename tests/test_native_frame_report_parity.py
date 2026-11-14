"""Production ABI and offline HTML regressions for migrated frame behavior."""
import json
import hashlib
import re
from pathlib import Path

import pytest

from perfsage import native_unit
from perfsage.vnext.native_execution import _request
from perfsage.vnext.native_result_projection import trace_result
from perfsage.vnext.legacy_report_adapter import adapt
from test_native_parallel_1_sources_scopes import _config,_source,FACT_TRACE


def test_preview_formatting_is_python_only_and_preserves_unknown_conclusion(monkeypatch):
    from copy import deepcopy
    from perfsage.vnext.native_preview_projection import project_previews
    def forbidden(*args,**kwargs):raise AssertionError('presentation must not call the kernel')
    monkeypatch.setattr(native_unit,'execute',forbidden)
    raw=dict(status='insufficient',primary_conclusion=dict(mechanism='unknown'),
        frame_trace_window=dict(schema='native-frame-preview-facts/1',start_ns=1000000,end_ns=3000000,
            tracks=[dict(thread_key='100',thread_name='app',kind='state',events=[dict(
                id='s1',name='running',start_ns=1000000,end_ns=2000000,duration_ns=1000000)])],
            event_count=1,observed_event_count=1,truncated=False,relations=[]))
    before=deepcopy(raw);formatted=project_previews(raw)
    assert raw==before and formatted['status']=='insufficient'
    assert formatted['primary_conclusion']==raw['primary_conclusion']
    assert formatted['frame_trace_window']['tracks'][0]['events'][0]['start_ms']==0
    assert formatted['frame_trace_window']['tracks'][0]['events'][0]['end_ms']==1
    assert formatted['frame_trace_window']['missing_tracks']==['slice']
    assert project_previews(formatted)==formatted


def execute(tmp_path,sources,platform,mode='frame_duration',by_side=None):
    sources=[dict(row,sha256=hashlib.sha256(Path(row['path']).read_bytes()).hexdigest()) for row in sources]
    config=_config(mode);config['frame_platform']=platform
    if by_side:config['frame_platform_by_side']=by_side
    manifest=dict(run_id='frame-parity',config=config,sources=sources,metrics=[],local_scopes=[],comparison_context={})
    request=_request(manifest,'frame-parity','frame-parity',native_unit.implementation_identity())
    request['input_assets']=[dict(row,cache_directory=str(tmp_path/'facts'/row['source_id'])) for row in sources]
    analysis=native_unit.execute(request)['analysis']
    return trace_result(analysis,manifest)


@pytest.mark.parametrize('platform,expected',[('guest',{'aosp'}),('aosp',{'aosp'}),('harmony',{'openharmony'})])
def test_radar_selection_filters_other_platform_in_one_mixed_trace(tmp_path,platform,expected):
    analysis=execute(tmp_path,[_source('mixed',FACT_TRACE,platform='all')],platform,'jank_event_sync')
    assert analysis['metrics']
    assert {row['scope']['platform'] for row in analysis['metrics']}==expected
    assert all(row['scope']['platform'] in expected for row in analysis['findings'] if row['metric_kind']=='jank')


def test_platform_selection_is_resolved_per_comparison_side(tmp_path):
    sources=[_source(side,FACT_TRACE,side=side,platform='all') for side in ('target','baseline')]
    analysis=execute(tmp_path,sources,'all','jank_event_sync',dict(target='guest',baseline='harmony'))
    assert {row['scope']['platform'] for row in analysis['metrics'] if row['side']=='target'}=={'aosp'}
    assert {row['scope']['platform'] for row in analysis['metrics'] if row['side']=='baseline'}=={'openharmony'}


def joint_trace(path,post_wait=True,render_process=100,render_name='RenderThread',render_identity=42,previous_frame=False):
    rows=[]
    def event(stamp,tid,name,body,pid=100):
        rows.append((stamp,'%s-%d (%d) [000] .... %.9f: %s\n'%(name,tid,pid,stamp,body)))
    event(.99,0,'swapper','sched_switch: prev_comm=swapper prev_pid=0 prev_prio=120 prev_state=R ==> next_comm=com.example.app next_pid=100 next_prio=120',0)
    if previous_frame:
        event(.999,100,'com.example.app','print: B|100|Choreographer#doFrame 41')
        event(1,100,'com.example.app','print: E')
    event(1,100,'com.example.app','print: B|100|Choreographer#doFrame 42')
    event(1.001,100,'com.example.app','print: B|100|measureWork')
    event(1.009,100,'com.example.app','print: E')
    if post_wait:event(1.01,100,'com.example.app','print: B|100|postAndWait')
    event(1.011,100,'com.example.app','sched_switch: prev_comm=com.example.app prev_pid=100 prev_prio=120 prev_state=S ==> next_comm='+render_name+' next_pid=101 next_prio=120')
    event(1.012,101,render_name,'print: B|%d|DrawFrame %d'%(render_process,render_identity),render_process)
    event(1.013,101,render_name,'print: B|%d|shader_compile'%render_process,render_process)
    event(1.08,101,render_name,'print: E',render_process)
    event(1.085,101,render_name,'print: E',render_process)
    event(1.09,101,render_name,'sched_wakeup: comm=com.example.app pid=100 prio=120 success=1 target_cpu=0',render_process)
    event(1.091,101,render_name,'sched_switch: prev_comm='+render_name+' prev_pid=101 prev_prio=120 prev_state=S ==> next_comm=com.example.app next_pid=100 next_prio=120',render_process)
    if post_wait:event(1.095,100,'com.example.app','print: E')
    event(1.1,100,'com.example.app','print: E')
    event(1.11,100,'com.example.app','sched_switch: prev_comm=com.example.app prev_pid=100 prev_prio=120 prev_state=S ==> next_comm=swapper next_pid=0 next_prio=120')
    path.write_text(''.join(row for _,row in sorted(rows,key=lambda item:item[0])),encoding='utf-8')
    return path


@pytest.mark.parametrize('post_wait',[True,False])
def test_joint_thread_facts_and_trace_preview_reach_actual_html(tmp_path,post_wait):
    path=joint_trace(tmp_path/'joint.ftrace',post_wait,render_name='short-render')
    from test_native_frame_render_scope import execute as execute_repeated
    raw=execute_repeated(tmp_path,[_source('joint',path,platform='all')],'guest')
    analysis=trace_result(raw,dict(run_id='joint-parity',config=_config(),sources=[]))
    finding=next(row for row in analysis['findings'] if row.get('frame_analysis'))
    assert finding['render_thread_ids']==[101]
    responsibility=finding['result']['frame_responsibility']
    assert responsibility['accounting']=='independent_thread_time'
    assert responsibility['total_owned_ns']==finding['end_ns']-finding['start_ns']
    assert finding['result']['frame_display_states_ns']['sleep']==79_000_000
    assert finding['result']['android_frame_scope']['thread_states'][1]['states_ns']['running']>0
    whole=finding['frame_analysis']
    assert len(whole['participants'])==2
    assert whole['impact_threshold_ns']==(finding['end_ns']-finding['start_ns']+19)//20
    assert all(row['impact_threshold_ns']==whole['impact_threshold_ns'] for row in finding['hypotheses'])
    before=json.dumps(analysis,sort_keys=True)
    report=adapt(analysis,explanation_source=lambda *args,**kwargs:{})
    frame=next(item for item in report['frame']['items'] if item['target'].get('frame_analysis'))
    renderer=next(row for row in frame['target']['scheduler_threads'] if row['role']=='render')
    assert renderer['available'] and renderer['metrics']
    chart=frame['trace_evidence']['target']
    assert chart['duration_ms']==(finding['end_ns']-finding['start_ns'])/1e6 and chart['event_count']>0
    assert {'state','slice'}.issubset({track['kind'] for track in chart['tracks']})
    assert all(track['kind'] in {'state','slice','wakeup'} for track in chart['tracks'])
    assert {track['thread_key'] for track in chart['tracks']}=={'100','101'}
    assert all(track['events'] for track in chart['tracks'])
    assert any(event['name']=='shader_compile' for track in chart['tracks'] for event in track['events'])
    from perfsage.reporting import ReportRenderer
    html=''.join(ReportRenderer().chunks(report))
    payload=json.loads(re.search(r'const REPORT_DATA = (.*?);</script>',html,re.S).group(1))
    actual=next(item for item in payload['frame']['items'] if item['frame_key']==frame['frame_key'])
    assert 'frame_analysis' not in actual['target']
    assert frame['target']['frame_analysis']==whole
    assert actual['trace_evidence']['target']['tracks']
    assert next(row for row in actual['target']['scheduler_threads'] if row['role']=='render')['available']
    assert json.dumps(analysis,sort_keys=True)==before


@pytest.mark.parametrize('pid,frame',[(999,42),(100,43)])
def test_renderer_requires_same_process_and_exact_frame(tmp_path,pid,frame):
    path=joint_trace(tmp_path/'unlinked.ftrace',render_process=pid,render_identity=frame,previous_frame=True)
    analysis=execute(tmp_path,[_source('unlinked',path,platform='all')],'guest')
    finding=next(row for row in analysis['findings'] if row['metric_kind']=='jank')
    assert not finding.get('render_thread_ids')
    assert finding['result']['states_ns']['sleep']==79_000_000


def test_version_plan_without_checksum_binds_acquired_dependency_snapshot_and_recovery(tmp_path):
    from test_native_parallel_1_sources_scopes import _execute
    path=joint_trace(tmp_path/'version.ftrace',post_wait=False,render_identity=999,previous_frame=True)
    checksum=hashlib.sha256(path.read_bytes()).hexdigest()
    planned=_source('version-source',path,platform='aosp',
        plan_identity='frozen-version-plan',acquisition_identity='version-object-revision-1')
    planned['sha256']=None
    asset=dict(planned,sha256=checksum,cache_directory=str(tmp_path/'facts'))
    first=_execute(tmp_path,[planned],input_assets=[asset])
    assert first['analysis']['findings']
    actual=first['analysis']['sources'][0]
    assert actual['sha256'] is None
    assert actual['dependency_source_snapshot']['sha256']==checksum
    assert actual['dependency_source_snapshot']['acquisition_identity']=='version-object-revision-1'
    assert any(row.get('dependency_continuation') for row in first['analysis']['findings'])
    recovered=_execute(tmp_path,[planned],input_assets=first['continuation']['assets'])
    assert recovered['analysis']['sources'][0]['dependency_source_snapshot']==actual['dependency_source_snapshot']
    assert recovered['diagnostics']['source_diagnostics'][0]['diagnostics']['recovery_status']=='reused'
    with pytest.raises(native_unit.NativeUnitRejected,match='source_sha256'):
        _execute(tmp_path,[planned],input_assets=[dict(asset,sha256=None,
            cache_directory=str(tmp_path/'missing-snapshot'))])


@pytest.mark.parametrize('explicit_thread',[False,True])
def test_fence_dependency_observations_survive_recovery_and_separate_windows(tmp_path,explicit_thread):
    from test_native_parallel_1_sources_scopes import _execute
    path=joint_trace(tmp_path/'fence.ftrace',post_wait=False,render_identity=999)
    # A frame whose end is inside a prior window is deliberately excluded.
    # Use two observed frames to test independent dependency receipts, leaving
    # overlapping-window exclusion to test_native_fence_previous_window.
    second=joint_trace(tmp_path/'second.ftrace',post_wait=False,render_identity=999)
    shifted=re.sub(r'(\.\.\.\. )([0-9.]+)(:)',
                   lambda match:match[1]+f'{float(match[2])+.2:.9f}'+match[3],
                   second.read_text(encoding='utf8').replace('Choreographer#doFrame 42','Choreographer#doFrame 43'))
    path.write_text(path.read_text(encoding='utf8')+shifted,encoding='utf8')
    checksum=hashlib.sha256(path.read_bytes()).hexdigest()
    source=_source('fence-source',path,sha256=checksum)
    rows=[dict(row=index+2,source_id='fence-source',kind='fence-gap',start_ns=start,
               end_ns=1_105_000_000+index*200_000_000,platform='aosp',threshold_ms=33.3)
          for index,start in enumerate((1_090_000_000,1_290_000_000))]
    if explicit_thread:
        for index,row in enumerate(rows):
            row.update(thread_id=100,start_ns=1_000_000_000+index*200_000_000)
    def run(directory,selected,assets=None):
        return _execute(directory,[source],kind='fence-gap',rows=selected,input_assets=assets)
    first=run(tmp_path,rows)
    def details(result):
        return [detail for window in result['analysis']['window_calculations'] for detail in window['details']]
    findings=details(first)
    assert len(findings)==2
    ids=[row['observation_id'] for row in findings]
    assert all(ids) and len(set(ids))==2
    receipts=first['continuation']['investigation']['dependency_queries']
    assert set(ids)<=set(receipts)
    for finding in findings:
        identity=receipts[finding['observation_id']]['query_identity']
        assert identity['observation_id']==finding['observation_id']
        assert identity['source_snapshot']['source_id']=='fence-source'
        assert identity['source_snapshot']['sha256']==checksum
    recovered=run(tmp_path,rows,first['continuation']['assets'])
    assert [row['observation_id'] for row in details(recovered)]==ids
    reordered=run(tmp_path,list(reversed(rows)),first['continuation']['assets'])
    # Window projection sorts by workbook row; query identity ignores plan order.
    assert set(reordered['continuation']['investigation']['dependency_queries'])==set(receipts)
    other=dict(source,source_id='other-source')
    other_rows=[dict(row,source_id='other-source') for row in rows]
    independent=_execute(tmp_path/'other',[other],kind='fence-gap',rows=other_rows)
    assert not set(ids)&set(independent['continuation']['investigation']['dependency_queries'])


def test_excel_guest_fence_window_reaches_native_investigation_and_report(tmp_path,monkeypatch,offline_summary_model):
    from test_vnext_window_inputs import _workbook
    from perfsage.vnext.window_inputs import read_windows
    from perfsage.vnext.mode_execution import run_rows
    from perfsage.vnext import legacy_report_adapter
    def forbidden(*args,**kwargs):
        pytest.fail('completed native windows must not reenter Python supplementary investigation')
    monkeypatch.setattr(legacy_report_adapter,'frame_mechanism_results',forbidden,raising=False)
    path=joint_trace(tmp_path/'excel-guest.ftrace',post_wait=False,render_identity=999)
    book=tmp_path/'windows.xlsx'
    _workbook(book,trace=str(path),start=1095,end=1105,include_application=False)
    rows=read_windows(book,default_application='com.example.app')
    config=_config('present_fence');config['frame_platform']='guest'
    workspace=tmp_path/'run'
    result=run_rows(rows,workspace,kind='fence-gap',configuration=config,workers=1,summary_model=offline_summary_model)
    assert len(result['windows'])==1
    window=result['windows'][0]
    assert window['status']=='analyzed'
    assert window['window']['start_ms']==1095 and window['window']['end_ms']==1105
    from perfsage.output_branding import REPORT_NAME
    assert (workspace/REPORT_NAME).is_file()
    assert not (workspace/'report.html').exists()
    assert (workspace/'result.json').is_file()
