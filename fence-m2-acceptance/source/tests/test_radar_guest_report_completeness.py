"""Radar counts, investigated records and problem groups are separate populations."""
from copy import deepcopy
from pathlib import Path
import pytest

from test_native_parallel_1_sources_scopes import _execute,_source
from perfsage.vnext.legacy_report_adapter import adapt


def radar_trace(path,recorded_name=None):
    rows=[]
    if recorded_name:
        rows.append('<...>-0 ( 0) [000] .... 0.990000000: sched_switch: prev_comm=swapper prev_pid=0 prev_prio=120 prev_state=R ==> next_comm='+recorded_name+' next_pid=100 next_prio=120\n')
    for index in range(8):
        start=1+index*.3
        for stamp,payload in ((start,'B|100|Choreographer#doFrame '+str(index)),
                              (start+.01,'B|100|jank_event_sync: jank_frames=9 appid=test'),
                              (start+.02,'E'),(start+.025,'B|100|measureWork'),
                              (start+.099,'E'),(start+.1,'E')):
            rows.append('<...>-100 ( 100) [000] .... %.9f: print: %s\n'%(stamp,payload))
    if recorded_name:
        rows.append('<...>-100 ( 100) [000] .... 3.500000000: sched_switch: prev_comm=<...> prev_pid=100 prev_prio=120 prev_state=S ==> next_comm=swapper next_pid=0 next_prio=120\n')
    path.write_text(''.join(rows),encoding='utf8')
    return path


def result(tmp_path,recorded_name=None):
    path=radar_trace(tmp_path/'radar.ftrace',recorded_name)
    return _execute(tmp_path,[_source('guest',path,platform='guest')],mode='jank_event_sync')['analysis']


def test_native_recovers_guest_application_from_scheduler_despite_abbreviated_marker_headers(tmp_path):
    analysis=result(tmp_path,'com.example.music')
    from perfsage.trace_thread_names import recover_thread_names
    assert recover_thread_names(tmp_path/'radar.ftrace',[100],{100:'<...>'})[100]=='com.example.music'
    assert len(analysis['metrics'])==len(analysis['findings'])==8
    for finding in analysis['findings']:
        assert finding['result']['thread_name']=='com.example.music'
        assert finding['result']['process_name']=='com.example.music'
        assert finding['scope']['application']=='com.example.music'
        assert finding['scope']['application_identity_source']=='trace_main_thread_name'
        assert finding['analysis_purpose']=='frame_root_cause'
    assert analysis['frame_inventory']['frame_count']==8
    assert any(row.get('causal_function')=='measurework' and row['primary_conclusion']['function']=='measureWork'
               for row in analysis['findings'])


def test_ungrouped_unknown_frames_remain_visible_without_becoming_confirmed(tmp_path):
    analysis=result(tmp_path)
    assert len(analysis['metrics'])==len(analysis['findings'])==8 and not analysis['groups']
    before=deepcopy(analysis)
    def explanations(findings,*,eligible_ids,audit_out,**kwargs):
        assert eligible_ids==set()
        return {}
    report=adapt(analysis,explanation_source=explanations)
    assert report['overview']['version_comparison']['target_frame_count']==8
    assert report['frame']['overview']['target_frame_count']==8
    assert len(report['frame']['items'])==8
    assert report['overview']['core_issues']==[]
    assert report['overview']['root_cause_distribution']==[]
    assert all('原因待确认'==row['target']['root_cause'] for row in report['frame']['items'])
    assert analysis==before


