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
        private_workspace='',implementation_checks_enabled=False,implementation_checks=[],
        implementation_check_timeout_seconds=300,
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
    for field in ('research_export_domains','research_import_domains'):
        domains=value.get(field,['public'])
        if not isinstance(domains,list) or any(domain not in ('public','internal') for domain in domains):
            raise ValueError('invalid '+field)
    model=value.get('llm') or {}
    for field in ('release_approvers','quality_reviewers'):
        if field in value and (not isinstance(value[field],list) or any(not isinstance(v,str) or not v.strip() for v in value[field])):
            raise ValueError('invalid '+field)
    for field in ('component_builds','source_builds'):
        if field in value and not isinstance(value[field],dict):raise ValueError('invalid '+field)
    for key,build in (value.get('source_builds') or {}).items():
        if not isinstance(key,str) or not re.fullmatch('[0-9a-f]{64}',key) or not isinstance(build,str) or not build:
            raise ValueError('source_builds requires exact content digests and build IDs')
    for key in ('daily_calls','daily_token_reservations','max_request_reservation','max_output_tokens','timeout_seconds'):
        if key in ('daily_calls','daily_token_reservations') and model.get(key,0) is None:continue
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
    if settings.get('baseline'):
        # Initial coverage is not a change scan or a pre-existing-handler seed.
        from .baseline import build,research_baseline
        store=EvolutionStore(settings['workspace']);inventory=build(store,settings)
        return dict(mode='initial_baseline',inventory=inventory,
            research=research_baseline(store,settings,inventory['baseline_id']),
            publication='requires_external_agent_review_native_verification_and_approval')
    if (settings.get('public_pipeline') or {}).get('enabled'):
        from .pipeline import cycle as pipeline_cycle
        synced=sync_public(settings) if settings.get('sync_public') else []
        result=pipeline_cycle(EvolutionStore(settings['workspace']),settings,
            (settings.get('public_pipeline') or {}).get('proposal_file'))
        if synced:result['sync_public']=synced
        return result
    store=EvolutionStore(settings['workspace']);results=[]
    if settings.get('sync_public'):results.extend(sync_public(settings))
    for source in settings['repositories']:
        try:results.append(scan(store,source,settings))
        except Exception as exc:results.append(dict(repository=source['id'],status='scan_failed',error_type=type(exc).__name__))
    return dict(sources=results,research=drain_research(store,settings.get('llm') or {}),
        publication='not_automatic',runtime_llm_calls=0)


