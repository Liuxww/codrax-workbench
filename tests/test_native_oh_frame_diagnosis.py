"""Source-shaped OH stage evidence through the production native ABI."""
import hashlib
from contextlib import nullcontext

import pytest

from perfsage import native_unit
from perfsage.vnext.native_execution import _request
from test_native_parallel_1_sources_scopes import _config, _source


def pipeline_request(tmp_path, *, sync=True, render_parent='RenderFrame',
                     transaction='[pid:100, index:1]', lost=False, unknown=False,
                     dependencies=False, selection='[100,1] [200,2]',
                     deferred='cache[100,1] cache[200,2]', deferred_cycles=1,
                     cache_wait_blocked=False, submit_in_ui=False, record_wakeup=True):
    events=[]
    names={100:'com.first.app',200:'com.second.app',300:'render_service',301:'UniRender'}
    cpus={tid:i for i,tid in enumerate(names)}
    def event(t,tid,payload):
        pid=300 if tid==301 else tid
        events.append((t,len(events),f'{names[tid]}-{tid} ({pid}) [{cpus[tid]:03d}] .... {t:.9f}: {payload}\n'))
    def span(tid,a,b,name):
        event(a,tid,f'print: B|{300 if tid==301 else tid}|H:{name}')
        event(b,tid,'print: E')
    for tid in names:
        if not unknown or tid!=301:
            event(.9,tid,f'sched_switch: prev_comm=swapper prev_pid=0 prev_prio=120 prev_state=R ==> next_comm={names[tid]} next_pid={tid} next_prio=120')
        # Explicit process identity is independent of scheduler coverage.
        span(tid,.91,.911,'identity')
    span(100,1.,1.1,'ReceiveVsync name:WM_100 now:1000000000 vsyncId:41')
    span(100,1.0001,1.0999,'OnVsyncEvent now:1000000000')
    span(100,1.001,1.099,'UIVsyncTask[timestamp:1000000000][vsyncID:41][instanceID:6]')
    span(100,1.002,1.024,'FlushDirtyNodeUpdate')
    span(100,1.003,1.022,'CustomNode:BuildItem Example')
    span(100,1.025,1.085,'UITaskScheduler::FlushTask')
    span(100,1.026,1.065,'FlushLayoutTask')
    span(100,1.027,1.043,'Measure[Text][self:7][parent:2]')
    span(100,1.045,1.060,'Layout[Text][self:7][parent:2]')
    span(100,1.067,1.084,'FlushRenderTask 90')
    span(100,1.068,1.082,'FrameNode[Text][id:7][parentId:2]::RenderTask')
    span(200,1.,1.004,'ReceiveVsync name:WM_200 now:1000000000 vsyncId:41')
    span(200,1.0001,1.0039,'OnVsyncEvent now:1000000000')
    span(300,1.009,1.091,'ReceiveVsync name:rs now:1009000000 vsyncId:99')
    span(300,1.010,1.090,'RSMainThread::DoComposition')
    span(300,1.012,1.042,'RSMainThread::ProcessCommandUni '+selection)
    span(300,1.013,1.025,transaction)
    span(300,1.026,1.035,'[pid:200, index:2]')
    span(300,1.044,1.070,'QuickPrepareSurfaceRenderNode nodeId[429496729601]')
    span(300,1.071,1.080,'Animate [nodeSize, totalAnimationSize] is [1, 2]')
    if sync:
        span(301,1.1,1.180,render_parent)
        span(301,1.101,1.130,'Sync')
        span(301,1.131,1.132,'UnlockMainThread')
    span(301,1.135,1.148,'Render vsyncId: 99')
    span(301,1.136,1.147,'RSSurfaceRenderNodeDrawable::OnDraw[app](0, 0, 2, 2), id:1')
    span(301,1.140,1.145,'RSSurfaceRenderNodeDrawable::OnDraw[hidden](0, 0, 2, 2) occlusion skip, id:2')
    if dependencies:
        span(100,1.005 if submit_in_ui else .94,1.006 if submit_in_ui else .941,
             'MarshRSTransactionData transactionFlag:[100,1] timestamp:940000000')
        span(200,.942,.943,'MarshRSTransactionData transactionFlag:[200,2] timestamp:942000000')
        for cycle in range(deferred_cycles):
            offset=.02*cycle
            span(300,.959+offset,.969+offset,f'ReceiveVsync name:rs now:{959000000+20000000*cycle} vsyncId:{97+cycle}')
            span(300,.960+offset,.968+offset,'RSMainThread::DoComposition')
            span(300,.961+offset,.967+offset,'RSMainThread::ProcessCommandUni '+deferred)
        span(301,1.1362,1.1385,'RSSubThread::DrawableCache [surface] id:[429496729601]')
        span(301,1.137,1.138,'RsSubThreadCache::SubDraw[surface] 429496729601, w:2.0 h:2.0, isHigh:0')
        span(301,1.1388,1.1392,'HandleSubThreadNode wait 0 429496729601')
        span(301,1.1393,1.1395,'HandleSubThreadNode wait 1 429496729601')
        if cache_wait_blocked:
            event(1.13885,301,'sched_switch: prev_comm=UniRender prev_pid=301 prev_prio=120 prev_state=S ==> next_comm=swapper next_pid=0 next_prio=120')
            if record_wakeup:
                event(1.13915,300,'sched_wakeup: comm=UniRender pid=301 prio=120 target_cpu=3')
            event(1.13915,301,'sched_switch: prev_comm=swapper prev_pid=0 prev_prio=120 prev_state=R ==> next_comm=UniRender next_pid=301 next_prio=120')
    if sync and not unknown:
        event(1.105,301,'sched_switch: prev_comm=UniRender prev_pid=301 prev_prio=120 prev_state=S ==> next_comm=swapper next_pid=0 next_prio=120')
        if record_wakeup:
            event(1.125,300,'sched_wakeup: comm=UniRender pid=301 prio=120 target_cpu=3')
        event(1.125,301,'sched_switch: prev_comm=swapper prev_pid=0 prev_prio=120 prev_state=R ==> next_comm=UniRender next_pid=301 next_prio=120')
    for tid in names:
        if not unknown or tid!=301:
            event(1.3,tid,f'sched_switch: prev_comm={names[tid]} prev_pid={tid} prev_prio=120 prev_state=S ==> next_comm=swapper next_pid=0 next_prio=120')
    path=tmp_path/'pipeline.ftrace'
    path.write_text(('# LOST 2 EVENTS\n' if lost else '')+''.join(e[2] for e in sorted(events)),encoding='utf8')
    source=_source('target',path,platform='openharmony',sha256=hashlib.sha256(path.read_bytes()).hexdigest())
    config=_config();config['frame_platform']='harmony'
    request=_request(dict(run_id='oh-pipeline',config=config,sources=[source],metrics=[],local_scopes=[]),
                     'oh-pipeline','oh-pipeline',native_unit.implementation_identity())
    request['input_assets']=[dict(source,cache_directory=str(tmp_path/'facts'))]
    return request


