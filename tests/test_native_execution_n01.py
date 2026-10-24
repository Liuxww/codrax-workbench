"""N01 production orchestration boundaries; kernel calls are explicit test doubles.

These tests execute persistence, scheduling and publication control. They do not
claim native algorithm/build acceptance or introduce Python analysis rules.
"""
from contextlib import nullcontext
import hashlib
import json
from pathlib import Path
from time import perf_counter
from types import SimpleNamespace

import pytest

from perfsage import native_unit
from perfsage.vnext import native_execution as execution
from perfsage.vnext.native_checkpoints import _sources_identity


def _calculation(manifest, fingerprint):
    return dict(schema='perfsage-vnext-analysis/1', run_id=manifest['run_id'],
        analysis_fingerprint=fingerprint, status='partial', sources=[], metrics=[],
        findings=[], groups=[], formal_groups=[], scope_views=[], coverage={},
        comparison_contract={}, ledgers={}, hypothesis_validation={},
        impact_attribution={}, grouping_coverage={}, decisions=[], optimizations=[])


def _context(tmp_path):
    return SimpleNamespace(run=tmp_path, manifest=dict(run_id='aggregate', config={}),
        analysis_fingerprint='aggregate-fingerprint', publication_guard=nullcontext,
        started=perf_counter(),workers=1)


def test_version_aggregate_stages_derived_data_and_publishes_native_result(tmp_path, monkeypatch):
    context=_context(tmp_path)
    implementation=dict(abi=1, artifact_sha256='a'*64)
    monkeypatch.setattr(native_unit, 'implementation_identity', lambda: implementation)
    parts=[dict(schema='case-checkpoint-receipt/1', unit='case-1', status='partial')]
    captured=[]
    def reduce(request, *, cancelled, progress=None, workspace=None,findings=None):
        assert not cancelled()
        reference=request['receipts'][0]
        data=Path(reference['path']).read_bytes()
        assert reference['schema']=='native-derived-receipt-reference/1'
        assert reference['codec']=='case-checkpoint-receipt/1'
        assert len(data)==reference['bytes']
        assert hashlib.sha256(data).hexdigest()==reference['sha256']
        assert json.loads(data)==parts[0]
        assert request['frozen_input']['manifest']['selected_history']==[{'revision_id':'old'}]
        captured.append(request)
        return _calculation(context.manifest, context.analysis_fingerprint)
    monkeypatch.setattr(native_unit, 'reduce_streamed', reduce)
    publications=[]
    def publish(result, history):
        publications.append((result,history))
        (tmp_path/'published.json').write_text(json.dumps(result),encoding='utf-8')
        return result
    result=execution.publish_receipts(context,parts,1,load_history=lambda:[{'revision_id':'old'}],
        publish=publish,excluded=[{'source_id':'unsupported'}])
    assert result['status']=='partial'
    assert result['case_batch_execution']['completed']==1
    assert publications==[(result,[{'revision_id':'old'}])]
    assert captured[0]['frozen_input']['excluded_sources']==[{'source_id':'unsupported'}]
    assert json.loads((tmp_path/'published.json').read_text(encoding='utf-8'))['status']=='partial'
    # Re-running the same derived input has one deterministic staging destination.
    execution.publish_receipts(context,parts,1,load_history=lambda:[{'revision_id':'old'}],publish=publish)
    assert len(list((tmp_path/'native-unit-checkpoints').glob('derived-*.json')))==1
    assert len(result['findings'])==0


@pytest.mark.parametrize('failure', ['cancelled','rejected','foreign_lineage'])
def test_aggregate_failure_never_calls_publication(tmp_path,monkeypatch,failure):
    context=_context(tmp_path)
    monkeypatch.setattr(native_unit,'implementation_identity',lambda:{'abi':1})
    published=[];reduced=[]
    monkeypatch.setattr(execution,'cancellation_requested',lambda run:failure=='cancelled')
    def reduce(*args,**kwargs):
        reduced.append(True)
        raise native_unit.NativeUnitRejected('invalid unit')
    monkeypatch.setattr(native_unit,'reduce_streamed',reduce)
    parts=([dict(schema='native-analysis-unit-reference/1',analysis_fingerprint='old')]
        if failure=='foreign_lineage' else [dict(schema='case-checkpoint-receipt/1')])
    expected=native_unit.NativeUnitCancelled if failure=='cancelled' else native_unit.NativeUnitRejected
    with pytest.raises(expected):
        execution.publish_receipts(context,parts,1,load_history=lambda:[],publish=lambda *args:published.append(args))
    assert not published
    if failure!='rejected':assert not reduced


