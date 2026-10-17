"""Native target-only captures may create multiple internal receipts per unit."""
from dataclasses import asdict
from io import BytesIO
from pathlib import Path
import os
import sys
from perfsage.runtime.contracts import ObjectRef,ResourceDemand,encode
from perfsage.runtime.coordinator import ExecutionCoordinator
from perfsage.runtime.node_workspace import NodeAnalysisCommand
from perfsage.runtime.process_executor import ProcessWorkExecutor
from perfsage.runtime.source_materialization import read_descriptor
from perfsage.runtime.workflow import WorkerActivity
from perfsage.workbench.processes import ProcessTree
from test_runtime_work_planner import registered


def test_multiple_ordered_receipts_assemble_after_node_cleanup(tmp_path,monkeypatch):
    native=Path(os.environ.get('PERFSAGE_TEST_NATIVE_LIBRARY') or os.environ.get('PERFSAGE_NATIVE_LIBRARY') or 'build/perfsage-result-assembly-20261015.dll').resolve()
    monkeypatch.setenv('PERFSAGE_NATIVE_LIBRARY',str(native));monkeypatch.setenv('PERFSAGE_INTERVAL_LIBRARY',str(native))
    monkeypatch.setenv('PYTHONPATH',str(Path('src').resolve()))
    objects,planner,repository,original,publication,_=registered(tmp_path,cases=2)
    plan=read_descriptor(objects,original.request_ref,access_domain='project')
    sources=read_descriptor(objects,ObjectRef(**plan['sources_ref']),access_domain='project',max_bytes=8*1024*1024)
    sources=[row for row in sources if row['side']=='target']
    directory=str(tmp_path/'captures')
    contexts={}
    for ordinal,row in enumerate(sources):
        row['name']='input%d.ftrace'%ordinal;row['path']=directory+'/'+row['name']
        contexts[row['source_id']]=dict(data_directory=directory,business_identity_required=False)
    metadata=dict(contexts=contexts,prepared_local_tools=dict(scopes=[],coverage=[dict(side='target',data_directory=directory)]),maps=[])
    prepared=objects.put(BytesIO(encode(metadata).encode()),schema_version='codrax-prepared-inputs/1',access_domain='project')
    frozen=planner.freeze_request(sources,prepared,plan['configuration'],access_domain='project',plan_revision='plan/1')
    task=repository.create_idempotent('multi-receipt',frozen)
    coordinator=ExecutionCoordinator(repository,publication);units=coordinator.register_prepared_plan(planner,task)
    assert len(units)==2
    repository.register_node('node',ResourceDemand(1,0,1024*1024))
    command=NodeAnalysisCommand(sys.executable,objects,tmp_path.parent/'multi-node',repository=repository)
    owner=lambda args,**kwargs:ProcessTree(args,log_path=tmp_path/'child.log')
    executor=ProcessWorkExecutor(tmp_path/'scratch',owner,command,timeout_seconds=120,release_storage=command.release_storage)
    worker=WorkerActivity(repository,executor,'node',lambda _:ResourceDemand(1,0,1024*1024),access_domains=('project',),publication=publication)
    first=worker.execute(units[0]);manifest=read_descriptor(objects,first.artifacts[0],access_domain='project')
    assert manifest['case_receipts']==[] and manifest['case_receipts_ref']['schema_version']=='codrax-case-receipt-index/1'
    from perfsage.runtime.case_results import CommittedCaseResults
    receipts=list(CommittedCaseResults(repository,objects).receipts(task.task_id))
    assert [[row['source_id'] for row in part['source_identities']] for part in receipts]==[[row['source_id']] for row in sources]
    with monkeypatch.context() as scoped:
        original_open=objects.open
        def small_only(ref,**options):
            assert ref.schema_version!='codrax-case-receipt/1','population reads must not stream large receipts'
            return original_open(ref,**options)
        scoped.setattr(objects,'open',small_only)
        populations=list(CommittedCaseResults(repository,objects).populations(task.task_id))
        candidates=list(CommittedCaseResults(repository,objects).candidates(task.task_id))
    assert [row['status'] for row in populations]==['complete','complete']
    assert [row['population']['target_jank'] for row in populations]==[1,1]
    assert [row['status'] for row in candidates]==['complete','complete']
    assert [len(row['candidates']['records']) for row in candidates]==[1,1]
    with monkeypatch.context() as scoped:
        original_open=objects.open
        def small_only(ref,**options):
            assert ref.schema_version!='codrax-case-receipt/1'
            return original_open(ref,**options)
        scoped.setattr(objects,'open',small_only)
        population_snapshot=coordinator.freeze_population(objects,task.task_id,1)
        assert coordinator.freeze_population(objects,task.task_id,1)==population_snapshot
    frozen=read_descriptor(objects,population_snapshot,access_domain='project',max_bytes=8*1024*1024)
    assert frozen['total_target_jank']==2 and len(frozen['commits'])==1
    investigation=coordinator.freeze_investigation(objects,task.task_id,1,.1)
    allocation=read_descriptor(objects,investigation,access_domain='project',max_bytes=8*1024*1024)
    assert allocation['reserved']==0 # Both fixture frames are already explained deterministically.
    assert len(allocation['parts'])==2 and allocation['policy']['readiness']=='requires_source_validation'
    assert coordinator.freeze_investigation(objects,task.task_id,1,.1)==investigation
    assert not list(command.workspaces.root.iterdir())
    final=worker.execute(units[1]);assert coordinator.finalize(task.task_id,1).status=='completed'
    assert coordinator.freeze_population(objects,task.task_id,1)==population_snapshot
    final_manifest=read_descriptor(objects,final.artifacts[0],access_domain='project')
    from perfsage.vnext.result_store import read_result
    def result(value):
        ref=ObjectRef(**next(row['ref'] for row in value['members'] if row['name']=='analysis.json'))
        return read_result(objects.local_read_path(ref,access_domain='project'),keys=('findings','coverage','case_batch_execution'))
    before=result(manifest);after=result(final_manifest)
    assert after['coverage']==before['coverage'] and after['case_batch_execution']['completed']==2
    assert len(after['findings'])==len(before['findings'])==2
    for old,new in zip(before['findings'],after['findings']):
        for field in ('source_id','observation_id','metric_id','measurement','top_function','causal_function','result'):
            assert old.get(field)==new.get(field),field
    assert worker.execute(units[0])==first
