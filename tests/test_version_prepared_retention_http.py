import json
from pathlib import Path

from test_workbench_version_paths import local_tool,download_server,configure_paths
from test_workbench_version_flow import service,group,run_prepare
from perfsage.workbench.version_downloads import acquire_analysis_inputs
from perfsage.workbench.version_lifecycle import cleanup_finished
from perfsage.vnext.configuration import load_configuration


def test_http_case_a_completed_then_b_then_a_preserves_verified_downloads(tmp_path,local_tool,download_server):
    state,url=download_server;configure_paths(local_tool,url)
    script=Path(local_tool['script'])
    script.write_text(script.read_text().replace('capture/a.ftrace','capture/music_01/hitrace/a.ftrace')
        .replace('capture/b.ftrace','capture/camera_01/hitrace/b.ftrace'))
    app,client,headers,base=service(tmp_path/'retention-http',local_tool)
    reply=client.post(base+'/version-import',headers=headers,json=dict(groups=[group(client,headers,base)],request_key='retained'))
    assert reply.status_code==202,reply.text
    ack=reply.json();assert run_prepare(app,ack['job_id'])['status']=='completed'
    with app.state.store.db(write=True) as db:
        configuration=load_configuration();configuration['workers']=1
        db.execute('INSERT INTO profiles(id,name,config) VALUES(?,?,?)',('retention','test',json.dumps(configuration)))
    before_aux={}
    for index,case in enumerate(('music','camera','music')):
        payload=dict(dataset_ids=[ack['id']],profile_id='retention',kind='trace',mode='frame_duration',
                     analysis_intensity='low',test_case_name=case,request_key='retain-%d'%index)
        reply=client.post(base+'/jobs',headers=headers,json=payload)
        assert reply.status_code==202,reply.text
        identity=reply.json()['id']
        with app.state.store.db(write=True) as db:
            db.execute("UPDATE jobs SET attempt=1,status='running' WHERE id=?",(identity,))
            job=dict(db.execute('SELECT * FROM jobs WHERE id=?',(identity,)).fetchone())
        request=json.loads(job['request'])
        acquire_analysis_inputs(app.state.store,job,request,lambda:False,lambda *a,**kw:None)
        with app.state.store.db(write=True) as db:
            db.execute("UPDATE jobs SET status='completed' WHERE id=?",(identity,))
            rows=db.execute('SELECT available,storage_path,kind FROM assets WHERE dataset_id=?',(ack['id'],)).fetchall()
        cleanup_finished(app.state.store)
        assert all(row['available'] and Path(row['storage_path']).is_file() for row in rows)
        auxiliary={row['storage_path']:Path(row['storage_path']).stat().st_mtime_ns for row in rows if row['kind']!='trace'}
        if index==0:before_aux=auxiliary
        else:assert auxiliary==before_aux
    assert len([path for path in state['calls'] if path.endswith('.ftrace')])==2
    with app.state.store.db() as db:
        row=db.execute('SELECT request,manifest FROM datasets WHERE id=?',(ack['id'],)).fetchone()
    assert json.loads(row['request'])['version_materialized_cases']==['camera','music']
    assert json.loads(row['manifest'])['complete']
    assert client.post('/api/workbench/v1/datasets/'+ack['id']+'/release-version',headers=headers,json={}).status_code==202
    cleanup_finished(app.state.store)
    assert all(not Path(row['storage_path']).exists() for row in rows)
