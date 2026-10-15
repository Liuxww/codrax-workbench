"""Remote failures can be located without inventing frame-operation matches."""
import io
import json
from pathlib import Path
from zipfile import ZipFile

import pytest

from perfsage.vnext.local_tools import apply_scopes,collect
from perfsage.trace_clock import source_clock_alignment
from perfsage.workbench.version_units import capture_name
from test_workbench_version_paths import local_tool,download_server,configure_paths
from test_workbench_version_flow import service,group,run_prepare,TRACE
from test_prepared_metadata import environment,shared,install_tools

NAME='trace_20251005080000@123456-999.ftrace'
WALL=1759622400000000


def source(root,**extra):
    return dict(source_id='s',path=str(root/'music_01'/'hitrace'/NAME),side='target',
                data_directory=str(root),business_identity_required=True,**extra)


def operation(**extra):
    return dict(side='target',test_case_name='music',test_case_execution_id='01',
                operation_name='scroll',start_us=1_000_000,end_us=1_100_000,**extra)


@pytest.mark.parametrize('reason',['operation_catalog_empty','operation_source_mismatch',
    'clock_anchor_unavailable','frame_outside_operation_intervals','frame_crosses_operation_boundary',
    'clock_uncertainty_exceeds_operation','ambiguous_operation','matched','case_identity_unavailable'])
def test_diagnostics_preserve_scope_decisions_and_report_reason(tmp_path,caplog,reason):
    s=source(tmp_path);rows=[operation()]
    obs=dict(source_id='s',start_ns=1_010_000_000,end_ns=1_080_000_000,scope={})
    if reason=='operation_catalog_empty':rows=[]
    elif reason=='operation_source_mismatch':rows[0]['test_case_execution_id']='02'
    elif reason in ('clock_anchor_unavailable','clock_uncertainty_exceeds_operation'):
        rows[0].update(start_us=WALL,end_us=WALL+100_000,time_domain='unix')
        if reason=='clock_uncertainty_exceeds_operation':
            s['clock_alignment']=dict(status='aligned',offset_ns=WALL*1000-1_000_000_000,uncertainty_ns=99_999_999)
    elif reason=='frame_outside_operation_intervals':rows[0].update(start_us=2_000_000,end_us=2_100_000)
    elif reason=='frame_crosses_operation_boundary':rows[0]['end_us']=1_050_000
    elif reason=='ambiguous_operation':rows.append(dict(rows[0],operation_name='tap'))
    elif reason=='case_identity_unavailable':s['path']=str(tmp_path/'capture'/'trace.ftrace')
    apply_scopes([obs],[s],rows)
    assert obs['operation_alignment']['reason']==reason
    assert bool(obs['scope'].get('operation_name'))==(reason=='matched')
    assert obs['start_ns']==1_010_000_000 and obs['end_ns']==1_080_000_000
    messages=[row.getMessage() for row in caplog.records if 'stage=operation_alignment ' in row.getMessage()]
    assert len(messages)==1 and reason in messages[0]


def test_capture_name_comes_from_database_path_not_display_label():
    item=dict(name='display.ftrace',file_path='capture/music_01/device/'+NAME)
    assert capture_name(item)==NAME
    assert source_clock_alignment(capture_name(item),dict(first_ns=1_000_000_000))['status']=='aligned'
    assert source_clock_alignment(item['name'],dict(first_ns=1_000_000_000))['status']=='wall_clock_anchor_missing'


def test_failed_preparation_retries_operation_adapter_after_it_is_installed(environment,tmp_path,caplog):
    from perfsage.workbench.inputs import prepare_dataset
    from perfsage.workbench.prepared_metadata import for_analysis
    store,root=environment;tools=install_tools(store,root.parent/'tools')
    script=tools/'scope_catalog.py';content=script.read_text();script.unlink()
    dataset=shared(store,root)
    manifest=prepare_dataset(store,dataset)
    assert manifest['prepared_metadata']['status']['scope_catalog']['status']=='not_installed'
    script.write_text(content)
    prepared=for_analysis(store,dict(dataset_ids=[dataset]))
    assert prepared['coverage'][0]['status']=='not_installed'
    entry=next(row for row in manifest['entries'] if row['kind']=='trace')
    s=dict(source_id='s',path=entry['path'],side='target',**entry['prepared_context'])
    facts=collect(tmp_path/'retry',[s],'frame_duration',tools,prepared=prepared)
    assert len(facts['scopes'])==1
    assert facts['status']['scope_catalog']['reused_directories']==0
    assert facts['status']['scope_catalog']['status']=='succeeded'
    assert any('catalog_status=not_installed' in row.getMessage() for row in caplog.records)


