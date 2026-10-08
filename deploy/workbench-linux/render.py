"""Render operator-reviewed Linux HTTP deployment files; never install/start."""
import argparse
import ipaddress
import json
from pathlib import Path


ROOT = Path(__file__).resolve().parent


def render(server_ip, public_port, destination):
    address = ipaddress.IPv4Address(server_ip)
    if not any(address in ipaddress.ip_network(net) for net in ('10.0.0.0/8','172.16.0.0/12','192.168.0.0/16')):
        raise ValueError('server IP must be an RFC1918 private IPv4 address')
    if type(public_port) is not int or not 1 <= public_port <= 65535:
        raise ValueError('public port must be between 1 and 65535')
    ip = str(address)
    host = ip if public_port == 80 else ip + ':' + str(public_port)
    output = Path(destination)
    # Do not overwrite operator edits or an already deployed configuration.
    output.mkdir(parents=True, exist_ok=False)
    configuration = dict(schema='workbench-deployment/1', allowed_hosts=[host],
                         allowed_origins=['http://' + host], secure_cookies=False,
                         allow_intranet_http=True, assistant_model=dict(enabled=False), limits=dict(max_upload_bytes=1024**3,
                         max_project_bytes=2*1024**3,max_tasks=1,workers=2,stop_grace_seconds=15))
    (output/'deployment.json').write_text(json.dumps(configuration,indent=2)+'\n',encoding='utf-8')
    nginx = (ROOT/'nginx.conf.in').read_text(encoding='utf-8')
    (output/'perfsage.conf').write_text(nginx.replace('@IP@',ip).replace('@PORT@',str(public_port)).replace('@HOST@',host),encoding='utf-8')
    (output/'perfsage.service').write_bytes((ROOT/'perfsage.service').read_bytes())
    return 'http://' + host


if __name__ == '__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--server-ip',required=True)
    parser.add_argument('--public-port',type=int,default=80)
    parser.add_argument('--output',required=True)
    args=parser.parse_args()
    print(render(args.server_ip,args.public_port,args.output))