def execute(tmp_path,**options):
    return native_unit.execute(pipeline_request(tmp_path,**options))


def partitions(diagnosis):
    for state,total in diagnosis['states_ns'].items():
        assert sum(p['exclusive_states_ns'][state] for p in diagnosis['stages'])==total
        assert (sum(a['states_ns'][state] for a in diagnosis['application_contributions'])+
                diagnosis['shared_states_ns'][state]+diagnosis['unattributed_states_ns'][state])==total


def test_ui_stages_preserve_ui_statistics_and_primary(tmp_path):
    analysis=execute(tmp_path)['analysis']
    assert analysis['frame_inventory']['frame_count']==2
    assert analysis['frame_inventory']['observed_anomaly_frame_count']==1
    finding,=analysis['findings']
    d=finding['oh_frame_diagnosis'];partitions(d)
    assert d['primary_unchanged'] and d['domain']=='ui'
    phases={p['id'] for p in d['stages']}
    assert {'oh_ui_build_execution','oh_ui_layout_execution','oh_ui_render_task_execution'}<=phases
    assert d['queue_observations'][0]['queued_roots']=='90'
    assert d['queue_observations'][0]['executed_node_count_claim'] is False
    assert {n['kind'] for n in d['node_observations']}=={'measure','layout','render'}
    assert finding['primary_conclusion']['impact_duration_ns']>0
    assert any(c['root_cause_id']=='oh_ui_build_execution' for c in finding['native_frame_explanations'])


