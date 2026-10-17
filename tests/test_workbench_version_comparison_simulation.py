"""Four distinct captures through local catalog, GET download and real analysis."""
import io
import json
import hashlib
import re
from functools import partial
from http.server import SimpleHTTPRequestHandler,ThreadingHTTPServer
from pathlib import Path
from threading import Thread
from zipfile import ZipFile
import pytest

from test_workbench_version_flow import service,run_prepare
from test_workbench_execution import explicit_configuration,result_payload
from perfsage.workbench import worker
from perfsage.workbench.version_lifecycle import cleanup_finished
from perfsage.vnext import tasks


CATALOG_SCRIPT='''import argparse,json
from pathlib import Path
p=argparse.ArgumentParser()
for name in ('request-json','result-json','config-json'):p.add_argument('--'+name)
a=p.parse_args();m=json.loads(Path(a.request_json).read_text());c=json.loads(Path(a.config_json).read_text())
catalog=json.loads(Path(c['catalog']).read_text());schema='perfsage-version-source/1';action=m['action']
if action in ('products','versions'):
 items=[dict(id='music',name='Synthetic music',revision='1')] if action=='products' else [dict(id=v,name=v,revision='1') for v in catalog]
 r=dict(schema=schema,action=action,status='found',snapshot_id=action+'-1',items=items,next_cursor=None)
 if action=='versions':r['product_id']=m['product_id']
else:
 v=m['version_id'];r=dict(schema=schema,status='found',version_id=v,snapshot_id='capture-'+v,path_prefix=catalog[v]['prefix'],items=catalog[v]['items'],next_cursor=None)
Path(a.result_json).write_text(json.dumps(r),encoding='utf-8')
'''


def trace_bytes(duration_ms,frame_id):
    start=1.;end=start+duration_ms/1000
    events=[(0.99,'other-20 ( 20) [000] .... 0.990000: sched_switch: prev_pid=20 prev_state=R ==> next_pid=42'),
            (start,'com.music.app-42 ( 42) [000] .... 1.000000: print: B|42|Choreographer#doFrame '+str(frame_id)),
            (1.001,'com.music.app-42 ( 42) [000] .... 1.001000: print: B|42|measure'),
            (end-.001,'com.music.app-42 ( 42) [000] .... %.6f: print: E|42|'%(end-.001)),
            (end,'com.music.app-42 ( 42) [000] .... %.6f: print: E|42|'%end),
            (1.2,'com.music.app-42 ( 42) [000] .... 1.200000: sched_switch: prev_pid=42 prev_state=S ==> next_pid=20')]
    return ('\n'.join(row for _,row in sorted(events))+'\n').encode()


@pytest.mark.parametrize('baseline_durations,units_per_group',[((10,12),1),((30,40),1),((10,12),50)],
                         ids=['normal-baseline','jank-baseline','100-target-100-baseline'])
