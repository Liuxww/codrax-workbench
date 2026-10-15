"""Offline public/internal repository research with bounded optional model use."""
import argparse
from importlib import resources
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import time

from .store import EvolutionStore
from .scanner import scan,drain_research,git


def public_sources():
    with resources.open_text('perfsage.knowledge','public_research_sources.json',encoding='utf8') as stream:return json.load(stream)['repositories']


def initialize(path):
    path=Path(path).resolve();path.parent.mkdir(parents=True,exist_ok=True)
    root=path.parent/'state'
    value=dict(schema='codrax-capability-evolution/1',workspace=str(root),interval_seconds=1800,
        files_per_cycle=24,max_file_bytes=524288,research_input_bytes=6000,sync_public=False,
        repositories=[dict(id=row['id'],path=str(root/'public-mirrors'/(row['id']+'.git')),
            ref='refs/heads/codrax-source',include=row['include'],access_domain='public') for row in public_sources()],
        llm=dict(enabled=False,endpoint='https://YOUR-INTERNAL-MODEL/chat/completions',model='YOUR-MODEL',
            api_key_env='CODRAX_RESEARCH_API_KEY',allowed_domains=['public'],allow_http=False,
            daily_calls=2,daily_token_reservations=20000,max_request_reservation=12000,max_output_tokens=1500,timeout_seconds=60))
    with path.open('x',encoding='utf8') as stream:json.dump(value,stream,ensure_ascii=False,indent=2)
    try:path.chmod(0o600)
    except OSError:pass
    return path


def load(path):
    with Path(path).open('rb') as stream:raw=stream.read(1024*1024+1)
    if len(raw)>1024*1024:raise ValueError('configuration exceeds 1 MiB')
    value=json.loads(raw)
    if value.get('schema')!='codrax-capability-evolution/1':raise ValueError('invalid evolution configuration')
    for key,default in [('interval_seconds',1800),('files_per_cycle',24),('max_file_bytes',524288),('research_input_bytes',6000)]:
        if type(value.get(key,default)) is not int or value.get(key,default)<1:raise ValueError('invalid '+key)
    if value.get('interval_seconds',1800)<60:raise ValueError('watch interval must be at least 60 seconds')
    sources=value.get('repositories')
    if not isinstance(sources,list) or not sources:raise ValueError('source repositories required')
    identities=[source.get('id') for source in sources]
    if len(set(identities))!=len(identities) or any(not isinstance(key,str) or not re.fullmatch('[a-zA-Z0-9_-]{1,64}',key) for key in identities):
        raise ValueError('invalid repository identities')
    for source in sources:
        if source.get('access_domain') not in ('public','internal'):raise ValueError('explicit source access domain required')
    model=value.get('llm') or {}
    for key in ('daily_calls','daily_token_reservations','max_request_reservation','max_output_tokens','timeout_seconds'):
        if key in model and (type(model[key]) is not int or model[key]<1):raise ValueError('invalid model '+key)
    return value


def sync_public(settings):
    root=Path(settings['workspace']).resolve()/'public-mirrors';root.mkdir(parents=True,exist_ok=True)
    sources={source['id']:source for source in settings['repositories']};outcomes=[]
    for public in public_sources():
        source=sources.get(public['id'])
        if source is None or source['access_domain']!='public':continue
        target=Path(source['path']).absolute()
        if target.resolve()!=root/(public['id']+'.git') or target.resolve()!=target:
            raise ValueError('public sync only owns its exact mirror directories')
        try:
            if not target.exists():
                subprocess.run(['git','clone','--bare','--depth','1','--filter=blob:none','--single-branch','--branch',public['ref'],
                    public['url'],str(target)],stdout=subprocess.PIPE,stderr=subprocess.PIPE,timeout=300,check=True)
                revision=git(target,'rev-parse','HEAD').decode().strip()
            else:
                if git(target,'remote','get-url','origin').decode().strip()!=public['url']:raise ValueError('mirror origin differs')
                git(target,'fetch','--depth','1','--filter=blob:none','origin',public['ref'])
                revision=git(target,'rev-parse','FETCH_HEAD').decode().strip()
            git(target,'update-ref','refs/heads/codrax-source',revision)
            outcomes.append(dict(repository=public['id'],status='synchronized',revision=revision))
        except Exception as exc:outcomes.append(dict(repository=public['id'],status='sync_failed',error_type=type(exc).__name__))
    return outcomes


def cycle(settings):
    store=EvolutionStore(settings['workspace']);results=[]
    if settings.get('sync_public'):results.extend(sync_public(settings))
    for source in settings['repositories']:
        try:results.append(scan(store,source,settings))
        except Exception as exc:results.append(dict(repository=source['id'],status='scan_failed',error_type=type(exc).__name__))
    return dict(sources=results,research=drain_research(store,settings.get('llm') or {}),
        publication='not_automatic',runtime_llm_calls=0)


def main(argv=None):
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('command',choices=('init','sync-public','once','watch','service-start','service-stop','service-status'))
    parser.add_argument('--config',required=True);parser.add_argument('--environment-file')
    args=parser.parse_args(argv)
    if args.command=='init':print(initialize(args.config));return
    settings=load(args.config)
    if args.command.startswith('service-'):
        from .service import control
        control(args.command[8:],args.config,settings,args.environment_file);return
    if args.command=='sync-public':print(json.dumps(sync_public(settings),ensure_ascii=False));return
    try:
        while True:
            print(json.dumps(cycle(settings),ensure_ascii=False),flush=True)
            if args.command=='once':break
            time.sleep(settings.get('interval_seconds',1800))
            settings=load(args.config) # configuration changes take effect between cycles, never within a reservation
    except KeyboardInterrupt:return


if __name__=='__main__':main()
