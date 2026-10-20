"""Durable publication is allowed only for the exact completed native request."""
from contextlib import nullcontext
import copy
import json
import pytest
from perfsage import native_unit
from perfsage.vnext import native_execution as execution
from perfsage.vnext.native_checkpoints import _sources_identity
from perfsage.vnext.history_snapshots import freeze_history


def request():
    source=dict(source_id='s',path='/trace/a.sys',side='target',sha256='original',plan_identity=None)
    return execution._request(dict(run_id='run',sources=[source],config={}),
        'unit','fingerprint',dict(abi=1,artifact_sha256='a'*64))


def test_reduction_phase_is_visible_after_all_batches_and_closes_on_cancel(monkeypatch,caplog):
    def cancel(*args,**kwargs):raise native_unit.NativeUnitCancelled('stop reduction')
    monkeypatch.setattr(native_unit,'reduce',cancel)
    with pytest.raises(native_unit.NativeUnitCancelled,match='stop reduction'):
        execution._reduce({'run_id':'version-run'},[{'bytes':123}], 'fp',{},cancelled=lambda:False)
    assert 'stage=native_reduce status=running' in caplog.text
    assert 'stage=native_reduce status=failed' in caplog.text
    assert 'units=1 checkpoint_bytes=123' in caplog.text


def outcome(value):
    return dict(schema='native-analysis-unit-result/1',unit_identity=value['unit_identity'],
        analysis_fingerprint=value['analysis_fingerprint'],attempt=value['attempt'],
        analysis=dict(status='completed',sources=[dict(status='observed')],findings=[dict(id='keep')]),
        receipt=dict(schema='native-analysis-unit-receipt/1',unit_identity=value['unit_identity'],
            analysis_fingerprint=value['analysis_fingerprint'],
            kind=value['kind'],run_id=value['manifest']['run_id'],configuration=value['manifest']['config'],
            source_identities=_sources_identity(value['manifest']['sources']),payload={}),
        continuation=dict(investigation=dict(eligible_observation_ids=['obs']),budget_receipt={'spent':5}))


def test_exact_checkpoint_reuses_without_recomputing_or_changing_observation(tmp_path):
    value=request();saved=execution._save_outcome(tmp_path,value,outcome(value),nullcontext,lambda:False)
    retry=dict(value,attempt='next-process',input_assets=[dict(path='other-staging-directory')],execution_slots=32)
    assert execution._saved(tmp_path,retry,resume=True)==saved
    assert execution._resume_state(saved)['previous']['budget_receipt']=={'spent':5}
    assert execution._resume_state(saved)['completed_analysis']['findings']==[{'id':'keep'}]


def test_continuation_checkpoint_keeps_stable_analysis_owner_and_old_judgment(tmp_path):
    initial=request();first=execution._save_outcome(tmp_path,initial,outcome(initial),nullcontext,lambda:False)
    original=(tmp_path/'unit.json').read_bytes()
    continued=copy.deepcopy(initial);continued.update(unit_identity='revision-2',analysis_unit_identity='unit')
    produced=outcome(continued)
    with pytest.raises(native_unit.NativeUnitRejected,match='frozen source identities'):
        execution._save_outcome(tmp_path,continued,produced,nullcontext,lambda:False)
    produced['receipt']['analysis_unit_identity']='unit'
    second=execution._save_outcome(tmp_path,continued,produced,nullcontext,lambda:False)
    assert second['analysis_unit_identity']==first['analysis_unit_identity']=='unit'
    assert second['unit_identity']=='revision-2'
    assert (tmp_path/'unit.json').read_bytes()==original
    assert execution._saved(tmp_path,dict(continued,analysis_unit_identity='other'),resume=True) is None
    assert execution._load_outcome(second)['receipt']['analysis_unit_identity']=='unit'


@pytest.mark.parametrize('change',['kernel','side','source','config'])
def test_changed_frozen_input_or_kernel_cannot_reuse(tmp_path,change):
    value=request();execution._save_outcome(tmp_path,value,outcome(value),nullcontext,lambda:False)
    retry=copy.deepcopy(value)
    if change=='kernel':retry['implementation']['artifact_sha256']='b'*64
    if change=='side':retry['manifest']['sources'][0]['side']='baseline'
    if change=='source':retry['manifest']['sources'][0]['sha256']='different'
    if change=='config':retry['manifest']['config']['threshold']=123
    assert execution._saved(tmp_path,retry,resume=True) is None


@pytest.mark.parametrize('change',['attempt','source','eligibility'])
def test_late_or_incomplete_result_is_not_published(tmp_path,change):
    value=request();result=outcome(value)
    if change=='attempt':result['attempt']='late-attempt'
    if change=='source':result['receipt']['source_identities'][0]['side']='baseline'
    if change=='eligibility':result['continuation']['investigation']={}
    with pytest.raises(native_unit.NativeUnitRejected):
        execution._save_outcome(tmp_path,value,result,nullcontext,lambda:False)
    assert not list(tmp_path.iterdir())