def _job():
    manifest=dict(run_id='run',config={},sources=[dict(source_id='s',path='trace.ftrace',
        sha256='source',side='target')])
    request=execution._request(manifest,'unit','fp',dict(abi=1,artifact_sha256='a'*64))
    return dict(batch=dict(sources=manifest['sources']),request=request)


def _outcome(request,status='succeeded'):
    return dict(schema='native-analysis-unit-result/1',unit_identity=request['unit_identity'],
        analysis_fingerprint=request['analysis_fingerprint'],attempt=request['attempt'],
        analysis=dict(status=status,sources=[dict(source_id='s',status='observed')]),
        receipt=dict(schema='native-analysis-unit-receipt/1',unit_identity=request['unit_identity'],
            analysis_fingerprint=request['analysis_fingerprint'],kind='trace',run_id='run',
            configuration={},source_identities=_sources_identity(request['manifest']['sources'])),
        continuation=dict(investigation=dict(eligible_observation_ids=[]),budget_receipt=dict(spent=7)))


def test_execute_jobs_replays_durable_callback_without_reacquisition(tmp_path,monkeypatch):
    calls=[];callbacks=[];acquisitions=[];releases=[]
    monkeypatch.setattr(execution,'prepare_sources',lambda *args,**kwargs:
        (acquisitions.append(True) or [dict(source_id='s',path='prepared')],[]))
    monkeypatch.setattr(execution,'release_sources',lambda run,working,lifecycle:releases.append(working['unit_id']))
    monkeypatch.setattr(execution,'_source_snapshot_error',lambda source:None)
    def execute(request,**kwargs):
        calls.append(request)
        return _outcome(request)
    monkeypatch.setattr(native_unit,'execute',execute)
    config=dict(budgets=dict(max_trace_bytes=1024))
    def run(job,resume):
        return execution._execute_jobs(tmp_path,[job],config,4,nullcontext,lambda:False,
            resume=resume,on_unit=lambda job,outcome:callbacks.append(outcome))
    first=run(_job(),False)
    second=run(_job(),True)
    assert first==second
    assert len(calls)==len(acquisitions)==1
    assert calls[0]['execution_slots']==1
    assert len(callbacks)==2 and callbacks[0]==callbacks[1]
    assert releases==['unit','unit']
    assert first[0]['reusable'] is True


@pytest.mark.parametrize('status', ['partial','failed','cancelled'])
def test_incomplete_units_are_not_reused_as_success(tmp_path,monkeypatch,status):
    calls=[]
    monkeypatch.setattr(execution,'prepare_sources',lambda *args,**kwargs:([dict(source_id='s',path='prepared')],[]))
    monkeypatch.setattr(execution,'release_sources',lambda *args:None)
    monkeypatch.setattr(execution,'_source_snapshot_error',lambda source:None)
    def execute(request,**kwargs):
        calls.append(request)
        return _outcome(request,status)
    monkeypatch.setattr(native_unit,'execute',execute)
    config=dict(budgets=dict(max_trace_bytes=1024))
    first=execution._execute_jobs(tmp_path,[_job()],config,1,nullcontext,lambda:False,resume=False)
    second=execution._execute_jobs(tmp_path,[_job()],config,1,nullcontext,lambda:False,resume=True)
    assert len(calls)==2
    assert not first[0]['reusable'] and not second[0]['reusable']
    assert calls[1]['budget_receipt']=={'spent':7}
    assert calls[1]['continuation']['completed_analysis']['status']==status