def test_supplementary_layout_decisions_satisfy_workbench_result_contract(tmp_path):
    from test_native_parallel_1_sources_scopes import _config
    from perfsage.vnext.native_result_projection import trace_result
    path=tmp_path/'layout.ftrace'
    path.write_text(''.join([
        'app-100 ( 100) [000] .... 0.990000000: sched_switch: prev_comm=swapper prev_pid=0 prev_prio=120 prev_state=R ==> next_comm=app next_pid=100 next_prio=120\n',
        'app-100 ( 100) [000] .... 1.000000000: print: B|100|H:OnVsyncEvent now:1000000000\n',
        'app-100 ( 100) [000] .... 1.001000000: print: B|100|UITaskScheduler::FlushTask\n',
        'app-100 ( 100) [000] .... 1.002000000: print: B|100|FlushLayoutTask\n',
        'app-100 ( 100) [000] .... 1.090000000: print: E\n',
        'app-100 ( 100) [000] .... 1.099000000: print: E\n',
        'app-100 ( 100) [000] .... 1.100000000: print: E\n',
        'app-100 ( 100) [000] .... 1.110000000: sched_switch: prev_comm=app prev_pid=100 prev_prio=120 prev_state=S ==> next_comm=swapper next_pid=0 next_prio=120\n',
    ]),encoding='utf-8')
    analysis=_execute(tmp_path,[_source('layout',path,platform='harmony')])['analysis']
    decisions=[r for r in analysis['decisions'] if r['root_cause_id']=='oh_ui_layout_execution']
    assert decisions==[]
    assert any(row['mechanism']=='oh_ui_layout_execution' and row['evidence_kind']=='stage_measurement'
               for finding in analysis['findings'] for row in finding['evidence']['public_mechanisms'])
    projected=trace_result(analysis,dict(run_id='native-parallel-1',config=_config()))
    assert projected['decisions']==analysis['decisions']
    assert [row['primary_conclusion'] for row in projected['findings']]==[row['primary_conclusion'] for row in analysis['findings']]
    assert [row['states_ns'] for row in projected['findings']]==[row['states_ns'] for row in analysis['findings']]
    # Duration-based Harmony callbacks are real frames even without problem
    # group admission or an AOSP do_frame_vsync_id.
    projected['groups']=[];projected['formal_groups']=[]
    report=adapt(projected,explanation_source=lambda *args,**kwargs:{})
    assert len(report['frame']['items'])==1
    assert report['frame']['items'][0]['trace_evidence']['target']['event_count']>0
    projected['findings']=[dict(row,result={key:value for key,value in row['result'].items()
        if key!='frame_timeline'}) for row in projected['findings']]
    assert len(adapt(projected,explanation_source=lambda *args,**kwargs:{})['frame']['items'])==1


def test_saved_report_keeps_ungrouped_frames_even_with_older_empty_display_cache(tmp_path):
    from perfsage.vnext.result_store import write_result,ResultReader
    from perfsage.vnext.frame_explanation_assets import asset_path,SCHEMA
    from perfsage.vnext.external_report import project_report
    analysis=result(tmp_path)
    path=tmp_path/'analysis.json';write_result(path,analysis)
    reader=ResultReader(path)
    write_result(asset_path(path),dict(schema=SCHEMA,source_identity=list(reader.identity),
        display_scopes=[dict(row.get('scope') or {},application='应用未识别') for row in analysis['findings']],
        thread_names=[],findings=[]))
    class OldEmptyCache:
        identity=reader.identity
        def get(self,*args):return []
    with project_report(path,frame_rows=OldEmptyCache()) as (report,_):
        assert len(report['frame']['items'])==8
        assert report['frame']['overview']['target_frame_count']==8
        assert report['overview']['core_issues']==[]
        # Check the actual offline HTML payload consumed by report.js, not
        # only the intermediate Python projection. Do not open the report.
        import re,json
        from perfsage.reporting import ReportRenderer
        html=''.join(ReportRenderer().chunks(report))
        encoded=re.search(r'const REPORT_DATA = (.*?);</script>',html,re.S)
        assert encoded is not None
        payload=json.loads(encoded.group(1))
        assert len(payload['frame']['items'])==8
        assert payload['frame']['overview']['target_frame_count']==8
        assert '检测记录 8 帧' in html



def test_sys_tail_identity_tables_reach_frame_investigation_without_scheduler_comm(tmp_path):
    import struct
    from test_native_parallel_1_sources_scopes import _make_binary_sys
    path=_make_binary_sys(tmp_path/'tail.sys')
    raw=path.read_bytes();parts=[];cursor=12
    while cursor<len(raw):
        kind,size=struct.unpack_from('<II',raw,cursor)
        parts.append((kind,raw[cursor:cursor+8+size]));cursor+=8+size
    # Real collectors place the identity maps after CPU pages, not before.
    parts.sort(key=lambda item:item[0] in (2,3))
    assert [kind for kind,_ in parts[-2:]]==[2,3]
    path.write_bytes(raw[:12]+b''.join(data for _,data in parts))
    analysis=_execute(tmp_path,[_source('sys-tail',path,platform='guest',format='openharmony_sys')])['analysis']
    assert len(analysis['findings'])==1
    finding=analysis['findings'][0]
    assert finding['thread_id']==100
    assert finding['scope']['application']=='com.example.app'
    assert finding['result']['thread_name']=='com.example.app'
    assert finding['result']['process_name']=='com.example.app'
    assert finding['analysis_purpose']=='frame_root_cause'