def main(argv=None):
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('command',choices=('init','sync-public','once','watch','service-start','service-stop','service-status',
        'export-research','import-proposals','review-candidates','foundation-status','validate-ir','validate-manifest','prepare-implementation','verify-implementation',
        'pipeline-lock-seed','pipeline-once','pipeline-stage','pipeline-evaluate','package-approve','package-activate','package-resolve','package-status','package-freeze','package-record-quality',
        'baseline-build','baseline-research','baseline-review','gap-observe','gap-research','gap-link','gap-status'))
    parser.add_argument('--config',required=True);parser.add_argument('--environment-file')
    parser.add_argument('--proposal',help='local Luna proposal JSON; never executable code')
    parser.add_argument('--ir');parser.add_argument('--request');parser.add_argument('--candidate-id');parser.add_argument('--task-id')
    parser.add_argument('--package-id');parser.add_argument('--evaluation-id');parser.add_argument('--actor')
    parser.add_argument('--channel',choices=('staging','production'),default='staging')
    parser.add_argument('--expected-generation',type=int);parser.add_argument('--deactivate',action='store_true')
    parser.add_argument('--build-file');parser.add_argument('--force',action='store_true')
    parser.add_argument('--quality-report')
    parser.add_argument('--baseline-id');parser.add_argument('--review-file')
    parser.add_argument('--gap-file');parser.add_argument('--gap-ref');parser.add_argument('--request-id')
    parser.add_argument('--research-limit',type=int,default=4)
    args=parser.parse_args(argv)
    if args.command=='init':print(initialize(args.config));return
    settings=load(args.config)
    if args.command.startswith('gap-'):
        from . import gaps
        from .review import read_json
        store=EvolutionStore(settings['workspace'])
        if args.command=='gap-observe':
            if not args.gap_file:parser.error('--gap-file required')
            result=gaps.observe(store,read_json(args.gap_file))
        elif args.command=='gap-link':
            if not args.request_id or not args.review_file:parser.error('--request-id/--review-file required')
            result=gaps.link(store,args.request_id,read_json(args.review_file))
        elif args.command=='gap-status':
            if not args.gap_ref:parser.error('--gap-ref required')
            result=gaps.links(store,args.gap_ref)
        else:result=gaps.research_requests(store,args.gap_ref)
        print(json.dumps(result,ensure_ascii=False));return
    if args.command.startswith('baseline-'):
        from .baseline import build,research_baseline,record_agent_review
        from .review import read_json
        store=EvolutionStore(settings['workspace'])
        if args.command=='baseline-build':result=build(store,settings)
        elif args.command=='baseline-research':
            if not args.baseline_id:parser.error('--baseline-id required')
            result=research_baseline(store,settings,args.baseline_id,args.research_limit)
        else:
            if not all((args.baseline_id,args.candidate_id,args.review_file)):parser.error('baseline-id/candidate-id/review-file required')
            result=record_agent_review(store,args.baseline_id,args.candidate_id,read_json(args.review_file))
        print(json.dumps(result,ensure_ascii=False));return
    if args.command.startswith(('pipeline-','package-')):
        from . import pipeline,packages
        from .review import read_json
        store=EvolutionStore(settings['workspace']);command=args.command
        if command=='pipeline-lock-seed':result=pipeline.lock_proposal(store,settings)
        elif command=='pipeline-once':result=pipeline.cycle(store,settings,args.proposal)
        elif command=='pipeline-stage':
            if not args.proposal:parser.error('--proposal required')
            result=pipeline.stage(store,settings,args.proposal)
        elif command=='pipeline-evaluate':
            if not args.package_id:parser.error('--package-id required')
            result=pipeline.evaluate(store,settings,args.package_id,force=args.force)
        elif command in ('package-approve','package-record-quality'):
            if not all((args.package_id,args.evaluation_id,args.actor)):parser.error('package/evaluation/actor required')
            if command=='package-record-quality':
                if not args.quality_report:parser.error('--quality-report required')
                result=packages.record_quality(store,settings,args.package_id,args.evaluation_id,args.actor,read_json(args.quality_report))
            else:result=packages.approve(store,settings,args.package_id,args.evaluation_id,args.actor,args.channel)
        elif command=='package-activate':
            if not args.actor or args.expected_generation is None or bool(args.package_id)==bool(args.deactivate):
                parser.error('actor, expected-generation and exactly one package-id/deactivate required')
            result=packages.activate(store,settings,None if args.deactivate else args.package_id,args.actor,args.channel,args.expected_generation)
        elif command=='package-resolve':result=packages.resolve(store,args.channel,read_json(args.build_file) if args.build_file else None)
        elif command=='package-freeze':result=packages.freeze(store,settings,args.channel)
        else:result=packages.get(store,'capability_packages',args.package_id) if args.package_id else packages.head(store,args.channel)
        print(json.dumps(result,ensure_ascii=False));return
    if args.command=='foundation-status':
        with resources.open_text('perfsage.knowledge','public_foundation_plan.json',encoding='utf8') as stream:plan=json.load(stream)
        print(json.dumps(plan,ensure_ascii=False));return
    if args.command in ('validate-ir','validate-manifest'):
        from .review import read_json
        from .ir import validate,validate_manifest
        if not args.ir:parser.error(args.command+' requires --ir')
        if args.command=='validate-manifest':validate_manifest(read_json(args.ir))
        else:validate(read_json(args.ir),read_json(args.request) if args.request else None)
        print(json.dumps(dict(status='contract_valid',causal_validation=False,runtime_dispatch=False)));return
    if args.command in ('prepare-implementation','verify-implementation'):
        from .implementation import prepare,verify
        store=EvolutionStore(settings['workspace'])
        if args.command=='prepare-implementation':
            if not args.candidate_id:parser.error('prepare-implementation requires --candidate-id')
            result=prepare(store,settings,args.candidate_id)
        else:
            if not args.task_id:parser.error('verify-implementation requires --task-id')
            result=verify(store,settings,args.task_id)
        print(json.dumps(result,ensure_ascii=False));return
    if args.command in ('export-research','import-proposals','review-candidates'):
        from .review import export_packets,import_proposals
        store=EvolutionStore(settings['workspace'])
        if args.command=='export-research':result=export_packets(store,settings)
        elif args.command=='import-proposals':
            if not args.proposal:parser.error('import-proposals requires --proposal')
            result=import_proposals(store,settings,args.proposal)
        else:result=dict(candidates=[{key:row[key] for key in ('id','mechanism','status','created')}
            for row in store.candidate_summaries()],publication='not_automatic')
        print(json.dumps(result,ensure_ascii=False));return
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