def test_rs_sync_is_detected_even_when_render_itself_is_short(tmp_path):
    rs=execute(tmp_path)['analysis']['oh_rs_analysis']
    frame,=rs['frames'];finding=next(f for f in frame['findings'] if f['frame_role']=='rs_render')
    assert finding['duration_ns']==80_000_000
    assert next(s for s in frame['stages'] if s['role']=='rs_render')['stage_name']=='H:RenderFrame'
    d=finding['oh_frame_diagnosis'];partitions(d)
    sync=next(p for p in d['stages'] if p['id']=='oh_rs_sync_execution')
    assert sync['exclusive_states_ns']['sleep']==20_000_000
    assert any(c['root_cause_id']=='oh_rs_sync_execution_wait' for c in finding['native_frame_explanations'])
    assert d['presentation_claim'] is False


def test_transaction_contributions_require_actual_matching_handling_scopes(tmp_path):
    frame,=execute(tmp_path)['analysis']['oh_rs_analysis']['frames']
    finding=next(f for f in frame['findings'] if f['frame_role']=='rs_main')
    d=finding['oh_frame_diagnosis'];partitions(d)
    assert {a['process_id']:a['states_ns']['running'] for a in d['application_contributions']}=={
        100:12_000_000,200:9_000_000}
    assert d['shared_states_ns']['running']>0 and d['unattributed_states_ns']['running']>0
    assert all(a['delay_owner_claim'] is False for a in d['application_contributions'])


@pytest.mark.parametrize('transaction',['[pid:100, index:-1]','[pid:100, index:4294967297]',
                                         '[pid:100, index:3]','[pid:999, index:1]'])
def test_malformed_truncated_or_unmatched_transaction_remains_unattributed(tmp_path,transaction):
    frame,=execute(tmp_path,transaction=transaction)['analysis']['oh_rs_analysis']['frames']
    d=next(f for f in frame['findings'] if f['frame_role']=='rs_main')['oh_frame_diagnosis']
    partitions(d)
    assert {a['process_id'] for a in d['application_contributions']}=={200}


def test_time_nearby_sync_without_renderframe_parent_is_not_attached(tmp_path):
    frame,=execute(tmp_path,render_parent='UnrelatedTask')['analysis']['oh_rs_analysis']['frames']
    assert {f['frame_role'] for f in frame['findings']}=={'rs_main'}
    assert next(s for s in frame['stages'] if s['role']=='rs_render')['end_ns']-next(
        s for s in frame['stages'] if s['role']=='rs_render')['start_ns']==13_000_000


def test_capture_loss_does_not_publish_confirmed_stage_explanations(tmp_path):
    analysis=execute(tmp_path,lost=True)['analysis']
    for finding in analysis['findings']+analysis['oh_rs_analysis']['frames'][0]['findings']:
        assert finding['oh_frame_diagnosis']['status']=='partial'
        assert not any(c.get('source')=='deterministic_oh_frame_stage' and c.get('status')=='supported'
                       for c in finding['native_frame_explanations'])


def test_unknown_scheduler_is_not_replaced_with_wall_time_cpu(tmp_path):
    frame,=execute(tmp_path,unknown=True)['analysis']['oh_rs_analysis']['frames']
    finding=next(f for f in frame['findings'] if f['frame_role']=='rs_render')
    d=finding['oh_frame_diagnosis'];partitions(d)
    assert d['status']=='partial' and d['states_ns']['running']==0
    assert d['states_ns']['unknown']==80_000_000


def test_report_keeps_rs_stage_explanations_and_measured_contributions(tmp_path):
    from perfsage.vnext.legacy_report_adapter import adapt
    from perfsage.reporting import ReportRenderer
    report=adapt(execute(tmp_path)['analysis'])
    stages=report['oh_rs_analysis']['cards'][0]['rs_stages']
    assert all(stage['oh_frame_diagnosis'] for stage in stages)
    assert any(stage['oh_frame_diagnosis']['application_contributions'] for stage in stages)
    assert any(len(stage['target']['analysis_results'])>1 for stage in stages)
    html=''.join(ReportRenderer().chunks(report,scratch_dir=tmp_path))
    assert '排他阶段计量' in html and '事务处理贡献' in html


def test_fact_reopen_preserves_stage_measurements_and_sender_contributions(tmp_path):
    data=pipeline_request(tmp_path,dependencies=True)
    first=native_unit.execute(data)
    data['input_assets']=first['continuation']['assets']
    second=native_unit.execute(data)
    def diagnoses(result):
        a=result['analysis']
        return [f['oh_frame_diagnosis'] for f in a['findings']]+[
            f['oh_frame_diagnosis'] for frame in a['oh_rs_analysis']['frames'] for f in frame['findings']]
    assert diagnoses(first)==diagnoses(second)


