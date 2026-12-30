import json
from pathlib import Path
from types import SimpleNamespace

import pytest
from perfsage import native_unit
from perfsage.vnext.summary_publication import SummaryPublication
from perfsage.vnext.tasks import task_progress


def test_startup_names_share_one_serialization_on_filesystems_without_links(tmp_path,monkeypatch):
    from contextlib import nullcontext
    from perfsage.vnext import run_publication
    writes=[]
    save=run_publication.atomic_json
    def record(path,*args,**kwargs):
        writes.append(path.name)
        save(path,*args,**kwargs)
    def unsupported(*args):
        raise OSError('hard links unavailable')
    monkeypatch.setattr(run_publication,'atomic_json',record)
    monkeypatch.setattr(run_publication.os,'link',unsupported)
    monkeypatch.setattr(run_publication,'render_mode_report',lambda root,*args:(root/'report.html').write_text('ready'))
    run_publication.publish_mode_result(tmp_path,dict(status='succeeded'),'startup',nullcontext,
        lambda:False,result_names=('analysis.json','result.json'))
    assert writes==['analysis.json']
    assert (tmp_path/'analysis.json').read_bytes()==(tmp_path/'result.json').read_bytes()


def _version_retry_fixture(tmp_path):
    from perfsage.vnext.contracts import stable_id
    from perfsage.vnext.importer import digest
    from perfsage.vnext.summary_trace_intervals import version_frame_results
    run,saved=_saved_summary_fixture(tmp_path)
    analysis=dict(status='succeeded',retained_statistics=[dict(count=2)],
        comparison_coverage=dict(executions=[dict(execution_id='internal-id',execution_label='old label',target_frames=2)]),
        frame_comparisons=[dict(comparison_id='saved-pair',status='succeeded',answer_markdown='unchanged Codrax answer')])
    row=dict(app_name='app',test_scene_name='case',atom_scene_operation='op',agent_analysis=analysis)
    saved['overview']['operation_comparison']['rows']=[row]
    saved['overview']['agent_version_summary']=dict(status='succeeded',synthesis_status='partial')
    from perfsage.vnext.result_store import write_result
    write_result(run/'analysis.json',saved)
    directory=run/'operation-summaries'/'version-investigation-old';directory.mkdir(parents=True)
    facts=directory/'input.jsonl';facts.write_text(json.dumps(dict(analysis_fingerprint='frozen'))+'\n',encoding='utf8')
    request=dict(run_id=run.name,analysis_task='version_investigation_summary',input_sha256=digest(facts),input_record_count=1,
        operation_summaries=[dict(operation_id=stable_id('operation',('app','case','op')),
            frame_results=version_frame_results(analysis['frame_comparisons']),
            auxiliary_statistics=analysis['retained_statistics'],execution_coverage=analysis['comparison_coverage'])])
    (directory/'request.json').write_text(json.dumps(request),encoding='utf8')
    return run,saved,directory


def test_cleanup_preserves_frozen_version_retry_inputs(tmp_path):
    from perfsage.result_retention import clean_completed_run
    from perfsage.vnext.result_store import write_result
    from perfsage.vnext.summary_publication import version_summary_retry_input
    run,saved,packet=_version_retry_fixture(tmp_path)
    summaries=packet.parent
    work=summaries/'version-input.jsonl'
    work.write_bytes(b'duplicate')
    guest=run/'platforms'/'guest'/'operation-summaries';guest.mkdir(parents=True)
    (guest/'input-op.jsonl').write_bytes(b'intermediate')
    frame_report=summaries/'operation-summary-op'/'frames'/'attempt-1'/'report.html'
    frame_report.parent.mkdir(parents=True)
    frame_report.write_bytes(b'published frame answer')
    frame_json=frame_report.with_name('investigation.json')
    frame_json.write_bytes(b'{}')
    frame=saved['overview']['operation_comparison']['rows'][0]['agent_analysis']['frame_comparisons'][0]
    frame.update(report={'html_path':str(frame_report)},investigation_json_path=str(frame_json))
    write_result(run/'analysis.json',saved)
    proof=version_summary_retry_input(run)
    assert proof is not None

    receipt=clean_completed_run(run,'completed')
    assert set(receipt['removed'])=={'operation-summaries/version-input.jsonl',
                                    'platforms/guest/operation-summaries/input-op.jsonl'}
    assert not work.exists() and not (guest/'input-op.jsonl').exists()
    assert frame_report.read_bytes()==b'published frame answer' and frame_json.read_bytes()==b'{}'
    assert version_summary_retry_input(run)==proof


@pytest.mark.parametrize('damage',['none','low','complete','frame','facts','run','missing_receipt','stats'])
def test_version_retry_requires_saved_failure_and_unchanged_material(tmp_path,damage):
    from perfsage.vnext.summary_publication import version_summary_retry_input
    from perfsage.vnext.result_store import write_result
    run,saved,directory=_version_retry_fixture(tmp_path)
    if damage=='low':
        manifest=json.loads((run/'import.json').read_text('utf8'));manifest['config']['analysis_intensity']='low'
        (run/'import.json').write_text(json.dumps(manifest),encoding='utf8')
    if damage=='complete':saved['overview']['agent_version_summary']=dict(status='succeeded')
    if damage=='frame':saved['overview']['operation_comparison']['rows'][0]['agent_analysis']['frame_comparisons'][0]['answer_markdown']='changed'
    if damage=='facts':(directory/'input.jsonl').write_text('changed',encoding='utf8')
    if damage=='run':saved['run_id']='other'
    if damage=='missing_receipt':(directory/'request.json').unlink()
    if damage=='stats':saved['overview']['operation_comparison']['rows'][0]['agent_analysis']['retained_statistics'][0]['count']=99
    write_result(run/'analysis.json',saved)
    assert bool(version_summary_retry_input(run)) is (damage=='none')
    assert bool(version_summary_retry_input(run,replay=True)) is (damage in ('none','complete'))


def test_version_retry_preserves_ordered_phase_points_across_json(tmp_path):
    from perfsage.vnext.result_store import write_result
    from perfsage.vnext.summary_publication import version_summary_retry_input
    from perfsage.vnext.version_summary import _saved_findings

    run,saved,directory=_version_retry_fixture(tmp_path)
    row=saved['overview']['operation_comparison']['rows'][0]
    phase=dict(id='layout_to_draw',rows=[dict(target_frame='target-0',status='measured',
        focal=dict(start_point='layout',end_point='draw'),duration=dict(delta_ns=2000000),
        scheduler=dict(running_ns=dict(delta_ns=1000000)))])
    row['operation_evidence']=dict(execution_flow=dict(executions=[]),
                                   comparison_ledger=dict(frame_milestones=[phase]))
    write_result(run/'analysis.json',saved)
    path=directory/'request.json'
    request=json.loads(path.read_text('utf8'))
    request['version_two_step']=True
    request['operation_summaries'][0].update(operation_findings=_saved_findings(row),
        operation_behavior=[],frame_results=[])
    path.write_text(json.dumps(request),encoding='utf8')

    assert version_summary_retry_input(run)
    assert version_summary_retry_input(run,replay=True)
    request['operation_summaries'][0]['operation_findings'][0]['phase_points']=['draw','layout']
    path.write_text(json.dumps(request),encoding='utf8')
    assert version_summary_retry_input(run) is None
    assert version_summary_retry_input(run,replay=True) is None


def test_version_retry_skips_incomplete_new_receipt_and_ignores_only_execution_label(tmp_path):
    from perfsage.vnext.summary_publication import version_summary_retry_input
    from perfsage.vnext.result_store import write_result
    run,saved,_=_version_retry_fixture(tmp_path)
    (run/'operation-summaries'/'version-investigation-zzzz-incomplete').mkdir()
    coverage=saved['overview']['operation_comparison']['rows'][0]['agent_analysis']['comparison_coverage']
    coverage['executions'][0]['execution_label']='未提供'
    write_result(run/'analysis.json',saved)
    assert version_summary_retry_input(run)
    coverage['executions'][0]['execution_id']='different-internal-id'
    write_result(run/'analysis.json',saved)
    assert version_summary_retry_input(run) is None


@pytest.mark.parametrize('status',['failed','cancelled','succeeded'])
def test_version_retry_never_requires_frame_success(tmp_path,status):
    from perfsage.vnext.summary_publication import version_summary_retry_input
    from perfsage.vnext.result_store import write_result
    run,saved,directory=_version_retry_fixture(tmp_path)
    frame=saved['overview']['operation_comparison']['rows'][0]['agent_analysis']['frame_comparisons'][0]
    frame.update(status=status,answer_markdown='',error='saved failure or missing answer')
    request=json.loads((directory/'request.json').read_text('utf8'))
    request['operation_summaries'][0]['frame_results'][0].update(status=status,answer_markdown='',error=frame['error'])
    (directory/'request.json').write_text(json.dumps(request),encoding='utf8')
    write_result(run/'analysis.json',saved)
    assert version_summary_retry_input(run)


@pytest.mark.parametrize('policy',[None,'previous-policy','current'])
def test_explicit_version_retry_allows_superseded_rollup_policy_only(tmp_path,policy):
    from perfsage.vnext.summary_agent import OPERATION_ROLLUP_POLICY
    from perfsage.vnext.summary_publication import version_summary_retry_input
    from perfsage.vnext.result_store import write_result
    run,saved,_=_version_retry_fixture(tmp_path)
    saved['overview']['agent_version_summary']=dict(status='succeeded',
        input_coverage='saved_operation_statistics_and_codrax_results',
        operation_rollup_policy=OPERATION_ROLLUP_POLICY if policy=='current' else policy)
    write_result(run/'analysis.json',saved)
    assert bool(version_summary_retry_input(run)) is (policy!='current')