def test_two_target_two_baseline_real_comparison(tmp_path,baseline_durations,units_per_group):
    # Bound Windows path depth; execution creates long, identity-bearing names.
    bulk=units_per_group==50
    root=tmp_path.parent/('v100' if bulk else 'v4n' if baseline_durations[0]==10 else 'v4j');root.mkdir();files=root/'download-files';files.mkdir()
    catalog={};durations={'target-A':90,'target-B':110,'baseline-A':baseline_durations[0],'baseline-B':baseline_durations[1]}
    inventory=[];case_catalog=[];all_operations=[];expected_metrics={'target':0,'baseline':0}
    for index,(version,duration) in enumerate(durations.items()):
        prefix='captures/'+version;folder=files/prefix;folder.mkdir(parents=True)
        items=[];operations_by_case={}
        for unit in range(units_per_group):
            case='case-%02d'%(unit//5+1) if bulk else 'music'
            execution='%02d'%(unit%5+1) if bulk else '01'
            identity=case+'_'+execution if bulk else 'music_01'
            path=folder/identity/'hitrace'/('capture-'+version+'.ftrace');path.parent.mkdir(parents=True)
            if bulk:
                category=('worse','improved','unchanged-jank','normal')[unit%4]
                target_ms,baseline_ms={'worse':(90,10),'improved':(10,90),'unchanged-jank':(40,40),'normal':(12,10)}[category]
                selected_ms=target_ms if version.startswith('target') else baseline_ms
                frame_durations=[10,selected_ms,10];payload=b''
                for operation,ms in enumerate(frame_durations):
                    offset=100+unit*10+operation*.3-1
                    text=trace_bytes(ms,index*1000+unit*3+operation+1).decode()
                    text=re.sub(r'(\.\.\.\. )(\d+\.\d+)(:)',lambda match:match[1]+'%.6f'%(float(match[2])+offset)+match[3],text)
                    payload+=text.encode()
                    start=100+unit*10+operation*.3
                    operations_by_case.setdefault(case,[]).append(dict(test_case_name=case,execution_id=execution,
                        operation_name=('open','scroll','back')[operation],sequence=operation+1,
                        start_us=int((start-.01)*1e6),end_us=int((start+.2)*1e6),time_domain='trace'))
                expected_metrics[version.split('-')[0]]+=sum(ms>33.3 for ms in frame_durations)
            else:
                payload=trace_bytes(duration,index+1);category='single-frame';frame_durations=[duration]
                operations_by_case.setdefault(case,[]).append(dict(test_case_name=case,execution_id=execution,operation_name='scroll',start_us=990000,end_us=1200000))
            path.write_bytes(payload)
            item={'file_path':path.relative_to(files).as_posix(),'size':len(payload),'sha256':hashlib.sha256(payload).hexdigest(),
                  'labels':{'test_case':case}}
            items.append(item)
            inventory.append(dict(side=version.split('-')[0],group=version,case=case,execution_id=execution,
                execution_directory=identity,category=category,frame_durations_ms=frame_durations,**item))
        zipped=io.BytesIO()
        with ZipFile(zipped,'w') as archive:
            for case,operations in operations_by_case.items():
                archive.writestr(case+'.json',json.dumps(operations))
                if bulk:(folder/(case+'.json')).write_text(json.dumps(operations,indent=2))
        (folder/'operations.zip').write_bytes(zipped.getvalue())
        (folder/'io-map.json').write_text(json.dumps({'8:1':{'42':'/synthetic/music'}}))
        catalog[version]={'prefix':prefix,'items':items}
        all_operations.extend(dict(row,side=version.split('-')[0],group=version)
                              for rows in operations_by_case.values() for row in rows)
    (root/'trace-inventory.json').write_text(json.dumps(inventory,indent=2))
    if bulk:
        case_catalog=[dict(test_case_name='case-%02d'%number,execution_ids=['%02d'%execution for execution in range(1,6)],
            operations=['open','scroll','back']) for number in range(1,11)]
        (root/'test-cases.json').write_text(json.dumps(case_catalog,indent=2))
        (root/'operations.json').write_text(json.dumps(all_operations,indent=2))
        for side in ('target','baseline'):
            with ZipFile(root/(side+'-100-traces.zip'),'w') as archive:
                for item in inventory:
                    if item['side']==side:
                        path=files/item['file_path'];archive.write(path,item['file_path'])
    catalog_path=root/'catalog.json';catalog_path.write_text(json.dumps(catalog,indent=2))
    script=root/'local_tools'/'version_source.py';script.parent.mkdir();script.write_text(CATALOG_SCRIPT)
    script.with_name('scope_catalog.py').write_text('import argparse,json\nfrom pathlib import Path\np=argparse.ArgumentParser()\np.add_argument("--request-json");p.add_argument("--result-json");a=p.parse_args()\nr=json.loads(Path(a.request_json).read_text());rows=[]\nfor path in r["operation_files"]:rows.extend(json.loads(Path(path).read_text()))\nPath(a.result_json).write_text(json.dumps(rows))\n')
    script.with_name('io_file_map.py').write_text('import argparse,json\nfrom pathlib import Path\np=argparse.ArgumentParser()\np.add_argument("--request-json");p.add_argument("--result-json");a=p.parse_args()\nr=json.loads(Path(a.request_json).read_text());Path(a.result_json).write_text(Path(r["io_map_file"]).read_text())\n')
    calls=[]
    class Handler(SimpleHTTPRequestHandler):
        def log_message(self,*args):pass
        def do_GET(self):calls.append(self.path);super().do_GET()
    server=ThreadingHTTPServer(('127.0.0.1',0),partial(Handler,directory=str(files)))
    thread=Thread(target=server.serve_forever,daemon=True);thread.start()
    try:
        config=dict(transport='local',id='synthetic-version-data',revision='1',script=str(script),settings={'catalog':str(catalog_path)},
                    download=dict(base_url='http://127.0.0.1:'+str(server.server_port),operations_suffix='operations.zip',io_map_suffix='io-map.json'))
        app,client,headers,base=service(root/'workspace',config)
        selections=[];dataset_ids=[]
        def query(action,body):
            response=client.post(base+'/version/'+action,json=body,headers=headers)
            assert response.status_code==200,response.text
            return response.json()
        for side in ('target','baseline'):
            groups=[]
            for number,letter in enumerate(('A','B'),1):
                product=query('products',{})
                versions=query('versions',{'parent_query_id':product['query_id'],'selected_id':'music'})
                version=side+'-'+letter
                candidates=query('files',{'parent_query_id':versions['query_id'],'selected_id':version})
                # Registration has no comparison role. Both reusable datasets
                # use the current UI's target-1/2 identities; dataset_roles at
                # analysis submission must remap sources AND operation scopes.
                groups.append(dict(selection_id='target-'+str(number),side='target',product_id='music',version_id=version,
                                   query_id=candidates['query_id'],candidate_ids=[row['id'] for row in candidates['items']]))
            body={'groups':groups,'request_key':'simulation-'+side}
            response=client.post(base+'/version-import',json=body,headers=headers)
            assert response.status_code==202,response.text
            ack=response.json();selections.extend(groups);dataset_ids.append(ack['id'])
            # Auxiliary metadata is prepared before analysis; raw Traces are
            # still acquired by the analysis working-set controller.
            assert ack['job_id'] and ack['status']=='queued'
            assert client.post(base+'/version-import',json=body,headers=headers).json()['job_id']==ack['job_id']
            prepared=run_prepare(app,ack['job_id'])
            assert prepared['status']=='completed',prepared
        with app.state.store.db(write=True) as db:
            db.execute('INSERT INTO profiles(id,name,config) VALUES(?,?,?)',('synthetic-comparison','Synthetic comparison',json.dumps(explicit_configuration())))
            frozen=[json.loads(db.execute('SELECT request FROM datasets WHERE id=?',(value,)).fetchone()[0]) for value in dataset_ids]
            trace_assets=[dict(row) for row in db.execute("SELECT * FROM assets WHERE kind='trace'")]
        assert trace_assets==[]
        for request in frozen:
            units=request['version_execution_units']['units']
            assert len(units)==units_per_group
            assert all(len(unit['members'])==2 and unit['evidence_comparability']=='unchecked' for unit in units)
            if not bulk:assert units[0]['execution_directory']=='music_01'
        expected_downloads=4*units_per_group+8
        assert len(calls)==8 and all('operations.zip' in call or 'io-map.json' in call for call in calls)
        submission={'request_key':'synthetic-comparison','dataset_ids':dataset_ids,'dataset_roles':dict(zip(dataset_ids,('target','baseline'))),'profile_id':'synthetic-comparison','kind':'trace'}
        response=client.post(base+'/jobs',json=submission,headers=headers)
        assert response.status_code==202,response.text
        job_id=response.json()['id'];completed=run_prepare(app,job_id)
        assert completed['status']=='completed',completed
        with app.state.store.db() as db:trace_assets=[dict(row) for row in db.execute("SELECT * FROM assets WHERE kind='trace'")]
        assert len(trace_assets)==units_per_group*4
        assert {row['side'] for row in trace_assets}=={'target'}
        # Completed execution batches may already have removed task-owned copies.
        # The download source is external and must remain byte-for-byte intact.
        assert len({item['sha256'] for item in inventory})==units_per_group*4
        assert all(hashlib.sha256((files/item['file_path']).read_bytes()).hexdigest()==item['sha256']
                   for item in inventory)
        assert len(calls)==expected_downloads
        status=tasks.task_status(worker.execution_workspace(app.state.store,completed),completed['engine_run_id'])
        result=result_payload(status,'trace')
        (root/'analysis-summary.json').write_text(json.dumps({'job_id':job_id,'dataset_ids':dataset_ids,'groups':selections,
            'durations_ms':durations,'download_requests':calls,'artifacts':status['artifacts'],
            'coverage':result['coverage'],'comparison_contract':result['comparison_contract'],
            'trace_count':len(inventory),'case_count':len(case_catalog),'operation_records':len(all_operations),
            'overall_ledger':result['ledgers']['overall']},ensure_ascii=False,indent=2))
        assert len(result['sources'])==units_per_group*4
        assert sorted(row['side'] for row in result['sources'])==['baseline']*(units_per_group*2)+['target']*(units_per_group*2)
        for source in result['sources']:
            group=source['acquisition_group']
            assert group['dataset_id']==dataset_ids[source['side']=='baseline']
            assert group['selection_id'] in ('target-1','target-2')
        frames_per_trace=3 if bulk else 1
        operation_rows=result['operation_frame_observations']['rows']
        assert result['operation_frame_inventory']['assigned_frames']==units_per_group*4*frames_per_trace
        assert result['operation_frame_inventory']['unassigned_frames']==0
        assert len(operation_rows)==units_per_group*4*frames_per_trace
        assert sorted(row['side'] for row in operation_rows)==['baseline']*(units_per_group*2*frames_per_trace)+['target']*(units_per_group*2*frames_per_trace)
        expected_executions={(row['case'],row['execution_id']) for row in inventory}
        assert {(row['scope']['test_case_name'],row['scope']['test_case_execution_id']) for row in operation_rows}==expected_executions
        if bulk:assert {row['scope']['operation_name'] for row in operation_rows}=={'open','scroll','back'}
        source_info={row['source_id']:row for row in result['sources']}
        for row in operation_rows:
            source=source_info[row['source_id']]
            assert row['side']==source['side']
            assert row['scope']['test_case_name']==source['test_case_name']
            assert row['scope']['test_case_execution_id']==source['test_case_execution_id']
        target_janks={row['observation_id'] for row in result['findings'] if row['side']=='target' and row['metric_kind']=='jank'}
        for problem in result['impact_attribution']['problems']:
            assert set(problem.get('affected_observation_ids') or [])<=target_janks
        assert result['impact_attribution']['explained_union_frames']<=len(target_janks)
        assert result['findings'] and result['metrics']
        assert result['coverage']['analyzed']==units_per_group*4 and result['coverage']['failed']==0
        if not bulk:assert sorted(row['duration_ns']//1000000 for row in result['metrics'] if row['side']=='target')==[90,110]
        baseline_metrics=[row for row in result['metrics'] if row['side']=='baseline']
        if bulk:
            assert len(baseline_metrics)==expected_metrics['baseline']
            assert len([row for row in result['metrics'] if row['side']=='target'])==expected_metrics['target']
            run=Path(status['artifacts']['analysis.json']).parent
            assert all(row['scope'].get('operation_name') in ('open','scroll','back')
                       for row in result['findings'])
        else:assert len(baseline_metrics)==sum(ms>33.3 for ms in baseline_durations)
        # Directory identity alone never proves comparable exposure or frame pairing.
        if result['comparison_contract']['method']=='not_comparable':
            assert result['ledgers']['overall']['delta'] is None
        items=client.get('/api/workbench/v1/jobs/'+job_id+'/artifacts').json()['items']
        assert any(row['name'].endswith('.html') for row in items)
        for item in items:
            assert client.get('/api/workbench/v1/artifacts/'+item['id']+'/download').status_code==200
        assert client.post(base+'/jobs',json=submission,headers=headers).json()['id']==job_id
        assert len(calls)==expected_downloads
        raw_paths=[Path(row['storage_path']) for row in trace_assets]
        cleanup_finished(app.state.store)
        from perfsage.workbench.result_cleanup import cleanup_completed
        cleanup_completed(app.state.store)
        if bulk:assert not (run/'local-tools').exists()
        assert all(not path.exists() for path in raw_paths)
        assert client.get('/api/workbench/v1/version-capacity').json()['status']=='idle'
        assert all(Path(value).exists() for value in status['artifacts'].values())
    finally:
        server.shutdown();server.server_close();thread.join()
