import os
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict
from io import BytesIO
from pathlib import Path
import sys

import pytest
from perfsage.runtime.artifacts import LocalArtifactStore
from perfsage.runtime.contracts import ResourceDemand,encode
from perfsage.runtime.coordinator import ExecutionCoordinator
from perfsage.runtime.database import SQLiteDatabase
from perfsage.runtime.node_workspace import NodeAnalysisCommand
from perfsage.runtime.process_executor import ProcessWorkExecutor
from perfsage.runtime.repository import DurableTaskRepository,Conflict
from perfsage.runtime.source_materialization import read_descriptor
from perfsage.runtime.work_planner import WorkPlanner,UnsupportedExecutionPlan
from perfsage.runtime.workflow import PublicationService,WorkerActivity
from perfsage.workbench.processes import ProcessTree
from test_runtime_native_analysis_child import TRACE


def registered(tmp_path,*,cases=2,model=False,baseline_only=False,managed=False):
    objects=LocalArtifactStore(tmp_path/'objects')
    repository=DurableTaskRepository(SQLiteDatabase(tmp_path/'state.sqlite')).initialize()
    lifecycle=None
    if managed:
        from perfsage.runtime.source_lifetime import ManagedSources
        lifecycle=ManagedSources(repository,objects)
        ref=lifecycle.create(BytesIO(TRACE.encode()),access_domain='project',owner='prepare:comparison')
    else:ref=objects.put(BytesIO(TRACE.encode()),schema_version='codrax-trace-source/1',access_domain='project')
    sources=[];metadata=dict(contexts={},prepared_local_tools=dict(scopes=[],coverage=[]),maps=[])
    for case in range(cases):
        for side in ('target','baseline'):
            if baseline_only and side=='target':continue
            identity='source-%s-%d'%(side,case);directory=str(tmp_path/'logical'/side/('Case%d_001'%case))
            sources.append(dict(source_id=identity,path=directory+'/hitrace/sample.ftrace',side=side,name='sample.ftrace',ref=asdict(ref)))
            metadata['contexts'][identity]=dict(data_directory=directory,case_directory=directory,business_identity_required=True,
                prepared_source_id='asset-'+identity)
            metadata['prepared_local_tools']['coverage'].append(dict(side=side,data_directory=directory))
            metadata['prepared_local_tools']['scopes'].append(dict(side=side,data_directory=directory,source_id='asset-'+identity,
                test_case_name='Case%d'%case,test_case_execution_id='001',operation_name='launch',operation_index=1,
                start_us=1000000,end_us=1100000,time_domain='trace'))
    prepared=objects.put(BytesIO(encode(metadata).encode()),schema_version='codrax-prepared-inputs/1',access_domain='project')
    from perfsage.vnext.configuration import load_configuration
    config=load_configuration();config['workers']=8;config['frame_platform']='aosp'
    config['jank_detection']['mode']='frame_duration';config['thresholds']['frame_duration_ms']=33.3
    for key in ('llm','codrax','trace_conversion','io_conversion','trace_streamer'):config[key]['enabled']=False
    config['codrax']['enabled']=model
    planner=WorkPlanner(objects)
    request=planner.freeze_request(sources,prepared,config,access_domain='project',plan_revision='plan/1',
        input_owner='prepare:comparison' if managed else None)
    task=repository.create_idempotent('comparison',request)
    publication=PublicationService(repository,objects)
    return objects,planner,repository,task,publication,config


def test_managed_sources_reclaimed_before_report_assembly_preserving_result(tmp_path,monkeypatch):
    native=Path(os.environ.get('PERFSAGE_TEST_NATIVE_LIBRARY') or os.environ.get('PERFSAGE_NATIVE_LIBRARY') or 'build/perfsage-result-assembly-20261015.dll').resolve()
    monkeypatch.setenv('PERFSAGE_NATIVE_LIBRARY',str(native));monkeypatch.setenv('PERFSAGE_INTERVAL_LIBRARY',str(native))
    monkeypatch.setenv('PYTHONPATH',str(Path('src').resolve()))
    objects,planner,repository,task,publication,_=registered(tmp_path,managed=True)
    from perfsage.runtime.source_lifetime import ManagedSources
    lifecycle=ManagedSources(repository,objects)
    coordinator=ExecutionCoordinator(repository,publication,managed_sources=lifecycle)
    identities=coordinator.register_prepared_plan(planner,task)
    snapshot=read_descriptor(objects,task.request_ref,access_domain='project')
    from perfsage.runtime.contracts import ObjectRef
    sources=read_descriptor(objects,ObjectRef(**snapshot['sources_ref']),access_domain='project',max_bytes=8*1024*1024)
    raw=ObjectRef(**sources[0]['ref'])
    legacy=objects.put(BytesIO(TRACE.encode()),schema_version='codrax-engine-artifact/1',access_domain='project')
    repository.register_node('node',ResourceDemand(1,0,1024*1024))
    command=NodeAnalysisCommand(sys.executable,objects,tmp_path.parent/'managed-native',repository=repository)
    executor=ProcessWorkExecutor(tmp_path/'scratch',ProcessTree,command,timeout_seconds=120,release_storage=command.release_storage)
    worker=WorkerActivity(repository,executor,'node',lambda _:ResourceDemand(1,0,1024*1024),access_domains=('project',),
        publication=publication,managed_sources=lifecycle)
    assert lifecycle.collect()==0
    worker.execute(identities[0]);assert objects.local_read_path(raw,access_domain='project').exists()
    worker.execute(identities[1]);assert not objects.local_read_path(raw,access_domain='project').exists()
    assert objects.local_read_path(legacy,access_domain='project').read_bytes()==TRACE.encode()
    commit=worker.execute(identities[-1]);assert coordinator.finalize(task.task_id,1).status=='completed'
    value=read_descriptor(objects,commit.artifacts[0],access_domain='project')
    analysis=ObjectRef(**next(row['ref'] for row in value['members'] if row['name']=='analysis.json'))
    from perfsage.vnext.result_store import read_result
    assert read_result(objects.local_read_path(analysis,access_domain='project'),keys=('coverage',))['coverage']['sources']==4


