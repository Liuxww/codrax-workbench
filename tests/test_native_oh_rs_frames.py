"""Retired independent RS population through the production native ABI."""
import hashlib
import copy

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


@pytest.mark.parametrize('platform', ['harmony', 'all', 'guest', 'aosp', None])
@pytest.mark.parametrize('final', [False, True])
def test_independent_rs_population_is_removed_for_every_platform(tmp_path, capfd, platform, final):
    data=request(tmp_path,platform=platform)
    if platform is None:
        data['manifest']['config'].pop('frame_platform')
    data.update(final_frame_results=final,output_profile='report')
    result=native_unit.execute(data)
    assert 'oh_rs_analysis' not in result['analysis']
    assert 'oh_rs_analysis' not in result['receipt']['payload']
    assert 'oh_rs_frame_' not in capfd.readouterr().err
    if platform in ('harmony','all',None):
        # The common trace catalogue includes render_service since a9b790df.
        # Retiring the separate RS pipeline must not suppress this ordinary frame.
        control=request(tmp_path/'ui-only',platform=platform,main=False)
        control.update(final_frame_results=final,output_profile='report')
        ui=native_unit.execute(control)['analysis']
        assert ui['frame_inventory']['frame_count']==2
        assert ui['frame_inventory']['observed_anomaly_frame_count']==0
        assert ui['findings']==[]
        inventory=result['analysis']['frame_inventory']
        assert inventory['frame_count']==ui['frame_inventory']['frame_count']+1
        assert inventory['observed_anomaly_frame_count']==1
        rs,=result['analysis']['findings']
        assert rs['thread_name']=='render_service' and rs['thread_id']==300
        assert rs['scope']['vsync_id']==99 and rs['analysis_purpose']=='frame_root_cause'
        assert rs['frame_attribution']['domain']=='rs'
        assert rs['frame_attribution']['duration_us']==56000


def test_ui_anomaly_keeps_its_root_and_fact_recovery_without_rs_population(tmp_path,capfd):
    data=request(tmp_path,ui_duration=.04)
    first=native_unit.execute(data)
    data['input_assets']=first['continuation']['assets']
    restored=native_unit.execute(data)
    assert first['analysis']['findings']
    assert restored['analysis']['metrics']==first['analysis']['metrics']
    inventories=[copy.deepcopy(result['analysis']['frame_inventory']) for result in (first,restored)]
    for inventory,expected in zip(inventories,('saved','reused')):
        for source in inventory['source_fact_inventory']:
            assert source['source_diagnostics'].pop('recovery_status')==expected
    assert inventories[0]==inventories[1]
    def roots(result):
        return [{key:row.get(key) for key in ('observation_id','primary_conclusion',
                'oh_frame_diagnosis','native_frame_explanations')} for row in result['analysis']['findings']]
    assert roots(restored)==roots(first)
    assert 'oh_rs_analysis' not in restored['analysis']
    assert 'oh_rs_frame_' not in capfd.readouterr().err


def test_version_sources_keep_only_common_rs_findings_without_retired_receipts(tmp_path,capfd):
    data=request(tmp_path/'target')
    baseline=request(tmp_path/'baseline',source_id='baseline',side='baseline')
    data['manifest']['sources']+=baseline['manifest']['sources']
    data['input_assets']+=baseline['input_assets']
    result=native_unit.execute(data)
    frames=[f for f in result['analysis']['findings'] if f['analysis_purpose']=='frame_root_cause']
    refs=[f for f in result['analysis']['findings'] if f['analysis_purpose']=='baseline_frame_reference']
    assert [(f['side'], f['scope']['vsync_id']) for f in refs]==[('baseline',99)]
    assert sorted((f['side'],f['thread_id'],f['scope']['vsync_id']) for f in frames)==[
        ('baseline',300,99),('target',300,99)]
    assert result['analysis']['frame_inventory']['frame_count']-len(frames)==4
    assert 'oh_rs_analysis' not in result['analysis']
    assert 'oh_rs_analysis' not in result['receipt']['payload']
    assert 'oh_rs_frame_' not in capfd.readouterr().err


def test_report_ignores_retired_rs_results_in_saved_analysis(tmp_path):
    from perfsage.vnext.legacy_report_adapter import adapt
    analysis=native_unit.execute(request(tmp_path))['analysis']
    expected=adapt(analysis)
    analysis['oh_rs_analysis']={'inventory':{'frame_count':1},'frames':[{'malformed_old_frame':True}]}
    assert adapt(analysis)==expected
    assert 'oh_rs_analysis' not in expected


def test_cancelled_request_still_reports_cancellation(tmp_path):
    with pytest.raises(Exception,match='cancel'):
        native_unit.execute(request(tmp_path),cancelled=lambda:True)


@pytest.mark.parametrize('kind,mode',[('trace','present_fence'),('fence-gap','external')])
def test_fence_requests_keep_their_existing_population(tmp_path,kind,mode):
    result,_=execute(tmp_path,kind=kind,mode=mode)
    assert 'oh_rs_analysis' not in result['analysis']
