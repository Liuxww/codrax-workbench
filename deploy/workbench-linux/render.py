"""Render operator-reviewed Linux HTTP deployment files; never install/start."""
import argparse
import ipaddress
import json
from pathlib import Path


ROOT = Path(__file__).resolve().parent


def deployment_config(server_ip, public_port, *, allow_company_ip=False):
    address = ipaddress.IPv4Address(server_ip)
    if type(allow_company_ip) is not bool:raise ValueError('allow_company_ip must be boolean')
    company_address=allow_company_ip and not (address.is_loopback or address.is_link_local or address.is_multicast or
        address.is_reserved or address in ipaddress.ip_network('0.0.0.0/8'))
    if not company_address and not any(address in ipaddress.ip_network(net) for net in ('10.0.0.0/8','172.16.0.0/12','192.168.0.0/16')):
        raise ValueError('server IP must be an RFC1918 private IPv4 address')
    if type(public_port) is not int or not 1 <= public_port <= 65535:
        raise ValueError('public port must be between 1 and 65535')
    ip = str(address)
    host = ip if public_port == 80 else ip + ':' + str(public_port)
    configuration = dict(schema='workbench-deployment/1', allowed_hosts=[host],
                         allowed_origins=['http://' + host], secure_cookies=False,
                         allow_intranet_http=True, trace_open_url_prefix='', assistant_model=dict(enabled=False), shared_directories=[], limits=dict(max_upload_bytes=1024**3,
                         max_project_bytes=2*1024**3,max_tasks=1,workers=2,stop_grace_seconds=15))
    if allow_company_ip:configuration['allow_company_http']=True
    return configuration


def render(server_ip, public_port, destination, *, allow_company_ip=False, project_root=None):
    configuration=deployment_config(server_ip,public_port,allow_company_ip=allow_company_ip)
    ip=str(ipaddress.IPv4Address(server_ip));host=configuration['allowed_hosts'][0]
    project=Path(project_root).resolve() if project_root else (ROOT.parents[1] if (ROOT.parents[1]/'pyproject.toml').is_file() else ROOT).resolve()
    if any(char in str(project) for char in ('"',"'",'$', '%','\n','\r',';')):
        raise ValueError('Project directory contains unsupported service configuration characters.')
    runtime=project/'runtime'
    output = Path(destination)
    # Do not overwrite operator edits or an already deployed configuration.
    output.mkdir(parents=True, exist_ok=False)
    (output/'deployment.json').write_text(json.dumps(configuration,indent=2)+'\n',encoding='utf-8')
    (output/'layout.json').write_text(json.dumps({'schema':'workbench-project-layout/1','project_root':str(project)},indent=2)+'\n',encoding='utf-8')
    nginx = (ROOT/'nginx.conf.in').read_text(encoding='utf-8')
    (output/'perfsage.conf').write_text(nginx.replace('@IP@',ip).replace('@PORT@',str(public_port)).replace('@HOST@',host).replace('@RUNTIME@',runtime.as_posix()),encoding='utf-8')
    service=(ROOT/'perfsage.service').read_text(encoding='utf-8')
    (output/'perfsage.service').write_text(service.replace('@RUNTIME@',runtime.as_posix()).replace('@PROJECT@',project.as_posix()),encoding='utf-8')
    return 'http://' + host


if __name__ == '__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--server-ip',required=True)
    parser.add_argument('--public-port',type=int,default=80)
    parser.add_argument('--output',required=True)
    parser.add_argument('--allow-company-ip',action='store_true',help='Explicitly allow the specified company IPv4 outside RFC1918')
    parser.add_argument('--project-root',help='Project directory containing runtime/config, data, venv, logs and backups')
    args=parser.parse_args()
    print(render(args.server_ip,args.public_port,args.output,allow_company_ip=args.allow_company_ip,project_root=args.project_root))
