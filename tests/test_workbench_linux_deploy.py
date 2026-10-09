"""Deployment rendering is portable; installing Linux units needs a Linux host."""
import importlib.util
from pathlib import Path
import pytest
from perfsage.workbench.deployment import load_deployment

ROOT=Path(__file__).resolve().parents[1]/'deploy'/'workbench-linux'
spec=importlib.util.spec_from_file_location('workbench_linux_render',ROOT/'render.py')
renderer=importlib.util.module_from_spec(spec)
spec.loader.exec_module(renderer)


@pytest.mark.parametrize('port',[80,8080])
def test_render_ip_port_matches_backend_proxy_and_systemd(tmp_path,port):
    output=tmp_path/'rendered'
    project=tmp_path/'project with spaces'
    url=renderer.render('10.22.33.44',port,output,project_root=project)
    settings=load_deployment(output/'deployment.json',8765)
    assert settings['origins']==(url,) and not settings['secure']
    nginx=(output/'perfsage.conf').read_text()
    assert 'listen '+str(port)+';' in nginx and 'proxy_pass http://127.0.0.1:8765;' in nginx
    assert '"'+url.split('://')[1]+'"' in nginx
    assert 'proxy_set_header Host $http_host;' in nginx
    assert 'proxy_set_header Origin $http_origin;' in nginx
    assert 'proxy_request_buffering off;' in nginx and 'client_max_body_size 1024m;' in nginx
    assert '@IP@' not in nginx and '@HOST@' not in nginx
    unit=(output/'perfsage.service').read_text()
    assert '--port 8765 --deployment "'+(project/'runtime/config/deployment.json').as_posix()+'"' in unit
    assert (project/'runtime/data').as_posix() in unit
    assert (project/'runtime/logs/service.log').as_posix() in unit
    assert '@RUNTIME@' not in unit+nginx
    assert '/var/lib/perfsage' not in unit and '/opt/perfsage' not in unit
    assert 'User=perfsage' in unit and 'KillMode=mixed' in unit
    with pytest.raises(FileExistsError):renderer.render('10.22.33.44',port,output)


@pytest.mark.parametrize('ip',['8.8.8.8','127.0.0.1','169.254.1.2','192.0.2.1','company','10.2.3.4;touch /tmp/x','::1'])
def test_render_rejects_non_private_or_injected_address(tmp_path,ip):
    with pytest.raises(ValueError):renderer.render(ip,80,tmp_path/'rendered')
    assert not (tmp_path/'rendered').exists()


def test_installer_is_initial_only_and_does_not_start_network_services():
    script=(ROOT/'install.sh').read_text(encoding='utf8')
    assert 'set -euo pipefail' in script and 'console.py setup' in script and 'exit 2' in script
    assert 'systemctl start' not in script and 'systemctl enable' not in script
    assert 'firewall-cmd' not in script and 'ufw ' not in script
    assert '-m pip' not in script and 'pip install' not in script and 'getpass' not in script


@pytest.mark.parametrize('ip',['7.12.34.56','100.64.1.2'])
@pytest.mark.parametrize('port',[80,8080])
def test_explicit_company_address_passes_render_and_backend(tmp_path,ip,port):
    output=tmp_path/'company'
    url=renderer.render(ip,port,output,allow_company_ip=True)
    settings=load_deployment(output/'deployment.json',8765)
    assert settings['origins']==(url,)
    assert settings['hosts']==(url[7:],)
    from fastapi.testclient import TestClient
    from perfsage.workbench.app import create_app
    client=TestClient(create_app(tmp_path/'service',**settings),base_url=url)
    assert client.get('/health').status_code==200
    assert client.get('/health',headers={'Host':'7.99.99.99'}).status_code==400


@pytest.mark.parametrize('ip',['0.1.2.3','127.0.0.1','169.254.1.2','224.0.0.1','255.255.255.255','240.1.2.3','company.internal','::1'])
def test_company_override_still_rejects_non_server_addresses(tmp_path,ip):
    with pytest.raises(ValueError):renderer.render(ip,80,tmp_path/'company',allow_company_ip=True)
