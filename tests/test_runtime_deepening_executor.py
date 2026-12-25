from io import BytesIO
from pathlib import Path
import sys

from perfsage.runtime.contracts import ResourceDemand,encode
from perfsage.runtime.deepening import DeepeningTasks
from perfsage.runtime.deepening_executor import DeepeningExecutor
from perfsage.runtime.source_materialization import read_descriptor
from perfsage.runtime.workflow import WorkerActivity,PublicationService
from perfsage.workbench.processes import ProcessTree
from test_runtime_deepening_source import fixture,repository


def test_owned_model_process_commits_with_preanalysis_and_cleans_private_bytes(repository,tmp_path,monkeypatch):
    from perfsage.codrax_capacity import record_agent_outcome
    monkeypatch.setenv('PERFSAGE_CODRAX_CAPACITY_DIR',str(tmp_path/'slots'))
    objects,source,plan,_,_=fixture(repository,tmp_path)
    profile=dict(enabled=True,semantic_version='transport-fixture/1',executables=[dict(id='fixture',path=sys.executable,
        args=[str(Path('tests/fixtures/runtime_model_endpoint.py').resolve()),'{request_json}','{output_json}'])])
    preferred=dict(profile['executables'][0],id='preferred',capacity_key='preferred')
    profile['executables'].append(preferred)
    record_agent_outcome(preferred,'succeeded',2)
    profile_ref=objects.put(BytesIO(encode(profile).encode()),schema_version='codrax-model-profile/1',access_domain='project')
    task,units=DeepeningTasks(repository,objects).register(plan,profile_ref)
    executor=DeepeningExecutor(repository,objects,plan,tmp_path/'node',sys.executable,ProcessTree,timeout_seconds=20)
    worker=WorkerActivity(repository,executor,'node',lambda _:ResourceDemand(),access_domains=('project',),
        publication=PublicationService(repository,objects))
    commit=worker.execute(units[0].unit_id)
    result=read_descriptor(objects,commit.artifacts[0],access_domain='project',max_bytes=8*1024*1024)
    assert result['status']=='candidate' and result['output']['result']['status']=='unknown'
    assert result['output']['endpoint_id']=='preferred'
    assert worker.execute(units[0].unit_id)==commit
    assert repository.finalize_if_current(task.task_id,1).status=='completed'
    assert not list(executor.sources.workspaces.root.iterdir())
    objects.verify(source)


def test_cancel_stops_model_tree_before_private_storage_release(repository,tmp_path):
    from concurrent.futures import ThreadPoolExecutor
    from time import monotonic,sleep
    import pytest
    from perfsage.runtime.investigation_consumption import InvestigationUncertain
    objects,source,plan,_,_=fixture(repository,tmp_path)
    profile=dict(enabled=True,semantic_version='transport-slow/1',executables=[dict(id='fixture',path=sys.executable,
        args=[str(Path('tests/fixtures/runtime_model_endpoint.py').resolve()),'{request_json}','{output_json}','slow'])])
    ref=objects.put(BytesIO(encode(profile).encode()),schema_version='codrax-model-profile/1',access_domain='project')
    task,units=DeepeningTasks(repository,objects).register(plan,ref)
    lease=repository.claim(units[0].unit_id,'model-owner','node',ResourceDemand())
    executor=DeepeningExecutor(repository,objects,plan,tmp_path/'node',sys.executable,ProcessTree,timeout_seconds=20)
    with ThreadPoolExecutor(max_workers=1) as pool:
        future=pool.submit(executor.execute,units[0],lease)
        deadline=monotonic()+10
        while not list(executor.process.root.rglob('entered')) and monotonic()<deadline:sleep(.05)
        assert list(executor.process.root.rglob('entered'))
        repository.request_cancel(task.task_id,task.revision)
        receipt=executor.cancel(lease)
        with pytest.raises(InvestigationUncertain):future.result(10)
    assert receipt.compute_stopped and receipt.memory_released and receipt.storage_released
    assert not list(executor.sources.workspaces.root.iterdir())
    objects.verify(source)