def test_saved_native_unit_reduction_keeps_stage_evidence(tmp_path):
    from perfsage.vnext.native_checkpoints import _save_outcome
    from perfsage.vnext.native_execution import _reduce
    data=pipeline_request(tmp_path,dependencies=True);out=native_unit.execute(data)
    (tmp_path/'units').mkdir()
    reference=_save_outcome(tmp_path/'units',data,out,lambda:nullcontext(),lambda:False)
    reduced=_reduce(data['manifest'],[reference],'oh-pipeline',native_unit.implementation_identity(),cancelled=lambda:False)
    assert reduced['findings'][0]['oh_frame_diagnosis']==out['analysis']['findings'][0]['oh_frame_diagnosis']
    original=[f for frame in out['analysis']['oh_rs_analysis']['frames'] for f in frame['findings']]
    restored=[f for frame in reduced['oh_rs_analysis']['frames'] for f in frame['findings']]
    assert original and all(f['oh_frame_diagnosis']['dependency_chains'] for f in original)
    assert [f['oh_frame_diagnosis'] for f in restored]==[f['oh_frame_diagnosis'] for f in original]


def test_dependency_facts_link_exact_transactions_and_keep_uifirst_generation_unknown(tmp_path):
    result=execute(tmp_path,dependencies=True)['analysis']
    # The extra prior composition is independently counted on the RS side.
    assert result['frame_inventory']['frame_count']==2
    assert result['frame_inventory']['observed_anomaly_frame_count']==1
    frames=result['oh_rs_analysis']['frames']
    main=next(f for frame in frames for f in frame['findings'] if f['frame_role']=='rs_main')
    chains=main['oh_frame_diagnosis']['dependency_chains']
    assert len(chains['transaction_chains'])==2
    assert {t['application']['process_id'] for t in chains['transaction_chains']}=={100,200}
    assert all(t['status']=='linked_partial' for t in chains['transaction_chains'])
    assert len(chains['cross_frame_propagation'])==2
    assert all(not p['blocking_predecessor_claim'] for p in chains['cross_frame_propagation'])
    render=next(f for frame in frames for f in frame['findings'] if f['frame_role']=='rs_render')
    cache=render['oh_frame_diagnosis']['dependency_chains']['uifirst_observations']
    assert next(c for c in cache if c['role']=='subdraw')['relations']
    assert {c['wait_branch'] for c in cache if c['role']=='cache_wait_branch'}=={
        'wait_path_requested','skip_without_wait'}
    assert all(c['generation_status']=='not_recorded' and not c['cross_frame_producer_claim'] for c in cache)


def test_dependency_collection_does_not_change_ui_metrics_or_primary(tmp_path):
    baseline=tmp_path/'baseline';baseline.mkdir()
    enriched=tmp_path/'enriched';enriched.mkdir()
    before=execute(baseline)['analysis'];after=execute(enriched,dependencies=True)['analysis']
    # These inputs deliberately contain different numbers of evidence events;
    # raw source_fact_inventory is not a UI frame statistic. Exact inventory
    # compatibility is separately checked with old/new libraries on ONE Trace.
    ui_stats=lambda a:{k:v for k,v in a['frame_inventory'].items() if k!='source_fact_inventory'}
    assert ui_stats(before)==ui_stats(after)
    assert [s['application_frame_count'] for s in before['frame_inventory']['source_fact_inventory']]==[
        s['application_frame_count'] for s in after['frame_inventory']['source_fact_inventory']]
    assert before['metrics']==after['metrics']
    def original_primary(analysis):
        return [{k:v for k,v in f['primary_conclusion'].items()
                 if k in {'id','cause','name','root_cause','root_cause_id','impact_duration_ns','impact_duration_ms','mechanism'}}
                for f in analysis['findings']]
    assert original_primary(before)==original_primary(after)


def test_native_dependency_multi_application_and_unknown_sender_are_separate(tmp_path):
    result=execute(tmp_path,dependencies=True,selection='[100,1] [200,2] [900,3]',
                   deferred='cache[100,1] cache[200,2] cache[900,3]')['analysis']
    frame=next(f for f in result['oh_rs_analysis']['frames'] if f['findings'])
    association=frame['application_association']
    assert association['status']=='multiple_applications'
    assert {a['process_id'] for a in association['applications']}=={100,200}
    assert association['unresolved_transaction_sources']==1
    main=next(f for f in frame['findings'] if f['frame_role']=='rs_main')
    chains=main['oh_frame_diagnosis']['dependency_chains']
    unknown,=[t for t in chains['transaction_chains'] if t['identity']['sender_pid']==900]
    assert unknown['application']=={'status':'unknown','process_id':None}
    assert unknown['status']=='unresolved' and not unknown['edges']
    assert {p['application']['process_id'] for p in chains['cross_frame_propagation']}=={100,200}


