import json
from pathlib import Path

import pytest

from test_workbench_artifacts import registered, service
from perfsage.workbench.artifacts import publish_job


@pytest.mark.parametrize('section,side', [('harmony','target'),('guest','baseline'),('report','target')])
def test_issue_identifies_published_card_and_tracks_resolution(service,section,side):
    _,client,headers,project,_=service
    store,result=registered(service)
    card=dict(frame_key='same-key',test_scene_name='Case',atom_scene_operation='滑动',
              target=dict(frame_display_name='帧 42',vsync_id=42,source_id='exact',trace_url='file:///private/sample%20trace.ftrace'))
    data=json.dumps(dict(frame=dict(items=[card],baseline_items=[card,card])),ensure_ascii=False)
    html=('<script>const REPORT_DATA = '+data+';</script>' if section=='report' else
          '<template data-platform-report="'+section+'"><script data-platform-payload>'+data+'</script></template>')
    Path(result['artifacts']['report.html']).write_text(html,encoding='utf-8')
    assert publish_job(store,'job',result,attempt=1)
    with store.db() as db:
        artifact=db.execute("SELECT * FROM artifacts WHERE name='report.html'").fetchone()
    root='/api/workbench/v1'
    submit=root+'/artifacts/'+artifact['id']+'/issues'
    listing=root+'/projects/'+project['id']+'/issues'
    locator=dict(section=section,side=side,index=int(side=='baseline'),key='same-key')
    payload=dict(description='请复核帧归属',category='操作归属',revision=artifact['sha256'],frame=locator)
    missing=client.post(submit,json=payload,headers=headers)
    assert missing.status_code==422 and missing.json()['error_code']=='missing_fields'
    blank=client.post(submit,json=dict(payload,submitter='   '),headers=headers)
    assert blank.status_code==422 and blank.json()['error_code']=='invalid_submitter'
    payload['submitter']='  张三  '
    assert client.post(submit,json=payload).status_code==403
    assert client.post(submit,json=dict(payload,revision='old'),headers=headers).status_code==409
    assert client.post(submit,json=dict(payload,frame=dict(locator,index=99)),headers=headers).status_code==409
    assert client.post(submit,json=dict(payload,frame=dict(locator,key='wrong')),headers=headers).status_code==409
    created=client.post(submit,json=payload,headers=headers)
    assert created.status_code==201
    assert client.post(submit,json=dict(payload,category='其他',frame=None,submitter='李四'),headers=headers).status_code==201
    found,=client.get(listing,params=dict(q='张三')).json()['items']
    assert found['submitter']=='张三' and found['author']=='analyst'
    page=client.get(listing,params=dict(limit=1)).json()
    assert page['next_cursor'] and not page['items'][0]['frame']
    issue,=client.get(listing,params=dict(cursor=page['next_cursor'])).json()['items']
    assert issue['id']==created.json()['id'] and issue['author']=='analyst'
    assert issue['frame']['operation']=='滑动' and issue['frame']['source']=='exact'
    assert issue['frame']['trace_name']=='sample trace.ftrace' and 'private' not in str(issue)
    assert all(issue['frame'][k]==v for k,v in locator.items())
    route=root+'/issues/'+issue['id']
    change=dict(status='已解决',resolution='复核完成',updated=issue['updated'])
    assert client.post(route,json=change,headers=headers).status_code==200
    assert client.post(route,json=change,headers=headers).status_code==409
    done,=client.get(listing,params=dict(q='滑动',status='已解决')).json()['items']
    assert done['resolution']=='复核完成' and done['handled_by']=='analyst'
    assert '反馈报告问题' in client.get('/reports/'+artifact['id']).text
    client.cookies.clear()
    assert client.get(listing).status_code==401
