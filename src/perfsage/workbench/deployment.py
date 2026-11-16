"""Operator-owned HTTP boundary settings; bind remains loopback only."""
import ipaddress
import json
import sqlite3
from pathlib import Path
from urllib.parse import urlsplit
from .contracts import LIMITS,WorkbenchError,fields


def validate_listener(settings,address,port):
    """Direct serving needs an exact configured IPv4 and matching HTTP origin."""
    if address=='127.0.0.1':return
    try:ip=ipaddress.IPv4Address(address)
    except ValueError:raise WorkbenchError('invalid_listener') from None
    if ip.is_loopback or ip.is_link_local or ip.is_multicast or ip.is_reserved or ip in ipaddress.ip_network('0.0.0.0/8'):
        raise WorkbenchError('invalid_listener')
    host=str(ip)+(':'+str(port) if port!=80 else '')
    if settings.get('secure') or tuple(settings.get('hosts',()))!=(host,) or tuple(settings.get('origins',()))!=('http://'+host,):
        raise WorkbenchError('listener_origin_mismatch',message='直接监听地址和端口必须与部署文件中的 Host/Origin 完全一致。')


def load_deployment(path,port):
    with open(path,'rb') as stream:data=stream.read(65537)
    if len(data)>65536:raise WorkbenchError('deployment_too_large')
    try:value=json.loads(data)
    except ValueError:raise WorkbenchError('invalid_deployment') from None
    fields(value,('schema','allowed_hosts','allowed_origins','secure_cookies','allow_intranet_http','allow_company_http','limits','assistant_model','codrax','version_source','shared_directories','result_archive_root','evolution_gap_collection','trace_open_url_prefix','librechat','agent_chat','storage'),('schema','allowed_hosts','allowed_origins','secure_cookies'))
    if value['schema']!='workbench-deployment/1' or type(value['secure_cookies']) is not bool:raise WorkbenchError('invalid_deployment')
    hosts=value['allowed_hosts'];origins=value['allowed_origins']
    intranet=value.get('allow_intranet_http',False)
    if type(intranet) is not bool or (intranet and value['secure_cookies']):raise WorkbenchError('invalid_deployment')
    company=value.get('allow_company_http',False)
    if type(company) is not bool or (company and (not intranet or value['secure_cookies'])):raise WorkbenchError('invalid_deployment')
    if not isinstance(hosts,list) or not 1<=len(hosts)<=16 or not isinstance(origins,list) or not 1<=len(origins)<=16:raise WorkbenchError('invalid_deployment')
    for host in hosts:
        if not isinstance(host,str) or any(c in host for c in ('*','/','@','\\',' ','\r','\n')) or not urlsplit('https://'+host).hostname:raise WorkbenchError('invalid_deployment_host')
    for origin in origins:
        if not isinstance(origin,str):raise WorkbenchError('invalid_deployment_origin')
        try:
            parsed=urlsplit(origin)
            origin_port=parsed.port
        except ValueError:raise WorkbenchError('invalid_deployment_origin') from None
        if parsed.netloc not in hosts or parsed.path or parsed.query or parsed.fragment:raise WorkbenchError('invalid_deployment_origin')
        if value['secure_cookies']:
            if parsed.scheme!='https':raise WorkbenchError('https_required')
        else:
            local=parsed.hostname in ('127.0.0.1','localhost') and origin_port==port
            try:
                address=ipaddress.ip_address(parsed.hostname or '')
                private=any(address in ipaddress.ip_network(network) for network in ('10.0.0.0/8','172.16.0.0/12','192.168.0.0/16'))
                explicit_company=company and address.version==4 and not (
                    address.is_loopback or address.is_link_local or address.is_multicast or address.is_reserved or
                    address in ipaddress.ip_network('0.0.0.0/8'))
            except ValueError:private=False;explicit_company=False
            if origin_port is not None and not 1<=origin_port<=65535:raise WorkbenchError('invalid_deployment_origin')
            if parsed.scheme!='http' or not (local or (intranet and (private or explicit_company))):
                raise WorkbenchError('insecure_origin_forbidden')
    limits=value.get('limits',{})
    fields(limits,LIMITS)
    if any((type(number) is not int or number<=0) for key,number in limits.items()
           if not (key=='task_timeout_seconds' and number is None)):
        raise WorkbenchError('invalid_deployment_limits')
    if limits.get('unit_prepare_workers',16)>64:
        raise WorkbenchError('invalid_deployment_limits')
    settings=dict(hosts=tuple(hosts),origins=tuple(origins),secure=value['secure_cookies'],limits=limits)
    if 'storage' in value:
        from ..runtime_storage import validate_storage
        try:settings['storage']=validate_storage(value['storage'])
        except ValueError as error:raise WorkbenchError('invalid_deployment_storage',message=str(error)) from error
    if 'trace_open_url_prefix' in value:
        from .trace_links import validate_prefix
        settings['trace_open_url_prefix']=validate_prefix(value['trace_open_url_prefix'])
    if 'evolution_gap_collection' in value:
        from .evolution_collection import validate_configuration
        config_path=Path(path).resolve()
        project_root=config_path.parent.parent.parent if config_path.parent.name=='config' and config_path.parent.parent.name=='runtime' else config_path.parent
        try:settings['evolution_gap_collection']=validate_configuration(value['evolution_gap_collection'],project_root)
        except (ValueError,OSError,KeyError,TypeError,sqlite3.Error) as exc:
            raise WorkbenchError('invalid_evolution_gap_collection',message='演进收集配置必须引用项目内已存在的知识工作区和固定绑定。') from exc
    if 'result_archive_root' in value:
        if not isinstance(value['result_archive_root'],str) or not Path(value['result_archive_root']).is_absolute():raise WorkbenchError('invalid_archive_root')
        settings['result_archive_root']=value['result_archive_root']
    if 'shared_directories' in value:
        from .shared_directories import validate_directories
        validate_directories(value['shared_directories'])
        settings['shared_directories']=value['shared_directories']
    if 'version_source' in value:
        from .version_provider import validate_provider
        config_path=Path(path).resolve()
        project_root=config_path.parent.parent.parent if config_path.parent.name=='config' and config_path.parent.parent.name=='runtime' else None
        settings['version_source']=validate_provider(value['version_source'],project_root)
    if 'assistant_model' in value:
        from .assistant import validate_model_settings
        settings['assistant_model']=validate_model_settings(value['assistant_model'])
    if 'codrax' in value:
        if not isinstance(value['codrax'],dict):raise WorkbenchError('invalid_deployment_codrax')
        settings['codrax']=value['codrax']
    # Retired key is accepted for existing private deployments, but never activated.
    if 'agent_chat' in value:
        from .agent_chat import validate_config
        settings['agent_chat']=validate_config(value['agent_chat'])
    return settings
