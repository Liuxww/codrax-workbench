"""Actual file-tool subprocesses through the shared version workflow."""
import hashlib
import json
from pathlib import Path
import time

import pytest
from perfsage.workbench.contracts import WorkbenchError
from perfsage.workbench.deployment import load_deployment
from perfsage.workbench.version_provider import create_provider,validate_provider
from test_workbench_version_flow import service,group,run_prepare,TRACE


SCRIPT='''import argparse,json,time,sys,subprocess
from pathlib import Path
p=argparse.ArgumentParser()
for name in ('request-json','result-json','config-json','download-file'):p.add_argument('--'+name)
a=p.parse_args();m=json.loads(Path(a.request_json).read_text(encoding='utf-8'));c=json.loads(Path(a.config_json).read_text(encoding='utf-8'))
assert c.get('private')=='synthetic'
if c.get('sleep'):time.sleep(30)
if c.get('child'):
 subprocess.Popen([sys.executable,'-c',"import time;from pathlib import Path;time.sleep(1);Path("+repr(c['child'])+").write_text('orphan')"])
schema='perfsage-version-source/1';action=m['action']
if action in ('products','versions'):
 items=[dict(id='p',name='product',revision='r')] if action=='products' else [dict(id='b1',name='version',revision='r')]
 r=dict(schema=schema,action=action,status='found',snapshot_id=action+'-s',items=items,next_cursor=None)
 if action=='versions':r['product_id']=m['product_id']
elif action=='lookup':
 r=dict(schema=schema,status='found',snapshot_id='files-s',version_id=m['version_id'],items=[dict(id='o1',name='sample.ftrace',revision='r',kind='trace',size=len(PAYLOAD),sha256=HASH,labels={})],next_cursor=None)
else:
 data=PAYLOAD if not c.get('corrupt') else PAYLOAD[:-1]+b'X'
 if c.get('oversize'):data+=b'X'
 Path(a.download_file).write_bytes(data)
 r=dict(schema=schema,candidate_id=m['candidate_id'],revision=m['revision'],offset=0,size=len(PAYLOAD),sha256=HASH)
if c.get('error'):r=dict(error_code=c['error'],retryable=True)
if c.get('missing'):sys.exit(0)
if c.get('bad_json'):
 Path(a.result_json).write_text('not json');sys.exit(0)
if c.get('huge'):
 Path(a.result_json).write_bytes(b'X'*(1024*1024+1));sys.exit(0)
Path(a.result_json).write_text(json.dumps(r),encoding='utf-8')
if c.get('exit'):sys.exit(c['exit'])
'''


@pytest.fixture
def local_tool(tmp_path):
    path=tmp_path/'local_tools'/'version_source.py';path.parent.mkdir()
    path.write_text('PAYLOAD='+repr(TRACE)+'\nHASH='+repr(hashlib.sha256(TRACE).hexdigest())+'\n'+SCRIPT,encoding='utf-8')
    return dict(transport='local',id='local',revision='1',script=str(path),settings={'private':'synthetic'})


def test_unified_catalog_download_prepare_and_capacity(tmp_path,local_tool):
    app,client,headers,base=service(tmp_path/'workspace',local_tool)
    selection=group(client,headers,base)
    response=client.post(base+'/version-import',json={'groups':[selection],'request_key':'local'},headers=headers)
    assert response.status_code==202,response.text
    job=response.json()['id'];run_prepare(app,job)
    with app.state.store.db() as db:
        dataset=db.execute('SELECT * FROM datasets WHERE id=?',(response.json()['id'],)).fetchone()
        asset=db.execute('SELECT * FROM assets WHERE dataset_id=?',(dataset['id'],)).fetchone()
    assert dataset['status']=='ready'
    assert Path(asset['storage_path']).read_bytes()==TRACE
    assert not list(Path(asset['storage_path']).parent.glob('*.part'))
    assert not list((app.state.store.root/'tmp'/'version-source').iterdir())
    assert client.get('/api/workbench/v1/version-capacity').json()['dataset_id']==dataset['id']