def test_native_uifirst_blocked_intersection_is_not_producer_or_delay_ownership(tmp_path):
    result=execute(tmp_path,dependencies=True,cache_wait_blocked=True)['analysis']
    render=next(f for frame in result['oh_rs_analysis']['frames'] for f in frame['findings']
                if f['frame_role']=='rs_render')
    cache=render['oh_frame_diagnosis']['dependency_chains']['uifirst_observations']
    wait,=[c for c in cache if c['role']=='cache_wait_branch' and not c['can_skip_wait']]
    skip,=[c for c in cache if c['role']=='cache_wait_branch' and c['can_skip_wait']]
    assert wait['scheduler_observation']['observed_blocked_ns']==300_000
    assert skip['scheduler_observation']['observed_blocked_ns']==0
    assert not wait['blocked_duration_claim'] and not wait['cross_frame_producer_claim']
    assert wait['application_status']=='unknown'


def test_native_transaction_deferral_propagates_across_two_actual_compositions(tmp_path):
    result=execute(tmp_path,dependencies=True,deferred_cycles=2)['analysis']
    main=next(f for frame in result['oh_rs_analysis']['frames'] for f in frame['findings']
              if f['frame_role']=='rs_main')
    propagation=main['oh_frame_diagnosis']['dependency_chains']['cross_frame_propagation']
    assert len(propagation)==2 and all(len(p['deferred_in'])==2 for p in propagation)
    for p in propagation:
        assert len({r['composition_call'] for r in p['deferred_in']})==2
        assert p['deferred_in'][-1]['end_ns']<=p['selected_in']['start_ns']
        assert not p['sustained_queue_backlog_claim'] and not p['blocking_predecessor_claim']


def test_native_transaction_skip_does_not_become_cross_frame_propagation(tmp_path):
    result=execute(tmp_path,dependencies=True,selection='skip to[100,1] [200,2]')['analysis']
    main=next(f for frame in result['oh_rs_analysis']['frames'] for f in frame['findings']
              if f['frame_role']=='rs_main')
    chains=main['oh_frame_diagnosis']['dependency_chains']
    assert {p['identity']['sender_pid'] for p in chains['cross_frame_propagation']}=={200}
    skipped=next(t for t in chains['transaction_chains'] if t['identity']['sender_pid']==100)
    assert skipped['index_skip_observations']==1 and skipped['status']=='unresolved'


def test_native_ui_submission_links_to_rs_without_merging_frame_domains(tmp_path):
    result=execute(tmp_path,dependencies=True,submit_in_ui=True,deferred_cycles=0)['analysis']
    ui,=result['findings']
    chains=ui['oh_frame_diagnosis']['dependency_chains']
    transaction,=chains['transaction_chains']
    assert transaction['application']['process_id']==100 and transaction['status']=='linked_partial'
    edge,=transaction['edges']
    assert edge['from']['thread_id']==100 and edge['to']['thread_id']==300
    assert not edge['blocked_duration_claim'] and transaction['context_only']
    assert ui['oh_frame_diagnosis']['domain']=='ui'
    assert result['frame_inventory']['frame_count']==2
    assert result['oh_rs_analysis']['inventory']['frame_count']==1


def test_missing_wakeup_keeps_wait_time_unknown(tmp_path):
    result=execute(tmp_path,dependencies=True,cache_wait_blocked=True,record_wakeup=False)['analysis']
    render=next(f for frame in result['oh_rs_analysis']['frames'] for f in frame['findings']
                if f['frame_role']=='rs_render')
    d=render['oh_frame_diagnosis']
    assert d['status']=='partial'
    assert next(s for s in d['stages'] if s['id']=='oh_rs_sync_execution')['exclusive_states_ns']['unknown']==20_000_000
    wait=next(w for w in d['dependency_chains']['uifirst_observations']
              if w['role']=='cache_wait_branch' and not w['can_skip_wait'])
    assert wait['scheduler_observation']['observed_blocked_ns']==0
    assert not wait['blocked_duration_claim']