def test_version_wall_clock_operations_reach_every_frame_in_real_pipeline(tmp_path,local_tool,download_server,monkeypatch,caplog):
    import test_workbench_version_paths
    from perfsage.workbench import worker
    from perfsage.vnext.configuration import load_configuration
    from perfsage.vnext.legacy_report_adapter import adapt
    payload=TRACE.replace(b'demo-10',b'com.example.app-10').replace(b'|doFrame',b'|Choreographer#doFrame 123').replace(b'1.020001',b'1.080001')
    monkeypatch.setattr(test_workbench_version_paths,'TRACE',payload)
    state,url=download_server;configure_paths(local_tool,url)
    script=Path(local_tool['script'])
    script.write_text(script.read_text().replace('dict(file_path=',"dict(name='display.ftrace',file_path=")
        .replace('capture/a.ftrace','capture/music_01/hitrace/'+NAME)
        .replace('capture/b.ftrace','capture/music_02/hitrace/'+NAME.replace('@123456','@789012')))
    # The catalog display names are display.ftrace. Only the original
    # locators contain the acquisition clock; downloads are hash-named locally.
    zipped=io.BytesIO()
    with ZipFile(zipped,'w') as archive:
        archive.writestr('music.json',json.dumps([dict(test_case_name='music',execution_id=execution,
            operation_name='scroll',start_us=WALL,end_us=WALL+1_000_000,time_domain='unix') for execution in ('01','02')]))
    state['payload']=zipped.getvalue()
    # Keep the real worker's copy/cache path below Windows MAX_PATH. The tools
    # retain their fixture paths; production Linux uses the same workflow.
    app,client,headers,base=service(tmp_path.parent/'vo',local_tool)
    datasets=[]
    for side in ('target','baseline'):
        selected=group(client,headers,base,side)
        ack=client.post(base+'/version-import',headers=headers,json=dict(groups=[selected],request_key=side)).json()
        assert run_prepare(app,ack['job_id'])['status']=='completed'
        datasets.append(ack['id'])
    profile=load_configuration();profile.update(workers=2,backend='python')
    with app.state.store.db(write=True) as db:
        db.execute('INSERT INTO profiles(id,name,config) VALUES(?,?,?)',('ops','test',json.dumps(profile)))
    response=client.post(base+'/jobs',headers=headers,json=dict(dataset_ids=datasets,profile_id='ops',
        dataset_roles={datasets[0]:'target',datasets[1]:'baseline'},
        kind='trace',mode='frame_duration',analysis_intensity='low',request_key='analyze'))
    assert response.status_code==202,response.text
    job_id=response.json()['id']
    with app.state.store.db(write=True) as db:
        db.execute("UPDATE jobs SET attempt=1,status='running',projection=? WHERE id=?",(json.dumps({'allocated_workers':2}),job_id))
    worker.execute_job(app.state.store,job_id,1)
    with app.state.store.db() as db:
        job=dict(db.execute('SELECT * FROM jobs WHERE id=?',(job_id,)).fetchone())
        artifact=db.execute("SELECT path FROM artifacts WHERE job_id=? AND name='report.html'",(job_id,)).fetchone()
    assert job['status']=='completed',job
    from perfsage.vnext.result_store import read_result
    result=read_result(Path(artifact['path']).with_name('analysis.json'))
    assert result['findings']
    assert {finding['side'] for finding in result['findings']}=={'target','baseline'}
    assert all(finding['scope'].get('operation_name')=='scroll' for finding in result['findings'])
    assert {finding['scope']['test_case_execution_id'] for finding in result['findings']}=={'01','02'}
    assert all(finding['operation_alignment']['status']=='matched' for finding in result['findings'])
    assert all('filename_and_first' in s['clock_alignment']['origin'] for s in result['sources'])
    assert all(frame['atom_scene_operation']=='scroll' for frame in adapt(result)['frame']['items'])
    messages=[row.getMessage() for row in caplog.records]
    for stage in ('operation_download','operation_prepared','operation_catalog','operation_alignment','operation_report'):
        assert any('stage='+stage in text for text in messages)