def test_case_units_pair_sides_preserve_operations_and_freeze_request(tmp_path):
    objects,planner,repository,task,publication,configuration=registered(tmp_path)
    configuration['workers']=64 # mutation after registration is not a new plan
    units=planner.plan(task)
    cases=[unit for unit in units if unit.stage=='trace-analysis']
    assert [unit.case_execution for unit in cases]==[('Case0','001'),('Case1','001')]
    assert units[-1].stage=='result-assembly' and units[-1].dependencies==tuple(unit.unit_id for unit in cases)
    for unit in cases:
        request=read_descriptor(objects,unit.input_refs[0],access_domain='project')
        assert request['configuration']['workers']==8
        assert [source['side'] for source in request['inputs']]==['target','baseline']
        from perfsage.runtime.contracts import ObjectRef
        metadata=read_descriptor(objects,ObjectRef(**request['metadata_ref']),access_domain='project')
        assert len(metadata['prepared_local_tools']['scopes'])==2
        assert {row['test_case_name'] for row in metadata['prepared_local_tools']['scopes']}=={unit.case_execution[0]}
    coordinator=ExecutionCoordinator(repository,publication)
    assert coordinator.register_prepared_plan(planner,task)==tuple(unit.unit_id for unit in units)
    assert coordinator.register_prepared_plan(planner,task)==tuple(unit.unit_id for unit in units)
    assert set(coordinator.ready_units(task.task_id))=={unit.unit_id for unit in cases}


def test_unimplemented_shared_model_budget_is_explicit_not_multiplied(tmp_path):
    _,planner,repository,task,_,_=registered(tmp_path,model=True)
    with pytest.raises(UnsupportedExecutionPlan,match='budget'):planner.plan(task)
    assert not repository.list_units(task.task_id)


def test_baseline_only_scope_is_not_silently_discarded(tmp_path):
    _,planner,_,task,_,_=registered(tmp_path,cases=1,baseline_only=True)
    with pytest.raises(UnsupportedExecutionPlan,match='baseline-only'):planner.plan(task)