@pytest.mark.parametrize('has_baseline',[True,False])
def test_version_without_operation_answers_reports_scope_without_model_or_fake_codrax(tmp_path,monkeypatch,has_baseline):
    from perfsage.vnext import version_summary,summary_agent
    run,saved=_saved_summary_fixture(tmp_path)
    saved['report_layout']['has_baseline']=has_baseline
    manifest=json.loads((run/'import.json').read_text('utf8'))
    facts=tmp_path/'version-input.jsonl';facts.write_text('{}\n',encoding='utf8')
    def forbidden(*a,**k):raise AssertionError('no operation answers must not dispatch a model or Codrax')
    monkeypatch.setattr(summary_agent,'invoke_summary',forbidden)
    result=version_summary._add_investigation(SimpleNamespace(manifest=manifest),saved,(facts,1),{})
    summary=result['overview']['agent_version_summary']
    assert summary['status']=='succeeded' and summary['generation_mode']=='no_operation_investigations'
    assert summary['investigated_operation_count']==0
    assert '<h3>丢帧统计</h3>' in summary['html']
    assert '本轮没有已保存的操作调查结果' not in summary['html']
    assert '目标丢帧 2' in summary['html'] and ('基线丢帧 1' in summary['html']) is has_baseline
    assert '不能据此判断没有性能问题' not in summary['html']
    assert 'agent_version_summary' not in saved['overview']
    assert facts.read_text('utf8')=='{}\n'


def test_cancel_after_reprojection_pending_snapshot_still_has_valid_version_retry_proof(tmp_path,monkeypatch):
    from contextlib import nullcontext
    from perfsage.vnext import summary_publication,summary_framewise,run_publication,version_summary
    from perfsage.vnext.result_store import write_result,read_result
    run,saved,_=_version_retry_fixture(tmp_path);stopped=[]
    analysis=saved['overview']['operation_comparison']['rows'][0]['agent_analysis']
    analysis['summary_architecture']='langchain-framewise-codrax/1'
    context=SimpleNamespace(run=run,manifest=json.loads((run/'import.json').read_text('utf8')),
        summary_observer=None,publication_guard=nullcontext)
    def project(directory,manifest,analysis,**kwargs):
        import copy
        projected=copy.deepcopy(analysis)
        projected['comparison_coverage']['executions'][0]['execution_label']='未提供'
        return projected
    monkeypatch.setattr(summary_framewise,'reproject_saved_operation',project)
    monkeypatch.setattr(version_summary,'add_investigation',lambda *a,**k:pytest.fail('cancelled pending snapshot invoked LLM'))
    def persist(context,validated,**kwargs):
        assert validated.result['overview']['agent_version_summary']['status']=='pending'
        assert '结论生成中' in validated.result['overview']['agent_version_summary']['html']
        write_result(run/'analysis.json',dict(validated.result,findings=list(kwargs['finding_reader']())))
        stopped.append(True)
        return validated.result
    monkeypatch.setattr(run_publication,'persist_analysis',persist)
    with pytest.raises(native_unit.NativeUnitCancelled):
        summary_publication.retry_version_summary(context,saved,saved['findings'],cancelled=lambda:bool(stopped))
    assert saved['overview']['agent_version_summary']['synthesis_status']=='partial'
    assert summary_publication.version_summary_retry_input(run)
    assert list(read_result(run/'analysis.json')['findings'])==saved['findings']


@pytest.mark.parametrize('with_focus',[False,True])
def test_explicit_version_retry_never_runs_operations_native_or_codrax(tmp_path,monkeypatch,with_focus):
    from perfsage.vnext import engine,native_checkpoints,native_execution,operation_agent_summary,version_summary,run_publication
    from perfsage.vnext.result_store import write_result
    run,saved,directory=_version_retry_fixture(tmp_path)
    if with_focus:
        from perfsage.vnext.finding_evidence import operation_key
        row=saved['overview']['operation_comparison']['rows'][0]
        saved['overview']['analysis_focus']=dict(policy='version-goal/7',custom=True,status='planned',
            questions=[dict(id='Q1',goal='count',metric='jank',topic='可比丢帧净差',markers=[],
                            operations=[operation_key(row)],explicit=True)],deferred=[],operation_limit=5,
            review=dict(version_input_id='superseded'))
        write_result(run/'analysis.json',saved)
    monkeypatch.setattr(engine,'_analysis_fingerprint',lambda *a:'frozen')
    monkeypatch.setattr(engine,'_source_snapshot_error',lambda *a:pytest.fail('saved version retry probed Trace'))
    monkeypatch.setattr(native_checkpoints,'completed_kernel_matches',lambda *a:True)
    def forbidden(*a,**k):raise AssertionError('version retry started other analysis')
    monkeypatch.setattr(native_execution,'run_trace',forbidden)
    monkeypatch.setattr(operation_agent_summary,'add_summaries',forbidden)
    monkeypatch.setattr(operation_agent_summary,'_run',forbidden)
    monkeypatch.setattr('perfsage.vnext.summary_llm.model_settings',lambda *a:{})
    calls=[]
    def version(context,result,facts,*a,**k):
        assert list(result['findings'])==saved['findings']
        assert facts[0]!=directory/'input.jsonl' and facts[0].read_bytes()==(directory/'input.jsonl').read_bytes()
        calls.append('version')
        return dict(result,overview=dict(result['overview'],agent_version_summary=dict(status='succeeded')))
    monkeypatch.setattr(version_summary,'add_investigation',version)
    def persist(context,validated,**kwargs):
        snapshot=dict(validated.result,findings=list(kwargs['finding_reader']()))
        assert snapshot['findings']==saved['findings']
        assert snapshot['overview']['operation_comparison']==saved['overview']['operation_comparison']
        write_result(run/'analysis.json',snapshot)
        return snapshot
    monkeypatch.setattr(run_publication,'persist_analysis',persist)
    result=engine._analyze_run(run,resume=True,resume_stage='version_summary_only')
    assert calls==['version'] and result['overview']['agent_version_summary']==dict(status='succeeded')
    if with_focus:
        receipt=result['overview']['analysis_focus']
        assert receipt['review']['version_input_id'] is None
        assert receipt['final'] and receipt['completion']=='open'
        assert receipt['answers'][0]['gaps']==['no_comparison']
    assert (directory/'request.json').exists()
    marker=json.loads((run/'summary-progress.json').read_text('utf8'))
    assert marker['terminal_published'] and marker['finished']==marker['total']==1


@pytest.mark.parametrize('damage',['fingerprint','kernel','missing_analysis','schema'])
def test_version_only_retry_rejects_invalid_saved_native_proof_without_fallback(tmp_path,monkeypatch,damage):
    from perfsage.vnext import engine,native_checkpoints,native_execution
    from perfsage.vnext.result_store import write_result
    run,saved,_=_version_retry_fixture(tmp_path)
    if damage=='schema':saved['frame_card_schema']='unknown';write_result(run/'analysis.json',saved)
    if damage=='missing_analysis':(run/'analysis.json').unlink()
    monkeypatch.setattr(engine,'_analysis_fingerprint',lambda *a:'changed' if damage=='fingerprint' else 'frozen')
    monkeypatch.setattr(native_checkpoints,'completed_kernel_matches',lambda *a:damage!='kernel')
    monkeypatch.setattr(native_execution,'run_trace',lambda *a,**k:pytest.fail('invalid version retry ran native fallback'))
    with pytest.raises(ValueError,match='retry proof'):engine._analyze_run(run,resume=True,resume_stage='version_summary_only')


@pytest.mark.parametrize('failure',['cancel','final_publish'])
def test_version_retry_cancel_or_final_failure_keeps_saved_conclusions(tmp_path,monkeypatch,failure):
    from perfsage.vnext import summary_publication,run_publication,version_summary
    from contextlib import nullcontext
    run,saved,directory=_version_retry_fixture(tmp_path);stopped=[]
    context=SimpleNamespace(run=run,manifest=json.loads((run/'import.json').read_text('utf8')),
        summary_observer=None,publication_guard=nullcontext)
    monkeypatch.setattr('perfsage.vnext.summary_llm.model_settings',lambda *a:{})
    def version(context,result,*a,**k):
        if failure=='cancel':stopped.append(True)
        return result
    monkeypatch.setattr(version_summary,'add_investigation',version)
    def persist(context,validated,**kwargs):
        assert list(kwargs['finding_reader']())==saved['findings']
        if kwargs.get('terminal',True):raise OSError('final report unavailable')
        return validated.result
    monkeypatch.setattr(run_publication,'persist_analysis',persist)
    error=native_unit.NativeUnitCancelled if failure=='cancel' else OSError
    with pytest.raises(error):summary_publication.retry_version_summary(context,saved,saved['findings'],cancelled=lambda:bool(stopped))
    assert (run/'report.html').read_text('utf8')=='saved native report'
    assert (directory/'request.json').exists()
    marker=json.loads((run/'summary-progress.json').read_text('utf8'))
    assert not marker.get('terminal_published') and not marker.get('summary_complete')


