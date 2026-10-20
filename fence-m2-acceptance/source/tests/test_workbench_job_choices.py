from test_workbench_app import service
from perfsage.workbench.job_choices import creation_choices


def test_detail_preserves_creation_choices_after_configuration_changes(service):
    app,client,headers,project,_=service
    base='/api/workbench/v1/projects/'+project['id']
    uploaded=client.post(base+'/uploads',params={'name':'example.ftrace'},content=b'synthetic',headers=headers).json()
    profile=client.get(base+'/profiles').json()['items'][0]['id']
    response=client.post(base+'/jobs',json=dict(request_key='choices',dataset_ids=[uploaded['id']],
        dataset_roles={uploaded['id']:'target'},profile_id=profile,kind='trace',mode='frame_duration',
        frame_platform='aosp',duration_threshold_ms=88.5,analysis_intensity='low'),headers=headers)
    assert response.status_code==202,response.text
    route='/api/workbench/v1/jobs/'+response.json()['id']
    original=client.get(route).json()['creation_choices']
    choices={row['label']:row['value'] for row in original}
    assert choices['分析平台']=='安卓应用'
    assert choices['分析强度']=='低'
    assert choices['丢帧帧耗时阈值']=='88.5 ms'
    assert choices['数据 1 · 目标']=='example.ftrace'
    assert '无模型' not in str(original)
    with app.state.store.db(write=True) as db:
        db.execute("UPDATE profiles SET name='changed',revision=revision+1 WHERE id=?",(profile,))
        db.execute("UPDATE assets SET name='changed.ftrace' WHERE dataset_id=?",(uploaded['id'],))
    assert client.get(route).json()['creation_choices']==original
    # Old tasks recover only their frozen settings, not the renamed live profile.
    with app.state.store.db(write=True) as db:
        db.execute("UPDATE jobs SET projection='{}' WHERE id=?",(response.json()['id'],))
    legacy={row['label']:row['value'] for row in client.get(route).json()['creation_choices']}
    assert legacy['丢帧帧耗时阈值']=='88.5 ms'
    assert legacy['分析配置']=='创建时名称未记录'
    prepared=client.get('/api/workbench/v1/jobs/'+uploaded['job']['id']).json()['creation_choices']
    assert any(row['value']=='example.ftrace' for row in prepared)


def test_window_and_radar_choices_use_frozen_request(service):
    app,_,_,_,_=service
    with app.state.store.db() as db:
        request=dict(kind='startup',frame_platform='guest',analysis_intensity='high',windows=[
            dict(start_ms=10,end_ms=20,clock_domain='trace-local',application_name='com.example',
                 test_case_name='launch',operation_name='click')])
        rows={row['label']:row['value'] for row in creation_choices(db,request,'analysis')}
        assert rows['启动识别方式']=='时间窗'
        assert rows['分析平台']=='卓易通应用'
        assert rows['时间窗 1']=='Trace 时间：10 ～ 20 ms · com.example'
        assert rows['用例']=='launch' and rows['操作']=='click'
        assert '丢帧帧耗时阈值' not in rows
        request.update(kind='trace',windows=[],mode='jank_event_sync',frame_platform_by_side={'target':'guest','baseline':'aosp'})
        radar={row['label']:row['value'] for row in creation_choices(db,request,'analysis')}
        assert radar['故障识别方式']=='雷达'
        assert radar['分析平台']=='目标：卓易通应用；基线：安卓应用'
        assert '丢帧帧耗时阈值' not in radar
