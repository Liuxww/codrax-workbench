"""Disabled independent ordinary OH populations through the production native ABI."""
import copy
import hashlib
from contextlib import nullcontext

import pytest

from perfsage import native_unit
from perfsage.vnext.native_execution import _request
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


@pytest.mark.parametrize('platform,side_platform', [('harmony',None),('all',None),(None,None),('guest',None),('aosp',None),('guest','harmony'),('harmony','guest')])
@pytest.mark.parametrize('profile', [None,'report'])
def test_all_platforms_skip_all_rs_stages(tmp_path,capfd,platform,side_platform,profile):
    data=request(tmp_path,platform=platform)
    if platform is None:data['manifest']['config'].pop('frame_platform')
    if side_platform:data['manifest']['config']['frame_platform_by_side']={'target':side_platform}
    if profile:data['output_profile']=profile
    result=native_unit.execute(data)
    assert 'oh_rs_frame_' not in capfd.readouterr().err
    assert 'oh_rs_analysis' not in result['analysis']
    assert 'oh_rs_analysis' not in result['receipt']['payload']
    if (side_platform or platform) in ('harmony','all',None):
        assert result['analysis']['frame_inventory']['frame_count']==2
        assert not result['analysis']['findings']

@pytest.mark.parametrize('side', ['target','baseline'])
@pytest.mark.parametrize('mode', ['frame_duration','frame_interval'])
def test_modes_and_sides_skip_rs(tmp_path,capfd,side,mode):
    result,_=execute(tmp_path,side=side,mode=mode)
    assert 'oh_rs_analysis' not in result['analysis']
    assert 'oh_rs_frame_' not in capfd.readouterr().err

def test_ui_analysis_fact_recovery_and_continuation(tmp_path,capfd):
    data=request(tmp_path,ui_duration=.08)
    first=native_unit.execute(data)
    data['input_assets']=first['continuation']['assets']
    data['continuation']={'previous':first['continuation']}
    restored=native_unit.execute(data)
    assert len(first['analysis']['findings'])==2
    def inventory(outcome):
        value=copy.deepcopy(outcome['analysis']['frame_inventory'])
        for row in value['source_fact_inventory']:
            status=row['source_diagnostics'].pop('recovery_status')
            assert status in ('saved','reused')
        return value
    assert inventory(first)==inventory(restored)
    def roots(outcome):
        return [(r.get('observation_id'),r.get('primary_conclusion'),r.get('oh_frame_diagnosis')) for r in outcome['analysis']['findings']]
    assert roots(first)==roots(restored)
    assert 'oh_rs_analysis' not in restored['analysis']
    assert 'oh_rs_frame_' not in capfd.readouterr().err

def test_version_sides_skip_rs(tmp_path,capfd):
    data=request(tmp_path/'target')
    baseline=request(tmp_path/'baseline',source_id='baseline',side='baseline')
    data['manifest']['sources']+=baseline['manifest']['sources']
    data['input_assets']+=baseline['input_assets']
    result=native_unit.execute(data)
    assert result['analysis']['frame_inventory']['frame_count']==4
    assert not result['analysis']['findings']
    assert 'oh_rs_analysis' not in result['analysis']
    assert 'oh_rs_frame_' not in capfd.readouterr().err

@pytest.mark.parametrize('options', [dict(ui=False),dict(main=False),dict(render_pid=400),dict(render_cycle=100),dict(main_duration=.004,render_duration=.004)])
def test_rs_variants_skip_entire_pipeline(tmp_path,capfd,options):
    result,_=execute(tmp_path,**options)
    assert 'oh_rs_analysis' not in result['analysis']
    assert 'oh_rs_frame_' not in capfd.readouterr().err

@pytest.mark.parametrize('kind,mode',[('trace','present_fence'),('fence-gap','external')])
def test_fence_skip_rs(tmp_path,capfd,kind,mode):
    result,_=execute(tmp_path,kind=kind,mode=mode)
    assert 'oh_rs_analysis' not in result['analysis']
    assert 'oh_rs_frame_' not in capfd.readouterr().err

def test_cancellation(tmp_path):
    with pytest.raises(native_unit.NativeUnitCancelled):
        native_unit.execute(request(tmp_path),cancelled=lambda:True)

def test_batch_reduction_does_not_create_rs(tmp_path,capfd):
    from perfsage.vnext.native_checkpoints import _save_outcome
    from perfsage.vnext.native_execution import _reduce
    produced=[execute(tmp_path/side,source_id=side,side=side) for side in ('target','baseline')]
    (tmp_path/'units').mkdir()
    refs=[_save_outcome(tmp_path/'units',data,outcome,lambda:nullcontext(),lambda:False) for outcome,data in produced]
    manifest=copy.deepcopy(produced[0][1]['manifest'])
    manifest['sources']+=produced[1][1]['manifest']['sources']
    result=_reduce(manifest,refs,'oh-rs-fingerprint',native_unit.implementation_identity(),cancelled=lambda:False)
    assert 'oh_rs_analysis' not in result
    assert 'oh_rs_frame_' not in capfd.readouterr().err

def test_application_frame_rs_evidence_kept(tmp_path,capfd):
    from test_native_oh_frame_diagnosis import pipeline_request
    result=native_unit.execute(pipeline_request(tmp_path,dependencies=True))
    findings=result['analysis']['findings']
    assert findings
    assert any(row.get('oh_frame_diagnosis') for row in findings)
    assert 'oh_rs_analysis' not in result['analysis']
    assert 'oh_rs_frame_' not in capfd.readouterr().err
