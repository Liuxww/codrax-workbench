"""A16 independent H01 acceptance; real delivered native library, no solver mocks.

Only synthetic input construction is shared with prior tests. Expectations and
publication, isolation, invariance and continuation checks are owned here.
"""
from contextlib import nullcontext
import copy
import hashlib
import json
import os
from pathlib import Path
import sys
import time

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'tests'))
from test_workbench_execution import service, prepared_request, create_job
from test_history_h01 import saved_result
from test_history_assembly_h01 import FRAME, config
from perfsage import native_unit
from perfsage.workbench import worker
from perfsage.vnext import tasks
from perfsage.vnext.history_snapshots import freeze_history, frozen_history_summary

OUT = ROOT / 'outputs/sprint-20261018-a16/h01-assembly-independent'
DLL_SHA = '9fee1662bf36f3ecfc8c3413ed1f2804fa601f8bd6150c4afcb820d893a530dd'


def digest(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def write(name, value):
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / name).write_text(json.dumps(value, ensure_ascii=False, indent=2)+'\n', encoding='utf8')


@pytest.fixture(scope='module', autouse=True)
def bind_candidate():
    delivery_path = ROOT / 'outputs/sprint-20261018-a02/h01-assembly/delivery.json'
    assert digest(delivery_path) == 'f4237cf092749a90f5aba00873b3623999effea03287783d7a4d6ff9af8bca89'
    delivery = json.loads(delivery_path.read_text(encoding='utf8'))
    library = Path(os.environ['PERFSAGE_NATIVE_LIBRARY']).resolve()
    assert digest(library) == DLL_SHA
    build_path = library.with_suffix(library.suffix+'.build.json')
    assert digest(build_path) == delivery['native']['build_sha256']
    build = json.loads(build_path.read_text(encoding='utf8'))
    assert len(build['sources']) == 131
    expected = {**build['sources'], **{str(ROOT/k):v for k,v in delivery['files'].items()}}
    assert {name:digest(name) for name in expected} == expected
    assert native_unit.implementation_identity() == {'abi':1, 'artifact_sha256':DLL_SHA}
    write('source-before.json', expected)
    yield
    after = {name:digest(name) for name in expected}
    write('source-after.json', after)
    assert after == expected
    assert digest(library) == DLL_SHA


@pytest.fixture(autouse=True)
def real_native_receipt(monkeypatch, request):
    """Observe actual delegates without replacing native results or decisions."""
    calls = []
    for name in ('execute', 'reduce'):
        original = getattr(native_unit, name)
        def observed(value, _name=name, _original=original, **kwargs):
            started = time.perf_counter()
            result = _original(value, **kwargs)
            frozen = value.get('frozen_input', {})
            history = frozen.get('history_summary_input')
            calls.append(dict(call=_name, seconds=time.perf_counter()-started,
                history_snapshot=history.get('snapshot_identity') if history else None,
                history_selected=history.get('selected_runs') if history else None,
                per_unit_history=('history_summary_input' in value.get('manifest', {})),
                actual_result_schema=result.get('schema')))
            return result
        monkeypatch.setattr(native_unit, name, observed)
    yield calls
    write(request.node.name+'.native.json', dict(candidate_sha256=DLL_SHA, calls=calls))


def artifact(store, job_id, name='analysis.json'):
    with store.db() as db:
        job = dict(db.execute('SELECT * FROM jobs WHERE id=?',(job_id,)).fetchone())
        row = dict(db.execute("SELECT * FROM artifacts WHERE job_id=? AND name=? AND state='published'", (job_id,name)).fetchone())
    assert job['status'] in ('completed', 'partial')
    assert digest(row['path']) == row['sha256']
    return job, row, json.loads(Path(row['path']).read_text(encoding='utf8'))


def history(result):
    return result['comparison_contract']['history_comparison_detail']


def task_result(workspace, task, **kwargs):
    outcome = tasks.execute_task(workspace, task['run_id'], defer_retention=True, **kwargs)
    assert outcome['status'] in ('completed','partial')
    status = tasks.task_status(workspace, task['run_id'])
    assert Path(status['artifacts']['report.html']).is_file()
    path = status['artifacts'].get('analysis.json', status['artifacts'].get('result.json'))
    return json.loads(Path(path).read_text(encoding='utf8'))


