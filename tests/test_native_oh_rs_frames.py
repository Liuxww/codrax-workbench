"""Independent ordinary OH populations through the production native ABI."""
import copy
import hashlib
from contextlib import nullcontext

import pytest

from perfsage import native_unit
from perfsage.vnext.native_execution import _request, _reduce
from test_native_parallel_1_sources_scopes import _config, _source


def trace(path, *, selection='[100,1] [200,18446744073709551615]',
          ui_duration=.004, main_duration=.054, render_duration=.033,
          render_cycle=99, render_pid=300, ui=True, main=True):
    events=[]
    names={100:'com.first.app',200:'com.second.app',300:'render_service',301:'UniRender',400:'OtherRS'}
    cpus={100:0,200:1,300:2,301:3,400:4}

    def event(stamp,tid,payload,pid=None):
        pid=tid if pid is None else pid
        events.append((stamp,len(events),'%s-%d (%d) [%03d] .... %.9f: %s\n'%
                       (names.get(tid,'worker'),tid,pid,cpus.get(tid,5),stamp,payload)))

    for tid in (100,200,300,301):
        event(.9,tid,'sched_switch: prev_comm=swapper prev_pid=0 prev_prio=120 prev_state=R ==> '
              'next_comm=%s next_pid=%d next_prio=120'%(names[tid],tid),render_pid if tid==301 else tid)
    if render_pid!=300:
        event(.91,render_pid,'print: B|%d|process_identity'%render_pid)
        event(.9101,render_pid,'print: E')

    def span(tid,pid,start,end,label):
        event(start,tid,'print: B|%d|%s'%(pid,label),pid)
        event(end,tid,'print: E',pid)

    if ui:
        for tid in (100,200):
            span(tid,tid,1.,1.+ui_duration,
                 'H:ReceiveVsync name:WM_%d now:1000000000 vsyncId:41'%tid)
            span(tid,tid,1.0001,1.+ui_duration-.0001,'H:OnVsyncEvent now:1000000000')
    if main:
        span(300,300,1.010,1.012+main_duration,'H:ReceiveVsync name:rs now:1010000000 vsyncId:99')
        span(300,300,1.011,1.011+main_duration,'H:RSMainThread::DoComposition')
        if selection:
            span(300,300,1.0111,1.0112,'H:RSMainThread::ProcessCommandUni '+selection)
        span(300,300,1.0113,1.011+main_duration-.0001,'RSPrepareWork')
    span(301,render_pid,1.08,1.08+render_duration,'H:Render vsyncId: %d'%render_cycle)
    span(301,render_pid,1.0801,1.08+render_duration-.0001,'shader_compile')
    for tid in (100,200,300,301):
        event(1.3,tid,'sched_switch: prev_comm=%s prev_pid=%d prev_prio=120 prev_state=S ==> '
              'next_comm=swapper next_pid=0 next_prio=120'%(names[tid],tid),render_pid if tid==301 else tid)
    path.write_text(''.join(line for _,_,line in sorted(events)),encoding='utf8')


def request(tmp_path, *, source_id='target', side='target', kind='trace', mode='frame_duration',
            platform='harmony', **options):
    tmp_path.mkdir(parents=True,exist_ok=True)
    path=tmp_path/(source_id+'.ftrace');trace(path,**options)
    source=_source(source_id,path,side=side,platform='openharmony',
                   sha256=hashlib.sha256(path.read_bytes()).hexdigest())
    config=_config(mode);config['frame_platform']=platform
    manifest=dict(run_id='oh-rs',config=config,sources=[source],metrics=[],local_scopes=[])
    data=_request(manifest,'oh-rs-'+source_id,'oh-rs-fingerprint',native_unit.implementation_identity(),kind=kind)
    data['input_assets']=[dict(source,cache_directory=str(tmp_path/'facts'))]
    return data


def execute(tmp_path,**options):
    data=request(tmp_path,**options)
    return native_unit.execute(data),data


