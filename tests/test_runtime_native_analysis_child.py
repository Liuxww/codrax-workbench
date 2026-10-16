"""Actual task facade -> native kernel -> referenced artifact delivery."""
from dataclasses import asdict
from io import BytesIO
import json
from pathlib import Path
import sys
import pytest

from perfsage.runtime.artifacts import LocalArtifactStore
from perfsage.runtime.contracts import ResourceDemand,WorkUnit,encode
from perfsage.runtime.database import SQLiteDatabase
from perfsage.runtime.process_executor import ProcessWorkExecutor
from perfsage.runtime.node_workspace import NodeAnalysisCommand,namespace
from perfsage.runtime.repository import DurableTaskRepository
from perfsage.runtime.workflow import PublicationService,WorkerActivity
from perfsage.workbench.processes import ProcessTree
from perfsage.vnext import tasks


TRACE='''# tracer: nop
swapper-0 (    0) [000] d..2 1.000000: sched_switch: prev_comm=swapper prev_pid=0 prev_prio=120 prev_state=R ==> next_comm=com.demo.app next_pid=10 next_prio=120
com.demo.app-10 (   10) [000] .... 1.000001: tracing_mark_write: B|10|Choreographer#doFrame 1234
com.demo.app-10 (   10) [000] .... 1.000002: tracing_mark_write: B|10|expensiveWork
com.demo.app-10 (   10) [000] .... 1.060000: tracing_mark_write: E|10
com.demo.app-10 (   10) [000] .... 1.060001: tracing_mark_write: E|10
com.demo.app-10 (   10) [000] d..2 1.060002: sched_switch: prev_comm=com.demo.app prev_pid=10 prev_prio=120 prev_state=S ==> next_comm=swapper next_pid=0 next_prio=120
'''