def test_cancelled_owner_cannot_publish_completed_native_result(tmp_path):
    value=request()
    with pytest.raises(native_unit.NativeUnitCancelled):
        execution._save_outcome(tmp_path,value,outcome(value),nullcontext,lambda:True)
    assert not list(tmp_path.iterdir())


def test_corrupted_checkpoint_does_not_restore_budget_or_conclusions(tmp_path):
    value=request();reference=execution._save_outcome(tmp_path,value,outcome(value),nullcontext,lambda:False)
    path=tmp_path/'unit.json';document=json.loads(path.read_text(encoding='utf-8'))
    document['continuation']['budget_receipt']['spent']=0
    path.write_text(json.dumps(document),encoding='utf-8')
    with pytest.raises(native_unit.NativeUnitRejected,match='integrity'):
        execution._resume_state(reference)


@pytest.mark.parametrize('kind',['startup','fence-gap'])
def test_window_modes_preserve_native_continuation_inventory(tmp_path,kind):
    value=request();value['kind']=kind
    reference=execution._save_outcome(tmp_path,value,outcome(value),nullcontext,lambda:False)
    assert reference['continuation_observation_ids']==['obs']
    assert execution._load_outcome(reference)['receipt']['kind']==kind


def test_malformed_continuation_cannot_publish_even_with_completed_status(tmp_path):
    value=request();result=outcome(value);result['continuation']=['not an object']
    with pytest.raises(native_unit.NativeUnitRejected,match='continuation object'):
        execution._save_outcome(tmp_path,value,result,nullcontext,lambda:False)
    assert not list(tmp_path.iterdir())


def test_explicit_history_is_frozen_and_resume_does_not_reselect(tmp_path):
    from types import SimpleNamespace
    class Catalog:
        def __init__(self):self.calls=[]
        def selected_problem_revisions(self,runs):
            self.calls.append(list(runs));return [dict(revision_id='revision-1',status='insufficient')]
    catalog=Catalog()
    context=SimpleNamespace(run=tmp_path,config={'history_runs':['old-run']},
        analysis_fingerprint='fingerprint',catalog=catalog,publication_guard=nullcontext)
    first=freeze_history(context.run,context.analysis_fingerprint,context.config['history_runs'],
        context.catalog.selected_problem_revisions,context.publication_guard)
    assert freeze_history(context.run,context.analysis_fingerprint,context.config['history_runs'],
            getattr(getattr(context,'catalog',None),'selected_problem_revisions',None),
            context.publication_guard,require_existing=True)==first
    assert catalog.calls==[['old-run']]
    context.config['history_runs']=['another-run']
    with pytest.raises(native_unit.NativeUnitRejected,match='frozen analysis'):
        freeze_history(context.run,context.analysis_fingerprint,context.config['history_runs'],
        context.catalog.selected_problem_revisions,context.publication_guard)


def test_continuation_cannot_invent_a_missing_historical_snapshot(tmp_path):
    from types import SimpleNamespace
    context=SimpleNamespace(run=tmp_path,config={'history_runs':['old-run']},
        analysis_fingerprint='fingerprint',publication_guard=nullcontext)
    with pytest.raises(native_unit.NativeUnitRejected,match='no frozen historical input'):
        freeze_history(context.run,context.analysis_fingerprint,context.config['history_runs'],
            getattr(getattr(context,'catalog',None),'selected_problem_revisions',None),
            context.publication_guard,require_existing=True)
    assert not list(tmp_path.iterdir())


def test_native_reduction_receives_verified_file_references_not_python_statistics(monkeypatch):
    captured=[]
    def reduce(value,**kwargs):
        captured.append(value)
        return dict(kind='fence-gap',status='partial',windows=[])
    monkeypatch.setattr(native_unit,'reduce',reduce)
    manifest=request()['manifest'];references=[{'path':'derived.json','sha256':'a'*64,'bytes':9}]
    result=execution._reduce(manifest,references,'fingerprint',{},kind='fence-gap',cancelled=lambda:False)
    assert result['status']=='partial'
    assert captured[0]['receipts'] is references
    assert captured[0]['frozen_input']['manifest'] is manifest


def test_native_reduction_cannot_return_different_run(monkeypatch):
    monkeypatch.setattr(native_unit,'reduce',lambda *args,**kwargs:dict(status='completed',run_id='other'))
    with pytest.raises(native_unit.NativeUnitRejected,match='another run'):
        execution._reduce(request()['manifest'],[],'fingerprint',{},cancelled=lambda:False)


def test_internal_population_summary_is_not_a_publishable_business_result(monkeypatch):
    monkeypatch.setattr(native_unit,'reduce',lambda *args,**kwargs:dict(status='partial',run_id='run',
        analysis_fingerprint='fingerprint',schema='native-analysis-unit-reduction/1',groups=[]))
    with pytest.raises(native_unit.NativeUnitRejected,match='business result schema'):
        execution._reduce(request()['manifest'],[],'fingerprint',{},cancelled=lambda:False)