def test_worker_explicit_mode_archive_selection_and_no_history_isolation(service, real_native_receipt):
    request, _ = prepared_request(service, 'fence-gap')
    prior = create_job(service, 'prior-mode', request)
    worker.execute_job(service, prior['id'], 1)
    old_job, registered, old_result = artifact(service, prior['id'], 'result.json')
    assert old_result.get('run_id',old_job['engine_run_id']) == old_job['engine_run_id']
    registered_before = Path(registered['path']).read_bytes()

    selected = copy.deepcopy(request)
    selected.update(kind='trace', history_ids=[prior['id']])
    selected.pop('windows')
    selected['configuration'].update(history_runs=['implicit-foreign'],
        history_result_refs={'implicit-foreign':{'path':'C:/not-authorized.json','sha256':'0'*64}})
    current = create_job(service, 'selected', selected)
    worker.execute_job(service, current['id'], 1)
    job, output, result = artifact(service, current['id'])
    run = Path(output['path']).parent
    frozen_bytes = (run/'native-history-input.json').read_bytes()
    frozen = json.loads(frozen_bytes)
    assert frozen['selected_runs'] == [old_job['engine_run_id']]
    assert len(frozen['result_summaries']) == 1
    summary = frozen['result_summaries'][0]
    assert summary['status'] == 'saved'
    assert summary['provenance'] == 'from_registered_artifact'
    assert summary['summary']['run_id'] == old_job['engine_run_id']
    assert Path(registered['path']).read_bytes() == registered_before
    refs = json.loads((run/'import.json').read_text(encoding='utf8'))['config']['history_result_refs']
    assert refs == {old_job['engine_run_id']:{'path':registered['path'],'sha256':registered['sha256']}}
    assert history(result)['selected_runs'] == [old_job['engine_run_id']]

    # Same data without explicit selection cannot inherit a profile's history.
    plain = copy.deepcopy(selected)
    plain.pop('history_ids')
    plain_job = create_job(service, 'unselected', plain)
    worker.execute_job(service, plain_job['id'], 1)
    _, plain_art, plain_result = artifact(service, plain_job['id'])
    imported = json.loads((Path(plain_art['path']).parent/'import.json').read_text(encoding='utf8'))['config']
    assert imported['history_runs'] == [] and 'history_result_refs' not in imported
    assert 'history_comparison_detail' not in plain_result['comparison_contract']
    assert len(result['findings']) == len(plain_result['findings']) > 0
    assert result['operation_frame_inventory']['frame_count'] == plain_result['operation_frame_inventory']['frame_count']
    # Original primary names/order are independent of historical summary intake.
    primary = lambda value:[r.get('primary_conclusion') for r in value['findings']]
    assert all(item is not None for item in primary(result))
    assert primary(result) == primary(plain_result)
    assert all(not row['per_unit_history'] for row in real_native_receipt)
    assert len([row for row in real_native_receipt if row['history_snapshot']]) == 1
    write('worker-proof.json',dict(prior_kind='fence-gap', selected_runs=frozen['selected_runs'],
        primary=primary(result), findings=len(result['findings']),
        frame_count=result['operation_frame_inventory']['frame_count'],
        frozen_sha256=hashlib.sha256(frozen_bytes).hexdigest(), published_sha256=output['sha256']))


def test_global_native_preserves_zero_unknown_and_does_not_multiply_history(tmp_path, real_native_receipt):
    cfg = config()
    refs = {}
    for name, count in (('normal',0),('unknown',None)):
        value = saved_result(name)
        value['metrics'][0]['count'] = count
        if count is None:
            value['operation_frame_inventory'].update(normal_frames=0,unknown_frames=10)
        path = tmp_path/(name+'.json')
        path.write_text(json.dumps(value),encoding='utf8')
        refs[name] = dict(path=str(path.resolve()),sha256=digest(path))
    refs['unavailable'] = None
    cfg.update(history_runs=list(refs), history_result_refs=refs)
    paths = []
    for index in range(3):
        path = tmp_path/('frame%d.ftrace'%index)
        path.write_text(FRAME.replace('701',str(811+index)),encoding='utf8')
        paths.append(str(path))
    workspace = tmp_path/'work'
    task = tasks.submit_trace_task(workspace,'independent-history',paths,configuration=cfg)
    result = task_result(workspace,task)
    detail = history(result)
    assert len(detail['populations']) == 2
    assert [r['frame_population']['frame_count'] for r in detail['populations']] == [10,10]
    assert sum(r['normal_samples'] for r in detail['cohorts']) == 1
    assert sum(r['unknown_samples'] for r in detail['cohorts']) == 1
    values = {m['run_id']:m['value'] for c in detail['cohorts'] for m in c['members']}
    assert values == {'normal':0,'unknown':None}
    assert detail['unavailable'] == [dict(run_id='unavailable', reason='registered_result_missing')]
    assert result['operation_frame_inventory']['frame_count'] == 3
    reductions = [r for r in real_native_receipt if r['call']=='reduce']
    assert len(reductions) == 1 and reductions[0]['history_selected'] == list(refs)
    assert all(not row['per_unit_history'] for row in real_native_receipt)
    run = workspace/'e'/task['run_id']
    frozen = (run/'native-history-input.json').read_bytes()
    for ref in refs.values():
        if ref:Path(ref['path']).unlink()
    again = task_result(workspace,task,resume=True)
    assert history(again) == detail
    assert (run/'native-history-input.json').read_bytes() == frozen
    write('population-proof.json',dict(history=detail, current_frame_count=3,
        frozen_sha256=hashlib.sha256(frozen).hexdigest()))