@pytest.mark.parametrize('changes',({'oversize':True},{'exit':2},{'error':'authentication_failed'}))
def test_failed_tool_never_publishes(tmp_path,local_tool,changes):
    # Query first, then change the private tool configuration for the prepare worker.
    app,client,headers,base=service(tmp_path/'workspace',local_tool)
    selection=group(client,headers,base)
    response=client.post(base+'/version-import',json={'groups':[selection],'request_key':'local'},headers=headers).json()
    local_tool['settings'].update(changes)
    with app.state.store.db(write=True) as db:db.execute("UPDATE settings SET value=? WHERE key='version-provider'",(json.dumps(validate_provider(local_tool)),))
    run_prepare(app,response['id'])
    with app.state.store.db() as db:
        assert db.execute('SELECT COUNT(*) FROM assets WHERE dataset_id=?',(response['id'],)).fetchone()[0]==0
        assert db.execute('SELECT status FROM datasets WHERE id=?',(response['id'],)).fetchone()[0]!='ready'
    assert not list(app.state.store.project_dir(base.rsplit('/',1)[1]).joinpath('uploads').glob('*.part'))


def test_timeout_cancel_nonzero_and_descendant_exit(tmp_path,local_tool):
    local_tool['settings']['sleep']=True
    provider=create_provider(local_tool,tmp_path/'workspace')
    with pytest.raises(WorkbenchError) as error:provider.catalog({'action':'products'},timeout=0.15)
    assert error.value.code=='timeout'
    ticks=[]
    def cancelled():ticks.append(1);return len(ticks)>2
    with pytest.raises(WorkbenchError) as error:provider.invoke({'action':'products'},30,cancelled)
    assert error.value.code=='cancelled'
    local_tool['settings'].pop('sleep');marker=tmp_path/'orphan'
    local_tool['settings']['child']=str(marker)
    provider=create_provider(local_tool,tmp_path/'workspace')
    assert provider.catalog({'action':'products'})['status']=='found'
    time.sleep(1.2)
    assert not marker.exists()
    assert not list((tmp_path/'workspace'/'tmp'/'version-source').iterdir())


def test_config_resolves_project_tool_without_an_extra_service(tmp_path,local_tool):
    config=tmp_path/'runtime'/'config'/'deployment.json';config.parent.mkdir(parents=True)
    local_tool['script']='local_tools/version_source.py'
    value=dict(schema='workbench-deployment/1',allowed_hosts=['127.0.0.1:8765'],allowed_origins=['http://127.0.0.1:8765'],secure_cookies=False,version_source=local_tool)
    config.write_text(json.dumps(value),encoding='utf-8')
    assert load_deployment(config,8765)['version_source']['script']==str(tmp_path/'local_tools'/'version_source.py')
    local_tool['script']='../../version_source.py'
    config.write_text(json.dumps(value),encoding='utf-8')
    with pytest.raises(WorkbenchError):load_deployment(config,8765)


@pytest.mark.parametrize('changes,code',[
    ({'missing':True},'provider_unavailable'),({'bad_json':True},'provider_unavailable'),
    ({'huge':True},'version_metadata_too_large'),({'exit':2},'provider_unavailable')])
def test_metadata_failure_is_not_an_empty_catalog(tmp_path,local_tool,changes,code):
    local_tool['settings'].update(changes)
    provider=create_provider(local_tool,tmp_path/'workspace')
    with pytest.raises(WorkbenchError) as error:provider.catalog({'action':'products'})
    assert error.value.code==code
    assert not list((tmp_path/'workspace'/'tmp'/'version-source').iterdir())


def test_local_download_uses_observed_content_without_remote_hash_check(tmp_path,local_tool):
    local_tool['settings']['corrupt']=True
    app,client,headers,base=service(tmp_path/'workspace',local_tool)
    selection=group(client,headers,base)
    ack=client.post(base+'/version-import',json={'groups':[selection],'request_key':'changed'},headers=headers).json()
    assert run_prepare(app,ack['id'])['status']=='completed'
    with app.state.store.db() as db:asset=db.execute('SELECT * FROM assets').fetchone()
    assert Path(asset['storage_path']).read_bytes()==TRACE[:-1]+b'X'
    assert asset['sha256']==hashlib.sha256(TRACE[:-1]+b'X').hexdigest()