def test_ui_normal_rs_long_is_detected_and_investigated_independently(tmp_path):
    result,_=execute(tmp_path)
    analysis=result['analysis'];rs=analysis['oh_rs_analysis']
    assert analysis['frame_inventory']['frame_count']==2
    assert analysis['frame_inventory']['observed_anomaly_frame_count']==0
    assert analysis['frame_inventory']['measured_normal_frame_count']==2
    assert analysis['metrics']==[] and analysis['findings']==[]
    assert rs['inventory']['frame_count']==rs['inventory']['anomaly_frame_count']==1
    frame,=rs['frames']
    assert frame['vsync_id']==99 and len(frame['findings'])==2
    assert {f['frame_role'] for f in frame['findings']}=={'rs_main','rs_render'}
    assert all(f['states_ns']['running']>0 for f in frame['findings'])
    assert all(f['primary_conclusion'] for f in frame['findings'])
    assert {a['process_id'] for a in frame['application_association']['applications']}=={100,200}
    assert frame['application_association']['status']=='multiple_applications'
    assert frame['application_association']['delay_owner_claim'] is False
    assert frame['presentation_claim'] is False and rs['ui_statistics_included'] is False
    assert result['receipt']['payload']['oh_rs_analysis']==rs


@pytest.mark.parametrize('selection,status,pids',[
    ('[100,1]','single_application',{100}),
    ('cache[100,1] skip to[200,2]','unknown',set()),
    ('[100,1] cache[200,2]','single_application',{100}),
    ('[100,1] [999,2]','single_application',{100}),
    ('[100,1] broken[200,2]','unknown',set()),
    ('[999,1]','unknown',set()),
    ('[300,1]','unknown',set()),
    ('','unknown',set()),
])
def test_application_membership_requires_ordered_selection_and_recorded_identity(tmp_path,selection,status,pids):
    result,_=execute(tmp_path,selection=selection)
    frame,=result['analysis']['oh_rs_analysis']['frames']
    association=frame['application_association']
    assert association['status']==status
    assert {a['process_id'] for a in association['applications']}==pids
    assert association['coverage']=='partial'


def test_main_and_render_short_are_not_summed_or_made_long_by_pipeline_gap(tmp_path):
    result,_=execute(tmp_path,main_duration=.004,render_duration=.004)
    rs=result['analysis']['oh_rs_analysis']
    assert rs['inventory']['frame_count']==rs['inventory']['normal_frame_count']==1
    assert rs['inventory']['anomaly_frame_count']==0 and rs['frames']==[]


@pytest.mark.parametrize('options',[dict(render_cycle=100),dict(render_pid=400),dict(main=False)])
def test_unlinked_render_is_an_independent_frame_with_unknown_application(tmp_path,options):
    result,_=execute(tmp_path,**options)
    rs=result['analysis']['oh_rs_analysis']
    render=next(f for f in rs['frames'] if f['stages'][0]['role']=='rs_render')
    assert render['application_association']['status']=='unknown'
    assert len(render['findings'])==1


def test_ui_anomalies_remain_in_original_population(tmp_path):
    result,_=execute(tmp_path,ui_duration=.08)
    analysis=result['analysis']
    assert analysis['frame_inventory']['observed_anomaly_frame_count']==2
    assert len(analysis['metrics'])==len(analysis['findings'])==2
    assert all(f['scope'].get('frame_domain')!='rs' for f in analysis['findings'])
    assert analysis['comparison_contract']['frame_matching']['target_jank_frames']==2
    assert analysis['oh_rs_analysis']['inventory']['anomaly_frame_count']==1


def test_rs_only_trace_does_not_require_an_application_ui_frame(tmp_path):
    result,_=execute(tmp_path,ui=False)
    assert result['analysis']['frame_inventory']['frame_count']==0
    assert result['analysis']['oh_rs_analysis']['inventory']['anomaly_frame_count']==1


def test_native_fact_cache_recovery_preserves_rs_identity_and_membership(tmp_path):
    result,data=execute(tmp_path)
    data['input_assets']=result['continuation']['assets']
    restored=native_unit.execute(data)
    left=copy.deepcopy(result['analysis']['oh_rs_analysis'])
    right=copy.deepcopy(restored['analysis']['oh_rs_analysis'])
    # Only the established recovery telemetry changes; every business/evidence
    # field, frame identity, application set and original root stays equal.
    for rs in (left,right):
        for frame in rs['frames']:
            for finding in frame['findings']:
                for row in (finding,finding['result']):
                    status=row['source_status']['diagnostics'].pop('recovery_status')
                    assert status in ('saved','reused')
    assert left==right