@pytest.mark.parametrize('referenced_sources',[False,True,'prepared'])
def test_real_native_analysis_delivers_result_set_without_trace_payload(tmp_path,monkeypatch,referenced_sources):
    from perfsage.native_library import discover_native_library
    native=Path(discover_native_library()).resolve()
    from perfsage.vnext.doctor import _check_native
    assert _check_native(native)['numeric_kernels']['whole_frame_computation']
    assert _check_native(native)['numeric_kernels']['complete_unit_boundary']
    monkeypatch.setenv('PERFSAGE_NATIVE_LIBRARY',str(native))
    monkeypatch.setenv('PERFSAGE_INTERVAL_LIBRARY',str(native))
    monkeypatch.setenv('PYTHONPATH',str(Path('src').resolve()))
    trace=tmp_path/'sample.ftrace';trace.write_text(TRACE,encoding='utf8')
    config=json.loads(Path('src/perfsage/vnext/default_config.json').read_text(encoding='utf8'))
    config['workers']=8;config['frame_platform']='aosp'
    config['jank_detection']['mode']='frame_duration';config['thresholds']['frame_duration_ms']=33.3
    for key in ('llm','codrax','trace_conversion','io_conversion','trace_streamer'):config[key]['enabled']=False
    # The existing engine's case-cache suffixes need a short Windows node
    # working root; the source fixture remains under the standard test path.
    engine_root=tmp_path.parent/('node-'+str(referenced_sources));workspace=engine_root/'case';workspace.mkdir(parents=True)
    frozen=tasks.submit_trace_task(workspace,'native-child',[str(trace)],configuration=config)
    original_run_id=frozen['run_id']
    objects=LocalArtifactStore(tmp_path/'objects')
    request=objects.put(BytesIO(encode(dict(workspace='case',run_id=frozen['run_id'],resume=False)).encode()),
        schema_version='codrax-engine-task/1',access_domain='project')
    if referenced_sources:
        with trace.open('rb') as stream:source=objects.put(stream,schema_version='codrax-trace-source/1',access_domain='project')
        from perfsage.vnext.contracts import stable_id
        source_id=stable_id('source',[source.checksum,'target',str(trace.resolve())])
        descriptor=dict(configuration=config,inputs=[dict(side='target',name=trace.name,ref=asdict(source),source_id=source_id)])
        schema='codrax-trace-unit/2'
        if referenced_sources=='prepared':
            directory=str(tmp_path/'logical'/'QQMusic_001')
            with BytesIO(b'[]') as stream:inode=objects.put(stream,schema_version='codrax-inode-map/1',access_domain='project')
            metadata=dict(contexts={source_id:dict(data_directory=directory,case_directory=directory,business_identity_required=True,
                test_case_name='QQMusic',test_case_execution_id='001',capture_name=trace.name)},
                prepared_local_tools=dict(scopes=[dict(side='target',data_directory=directory,source_id=source_id,
                    test_case_name='QQMusic',test_case_execution_id='001',operation_name='启动',operation_index=1,
                    start_us=1000000,end_us=1100000,time_domain='trace')],coverage=[dict(side='target',data_directory=directory)]),
                maps=[dict(source_ids=[source_id],ref=asdict(inode))])
            prepared=objects.put(BytesIO(encode(metadata).encode()),schema_version='codrax-prepared-inputs/1',access_domain='project')
            descriptor['metadata_ref']=asdict(prepared);schema='codrax-trace-unit/3'
        request=objects.put(BytesIO(encode(descriptor).encode()),schema_version=schema,access_domain='project')
    repository=DurableTaskRepository(SQLiteDatabase(tmp_path/'state.sqlite')).initialize()
    task=repository.create_idempotent('native-child',request)
    unit=WorkUnit(task.task_id,1,'case','plan/1','trace-analysis' if referenced_sources else 'engine-analysis',(request,))
    repository.register_unit(unit);repository.seal_plan(task.task_id,1,(unit.unit_id,))
    storage=1024*1024
    repository.register_node('node',ResourceDemand(1,0,2*storage))
    command=NodeAnalysisCommand(sys.executable,objects,engine_root)
    captured={}
    def release_storage(lease):
        if referenced_sources and not captured:
            node=engine_root/'node-units'/namespace(lease.grant_ref)
            for path in (node/'e').glob('*/analysis.json'):
                from perfsage.vnext.result_store import read_result
                diagnostics=read_result(path,keys=('status','sources'))
                if diagnostics['status']=='failed':print('native child failed sources:',diagnostics)
            imported_path=next((node/'e').glob('*/import.json'))
            captured['workspace']=node
            captured['imported']=json.loads(imported_path.read_text(encoding='utf8'))
            captured['source']=(node/'inputs'/'target'/trace.name).read_text(encoding='utf8')
            if referenced_sources=='prepared':captured['map']=Path(captured['imported']['sources'][0]['io_map_file']).read_bytes()
        return command.release_storage(lease)
    owner=lambda command,**kwargs:ProcessTree(command,log_path=tmp_path/'child.log')
    executor=ProcessWorkExecutor(tmp_path/'scratch',owner,command,timeout_seconds=120,release_storage=release_storage)
    worker=WorkerActivity(repository,executor,'node',lambda _:ResourceDemand(1,0,storage),access_domains=('project',),publication=PublicationService(repository,objects))
    commit=worker.execute(unit.unit_id)
    assert repository.finalize_if_current(task.task_id,1).status=='completed'
    with repository.database.transaction() as db:
        grant=db.execute('SELECT * FROM runtime_grant WHERE unit_id=?',(unit.unit_id,)).fetchone()
        assert grant['workers']==0 and grant['memory_bytes']==0
        assert grant['storage_bytes']==(0 if referenced_sources else storage)
        assert (grant['state']=='released')==bool(referenced_sources)
    with objects.open(commit.artifacts[0],access_domain='project') as stream:receipt=json.load(stream)
    assert receipt['status']=='completed'
    assert receipt['execution_workers']==1
    assert {'report.html','analysis.json'}<={member['name'] for member in receipt['members']}
    assert next(member for member in receipt['members'] if member['name']=='analysis.json')['visibility']=='internal'
    from perfsage.vnext.result_store import read_result
    if referenced_sources:
        workspace=captured['workspace']
        assert captured['source']==TRACE
        assert not workspace.exists() # copies, DBs and intermediates reclaimed
        frozen=dict(run_id=receipt['run_id'])
    analysis_ref=next(member['ref'] for member in receipt['members'] if member['name']=='analysis.json')
    from perfsage.runtime.contracts import ObjectRef
    result=read_result(objects._path(ObjectRef(**analysis_ref)),keys=('findings',))
    assert len(result['findings'])>=1
    if referenced_sources and referenced_sources!='prepared':
        # The same registration analyzed at another node must keep query and
        # continuation identities, not just produce a similar root name.
        original=tasks.execute_task(engine_root/'case',original_run_id,
            execution_workers=1,defer_retention=True)
        reference=read_result(original['artifacts']['analysis.json'],keys=('findings',))['findings'][0]
        finding=result['findings'][0]
        for key in ('source_id','observation_id','metric_id','measurement','top_function','causal_function','result'):
            assert finding[key]==reference[key],key
    if referenced_sources=='prepared':
        assert result['findings'][0]['scope']['operation_name']=='启动'
        assert result['findings'][0]['scope']['test_case_name']=='QQMusic'
    imported=captured['imported'] if referenced_sources else json.loads((workspace/'e'/frozen['run_id']/'import.json').read_text(encoding='utf8'))
    assert imported['config']['workers']==8 # allocation does not rewrite semantic/cache identity
    if referenced_sources=='prepared':
        assert imported['local_tool_status']['scope_catalog']['reused_directories']==1
        assert all(row.get('prepared') for row in imported['local_tool_status']['scope_catalog']['sources'])
        assert imported['sources'][0]['io_map_prepared'] is True
        assert captured['map']==b'[]'
        assert 'source_contexts' not in imported['config']
    assert trace.read_text(encoding='utf8')==TRACE
    assert not list((tmp_path/'scratch').iterdir())