def test_two_case_units_execute_on_actual_native_children_and_reclaim_storage(tmp_path,monkeypatch):
    native=Path(os.environ.get('PERFSAGE_TEST_NATIVE_LIBRARY') or os.environ.get('PERFSAGE_NATIVE_LIBRARY') or 'build/perfsage-result-assembly-20261015.dll').resolve()
    monkeypatch.setenv('PERFSAGE_NATIVE_LIBRARY',str(native));monkeypatch.setenv('PERFSAGE_INTERVAL_LIBRARY',str(native))
    monkeypatch.setenv('PYTHONPATH',str(Path('src').resolve()))
    objects,planner,repository,task,publication,_=registered(tmp_path)
    coordinator=ExecutionCoordinator(repository,publication)
    identities=coordinator.register_prepared_plan(planner,task)
    storage=1024*1024
    repository.register_node('node',ResourceDemand(2,0,2*storage))
    command=NodeAnalysisCommand(sys.executable,objects,tmp_path.parent/'native-node',repository=repository)
    owner=lambda command,log_path:ProcessTree(command,log_path=tmp_path/(log_path.parent.name+'.log'))
    executor=ProcessWorkExecutor(tmp_path/'scratch',owner,command,timeout_seconds=120,release_storage=command.release_storage)
    worker=WorkerActivity(repository,executor,'node',lambda _:ResourceDemand(1,0,storage),access_domains=('project',),publication=publication)
    with ThreadPoolExecutor(max_workers=2) as pool:commits=list(pool.map(worker.execute,identities[:-1]))
    assert len(commits)==2
    with pytest.raises(Conflict):coordinator.finalize(task.task_id,1)
    assert coordinator.ready_units(task.task_id)==(identities[-1],)
    final_commit=worker.execute(identities[-1])
    assert coordinator.finalize(task.task_id,1).status=='completed'
    assert not list(command.workspaces.root.iterdir())
    from perfsage.runtime.contracts import ObjectRef
    from perfsage.vnext.result_store import read_result
    observed=set()
    for commit in commits:
        receipt=read_descriptor(objects,commit.artifacts[0],access_domain='project')
        analysis=ObjectRef(**next(row['ref'] for row in receipt['members'] if row['name']=='analysis.json'))
        findings=read_result(objects._path(analysis),keys=('findings',))['findings']
        assert findings
        assert all(row['scope'].get('operation_name')=='launch' for row in findings)
        observed.update(row['scope']['test_case_name'] for row in findings)
    assert observed=={'Case0','Case1'}
    unified=read_descriptor(objects,final_commit.artifacts[0],access_domain='project')
    analysis=ObjectRef(**next(row['ref'] for row in unified['members'] if row['name']=='analysis.json'))
    whole=read_result(objects.local_read_path(analysis,access_domain='project'),keys=('findings','coverage','case_batch_execution'))
    assert whole['case_batch_execution']['completed']==2
    assert {row['scope']['test_case_name'] for row in whole['findings']}=={'Case0','Case1'}
    assert whole['coverage']['sources']==4
    # Replaying the report unit does not launch another analysis/assembly.
    assert worker.execute(identities[-1])==final_commit
    from perfsage.runtime.case_results import CommittedCaseResults
    derived=list(CommittedCaseResults(repository,objects).receipts(task.task_id))
    assert len(derived)==2
    assert [{row['side'] for row in receipt['source_identities']} for receipt in derived]==[{'target','baseline'}]*2
    assert [{row['source_id'] for row in receipt['source_identities']} for receipt in derived]==[
        {'source-target-0','source-baseline-0'},{'source-target-1','source-baseline-1'}]
    assert all(receipt['schema']=='native-analysis-unit-reference/1' and Path(receipt['path']).is_file() for receipt in derived)
    with repository.database.transaction() as db:
        assert db.execute("SELECT COUNT(*) FROM runtime_grant WHERE state!='released'").fetchone()[0]==0
    # Contrast against the ordinary whole-task facade using the same frozen
    # observations and prepared catalog, not summed per-report TOP statistics.
    from perfsage.vnext import tasks
    plan=read_descriptor(objects,task.request_ref,access_domain='project')
    registered_sources=read_descriptor(objects,ObjectRef(**plan['sources_ref']),access_domain='project',max_bytes=8*1024*1024)
    prepared=read_descriptor(objects,ObjectRef(**plan['prepared_ref']),access_domain='project',max_bytes=16*1024*1024)
    paths={'target':[],'baseline':[]};bindings={};contexts={}
    reference_root=tmp_path.parent/'reference-inputs'
    for index,source in enumerate(registered_sources):
        path=reference_root/str(index)/source['name'];path.parent.mkdir(parents=True)
        with objects.open(ObjectRef(**source['ref']),access_domain='project') as stream:path.write_bytes(stream.read())
        path=str(path.resolve());identity=source['source_id'];paths[source['side']].append(path)
        bindings[path]=dict(source_id=identity,side=source['side'],sha256=source['ref']['checksum'])
        contexts[path]=dict(prepared['contexts'][identity],operation_files=[],io_map_files=[])
    workspace=tmp_path.parent/'whole-reference'
    frozen=tasks.submit_trace_task(workspace,'whole-reference',paths['target'],baseline=paths['baseline'],configuration=plan['configuration'],
        source_bindings=bindings,acquisition_metadata=dict(source_contexts=contexts,prepared_local_tools=prepared['prepared_local_tools']))
    original=tasks.execute_task(workspace,frozen['run_id'],execution_workers=2,defer_retention=True)
    reference=read_result(original['artifacts']['analysis.json'],keys=('findings','coverage','case_batch_execution'))
    assert whole['coverage']==reference['coverage']
    assert whole['case_batch_execution']==reference['case_batch_execution']
    by_id=lambda rows:{row['observation_id']:row for row in rows}
    actual_findings=by_id(whole['findings']);expected_findings=by_id(reference['findings'])
    assert set(actual_findings)==set(expected_findings)
    for identity in actual_findings:
        for key in ('source_id','side','metric_id','measurement','top_function','causal_function','result'):
            assert (key in actual_findings[identity])==(key in expected_findings[identity]),key
            assert actual_findings[identity].get(key)==expected_findings[identity].get(key),key
