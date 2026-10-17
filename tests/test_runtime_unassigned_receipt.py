import os
"""Real native delivery for ordinary captures without formal case metadata."""
from dataclasses import asdict
from io import BytesIO
from pathlib import Path
import sys
import pytest
from perfsage.runtime.contracts import ObjectRef,ResourceDemand,encode
from perfsage.runtime.coordinator import ExecutionCoordinator
from perfsage.runtime.node_workspace import NodeAnalysisCommand
from perfsage.runtime.process_executor import ProcessWorkExecutor
from perfsage.runtime.source_materialization import read_descriptor
from perfsage.runtime.workflow import WorkerActivity
from perfsage.workbench.processes import ProcessTree
from test_runtime_work_planner import registered


@pytest.mark.parametrize('invalid',[False,'empty','unsupported'],ids=('ordinary-capture','empty-capture','unsupported-input'))
def test_unassigned_capture_delivers_self_contained_receipt_and_report(tmp_path,monkeypatch,invalid):
    native=Path(os.environ.get('PERFSAGE_TEST_NATIVE_LIBRARY') or os.environ.get('PERFSAGE_NATIVE_LIBRARY') or 'build/perfsage-result-assembly-20261015.dll').resolve()
    monkeypatch.setenv('PERFSAGE_NATIVE_LIBRARY',str(native));monkeypatch.setenv('PERFSAGE_INTERVAL_LIBRARY',str(native))
    monkeypatch.setenv('PYTHONPATH',str(Path('src').resolve()))
    objects,planner,repository,original,publication,_=registered(tmp_path,cases=1)
    plan=read_descriptor(objects,original.request_ref,access_domain='project')
    sources=read_descriptor(objects,ObjectRef(**plan['sources_ref']),access_domain='project',max_bytes=8*1024*1024)
    metadata=read_descriptor(objects,ObjectRef(**plan['prepared_ref']),access_domain='project')
    metadata['prepared_local_tools']['scopes']=[]
    metadata['prepared_local_tools']['coverage']=[]
    for source in sources:
        directory=str(tmp_path/'captures'/source['side'])
        source['path']=directory+'/input.ftrace'
        metadata['contexts'][source['source_id']]=dict(data_directory=directory,business_identity_required=False)
        metadata['prepared_local_tools']['coverage'].append(dict(side=source['side'],data_directory=directory))
    if invalid:
        payload=b'# tracer: nop\n# sched_switch: no records\n' if invalid=='empty' else b'not a trace\n'
        ref=objects.put(BytesIO(payload),schema_version='codrax-trace-source/1',access_domain='project')
        for source in sources:source['ref']=asdict(ref)
    prepared=objects.put(BytesIO(encode(metadata).encode()),schema_version='codrax-prepared-inputs/1',access_domain='project')
    frozen=planner.freeze_request(sources,prepared,plan['configuration'],access_domain='project',plan_revision='plan/1')
    task=repository.create_idempotent('ordinary-'+str(invalid),frozen)
    coordinator=ExecutionCoordinator(repository,publication)
    units=coordinator.register_prepared_plan(planner,task)
    assert len(units)==2 and repository.load_unit(units[0]).case_execution is None
    repository.register_node('node',ResourceDemand(1,0,1024*1024))
    command=NodeAnalysisCommand(sys.executable,objects,tmp_path.parent/('unassigned-'+str(invalid)),repository=repository)
    def release_storage(lease):
        for path in command.workspaces.root.glob('*/e/*/analysis.json'):
            from perfsage.vnext.result_store import read_result
            saved=read_result(path,keys=('status','sources'))
            if saved['status']=='failed':print('failed source diagnostics:',saved)
        return command.release_storage(lease)
    owner=lambda args,**kwargs:ProcessTree(args,log_path=tmp_path/'child.log')
    executor=ProcessWorkExecutor(tmp_path/'scratch',owner,command,timeout_seconds=120,release_storage=release_storage)
    worker=WorkerActivity(repository,executor,'node',lambda _:ResourceDemand(1,0,1024*1024),access_domains=('project',),publication=publication)
    if invalid=='unsupported':
        from perfsage.runtime.process_executor import ChildExecutionError
        with pytest.raises(ChildExecutionError):worker.execute(units[0])
        assert repository.load_unit_commit(units[0]) is None
        assert not list(command.workspaces.root.iterdir())
        return
    committed=worker.execute(units[0])
    manifest=read_descriptor(objects,committed.artifacts[0],access_domain='project')
    parent_ref=ObjectRef(**next(row['ref'] for row in manifest['members'] if row['name']=='analysis.json'))
    from perfsage.vnext.result_store import read_result
    parent=read_result(objects.local_read_path(parent_ref,access_domain='project'),keys=('findings',))['findings']
    from perfsage.runtime.case_results import CommittedCaseResults
    receipt=list(CommittedCaseResults(repository,objects).receipts(task.task_id))[0]
    assert {row['source_id'] for row in receipt['facts']['sources']}=={row['source_id'] for row in sources}
    assert not list(command.workspaces.root.iterdir())
    final=worker.execute(units[1]);assert coordinator.finalize(task.task_id,1).status=='completed'
    value=read_descriptor(objects,final.artifacts[0],access_domain='project')
    from perfsage.vnext.result_store import read_result
    analysis=ObjectRef(**next(row['ref'] for row in value['members'] if row['name']=='analysis.json'))
    result=read_result(objects.local_read_path(analysis,access_domain='project'),keys=('findings','coverage'))
    assert result['coverage']['sources']==2
    assert len(result['findings'])==len(parent)
    for original,combined in zip(parent,result['findings']):
        for field in ('source_id','observation_id','metric_id','measurement','top_function','causal_function','result'):
            assert combined.get(field)==original.get(field),field
    if invalid:
        assert not result['findings'] and result['coverage']['invalid_traces']==2
    else:assert result['findings']
    # Replay consumes the committed reference rather than recalculating.
    assert worker.execute(units[0])==committed
