from test_workbench_app import service


def test_history_choices_are_project_local_completed_and_paginated(service):
    app,client,headers,project,_=service
    base='/api/workbench/v1/projects/'+project['id']
    dataset=client.post(base+'/uploads?name=music.ftrace',content=b'synthetic',headers=headers).json()
    profile=client.get(base+'/profiles').json()['items'][0]['id']
    ids=[]
    for index in range(3):
        result=client.post(base+'/jobs',json=dict(request_key='history-%d'%index,dataset_ids=[dataset['id']],
            profile_id=profile,kind='trace',analysis_intensity='low'),headers=headers)
        assert result.status_code==202
        ids.append(result.json()['id'])
    with app.state.store.db(write=True) as db:
        db.execute("UPDATE jobs SET status='completed',engine_run_id='engine-history' WHERE id=?",(ids[0],))
        db.execute("UPDATE jobs SET status='partial' WHERE id=?",(ids[1],))
    assert client.get(base+'/history-choices').status_code==200
    response=client.get(base+'/history-choices?limit=1').json()
    assert len(response['items'])==1 and response['next_cursor']
    next_page=client.get(base+'/history-choices',params={'limit':1,'cursor':response['next_cursor']}).json()
    items=response['items']+next_page['items']
    assert {item['id'] for item in items}==set(ids[:2])
    assert all(item['status']=='completed' for item in items)
    assert next_page['next_cursor'] is None
    assert all(item['trace_names']==['music.ftrace'] for item in items)
    assert all(item['display_name']=='music.ftrace' for item in items)
    assert next(item for item in items if item['id']==ids[0])['available']
    assert not next(item for item in items if item['id']==ids[1])['available']
    assert not client.get(base+'/history-choices?q=absent').json()['items']
    assert len(client.get(base+'/history-choices?q=music').json()['items'])==2
    assert client.get(base+'/history-choices?q='+'x'*129).status_code==422
    client.post('/api/workbench/v1/logout',json={},headers=headers)
    assert client.get(base+'/history-choices').status_code==401
