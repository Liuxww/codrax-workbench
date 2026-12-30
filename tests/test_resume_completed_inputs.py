"""Resuming immutable frame results must not depend on mounted Trace inputs."""
from contextlib import nullcontext
import json
from types import SimpleNamespace

import pytest

from perfsage import native_unit
from perfsage.vnext import completed_frames, engine, native_execution, run_publication, window_tasks
from perfsage.vnext.completed_reports import CompletedReportSource
from perfsage.vnext.frame_card_report import CardRecords
from perfsage.vnext.summary_publication import SUMMARY_INPUT, save_summary_input
from test_completed_compact_summary import sample


def forbidden(*args,**kwargs):
    pytest.fail('completed input was reopened or recomputed')


def test_imported_task_skips_missing_trace_but_checks_tool(tmp_path):
    tool=tmp_path/'converter'
    tool.write_bytes(b'first')
    trace=str(tmp_path/'offline.ftrace')
    request=dict(inputs=[trace],configuration={},sources={trace:'frozen',str(tool):window_tasks.digest(tool)})
    window_tasks._verify_task_inputs(request,imported=True)
    with pytest.raises(FileNotFoundError):window_tasks._verify_task_inputs(request)
    tool.write_bytes(b'changed')
    with pytest.raises(ValueError,match='content changed'):window_tasks._verify_task_inputs(request,imported=True)


@pytest.mark.parametrize('platform',['harmony','guest','aosp'])
def test_committed_batches_bypass_source_and_card_reads(tmp_path,monkeypatch,platform):
    request,out=sample(tmp_path)
    request.update(kind='trace',final_frame_results=True,continuation={})
    request['manifest'].update(run_id='r',frame_marker_history={'items':['marker']*4000})
    source=request['manifest']['sources'][0]
    source.update(path=str(tmp_path/'offline.ftrace'),status='observed',report_platform=platform)
    ref=completed_frames.save(tmp_path,request,out,nullcontext,lambda:False)
    monkeypatch.setattr(native_execution,'_source_snapshot_error',forbidden)
    monkeypatch.setattr(native_execution,'prepare_sources',forbidden)
    monkeypatch.setattr(completed_frames,'frame_text',forbidden)
    job=dict(request=request,batch=dict(sources=[source]))
    assert native_execution._execute_jobs(tmp_path,[job],{},1,nullcontext,lambda:False,resume=True)==[ref]
    source['sha256']='different'
    assert completed_frames.committed_reference(tmp_path,request,require_complete=True) is None


def test_identities_share_only_frozen_fields_and_keep_existing_database_keys(tmp_path,monkeypatch):
    from perfsage.vnext import native_checkpoints as checkpoints
    history={'中🙂':[{'ratio':-0.0,'events':[None,True,1.3]}]*2000}
    jobs=[]
    for i in range(4):
        request,out=sample(tmp_path)
        request.update(attempt=str(i),execution_slots=i,frame_fact_window_ms=200,rows=[i])
        request['manifest'].update(frame_marker_history=history if i<3 else {'other':1},
            metrics=[{'id':i}],local_scopes=[{'case':i}])
        jobs.append(dict(request=request))
    expected=[checkpoints._request_identity(job['request']) for job in jobs]
    calls=[];encode=checkpoints._encode
    def counted(value):
        if value is history:calls.append(1)
        return encode(value)
    monkeypatch.setattr(checkpoints,'_encode',counted)
    checkpoints.prepare_request_identities(jobs,lambda:None)
    assert calls==[1] and [j['request_identity'] for j in jobs]==expected
    monkeypatch.setattr(completed_frames,'_request_identity',forbidden)
    for job in jobs:
        request=job['request'];identity=job['request_identity']
        ref=completed_frames.save(tmp_path,request,out,nullcontext,lambda:False,identity)
        restored,_=completed_frames.load(tmp_path,request,identity=identity,tokens='none')
        assert completed_frames.reference(tmp_path,request,restored,identity=identity)==ref
        assert completed_frames.committed_reference(tmp_path,request,identity=identity,require_complete=True)==ref


def test_unfinished_frame_is_not_a_complete_batch(tmp_path):
    request,out=sample(tmp_path)
    out['analysis']['findings'][1]['frame_result_complete']=False
    completed_frames.save(tmp_path,request,out,nullcontext,lambda:False)
    assert completed_frames.committed_reference(tmp_path,request,require_complete=True) is None


def test_legacy_final_summary_without_dispatch_reuses_saved_review(tmp_path,monkeypatch):
    from perfsage.vnext import operation_agent_summary as summaries
    context=SimpleNamespace(run=tmp_path,manifest=dict(config={}),summary_model=dict(enabled=False))
    result=dict(overview=dict(summary_levels_id='saved',main_agent=dict(final=True),
                              agent_version_summary=dict(status='succeeded')))
    monkeypatch.setattr(summaries,'_add_summaries',forbidden)
    assert summaries.add_summaries(context,result,resume_investigation=True) is result


@pytest.mark.parametrize('stage',['input','progress','ready'])
def test_summary_checkpoint_uses_only_saved_frames(tmp_path,monkeypatch,stage):
    run=tmp_path/'run'
    run.mkdir()
    request,out=sample(run)
    manifest=dict(request['manifest'],run_id=run.name,config={})
    (run/'import.json').write_text(json.dumps(manifest),encoding='utf8')
    ref=completed_frames.save(run,request,out,nullcontext,lambda:False)
    order=dict(schema='native-analysis-unit-order/1',implementation={},analysis_fingerprint='fp',receipts=[ref])
    (run/'native-unit-order.json').write_text(json.dumps(order),encoding='utf8')
    rows=CardRecords(CompletedReportSource([ref],lambda:False))
    result=dict(out['analysis'],run_id=run.name,analysis_fingerprint='fp',findings=rows,overview=dict(saved=1))
    save_summary_input(SimpleNamespace(run=run,publication_guard=nullcontext),result,lambda:False,
                       stage=stage,completed=['guest'])
    rows.close()
    monkeypatch.setattr(native_unit,'implementation_identity',lambda:{})
    monkeypatch.setattr(engine,'_analysis_fingerprint',lambda *a:'fp')
    monkeypatch.setattr(engine,'_source_snapshot_error',forbidden)
    monkeypatch.setattr(native_execution,'run_trace',forbidden)
    def read(context,result,*args,**kwargs):
        assert context.resumed_summary['completed']==['guest']
        assert result['overview']=={'saved':1}
        assert [r['observation_id'] for r in result['findings']]==['f0','f1','f2']
        result['findings'].close()
        return 'saved'
    monkeypatch.setattr(engine,'publish_trace',read if stage=='input' else forbidden)
    monkeypatch.setattr(run_publication,'resume_frame_investigation',read if stage=='progress' else forbidden)
    monkeypatch.setattr(run_publication,'persist_analysis',
        (lambda context,validated,**kw:read(context,validated.result)) if stage=='ready' else forbidden)
    assert engine._analyze_run(run,resume=True)=='saved'
    assert (run/SUMMARY_INPUT).exists()==(stage!='ready')
    if stage!='ready':
        order['receipts'][0]['header_sha256']='changed'
        (run/'native-unit-order.json').write_text(json.dumps(order),encoding='utf8')
        with pytest.raises(ValueError,match='committed frame headers'):engine._analyze_run(run,resume=True)
