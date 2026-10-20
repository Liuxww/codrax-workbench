"""Migration sequencing with synthetic legacy stores; never touches Linux services."""
import importlib.util
import json
from pathlib import Path
import sqlite3
import subprocess
import sys
import pytest
from source_deployment_fixture import source_project

DIRECTORY=Path(__file__).resolve().parents[1]/'deploy/workbench-linux'


@pytest.mark.parametrize('failure',[None,'backup','restore'])
@pytest.mark.parametrize('tools',[False,True])
def test_migration_preserves_legacy_and_switches_only_after_restore(tmp_path,monkeypatch,failure,tools):
    render_spec=importlib.util.spec_from_file_location('render',DIRECTORY/'render.py')
    renderer=importlib.util.module_from_spec(render_spec);render_spec.loader.exec_module(renderer)
    monkeypatch.setitem(sys.modules,'render',renderer)
    spec=importlib.util.spec_from_file_location('migration',DIRECTORY/'migrate.py')
    module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
    system=tmp_path/'system';project=source_project(tmp_path/'project')
    def path(value):
        if isinstance(value,str) and value.startswith(('/var/','/opt/','/etc/')):return system/value.lstrip('/')
        return Path(value)
    monkeypatch.setattr(module,'Path',path)
    # Windows may not grant symlink privileges; orchestration records registration.
    monkeypatch.setattr(Path,'symlink_to',lambda self,target:self.write_text('link:'+str(target)))
    old=path('/var/lib/perfsage');old.mkdir(parents=True)
    with sqlite3.connect(old/'service.sqlite') as db:db.execute('CREATE TABLE jobs(status TEXT)')
    entry=path('/opt/perfsage/venv/bin/perfsage-workbench');entry.parent.mkdir(parents=True);entry.touch()
    config=path('/etc/perfsage/deployment.json');config.parent.mkdir(parents=True)
    source=tmp_path/'codrax';source.write_text('synthetic executable')
    codrax={'enabled':True,'executables':[{'id':'one','path':str(source)},{'id':'two','path':str(source)}]} if tools else {'enabled':False}
    raw=json.dumps({'schema':'workbench-deployment/1','allowed_hosts':['10.1.2.3'],'allowed_origins':['http://10.1.2.3'],
                    'secure_cookies':False,'allow_intranet_http':True,'codrax':codrax}).encode()
    config.write_bytes(raw)
    old_nginx=config.parent/'perfsage.nginx.conf';old_nginx.write_text('server {\n    access_log off;\n}\n')
    unit=path('/etc/systemd/system/perfsage.service');unit.parent.mkdir(parents=True);unit.write_text('legacy unit')
    target=path('/etc/nginx/conf.d/perfsage.conf');target.parent.mkdir(parents=True);target.write_bytes(old_nginx.read_bytes())
    calls=[]
    def run(command,env):
        values=list(map(str,command));calls.append(values)
        assert str(project/'runtime') in env['TMPDIR']
        if 'venv' in values:
            venv=Path(values[-1]);(venv/'bin').mkdir(parents=True);(venv/'bin/python').touch()
        if 'wheel' in values:
            wheels=Path(values[values.index('--wheel-dir')+1]);wheels.mkdir();(wheels/'perfsage-test.whl').touch()
        if failure and failure in values:raise subprocess.CalledProcessError(2,values)
        if 'restore' in values:(project/'runtime/data').mkdir()
    if failure:
        with pytest.raises(subprocess.CalledProcessError):module.migrate(project,run,lambda *a,**kw:None,target)
        assert unit.read_text()=='legacy unit'
        assert not any('start' in row for row in calls)
    else:
        module.migrate(project,run,lambda *a,**kw:None,target)
        assert unit.read_text().startswith('link:'+str(project/'runtime/config'))
        saved=json.loads((project/'runtime/config/deployment.json').read_bytes())
        if tools:
            endpoints=saved['codrax']['executables']
            assert endpoints[0]['path']==endpoints[1]['path']
            assert Path(endpoints[0]['path']).parent==project/'runtime/tools'
            assert Path(endpoints[0]['path']).read_text()=='synthetic executable'
        else:assert (project/'runtime/config/deployment.json').read_bytes()==raw
        assert (project/'runtime/backups/legacy-perfsage.service').read_text()=='legacy unit'
        assert calls.index(['systemctl','stop','perfsage'])<next(i for i,row in enumerate(calls) if 'backup' in row)<next(i for i,row in enumerate(calls) if 'restore' in row)<calls.index(['systemctl','start','perfsage'])
    assert config.read_bytes()==raw and (old/'service.sqlite').exists()
    assert not any('git' in row or 'init' in row for row in calls)