@pytest.mark.parametrize('resume',[False,True])
@pytest.mark.parametrize('empty,active',[('harmony','guest'),('guest','harmony')])
def test_zero_jank_platform_keeps_counts_without_dispatch(tmp_path,monkeypatch,resume,empty,active):
    from perfsage.vnext import operation_agent_summary,run_publication
    from perfsage.vnext.run_pipeline import AnalysisContext
    run,result=_saved_summary_fixture(tmp_path)
    manifest=json.loads((run/'import.json').read_text('utf8'))
    events=[];calls=[];snapshots=[]
    context=AnalysisContext(run,manifest,manifest['config'],1,'native','frozen',None,0,summary_observer=events.append)
    result['report_layout']['metric_kind']='jank'
    zero=dict(detected_frame_count=18557,overview=dict(
        version_comparison=dict(target_frame_count=0,baseline_frame_count=0,frame_count_delta=0),
        operation_comparison=dict(status='available',rows=[dict(app_name='app',test_scene_name='case',
            atom_scene_operation=str(i),target_count=0,baseline_count=0,frame_count_delta=0) for i in range(3)])))
    result['platform_reports']={empty:zero,active:dict(overview=result['overview'])}
    def summarize(selected,scoped,*,on_progress,**kwargs):
        calls.append(selected.report_platform)
        on_progress(scoped,finished=0,total=1)
        return dict(scoped,overview=dict(scoped['overview'],done=True))
    def persist(context,validated,**kwargs):
        snapshots.append(validated.result)
        return validated.result
    monkeypatch.setattr(operation_agent_summary,'add_summaries',summarize)
    monkeypatch.setattr(run_publication,'persist_analysis',persist)
    published=run_publication._publish_platform_reports(context,result,result['findings'],lambda:False,resume=resume)
    assert calls==[active]
    assert len(snapshots)==2 and all(s['platform_reports'][empty]==zero for s in snapshots)
    assert published['platform_reports'][active]['overview']['done']
    assert events[-1]['finished']==events[-1]['total']==1
    assert all(e['platform_progress']['platform']==active for e in events if 'platform_progress' in e)


@pytest.mark.parametrize('single,split',[(True,False),(False,False),(False,True)])
def test_zero_jank_report_publishes_without_summary_or_recovery(tmp_path,monkeypatch,single,split):
    from perfsage.vnext import operation_agent_summary,run_publication,summary_publication
    from perfsage.vnext.result_store import write_result
    from perfsage.vnext.run_pipeline import AnalysisContext
    run,result=_saved_summary_fixture(tmp_path)
    manifest=json.loads((run/'import.json').read_text('utf8'))
    events=[]
    context=AnalysisContext(run,manifest,manifest['config'],1,'native','frozen',None,0,summary_observer=events.append)
    result['report_layout'].update(metric_kind='jank',has_baseline=not single)
    counts=dict(target_frame_count=0)
    if not single:counts.update(baseline_frame_count=0,frame_count_delta=0)
    result['overview']['version_comparison']=counts
    if split:result['platform_reports']={k:dict(overview=result['overview']) for k in ('guest','harmony')}
    class Rows(list):
        def close(self):pass
    result['findings']=Rows()
    monkeypatch.setattr(operation_agent_summary,'add_summaries',lambda *a,**kw:pytest.fail('empty summary'))
    def persist(context,validated,**kwargs):
        assert kwargs.get('terminal',True)
        write_result(run/'analysis.json',validated.result)
        return validated.result
    monkeypatch.setattr(run_publication,'persist_analysis',persist)
    assert run_publication.publish_trace(context,result,[])==result
    assert not events
    assert not summary_publication.summary_run_pending(run)
    assert run_publication.resume_frame_investigation(context,result,result['findings'],cancelled=lambda:False)==result
    assert not events


@pytest.mark.parametrize('counts,allowed',[
    (dict(target_frame_count=0,baseline_frame_count=0),False),
    (dict(target_frame_count=0,baseline_frame_count=4),True),
    (dict(target_frame_count=4,baseline_frame_count=4),True),
    (dict(target_frame_count=0),True)])
def test_version_retry_requires_nonempty_jank_scope(tmp_path,counts,allowed):
    from perfsage.vnext.result_store import write_result
    from perfsage.vnext.summary_publication import version_summary_retry_input
    run,saved,_=_version_retry_fixture(tmp_path)
    saved['report_layout']['metric_kind']='jank'
    saved['overview']['version_comparison']=counts
    write_result(run/'analysis.json',saved)
    assert bool(version_summary_retry_input(run)) is allowed
    assert bool(version_summary_retry_input(run,replay=True)) is allowed


