from pathlib import Path
import json
import pytest
from perfsage.evolution import implementation
from perfsage.evolution.store import EvolutionStore


def prepared(tmp_path,monkeypatch):
    core=tmp_path/'core';(core/'src').mkdir(parents=True);(core/'native').mkdir()
    (core/'src'/'main.py').write_text('read only',encoding='utf8')
    private=tmp_path/'private';private.mkdir()
    monkeypatch.setattr(implementation,'core_root',lambda:core)
    store=EvolutionStore(tmp_path/'state');candidate=store.save_candidate(dict(mechanism_id='private.test'),dict(status='source_verified_pending_behavior_review'))
    settings=dict(private_workspace=str(private),implementation_checks=[['tool','test']])
    return store,settings,core,implementation.prepare(store,settings,candidate)


def test_private_task_is_separate_and_cannot_approve_release(tmp_path,monkeypatch):
    store,settings,core,result=prepared(tmp_path,monkeypatch)
    task=store.implementation_task(result['task_id'])
    assert core not in Path(result['path']).parents
    assert not task['release_approved'] and task['runtime_extension_loader']=='not_implemented'
    assert implementation.prepare(store,settings,task['candidate_id'])==result
    assert task['checks']==[['tool','test']]
    assert task['native_boundaries']['scenario_abi']==2
    assert task['native_boundaries']['public_lifecycle_abi']==1
    assert task['native_boundaries']['private_extension_sdk']=='not_implemented'
    assert task['contract_resources']['analysis_ir'].endswith('analysis-ir.schema.json')


def test_agent_edit_of_task_copy_is_not_trusted(tmp_path,monkeypatch):
    store,settings,core,result=prepared(tmp_path,monkeypatch)
    path=Path(result['path']);value=json.loads(path.read_text());value['checks']=[['untrusted','command']]
    path.write_text(json.dumps(value),encoding='utf8')
    assert store.implementation_task(result['task_id'])['checks']==[['tool','test']]
    with pytest.raises(ValueError,match='modified'):implementation.prepare(store,settings,value['candidate_id'])


def test_core_change_prevents_validation_and_disabled_checks_do_not_execute(tmp_path,monkeypatch):
    store,settings,core,result=prepared(tmp_path,monkeypatch)
    with pytest.raises(ValueError,match='disabled'):implementation.verify(store,settings,result['task_id'])
    (core/'src'/'main.py').write_text('changed by another window',encoding='utf8')
    with pytest.raises(ValueError,match='core changed'):implementation.verify(store,settings,result['task_id'])


@pytest.mark.parametrize('location',['core','core/sub'])
def test_private_workspace_cannot_be_inside_replaced_core(tmp_path,monkeypatch,location):
    root=tmp_path/'core';(tmp_path/location).mkdir(parents=True)
    with pytest.raises(ValueError):implementation.private_root(tmp_path/location,root)