def test_incomplete_rs_stage_is_not_normal_after_fact_cache_recovery(tmp_path):
    from pathlib import Path
    data=request(tmp_path,render_duration=.004)
    path=Path(data['manifest']['sources'][0]['path'])
    lines=path.read_text('utf8').splitlines(True)
    endings=[i for i,line in enumerate(lines) if 'render_service-300 ' in line and 'print: E' in line]
    lines=[line for i,line in enumerate(lines) if i not in endings[-2:]]
    path.write_text(''.join(lines),encoding='utf8')
    for source in data['manifest']['sources']+data['input_assets']:
        source['sha256']=hashlib.sha256(path.read_bytes()).hexdigest()
    first=native_unit.execute(data)
    data['input_assets']=first['continuation']['assets']
    second=native_unit.execute(data)
    inventory=first['analysis']['oh_rs_analysis']['inventory']
    assert inventory['source_open_marker_count']>=2
    assert inventory['normal_frame_count']==0
    assert inventory['unmeasured_frame_count']==1
    assert first['analysis']['oh_rs_analysis']['status']=='partial'
    assert second['analysis']['oh_rs_analysis']['inventory']==inventory


def test_report_displays_rs_separately_without_adding_ui_rows(tmp_path):
    from perfsage.vnext.legacy_report_adapter import adapt
    from perfsage.reporting import ReportRenderer
    result,_=execute(tmp_path)
    report=adapt(result['analysis'])
    assert len(report['frame']['items'])==0
    assert len(report['oh_rs_analysis']['frames'])==1
    html=''.join(ReportRenderer().chunks(report,scratch_dir=tmp_path))
    assert 'OH RS 帧（独立分析）' in html
    assert 'com.first.app' in html and 'com.second.app' in html


@pytest.mark.parametrize('platform,side_platform',[
    ('guest',None),('aosp',None),('harmony','guest'),('guest','harmony'),
    ('harmony',None),('all',None),(None,None),
])
def test_rs_planning_respects_platform_before_entering_phase(tmp_path,capfd,platform,side_platform):
    data=request(tmp_path,platform=platform)
    if platform is None:
        data['manifest']['config'].pop('frame_platform')
    if side_platform:
        data['manifest']['config']['frame_platform_by_side']={'target':side_platform}
    result=native_unit.execute(data)
    output=capfd.readouterr().err
    enabled=(side_platform or platform) in ('harmony','all',None)
    assert ('phase=oh_rs_frame_planning ' in output)==enabled
    assert ('oh_rs_analysis' in result['analysis'])==enabled


def test_non_oh_selection_does_not_add_rs_population(tmp_path):
    result,_=execute(tmp_path,platform='aosp')
    assert 'oh_rs_analysis' not in result['analysis']


def test_mixed_side_rs_population_only_contains_admitted_sources(tmp_path):
    data=request(tmp_path/'target',platform='guest')
    baseline=request(tmp_path/'baseline',source_id='baseline',side='baseline')
    data['manifest']['sources']+=baseline['manifest']['sources']
    data['input_assets']+=baseline['input_assets']
    data['manifest']['config']['frame_platform_by_side']={'target':'harmony','baseline':'guest'}
    result=native_unit.execute(data)
    rs=result['analysis']['oh_rs_analysis']
    assert [row['source_id'] for row in rs['inventory']['source_counts']]==['target']
    assert rs['inventory']['frame_count']==1


def test_cancelled_request_does_not_publish_partial_rs_result(tmp_path):
    data=request(tmp_path)
    with pytest.raises(Exception,match='cancel'):
        native_unit.execute(data,cancelled=lambda:True)


@pytest.mark.parametrize('kind,mode',[('trace','present_fence'),('fence-gap','external')])
def test_fence_requests_keep_their_existing_population(tmp_path,kind,mode):
    result,_=execute(tmp_path,kind=kind,mode=mode)
    assert 'oh_rs_analysis' not in result['analysis']


def test_reducer_preserves_independent_source_counts_and_findings(tmp_path):
    from perfsage.vnext.native_checkpoints import _save_outcome
    produced=[execute(tmp_path/side,source_id=side,side=side) for side in ('target','baseline')]
    references=[]
    (tmp_path/'units').mkdir()
    for result,data in produced:
        references.append(_save_outcome(tmp_path/'units',data,result,lambda:nullcontext(),lambda:False))
    manifest=copy.deepcopy(produced[0][1]['manifest'])
    manifest['sources']+=produced[1][1]['manifest']['sources']
    result=_reduce(manifest,references,'oh-rs-fingerprint',native_unit.implementation_identity(),cancelled=lambda:False)
    assert result['oh_rs_analysis']['inventory']['frame_count']==2
    assert len(result['oh_rs_analysis']['frames'])==2