@pytest.mark.parametrize('platforms',[('android',),('harmony','guest')])
def test_comparison_publishes_once_per_platform_then_final(tmp_path,monkeypatch,platforms,caplog):
    from threading import Barrier
    from perfsage.vnext import operation_agent_summary,run_publication,report_publication
    from perfsage.vnext.run_pipeline import AnalysisContext
    from perfsage.vnext.result_store import read_result
    run,saved=_saved_summary_fixture(tmp_path)
    manifest=json.loads((run/'import.json').read_text('utf8'))
    events=[];renders=[];stages=[];recorded=[]
    overlap=Barrier(len(platforms),timeout=10)
    def observe(event):
        events.append(event)
        if 'platform_progress' in event:
            recorded.append(task_progress(tmp_path,'run')['platform_progress'])
    context=AnalysisContext(run,manifest,manifest['config'],1,'native','frozen',
        SimpleNamespace(stage=lambda *args,**kw:stages.append(args[1])),0,summary_observer=observe)
    class Rows(list):
        def close(self):pass
    data=dict(saved,findings=Rows(saved['findings']))
    if len(platforms)>1:
        data['platform_reports']={key:dict(overview=saved['overview']) for key in platforms}
    def render(run,result,*,output,frame_scan):
        renders.append(read_result(output/'analysis.json'))
        path=output/'report.html'
        path.write_text('revision '+str(len(renders)),encoding='utf8')
        return path
    def summarize(selected,result,*,on_progress,**kwargs):
        total=12//len(platforms)
        for i in [0,0,*range(1,total+1)]:
            updated=dict(result,overview=dict(result['overview'],done=i))
            on_progress(updated,finished=i,total=total)
            overlap.wait()
            if not selected.report_platform:
                assert events[-1]['revision']==len(renders)
                assert events[-1]['finished']==i
        return dict(updated,overview=dict(updated['overview'],final=True))
    monkeypatch.setattr(operation_agent_summary,'add_summaries',summarize)
    monkeypatch.setattr(report_publication,'render_trace_report',render)
    run_publication.publish_trace(context,data,[])
    assert len(renders)==len(platforms)+1
    assert stages.count('complete')==1 and events[-1]['terminal_published']
    assert all(row['findings']==saved['findings'] for row in renders)
    assert 'platform_progress' not in events[-1]
    final=read_result(run/'analysis.json')
    assert final==renders[-1]
    scoped=final.get('platform_reports') or {'android':final}
    assert all(row['overview']['final'] and row['overview']['done']==12//len(platforms) for row in scoped.values())
    if len(platforms)>1:
        assert list(scoped)==list(platforms)
        assert all(v['overview']['done']==0 for v in renders[1]['platform_reports'].values())
        assert recorded==[e['platform_progress'] for e in events if 'platform_progress' in e]
        for key in platforms:
            progress=[e['platform_progress'] for e in events if e.get('platform_progress',{}).get('platform')==key
                      and e['finished']==0]
            assert progress==[dict(platform=key,finished=i,total=6) for i in [0,0,*range(1,7)]]
        assert list(dict.fromkeys(e['finished'] for e in events))==[0,1,2]
        assert events[-1]['finished']==events[-1]['total']==2
    for stage in ('analysis_persistence','result_encoding','analysis_render'):
        assert caplog.text.count('stage='+stage+' ')==len(renders)


def test_platform_workers_share_source_capacity_and_keep_bindings_separate(tmp_path,monkeypatch):
    from threading import Barrier
    from perfsage import runtime_storage
    from perfsage.vnext.operation_agent_summary import operation_sources
    from perfsage.vnext.run_pipeline import AnalysisContext
    from perfsage.vnext.summary_publication import run_platform_summaries
    from perfsage.vnext.summary_sources import map_summary_queries

    config=dict(frame_platform='auto')
    manifest=dict(config=config,sources=[dict(source_id='a',path='capture')])
    admission=SimpleNamespace(capacity=4)
    context=AnalysisContext(tmp_path,manifest,config,1,'native','fixture',None,0,compute_admission=admission)
    monkeypatch.setattr(runtime_storage,'run_storage',lambda run:dict(summary_source_workers=2))
    both=Barrier(2,timeout=10)
    owners={}
    def summarize(selected,stopped):
        inputs=operation_sources(selected)
        assert inputs.compute_admission is admission
        assert inputs.configuration['frame_platform']==selected.report_platform
        owners[selected.report_platform]=inputs._source_locks['capture']
        def query(item):
            both.wait()
            assert not inputs.query_slots.acquire(blocking=False)
            both.wait()
            return item
        with inputs.cached(workers=4,reuse_facts=False):
            assert list(map_summary_queries(inputs,query,[selected.report_platform]))==[selected.report_platform]
    run_platform_summaries(context,('harmony','guest'),summarize,lambda:False)
    assert owners['harmony'] is owners['guest']
    assert config==dict(frame_platform='auto')


@pytest.mark.parametrize('failure',[RuntimeError,native_unit.NativeUnitCancelled])
def test_failed_platform_stops_sibling_before_return_and_never_seals(tmp_path,monkeypatch,failure):
    from threading import Event
    from perfsage.vnext import operation_agent_summary,run_publication
    from perfsage.vnext.run_pipeline import AnalysisContext
    from perfsage.vnext.execution_control import check_cancelled
    run,saved=_saved_summary_fixture(tmp_path)
    manifest=json.loads((run/'import.json').read_text('utf8'))
    events=[]
    context=AnalysisContext(run,manifest,manifest['config'],1,'native','fp',None,0,summary_observer=events.append)
    saved['platform_reports']={key:dict(overview=saved['overview']) for key in ('harmony','guest')}
    running=Event()
    released=Event()
    def summarize(selected,result,*,cancelled,**kwargs):
        if selected.report_platform=='harmony':
            assert running.wait(10)
            raise failure('harmony interrupted')
        running.set()
        try:
            for _ in range(1000):
                check_cancelled(cancelled)
                released.wait(.01)
            pytest.fail('sibling was not cancelled')
        finally:
            released.set()
    monkeypatch.setattr(operation_agent_summary,'add_summaries',summarize)
    monkeypatch.setattr(run_publication,'persist_analysis',lambda *a,**kw:pytest.fail('unexpected publication'))
    with pytest.raises(failure,match='harmony interrupted'):
        run_publication._publish_platform_reports(context,saved,saved['findings'],lambda:False,resume=True)
    assert released.is_set()
    assert not events[-1]['summary_complete'] and not events[-1].get('terminal_published')


def test_version_only_retries_overlap_and_merge_in_reverse_completion_order(tmp_path,monkeypatch):
    from threading import Barrier, Event
    from perfsage.vnext import run_publication,summary_publication
    from perfsage.vnext.run_pipeline import AnalysisContext
    platforms=('harmony','guest')
    saved=dict(platform_reports={key:dict(overview={}) for key in platforms})
    context=AnalysisContext(tmp_path,dict(run_id='run',config={}),{},1,'native','fp',None,0)
    pending=Barrier(2,timeout=10)
    guest_done=Event()
    snapshots=[]
    def retry(selected,result,proof,cancelled,on_pending):
        assert proof==selected.report_platform
        on_pending(dict(overview=dict(status='pending')))
        pending.wait()
        if proof=='harmony':assert guest_done.wait(10)
        return dict(overview=dict(status=proof))
    def persist(ctx,validated,*,terminal=True,**kwargs):
        reports=validated.result['platform_reports']
        status=[r['overview'].get('status') for r in reports.values()]
        snapshots.append((terminal,status))
        if status==['pending','guest']:guest_done.set()
        return validated.result
    monkeypatch.setattr(summary_publication,'version_summary_retry_input',
                        lambda *a:dict(platform_proofs={p:p for p in platforms}))
    monkeypatch.setattr(summary_publication,'_retry_saved_summary',retry)
    monkeypatch.setattr(run_publication,'persist_analysis',persist)
    summary_publication.retry_version_summary(context,saved,[],cancelled=lambda:False)
    assert len(snapshots)==5
    assert snapshots[1:]==[(False,['pending','pending']),(False,['pending','guest']),
                           (False,list(platforms)),(True,list(platforms))]


def test_operation_progress_retries_missing_first_report_and_checks_cancellation(tmp_path,monkeypatch):
    from perfsage.vnext import run_publication
    attempts=[];stop=False
    def persist(*args,**kwargs):
        attempts.append(kwargs['terminal'])
        if len(attempts)==1:raise OSError('unavailable')
    monkeypatch.setattr(run_publication,'persist_analysis',persist)
    context=SimpleNamespace(run=tmp_path,manifest=dict(run_id='run'))
    with SummaryPublication(context,{},[],lambda:stop,total=4) as publication:
        assert not publication.operation_progress({},finished=0)
        assert publication.operation_progress({},finished=1)
        assert publication.operation_progress({},finished=2)
        stop=True
        with pytest.raises(native_unit.NativeUnitCancelled):
            publication.operation_progress({},finished=3)
        stop=False
    assert attempts==[False,False]
    assert publication.state['revision']==1 and publication.state['finished']==2
    assert not publication.state.get('terminal_published')


@pytest.mark.parametrize('unit',['frames','operations','platforms'])
def test_progress_checkpoints_by_count_and_time_without_republishing(tmp_path,monkeypatch,unit):
    from perfsage.vnext import run_publication, summary_publication
    snapshots=[];renders=[];now=1.
    monkeypatch.setattr(summary_publication,'monotonic',lambda:now)
    monkeypatch.setattr(summary_publication,'save_summary_input',lambda *a,**k:snapshots.append(now))
    monkeypatch.setattr(run_publication,'persist_analysis',lambda *a,**kw:renders.append(kw['terminal']))
    context=SimpleNamespace(run=tmp_path,manifest=dict(run_id='run'))
    with SummaryPublication(context,{},[],lambda:False,total=12) as publication:
        publication.state['unit']=unit
        def update(i):
            if unit=='platforms':
                return publication.refresh(dict(platform_reports={'guest':{}}),finished=0,frame_platform='guest')
            if unit=='frames':return publication.refresh({},finished=i)
            return publication.operation_progress({},finished=i)
        for i in range(8):assert update(i)
        assert snapshots==[1.]
        now=2.
        assert update(8)
        now=122.
        assert update(9)
        assert snapshots==[1.,2.,122.]
        assert renders==[False] and publication.state['revision']==1
        assert publication.state['finished']==(0 if unit=='platforms' else 9)


def test_interleaved_frame_notifications_keep_platform_counts_and_share_stop(tmp_path,monkeypatch):
    from perfsage.vnext import run_publication
    monkeypatch.setattr(run_publication,'persist_analysis',lambda *args,**kwargs:None)
    context=SimpleNamespace(run=tmp_path,manifest=dict(run_id='run',config={}))
    reports={key:dict(overview=dict(trace_frame_analysis=dict(finished=n,total=9,deferred=0)))
             for key,n in [('harmony',2),('guest',5)]}
    result=dict(platform_reports=reports)
    with SummaryPublication(context,result,[],lambda:False,total=2) as publication:
        publication.state['unit']='platforms'
        budgets={}
        for key in reports:
            budgets[key]=publication.single_frame_budget(resume=False,platform=key)
            publication.refresh(result,finished=0,frame_platform=key)
        budgets['harmony'].notify(0,waiting=True)
        progress=publication.state['frame_progress']
        assert progress['platform']=='harmony' and progress['finished']==2
        budgets['guest'].rate_limit(3)
        progress=publication.state['frame_progress']
        assert progress['platform']=='guest' and progress['finished']==5
        assert budgets['harmony'].reason==budgets['guest'].reason=='rate_limited'


def test_interleaved_supplements_preserve_each_platform_checkpoint(tmp_path,monkeypatch):
    from perfsage.vnext import run_publication
    persisted=[]
    monkeypatch.setattr(run_publication,'persist_analysis',lambda ctx,data,**kw:persisted.append(data.result))
    context=SimpleNamespace(run=tmp_path,manifest=dict(run_id='run'))
    with SummaryPublication(context,{},[],lambda:False,total=2) as publication:
        for turn in (0,0,1,1,2,2):
            for key in ('guest','harmony'):
                receipt=dict(policy='version-goal/14',post_review=dict(admitted=['A'] if turn else []),
                             post_reviews=[{}]*turn)
                result=dict(platform_reports={key:dict(overview=dict(main_agent=receipt))})
                publication.operation_progress(result,finished=turn,platform=key,platform_index=0)
        assert publication.state['revision']==len(persisted)==6
        assert [next(iter(r['platform_reports'])) for r in persisted]==['guest','harmony']*3


@pytest.mark.parametrize('rounds',[1,2])
def test_supplement_checkpoint_is_published_once_per_platform(tmp_path,monkeypatch,rounds):
    from perfsage.vnext import run_publication
    persisted=[]
    def persist(context,analysis,**kwargs):
        assert kwargs['terminal'] is False
        persisted.append(analysis.result)
    monkeypatch.setattr(run_publication,'persist_analysis',persist)
    context=SimpleNamespace(run=tmp_path,manifest=dict(run_id='run'))
    with SummaryPublication(context,{},[],lambda:False,total=3) as publication:
        publication.state['unit']='platforms'
        for i,platform in enumerate(('harmony','guest','aosp')):
            def publish(receipt):
                key='analysis_focus' if platform=='guest' else 'main_agent'
                result=dict(platform_reports={platform:dict(overview={key:receipt})})
                return publication.operation_progress(result,finished=1,platform=platform,platform_index=i)
            assert publish(dict(selected=['A']))
            assert publish(dict(selected=['A']))
            for turn in range(rounds):
                for _ in range(3):
                    receipt=dict(selected=['A','B'],post_review=dict(admitted=['B'],finished=['A']))
                    if rounds>1:receipt.update(policy='version-goal/7',post_reviews=[{}]*(turn+1))
                    assert publish(receipt)
            assert len(persisted)==(i+1)*(rounds+1)
    assert publication.state['revision']==3*(rounds+1)


def test_intermediate_refresh_failure_keeps_analysis_and_previous_report(tmp_path,monkeypatch):
    events=[];calls=[];run=tmp_path/'run';run.mkdir()
    context=SimpleNamespace(run=run,manifest=dict(run_id='run'),summary_observer=events.append)
    def persist(context,validated,**kwargs):
        calls.append(kwargs)
        if len(calls)==2:raise OSError('/private/report path failed')
        (run/'report.html').write_text('revision '+str(len(calls)),encoding='utf8')
    monkeypatch.setattr('perfsage.vnext.run_publication.persist_analysis',persist)
    with SummaryPublication(context,{},[],lambda:False) as summary:
        summary.refresh({},finished=0,total=2)
        summary.refresh({},finished=1,total=2)
        assert (run/'report.html').read_text('utf8')=='revision 1'
        assert summary.state['revision']==1 and summary.state['refresh_error']['code']=='report_refresh_failed'
        assert '/private/' not in json.dumps(summary.state)
        summary.refresh({},finished=2,total=2)
    assert all(call['terminal'] is False for call in calls)
    assert summary.state['summary_complete'] and summary.state['revision']==2
    progress=task_progress(tmp_path,'run')
    assert progress['stage']=='summary_finalization' and progress['summary_unbounded']
    assert progress['report_available'] and progress['finished']==2


def test_summary_publication_cancellation_is_not_swallowed(tmp_path):
    context=SimpleNamespace(run=tmp_path,manifest=dict(run_id='run'),summary_observer=None)
    summary=SummaryPublication(context,{},[],lambda:True)
    with pytest.raises(native_unit.NativeUnitCancelled):summary.refresh({},finished=0)


@pytest.mark.parametrize('intensity',['low','medium','high'])
def test_native_snapshot_marks_only_scheduled_operations_without_changing_final_input(tmp_path,monkeypatch,intensity):
    import copy
    rows=[dict(app_name='app',test_scene_name='case',atom_scene_operation='op'+str(i),
        target_count=10-i,baseline_count=0,frame_count_delta=10-i) for i in range(7)]
    rows[0]['agent_analysis']=dict(status='failed',error='terminal failure')
    rows[1]['agent_analysis']=dict(status='succeeded',html='<p>original answer</p>')
    result=dict(report_layout=dict(has_baseline=True),overview=dict(operation_comparison=dict(status='available',rows=rows)))
    original=copy.deepcopy(result);snapshots=[]
    context=SimpleNamespace(run=tmp_path,manifest=dict(run_id='run',config=dict(
        report_summary_scope='version',summary_architecture='langchain-framewise-codrax/1',analysis_intensity=intensity)),summary_observer=None)
    def persist(context,validated,**kwargs):snapshots.append(validated.result)
    monkeypatch.setattr('perfsage.vnext.run_publication.persist_analysis',persist)
    SummaryPublication(context,result,[],lambda:False).refresh(result,finished=0)
    displayed=snapshots[0]['overview']['operation_comparison']['rows']
    assert result==original
    assert displayed[0]['agent_analysis']==rows[0]['agent_analysis']
    assert displayed[1]['agent_analysis']==rows[1]['agent_analysis']
    for index,row in enumerate(displayed[2:],2):
        scheduled=intensity=='high' or intensity=='medium' and index<5
        assert bool((row.get('agent_analysis') or {}).get('generation_in_progress'))==scheduled
        if scheduled:assert row['agent_analysis']['status']=='pending'
        else:assert 'agent_analysis' not in row


def test_lost_publication_lease_is_not_treated_as_refresh_fault(tmp_path,monkeypatch):
    stopped=[False]
    context=SimpleNamespace(run=tmp_path,manifest=dict(run_id='run'),summary_observer=None)
    def fail(*a,**k):
        stopped[0]=True
        raise RuntimeError('task lease superseded before publication')
    monkeypatch.setattr('perfsage.vnext.run_publication.persist_analysis',fail)
    summary=SummaryPublication(context,{},[],lambda:stopped[0])
    with pytest.raises(native_unit.NativeUnitCancelled):summary.refresh({},finished=0)
    assert 'refresh_error' not in summary.state


def test_superseded_owner_cannot_restore_summary_progress_marker(tmp_path):
    from contextlib import contextmanager
    @contextmanager
    def no_longer_owner():
        raise RuntimeError('task lease superseded before publication')
        yield
    context=SimpleNamespace(run=tmp_path,manifest=dict(run_id='run'),summary_observer=None,
        publication_guard=no_longer_owner)
    with pytest.raises(native_unit.NativeUnitCancelled):
        with SummaryPublication(context,{},[],lambda:True):pass
    assert not (tmp_path/'summary-progress.json').exists()


def test_summary_observer_failure_does_not_erase_progress(tmp_path,monkeypatch):
    def failed(state):raise RuntimeError('registry unavailable')
    context=SimpleNamespace(run=tmp_path,manifest=dict(run_id='run'),summary_observer=failed)
    monkeypatch.setattr('perfsage.vnext.run_publication.persist_analysis',lambda *a,**k:None)
    with SummaryPublication(context,{},[],lambda:False) as summary:
        summary.refresh({},finished=1,total=1)
    assert summary.state['revision']==1 and summary.state['summary_complete']


@pytest.mark.parametrize('fail_final',[False,True])
def test_terminal_summary_receipt_requires_final_report_publication(tmp_path,monkeypatch,fail_final):
    from perfsage.vnext import run_publication,version_summary,operation_agent_summary
    from perfsage.vnext.frame_card_records import SCHEMA
    class Rows(list):
        closed=False
        def close(self):self.closed=True
    rows=Rows()
    context=SimpleNamespace(run=tmp_path,manifest=dict(run_id='run',config=dict(analysis_intensity='medium')),
        summary_observer=None)
    result=dict(status='succeeded',frame_card_schema=SCHEMA,findings=rows)
    calls=[]
    def persist(context,validated,**kwargs):
        calls.append(kwargs.get('terminal',True))
        if kwargs.get('terminal',True) and fail_final:raise OSError('final disk failure')
        return validated.result
    monkeypatch.setattr(run_publication,'persist_analysis',persist)
    monkeypatch.setattr(version_summary,'_eligible',lambda *a:True)
    monkeypatch.setattr(operation_agent_summary,'add_summaries',lambda context,result,**k:dict(result,summary='complete'))
    if fail_final:
        with pytest.raises(OSError,match='final disk failure'):run_publication.publish_trace(context,result,[])
    else:assert run_publication.publish_trace(context,result,[])['summary']=='complete'
    saved=json.loads((tmp_path/'summary-progress.json').read_text('utf8'))
    assert bool(saved.get('terminal_published')) is (not fail_final)
    assert saved['summary_complete'] is (not fail_final)
    assert rows.closed and calls==[False,True]


@pytest.mark.parametrize('sealed',[False,True])
def test_resume_only_reuses_summary_after_final_publication(tmp_path,monkeypatch,sealed):
    from perfsage.result_retention import clean_completed_run
    from perfsage.vnext import engine,native_checkpoints,native_execution
    run=tmp_path/'run';run.mkdir()
    manifest=dict(run_id='run',sources=[],config={})
    saved=dict(run_id='run',status='succeeded',analysis_fingerprint='frozen')
    (run/'import.json').write_text(json.dumps(manifest),encoding='utf8')
    (run/'analysis.json').write_text(json.dumps(saved),encoding='utf8')
    (run/'report.html').write_text('previous successful native snapshot',encoding='utf8')
    (run/'summary-progress.json').write_text(json.dumps(dict(run_id='run',stage='summary_finalization',
        summary_complete=True,terminal_published=sealed)),encoding='utf8')
    frames=run/'completed-frames';frames.mkdir()
    (frames/'unit.sqlite').write_bytes(b'frame work')
    if sealed:
        clean_completed_run(run,'completed')
        assert not frames.exists()
    monkeypatch.setattr(engine,'_analysis_fingerprint',lambda *a:'frozen')
    monkeypatch.setattr(native_checkpoints,'completed_kernel_matches',lambda *a:True)
    monkeypatch.setattr('perfsage.vnext.tasks.task_execution_directory',lambda *a:run)
    calls=[]
    def resume(*a,**k):calls.append('resume');return dict(saved,resumed=True)
    monkeypatch.setattr(native_execution,'run_trace',resume)
    result=engine._analyze_run(run,resume=True)
    assert calls==([] if sealed else ['resume'])
    assert result.get('resumed',False) is (not sealed)
    marker=json.loads((run/'summary-progress.json').read_text('utf8'))
    assert marker['stage']=='native_resume' and marker['summary_unbounded'] is False
    assert marker['terminal_published'] is sealed


@pytest.mark.parametrize('initial_marker',['pending','missing','different_run'])
def test_repeated_cancelled_resumes_keep_required_summary_unfinished(tmp_path,monkeypatch,initial_marker):
    from perfsage.vnext import engine,native_checkpoints,native_execution
    from perfsage.vnext.frame_card_records import SCHEMA
    run=tmp_path/'run';run.mkdir()
    manifest=dict(run_id='run',sources=[],config=dict(analysis_intensity='medium',
        report_summary_scope='version',summary_architecture='langchain-framewise-codrax/1'))
    saved=dict(run_id='run',status='succeeded',analysis_fingerprint='frozen',frame_card_schema=SCHEMA,
        overview=dict(operation_comparison=dict(status='available',rows=[])))
    (run/'import.json').write_text(json.dumps(manifest),encoding='utf8')
    (run/'analysis.json').write_text(json.dumps(saved),encoding='utf8')
    (run/'report.html').write_text('native snapshot only',encoding='utf8')
    path=run/'summary-progress.json'
    if initial_marker!='missing':
        path.write_text(json.dumps(dict(run_id='other' if initial_marker=='different_run' else 'run',
            stage='summary_finalization',terminal_published=False,summary_unbounded=True)),encoding='utf8')
    monkeypatch.setattr(engine,'_analysis_fingerprint',lambda *a:'frozen')
    monkeypatch.setattr(native_checkpoints,'completed_kernel_matches',lambda *a:True)
    monkeypatch.setattr('perfsage.vnext.tasks.task_execution_directory',lambda *a:run)
    calls=[]
    def resume(*a,**k):
        calls.append('saved summary resume')
        raise native_unit.NativeUnitCancelled('cancel during saved summary resume')
    def forbidden(*a,**k):raise AssertionError('summary resume restarted native continuation')
    monkeypatch.setattr(engine,'publish_trace',resume)
    monkeypatch.setattr(native_execution,'run_trace',forbidden)
    for _ in range(2):
        with pytest.raises(engine.AnalysisCancelled,match='saved summary resume'):
            engine._analyze_run(run,resume=True)
        marker=json.loads(path.read_text('utf8'))
        assert marker['run_id']=='run' and marker['terminal_published'] is False
        assert marker['stage']=='native_resume' and marker['summary_unbounded'] is False
        assert task_progress(tmp_path,'run').get('summary_unbounded') is not True
    assert calls==['saved summary resume','saved summary resume']
    assert json.loads((run/'analysis.json').read_text('utf8'))==saved


@pytest.mark.parametrize('level,eligible,marker_kind,capture',[
    ('medium',True,'complete',False),('low',True,'pending',False),
    ('medium',False,'missing',False),('medium',True,'pending',True),
])
def test_summary_receipt_does_not_disable_valid_native_fast_resume(tmp_path,monkeypatch,level,eligible,marker_kind,capture):
    from perfsage.vnext import engine,native_checkpoints,native_execution
    from perfsage.vnext.frame_card_records import SCHEMA
    run=tmp_path/'run';run.mkdir()
    manifest=dict(run_id='run',sources=[],config=dict(analysis_intensity=level,
        report_summary_scope='version',summary_architecture='langchain-framewise-codrax/1'))
    saved=dict(run_id='run',status='succeeded',analysis_fingerprint='frozen',
        overview=dict(operation_comparison=dict(status='available',rows=[])))
    if eligible:saved['frame_card_schema']=SCHEMA
    (run/'import.json').write_text(json.dumps(manifest),encoding='utf8')
    (run/'analysis.json').write_text(json.dumps(saved),encoding='utf8')
    (run/'report.html').write_text('published report',encoding='utf8')
    if marker_kind!='missing':
        (run/'summary-progress.json').write_text(json.dumps(dict(run_id='run',terminal_published=marker_kind=='complete')),
            encoding='utf8')
    monkeypatch.setattr(engine,'_analysis_fingerprint',lambda *a:'frozen')
    monkeypatch.setattr(engine,'_has_single_case_receipt',lambda *a:True)
    monkeypatch.setattr(native_checkpoints,'completed_kernel_matches',lambda *a:True)
    def forbidden(*a,**k):raise AssertionError('valid completed analysis restarted native execution')
    monkeypatch.setattr(native_execution,'run_trace',forbidden)
    assert engine._analyze_run(run,resume=True,capture_case_receipt=capture)==saved


@pytest.mark.parametrize('marker,pending',[
    (None,True),({},True),({'run_id':'other','terminal_published':True},True),
    ({'run_id':'run','terminal_published':'true'},True),
    ({'run_id':'run','terminal_published':True},False),
])
def test_summary_completion_requires_its_own_explicit_terminal_receipt(marker,pending):
    from perfsage.vnext.summary_publication import summary_publication_pending
    manifest=dict(run_id='run',config=dict(report_summary_scope='version',summary_architecture='langchain-framewise-codrax/1'))
    result=dict(frame_card_schema='saved cards',overview=dict(operation_comparison=dict(status='available')))
    assert summary_publication_pending(manifest,result,marker) is pending


def test_ordinary_trace_preserves_frame_receipt_without_version_retry():
    from perfsage.vnext.summary_publication import summary_publication_pending,version_summary_retryable
    manifest=dict(run_id='run',config=dict(analysis_intensity='high',summary_architecture='langchain-framewise-codrax/1'))
    result=dict(status='succeeded',frame_card_schema='frame-card-checkpoint/1',
        overview=dict(operation_comparison=dict(status='available',rows=[dict(agent_analysis=dict(status='succeeded'))]),
            agent_version_summary=dict(status='failed')))
    assert summary_publication_pending(manifest,result,None) is True
    assert version_summary_retryable(manifest,result) is False


@pytest.mark.parametrize('marker,pending',[
    ('missing',True),('broken',True),('oversized',True),('other_run',True),('published',False),
])
def test_saved_summary_adapter_reads_metadata_and_bounds_terminal_marker(tmp_path,monkeypatch,marker,pending):
    from perfsage.vnext.summary_publication import summary_run_pending
    from perfsage.vnext.result_store import ResultReader,write_result
    run=tmp_path/'run';run.mkdir()
    manifest=dict(run_id='run',config=dict(report_summary_scope='version',summary_architecture='langchain-framewise-codrax/1'))
    (run/'import.json').write_text(json.dumps(manifest),encoding='utf8')
    write_result(run/'analysis.json',dict(run_id='run',frame_card_schema='saved cards',
        overview=dict(operation_comparison=dict(status='available')),findings=[dict(private_facts='must not be loaded')]))
    if marker!='missing':
        value=('{bad' if marker=='broken' else json.dumps(dict(run_id='other' if marker=='other_run' else 'run',
            terminal_published=True,padding='x'*16384 if marker=='oversized' else '')))
        (run/'summary-progress.json').write_text(value,encoding='utf8')
    read=ResultReader.read;keys=[]
    def observed(self,selected=None):
        if self.path.name=='analysis.json':keys.append(selected)
        return read(self,selected)
    def forbidden(*a,**k):raise AssertionError('resume proof loaded frame facts')
    monkeypatch.setattr(ResultReader,'read',observed)
    monkeypatch.setattr(ResultReader,'iter_findings',forbidden)
    assert summary_run_pending(run) is pending
    # A terminal receipt is sufficient. Otherwise read layout for single-version eligibility.
    assert keys==([] if marker=='published' else [('kind','frame_card_schema','overview','run_id','report_layout')])


@pytest.mark.parametrize('damage',['missing_manifest','broken_manifest','missing_analysis','broken_analysis','different_analysis_run','different_directory'])
def test_saved_summary_adapter_does_not_open_resume_without_analysis_proof(tmp_path,damage):
    from perfsage.vnext.summary_publication import summary_run_pending
    run=tmp_path/('other-directory' if damage=='different_directory' else 'run');run.mkdir()
    manifest=dict(run_id='run',config=dict(report_summary_scope='version',summary_architecture='langchain-framewise-codrax/1'))
    result=dict(run_id='other' if damage=='different_analysis_run' else 'run',frame_card_schema='saved cards',
        overview=dict(operation_comparison=dict(status='available')))
    if damage!='missing_manifest':(run/'import.json').write_text('{bad' if damage=='broken_manifest' else json.dumps(manifest),encoding='utf8')
    if damage!='missing_analysis':(run/'analysis.json').write_text('{bad' if damage=='broken_analysis' else json.dumps(result),encoding='utf8')
    assert summary_run_pending(run) is False


@pytest.mark.parametrize('architecture,level,capture',[
    (None,'medium',False),('langchain-framewise-codrax/1','low',False),
    ('langchain-framewise-codrax/1','medium',True),
])
def test_saved_summary_adapter_skips_analysis_for_tasks_without_agent_summary(tmp_path,monkeypatch,architecture,level,capture):
    from perfsage.vnext.summary_publication import summary_run_pending
    from perfsage.vnext.result_store import ResultReader
    manifest=dict(run_id='run',config=dict(summary_architecture=architecture,analysis_intensity=level))
    (tmp_path/'import.json').write_text(json.dumps(manifest),encoding='utf8')
    original=ResultReader.__init__
    def opened(self,path):
        if Path(path).name=='analysis.json':raise AssertionError('unrelated report metadata was read')
        original(self,path)
    monkeypatch.setattr(ResultReader,'__init__',opened)
    assert summary_run_pending(tmp_path,capture_case_receipt=capture) is False


def _saved_summary_fixture(tmp_path):
    from perfsage.vnext.frame_card_records import SCHEMA
    from perfsage.vnext.result_store import write_result
    run=tmp_path/'run';run.mkdir()
    manifest=dict(run_id='run',sources=[dict(source_id='target',side='target',path='original.ftrace')],
        config=dict(analysis_intensity='medium',report_summary_scope='version',summary_architecture='langchain-framewise-codrax/1'))
    scope=dict(application='app',test_case_name='case',test_case_execution_id='execution',operation_name='op',
        operation_start_us=10,operation_end_us=30)
    baseline=dict(observation_id='base',source_id='baseline',thread_id=8,start_ns=11000,end_ns=21000,
        vsync_id=41,frame_duration_ms=35,analysis_results=[dict(root_cause='saved baseline cause',impact_duration_ns=2000)])
    card=dict(app_name='app',test_scene_name='case',atom_scene_operation='op',baseline=baseline,
        baseline_match=dict(matched=True,reference_only=False),target=dict(vsync_id=42,frame_duration_ms=40,
            analysis_results=[dict(root_cause='saved target cause',impact_duration_ns=3000)]),
        difference_results=[dict(root_cause='saved difference',contribution_delta_ns=1000)])
    rows=[dict(observation_id='target-'+str(i),source_id='target',side='target',thread_id=7,
        start_ns=10000+i*1000,end_ns=20000+i*1000,metric_kind='jank',count=1,scope=scope,frame_card=card) for i in range(2)]
    saved=dict(run_id='run',status='succeeded',analysis_fingerprint='frozen',frame_card_schema=SCHEMA,
        elapsed_ms=1234.5,coverage=dict(analyzed=2),sources=manifest['sources'],report_layout=dict(has_baseline=True),
        extra_metadata=dict(unrecognized='preserve',counter=7),
        history_reviews=dict(persistence_receipts=[dict(request_id='saved-history')]),
        overview=dict(version_comparison=dict(target_frame_count=2,baseline_frame_count=1,frame_count_delta=1),
            operation_comparison=dict(status='available',rows=[])),findings=rows)
    (run/'import.json').write_text(json.dumps(manifest),encoding='utf8')
    write_result(run/'analysis.json',saved)
    (run/'report.html').write_text('saved native report',encoding='utf8')
    return run,saved


@pytest.mark.parametrize('platform',[None,'harmony','guest'])
def test_summary_reuses_only_finalized_frames_and_refreshes_review_evidence(tmp_path,monkeypatch,platform):
    from perfsage.vnext import report_publication,run_publication
    from perfsage.vnext.frame_card_report import CardRecords,FrameReportScan
    from perfsage.vnext.result_store import ResultReader
    from perfsage.vnext.run_pipeline import AnalysisContext,ValidatedAnalysis
    run,result=_saved_summary_fixture(tmp_path)
    rows=result['findings']
    for row in rows:
        row['scope']['report_platform']=platform or 'aosp'
        row['frame_card']['trace_evidence']=dict(target=dict(events=[dict(name='event')]))
    base=rows[0]['frame_card']['baseline']
    rows.append(dict(base,side='baseline',metric_kind='jank_reference',count=0,scope=rows[0]['scope'],
                     frame_card=dict(target=base)))
    result['sources'].extend([dict(source_id=sid,side='baseline',path=sid+'.ftrace')
                              for sid in ('baseline','supplement')])
    calls=[]
    def read(index):
        calls.append(index)
        yield from rows
    records=CardRecords(SimpleNamespace(references=[None],iter_records=read))
    result['findings']=records
    if platform:result['platform_reports']={platform:dict(overview=result['overview'])}
    context=AnalysisContext(run,dict(run_id='run'),{},1,'native','frozen',SimpleNamespace(stage=lambda *a,**kw:None),0)
    def render(run,result,*,output,frame_scan):
        reader=ResultReader(output/'analysis.json')
        assert list(reader.iter_findings())==rows
        expected=FrameReportScan(result)
        for index,row in enumerate(rows):expected.add(index,row)
        if platform:
            frame_scan=frame_scan.platforms[platform]
            expected=expected.platforms[platform]
        assert frame_scan.positions==expected.positions
        assert frame_scan.baseline_links.urls==expected.baseline_links.urls
        assert frame_scan.evidence_details.saved==expected.evidence_details.saved
        assert frame_scan.candidate_positions==expected.candidate_positions
        if 'extra_metadata' not in result:
            assert len(frame_scan.evidence_details.saved)==2
            assert list(frame_scan.candidate_positions.values())[0][0]==2
            assert len(frame_scan.baseline_links.urls['case','execution','op'])==2
        path=output/'report.html'
        path.write_text('verified',encoding='utf8')
        return path
    monkeypatch.setattr(report_publication,'render_trace_report',render)
    with SummaryPublication(context,result,records,lambda:False) as publication:
        assert publication.refresh(result,finished=0)
        payload=ResultReader(run/'analysis.json').frame_payload
        original=payload.stat()
        frame=dict(target_frame=rows[0],baseline_frames=[dict(base,side='baseline')],
                   codrax_frame_selection=dict(baseline=base))
        flow=dict(executions=[dict(execution_id='execution',observed_windows=dict(supplement={}))])
        operation=dict(test_scene_name='case',atom_scene_operation='op',operation_evidence=dict(execution_flow=flow),
                       agent_analysis=dict(frame_comparisons=[frame]))
        current=dict(result)
        del current['extra_metadata']
        overview=dict(result['overview'],operation_comparison=dict(rows=[operation]))
        if platform:current['platform_reports']={platform:dict(overview=overview)}
        else:current['overview']=overview
        assert publication.refresh(current,finished=1)
        assert payload.stat().st_ino==original.st_ino and payload.stat().st_mtime_ns==original.st_mtime_ns
        assert not ResultReader(run/'analysis.json').has_field('extra_metadata')
        run_publication.persist_analysis(context,ValidatedAnalysis(result,[]),finding_reader=publication.finding_reader)
        assert not payload.exists()
        assert ResultReader(run/'analysis.json').has_field('extra_metadata')
        publication.published()
    assert calls==[0]


@pytest.mark.parametrize('sealed',[False,True])
def test_published_frame_resume_uses_frozen_facts_after_kernel_change(tmp_path,monkeypatch,sealed):
    from perfsage.vnext import engine,native_checkpoints,native_execution,run_publication
    from perfsage.vnext.summary_publication import PUBLISHED_FRAME_RESUME
    run,saved=_saved_summary_fixture(tmp_path)
    def forbidden(*a,**k):pytest.fail('published resume must bypass native preanalysis and identity checks')
    if sealed:
        from perfsage.vnext import external_rows
        from perfsage.vnext.result_writer import write_frame_preview
        write_frame_preview(run/'analysis.json',saved)
        monkeypatch.setattr(external_rows.JsonRows,'__init__',forbidden)
    monkeypatch.setattr(engine,'_analysis_fingerprint',forbidden)
    monkeypatch.setattr(native_checkpoints,'completed_kernel_matches',forbidden)
    monkeypatch.setattr(native_execution,'run_trace',forbidden)
    def investigate(context,result,rows,**kwargs):
        assert context.analysis_fingerprint==result['analysis_fingerprint']=='frozen'
        assert [row['observation_id'] for row in rows]==[row['observation_id'] for row in saved['findings']]
        return dict(status='succeeded')
    monkeypatch.setattr(run_publication,'resume_frame_investigation',investigate)
    assert engine._analyze_run(run,resume=True,resume_stage=PUBLISHED_FRAME_RESUME)['status']=='succeeded'
    (run/'report.html').unlink()
    with pytest.raises(ValueError,match='published frame investigation input'):
        engine._analyze_run(run,resume=True,resume_stage=PUBLISHED_FRAME_RESUME)


def test_render_shares_schema_probe_index_with_frame_projection(tmp_path,monkeypatch):
    from perfsage.vnext import frame_card_report,report_publication
    from perfsage.vnext.result_store import ResultReader
    run,result=_saved_summary_fixture(tmp_path)
    indexes=[]
    original=ResultReader._record_index
    def record_index(reader):
        if reader._index is None:
            indexes.append(reader.path)
        return original(reader)
    monkeypatch.setattr(ResultReader,'_record_index',record_index)
    def project(reader,meta,scan,*args):
        assert list(reader.iter_findings())==result['findings']
        yield '<html>saved frames</html>'
    monkeypatch.setattr(frame_card_report,'_render_scope',project)
    path=report_publication.render_trace_report(run,result,frame_scan=object())
    assert 'saved frames' in path.read_text()
    assert indexes==[run/'analysis.json']


@pytest.mark.parametrize('change',['none','metadata','notice','resources','branding','replaced','missing'])
def test_terminal_reuses_only_unchanged_published_html(tmp_path,monkeypatch,caplog,change):
    from perfsage.reporting import ReportRenderer
    from perfsage.vnext import report_publication,run_publication
    from perfsage.vnext.frame_card_report import CardRecords
    from perfsage.vnext.result_store import ResultReader
    from perfsage.vnext.run_pipeline import AnalysisContext,ValidatedAnalysis
    run,result=_saved_summary_fixture(tmp_path)
    rows=result['findings']
    records=CardRecords(SimpleNamespace(references=[None],iter_records=lambda index:iter(rows)))
    result['findings']=records
    context=AnalysisContext(run,dict(run_id='run'),{},1,'native','frozen',SimpleNamespace(stage=lambda *a,**kw:None),0)
    reader=run_publication.PublishedCardRows(records)
    asset=tmp_path/'report.js'
    asset.write_text('source')
    monkeypatch.setattr(ReportRenderer,'asset_paths',lambda self:(asset,))
    logo=tmp_path/'codrax.svg'
    logo.write_text('original')
    monkeypatch.setattr('perfsage.output_branding.WATERMARK_ASSETS',(logo,asset))
    renders=[]
    def render(run,result,*,output,frame_scan):
        renders.append(result['overview'])
        path=output/'report.html'
        path.write_text(str(len(renders)))
        return path
    monkeypatch.setattr(report_publication,'render_trace_report',render)
    run_publication.persist_analysis(context,ValidatedAnalysis(result,[]),finding_reader=reader,terminal=False)
    report=run/'report.html'
    if change=='metadata':result['overview']['operation_comparison']['status']='updated'
    if change=='notice':result['coverage']['invalid_traces']=1
    if change=='resources':asset.write_text('replacement script')
    if change=='branding':logo.write_text('new logo')
    if change=='replaced':report.write_text('different content')
    if change=='missing':report.unlink()
    run_publication.persist_analysis(context,ValidatedAnalysis(result,[]),finding_reader=reader)
    assert report.read_text()==str(len(renders))
    assert len(renders)==(1 if change=='none' else 2)
    assert not list(run.glob('frame-data-*.json'))
    assert ResultReader(run/'analysis.json').read()['findings']==rows
    assert 'stage=publication_commit' in caplog.text
    assert 'operation=terminal_publication' in caplog.text
    assert 'phase=release_staging_and_writer' in caplog.text


def test_sealed_summary_resume_refreshes_then_exports_without_another_spool(tmp_path,monkeypatch,caplog):
    from perfsage.vnext import engine,external_rows,native_checkpoints,native_execution,report_publication
    from perfsage.vnext import operation_agent_summary,result_writer
    from perfsage.vnext.result_store import ResultReader
    run,saved=_saved_summary_fixture(tmp_path)
    path=run/'analysis.json'
    result_writer.write_frame_preview(path,saved)
    payload=ResultReader(path).frame_payload
    identity=payload.stat()
    monkeypatch.setattr(engine,'_analysis_fingerprint',lambda *a:'frozen')
    monkeypatch.setattr(engine,'_source_snapshot_error',lambda *a:None)
    monkeypatch.setattr(native_checkpoints,'completed_kernel_matches',lambda *a:True)
    def forbidden(*a,**k):pytest.fail('resumed publication restarted analysis or spooled frames')
    monkeypatch.setattr(native_execution,'run_trace',forbidden)
    monkeypatch.setattr(external_rows.JsonRows,'__init__',forbidden)
    def render(run,result,*,output,frame_scan):
        assert list(ResultReader(output/'analysis.json').iter_findings())==saved['findings']
        report=output/'report.html'
        report.write_text('verified')
        return report
    monkeypatch.setattr(report_publication,'render_trace_report',render)
    def summarize(context,result,*,on_progress,**kwargs):
        updated=dict(result,overview=dict(result['overview'],agent_version_summary=dict(status='succeeded')))
        on_progress(updated,finished=1,total=1)
        assert path.stat().st_ino!=original_manifest
        assert ResultReader(path).frame_payload==payload
        assert identity.st_ino==payload.stat().st_ino and identity.st_mtime_ns==payload.stat().st_mtime_ns
        assert list(result['findings'])==saved['findings']
        return updated
    monkeypatch.setattr(operation_agent_summary,'add_summaries',summarize)
    original_manifest=path.stat().st_ino
    result=engine._analyze_run(run,resume=True)
    assert result['findings']==saved['findings']
    assert not payload.exists() and ResultReader(path).frame_payload is None
    assert 'operation=summary_resume' in caplog.text and 'phase=verify_sealed_frames' in caplog.text
    assert ResultReader(path).read()['findings']==saved['findings']


def test_legacy_platform_resume_discards_only_aggregate_preview_placeholders(tmp_path,monkeypatch):
    from perfsage.vnext import engine,native_checkpoints
    from perfsage.vnext.result_store import write_result
    run,saved=_saved_summary_fixture(tmp_path)
    pending=dict(status='pending',generation_in_progress=True)
    complete=dict(status='succeeded',conclusion='saved')
    partial=dict(pending,evidence=['saved'])
    saved['overview']['operation_comparison']=dict(rows=[dict(agent_analysis=a) for a in (pending,complete,partial)])
    saved['platform_reports']={'guest':dict(overview=dict(operation_comparison=dict(rows=[dict(agent_analysis=pending)])))}
    write_result(run/'analysis.json',saved)
    monkeypatch.setattr(engine,'_analysis_fingerprint',lambda *a:'frozen')
    monkeypatch.setattr(native_checkpoints,'completed_kernel_matches',lambda *a:True)
    monkeypatch.setattr(engine,'publish_trace',lambda context,result,*a,**k:result)
    result=engine._analyze_run(run,resume=True)
    assert result['overview']['operation_comparison']['rows']==[{},dict(agent_analysis=complete),dict(agent_analysis=partial)]
    assert result['platform_reports']==saved['platform_reports']


def test_saved_summary_resume_survives_report_replacement_without_native_continuation(tmp_path,monkeypatch):
    from perfsage.vnext import engine,native_checkpoints,native_execution,run_publication,operation_agent_summary
    from perfsage.vnext.result_store import write_result,read_result
    run,saved=_saved_summary_fixture(tmp_path);publications=[]
    monkeypatch.setattr(engine,'_analysis_fingerprint',lambda *a:'frozen')
    monkeypatch.setattr(engine,'_source_snapshot_error',lambda *a:pytest.fail('saved summary probed Trace'))
    monkeypatch.setattr(native_checkpoints,'completed_kernel_matches',lambda *a:True)
    def forbidden(*a,**k):raise AssertionError('saved summary restarted native analysis')
    monkeypatch.setattr(native_execution,'run_trace',forbidden)
    monkeypatch.setattr(native_unit,'execute',forbidden)
    monkeypatch.setattr(native_unit,'execute_owned',forbidden)
    def persist(context,validated,**kwargs):
        snapshot=dict(validated.result,findings=list(kwargs['finding_reader']()))
        assert snapshot['findings']==saved['findings']
        for key in ('coverage','sources','elapsed_ms','history_reviews','analysis_fingerprint','report_layout','extra_metadata'):
            assert snapshot[key]==saved[key]
        publications.append(kwargs.get('terminal',True))
        write_result(run/'analysis.json',snapshot)
        return snapshot
    monkeypatch.setattr(run_publication,'persist_analysis',persist)
    def summarize(context,result,*,on_progress,**kwargs):
        assert list(result['findings'])==saved['findings']
        updated=dict(result,overview=dict(result['overview'],agent_version_summary=dict(status='succeeded')))
        on_progress(updated,finished=1,total=1)
        # The progress publication replaced the reader's original file.
        # The owned rows still contain the exact numeric/causal/matching facts.
        assert list(result['findings'])==saved['findings']
        return updated
    monkeypatch.setattr(operation_agent_summary,'add_summaries',summarize)
    result=engine._analyze_run(run,resume=True)
    assert publications==[False,True]
    assert read_result(run/'analysis.json')['findings']==saved['findings']
    assert result['overview']['agent_version_summary']['status']=='succeeded'
    assert json.loads((run/'summary-progress.json').read_text('utf8'))['terminal_published'] is True


@pytest.mark.parametrize('mismatch',['fingerprint','kernel','status','schema'])
def test_saved_summary_resume_keeps_native_path_when_saved_analysis_cannot_be_reused(tmp_path,monkeypatch,mismatch):
    from perfsage.vnext import engine,native_checkpoints,native_execution
    from perfsage.vnext.result_store import write_result
    run,saved=_saved_summary_fixture(tmp_path)
    if mismatch=='status':saved['status']='failed'
    if mismatch=='schema':saved['frame_card_schema']='different schema'
    write_result(run/'analysis.json',saved)
    monkeypatch.setattr(engine,'_analysis_fingerprint',lambda *a:'different' if mismatch=='fingerprint' else 'frozen')
    monkeypatch.setattr(native_checkpoints,'completed_kernel_matches',lambda *a:mismatch!='kernel')
    def forbidden(*a,**k):raise AssertionError('unverified saved result entered summary-only path')
    monkeypatch.setattr(engine,'publish_trace',forbidden)
    calls=[]
    monkeypatch.setattr(native_execution,'run_trace',lambda *a,**k:calls.append('native') or dict(status='native path'))
    assert engine._analyze_run(run,resume=True)['status']=='native path'
    assert calls==['native']


def test_cancellation_while_spooling_saved_summary_closes_owned_rows(tmp_path,monkeypatch):
    from perfsage.vnext import engine,native_checkpoints,native_execution,external_rows
    run,saved=_saved_summary_fixture(tmp_path)
    (run/'analysis.json').write_text(json.dumps(saved),encoding='utf8')
    before=(run/'analysis.json').read_bytes();cancelled=[False];owned=[]
    original=external_rows.JsonRows
    class TrackedRows(original):
        def __init__(self,*a,**k):super().__init__(*a,**k);owned.append(self)
        def append_row(self,row):super().append_row(row);cancelled[0]=True
    monkeypatch.setattr(external_rows,'JsonRows',TrackedRows)
    monkeypatch.setattr(engine,'_analysis_fingerprint',lambda *a:'frozen')
    monkeypatch.setattr(engine,'_source_snapshot_error',lambda *a:None)
    monkeypatch.setattr(native_checkpoints,'completed_kernel_matches',lambda *a:True)
    def forbidden(*a,**k):raise AssertionError('cancelled spool continued analysis')
    monkeypatch.setattr(engine,'publish_trace',forbidden)
    monkeypatch.setattr(native_execution,'run_trace',forbidden)
    with pytest.raises(engine.AnalysisCancelled):engine._analyze_run(run,resume=True,cancelled=lambda:cancelled[0])
    assert len(owned)==1 and owned[0]._file.closed
    assert (run/'analysis.json').read_bytes()==before


@pytest.mark.parametrize('has_baseline,intensity,count,expected',[
    (True,'medium',2,2),(True,'medium',7,5),(True,'high',7,7),(False,'medium',2,2),
])
def test_initial_summary_progress_has_total_before_first_agent_result(tmp_path,monkeypatch,has_baseline,intensity,count,expected):
    from perfsage.vnext import run_publication,version_summary,operation_agent_summary
    from perfsage.vnext.frame_card_records import SCHEMA
    class Rows(list):
        def close(self):pass
    run=tmp_path/'run';run.mkdir();events=[]
    context=SimpleNamespace(run=run,manifest=dict(run_id='run',config=dict(analysis_intensity=intensity)),
        summary_observer=events.append)
    rows=[dict(app_name='app',test_scene_name='case',atom_scene_operation='op-'+str(i),
        target_count=2,baseline_count=1,frame_count_delta=1) for i in range(count)]
    result=dict(status='succeeded',frame_card_schema=SCHEMA,findings=Rows(),report_layout=dict(has_baseline=has_baseline),
        overview=dict(operation_comparison=dict(status='available',rows=rows)))
    monkeypatch.setattr(run_publication,'persist_analysis',lambda context,validated,**k:validated.result)
    monkeypatch.setattr(version_summary,'_eligible',lambda *a:True)
    def investigate(context,result,**kwargs):
        # No agent result has been emitted yet; both the initial transition and
        # downloadable native snapshot already expose the actual selection.
        assert [state['total'] for state in events]==[expected,expected]
        assert all(state['finished']==0 for state in events)
        progress=task_progress(tmp_path,'run')
        assert progress['total']==expected and progress['report_available']
        return result
    monkeypatch.setattr(operation_agent_summary,'add_summaries',investigate)
    run_publication.publish_trace(context,result,[])
