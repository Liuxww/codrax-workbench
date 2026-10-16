"""Inventory existing lock sources first; optionally research with PerfSage's model.

No secret is copied into the evolution config, exported packets, or CLI output.
Public source acquisition is explicit (--materialize); the research phase never
fetches source or searches the network beyond the configured model endpoint.
"""
import argparse
import json
import os
from pathlib import Path
import subprocess
import sys

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'src'))


def initialize(path, repositories):
    from perfsage.evolution.scanner import git
    if path.exists():raise ValueError('configuration already exists; do not overwrite it')
    plan=json.loads((ROOT/'src/perfsage/knowledge/lock_baseline_plan.json').read_text(encoding='utf8'))
    sources=[]
    for item in plan['components']:
        location=repositories.get(item['repository_id'])
        if location is None:continue
        location=Path(location).resolve()
        # ls-tree/body review later runs without network. Initialization pins
        # this existing checkout and never assumes a moving release is exact.
        commit=git(location,'rev-parse','HEAD^{commit}').decode().strip()
        url=git(location,'remote','get-url','origin').decode().strip()
        include=sorted({pattern.split('/')[0] for pattern in item['paths']})
        sources.append(dict(id=item['repository_id'],path=str(location),url=url,ref=commit,
            include=include,access_domain='public'))
    value=dict(schema='codrax-capability-evolution/1',workspace=str(path.resolve().parent/'state'),
        repositories=sources,baseline=plan,
        llm=dict(enabled=False,allowed_domains=['public'],allow_http=False,daily_calls=16,
            daily_token_reservations=250000,max_request_reservation=32000,max_output_tokens=5000))
    path.parent.mkdir(parents=True,exist_ok=True)
    with path.open('x',encoding='utf8') as stream:json.dump(value,stream,ensure_ascii=False,indent=2)


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--config',required=True,type=Path)
    p.add_argument('--materialize',action='store_true')
    p.add_argument('--research',action='store_true')
    p.add_argument('--model-config',type=Path,default=ROOT/'config/perfsage.local.json')
    p.add_argument('--research-limit',type=int,default=4)
    p.add_argument('--baseline-id',help='resume a previously frozen baseline without rescanning source')
    p.add_argument('--research-path',action='append',default=[],help='prioritize a bounded source topic; other baseline chunks remain unresearched')
    p.add_argument('--context-file',type=Path,help='frozen baseline packet IDs and follow-up question, no source/commands')
    p.add_argument('--init',action='store_true')
    p.add_argument('--repository',action='append',default=[],metavar='ID=LOCAL_GIT_PATH')
    args=p.parse_args()
    from perfsage.evolution.cli import load
    from perfsage.evolution.baseline import build,research_baseline
    from perfsage.evolution.store import EvolutionStore
    if args.init:
        repositories={}
        for item in args.repository:
            key,separator,path=item.partition('=')
            if not separator or key in repositories:raise ValueError('unique ID=LOCAL_GIT_PATH required')
            repositories[key]=path
        initialize(args.config,repositories)
    settings=load(args.config)
    if args.materialize:
        # Explicit preparation may populate promisor blobs. No shell/model argv.
        import fnmatch
        from perfsage.evolution.scanner import git
        sources={s['id']:s for s in settings['repositories']}
        for item in settings['baseline']['components']:
            source=sources.get(item['repository_id'])
            if source is None:continue
            for entry in git(source['path'],'ls-tree','-r','-z',source['ref']).split(b'\0'):
                if not entry:continue
                meta,path=entry.split(b'\t',1);mode,kind,blob=meta.decode().split()
                if kind!='blob' or mode not in ('100644','100755'):continue
                if any(fnmatch.fnmatchcase(path.decode('utf8'),pattern) for pattern in item['paths']):
                    subprocess.run(['git','-C',source['path'],'cat-file','-e',blob],check=True,
                                   stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,timeout=120)
    store=EvolutionStore(settings['workspace'])
    result=dict(baseline_id=args.baseline_id) if args.baseline_id else build(store,settings)
    if args.research:
        from perfsage.config import Settings
        configured=Settings.from_file(args.model_config)
        endpoint=configured.model_endpoint
        if not endpoint or not configured.model_api_key:raise ValueError('PerfSage model is not configured')
        # Normalise only the conventional OpenAI-compatible base form.
        if not endpoint.rstrip('/').endswith('/chat/completions'):
            endpoint=endpoint.rstrip('/')+'/chat/completions'
        variable='CODRAX_BASELINE_PROCESS_KEY'
        previous=os.environ.get(variable)
        os.environ[variable]=configured.model_api_key
        model=dict(settings.get('llm') or {},enabled=True,endpoint=endpoint,
            model=configured.model_name,api_key_env=variable,thinking=configured.model_thinking,
            timeout_seconds=configured.model_timeout_seconds)
        try:
            if args.context_file:
                from perfsage.evolution.review import read_json
                from perfsage.evolution.baseline import research_context
                context=read_json(args.context_file)
                result['research']=research_context(store,dict(settings,llm=model),result['baseline_id'],context['packet_ids'],context['question'])
            else:result['research']=research_baseline(store,dict(settings,llm=model),result['baseline_id'],args.research_limit,args.research_path)
        finally:
            if previous is None:os.environ.pop(variable,None)
            else:os.environ[variable]=previous
    print(json.dumps(result,ensure_ascii=False))


if __name__=='__main__':main()