def test_frontier_continuation_keeps_history_even_when_latest_archive_is_corrupt(tmp_path, monkeypatch, real_native_receipt):
    from perfsage.vnext.engine import continue_investigation
    from perfsage.vnext.result_store import ResultReader
    # Reuse the author's raw wakeup fixture, not its assertions or execution.
    fixture_source = (ROOT/'tests/test_history_assembly_h01.py').read_text(encoding='utf8')
    wakeup = fixture_source.split("path.write_text('''h01.app",1)[1].split("''',encoding='utf8')",1)[0]
    path = tmp_path/'frontier.ftrace'
    path.write_text('h01.app'+wakeup,encoding='utf8')
    archive = tmp_path/'chosen.json'
    archive.write_text(json.dumps(saved_result('chosen')),encoding='utf8')
    cfg = config()
    cfg['budgets']['max_investigation_nodes'] = 1
    cfg['thresholds']['sleep_wakeup_min_duration_us'] = 0
    cfg.update(history_runs=['chosen'],history_result_refs={'chosen':dict(path=str(archive.resolve()),sha256=digest(archive))})
    workspace = tmp_path/'work'
    task = tasks.submit_trace_task(workspace,'independent-frontier',[str(path)],configuration=cfg)
    first = task_result(workspace,task)
    run = workspace/'e'/task['run_id']
    order = json.loads((run/'native-unit-order.json').read_text(encoding='utf8'))
    eligible = [item for receipt in order['receipts'] for item in receipt.get('continuation_observation_ids',[])]
    assert eligible
    snapshot = (run/'native-history-input.json').read_bytes()
    archive.unlink()
    archive.write_text('{a newer broken archive',encoding='utf8')
    original = ResultReader.read
    def no_archive(self, keys=None):
        assert self.path.resolve() != archive.resolve(), 'Continuation followed live history'
        return original(self, keys)
    monkeypatch.setattr(ResultReader,'read',no_archive)
    native_start = len(real_native_receipt)
    continued = continue_investigation(run,additional_nodes=4,observation_ids=eligible)
    new_calls = real_native_receipt[native_start:]
    assert any(c['call']=='execute' for c in new_calls)
    assert len([c for c in new_calls if c['call']=='reduce']) == 1
    assert continued['analysis_generation'] == 2
    assert history(continued) == history(first)
    assert (run/'native-history-input.json').read_bytes() == snapshot
    saved = json.loads((run/'analysis.json').read_text(encoding='utf8'))
    assert saved['continuations'][-1]['observations']
    changes = [(r['prior_nodes'],r['current_nodes'],r['remaining_frontier']) for r in saved['continuations'][-1]['observations']]
    assert changes == [(1,3,0)]
    assert len(saved['findings']) == len(first['findings'])
    assert history(saved) == history(first)
    assert (run/'report.html').is_file()
    order['history_summary_identity'] = 'tampered'
    (run/'native-unit-order.json').write_text(json.dumps(order),encoding='utf8')
    count = len(real_native_receipt)
    with pytest.raises(native_unit.NativeUnitRejected,match='historical summary snapshot changed'):
        continue_investigation(run,additional_nodes=1)
    assert len(real_native_receipt) == count
    write('continuation-proof.json',dict(generation=2,changes=changes,
        findings=len(saved['findings']), history_snapshot=history(saved)['snapshot_identity'],
        native_continuation_calls=len(new_calls), follows_live_archive=False))


@pytest.mark.parametrize('failure',['missing','digest','run_id','foreign_keys'])
def test_registered_io_unknown_and_rejection_are_distinct(tmp_path,failure):
    path = tmp_path/'archive.json'
    path.write_text(json.dumps(saved_result('chosen' if failure!='run_id' else 'wrong')),encoding='utf8')
    refs = {'chosen':dict(path=str(path.resolve()),sha256=digest(path))}
    if failure=='missing':path.unlink()
    elif failure=='digest':refs['chosen']['sha256']='0'*64
    elif failure=='foreign_keys':refs['not-selected']=None
    run = tmp_path/'current'
    run.mkdir()
    if failure=='missing':
        freeze_history(run,'fp',['chosen'],lambda ids:[],nullcontext,result_refs=refs)
        assert frozen_history_summary(run)['results'] == [dict(run_id='chosen',status='unavailable',reason='saved_result_missing')]
    else:
        with pytest.raises(native_unit.NativeUnitRejected):
            freeze_history(run,'fp',['chosen'],lambda ids:[],nullcontext,result_refs=refs)
        assert not (run/'native-history-input.json').exists()


def test_foreign_project_history_is_rejected_before_native(service,real_native_receipt):
    request,_ = prepared_request(service,'trace')
    prior = create_job(service,'foreign-history',request,status='completed',engine_run_id='not-authorized')
    with service.db(write=True) as db:
        db.execute('INSERT INTO projects(id,name,created) VALUES(?,?,?)',('other','other',time.time()))
        db.execute('UPDATE jobs SET project_id=? WHERE id=?',('other',prior['id']))
    current = dict(request,history_ids=[prior['id']])
    job = create_job(service,'foreign-reference',current)
    count = len(real_native_receipt)
    with pytest.raises(ValueError,match='history_unavailable'):
        worker.submit_analysis(service,job,current)
    assert len(real_native_receipt) == count
    with service.db() as db:
        assert not db.execute('SELECT 1 FROM artifacts WHERE job_id=?',(job['id'],)).fetchone()
