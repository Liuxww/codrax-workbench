"""One-shot lock P5/P6 pilot. Never approves or deploys its own result."""
import argparse
import json
from pathlib import Path
import sys

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'src'))


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--workspace',required=True,type=Path)
    parser.add_argument('--source-repo',required=True,type=Path)
    parser.add_argument('--library',required=True,type=Path)
    args=parser.parse_args()
    from perfsage.evolution.store import EvolutionStore
    from perfsage.evolution.pipeline import lock_proposal,cycle
    from perfsage.evolution.cli import load
    audit=json.loads((ROOT/'src/perfsage/knowledge/public_lock_owner_sources.json').read_text(encoding='utf8'))
    store=EvolutionStore(args.workspace);config=store.root/'config.json'
    if not config.exists():
        checks=[dict(role=role,argv=[sys.executable,str(ROOT/'scripts/check_lock_capability.py'),
            '--role',role,'--library','{kernel}','--result','{result}'],
            inputs=[str(ROOT/'scripts/check_lock_capability.py'),str(ROOT/'tests/test_lock_wait_chain.py'),str(ROOT/'tests/test_java_lock_owners.py')])
            for role in ('behavior','counterexample','performance')]
        settings=dict(schema='codrax-capability-evolution/1',workspace=str(store.root),files_per_cycle=4,
            max_file_bytes=524288,research_input_bytes=6000,interval_seconds=1800,
            repositories=[dict(id='aosp-art',url=audit['repository'],path=str(args.source_repo.resolve()),
                ref=audit['commit'],include=sorted({r['path'] for r in audit['excerpts']}),access_domain='public')],
            llm=dict(enabled=False,endpoint='https://YOUR-INTERNAL-MODEL/chat/completions',model='YOUR-MODEL',
                api_key_env='CODRAX_RESEARCH_API_KEY',allowed_domains=['public'],allow_http=False,
                daily_calls=2,daily_token_reservations=20000,max_request_reservation=12000,max_output_tokens=1500,timeout_seconds=60),
            release_approvers=[],quality_reviewers=[],component_builds={},source_builds={},analysis_channel='production',
            public_pipeline=dict(enabled=True,native_library=str(args.library.resolve()),checks=checks))
        settings['repositories'][0].update(component='aosp.art',capture_requirements={'tid_namespace':'linux_tid'},
            available_handlers=['art_lock_owner_wait_chain_v1','requires_native_implementation'])
        with config.open('x',encoding='utf8') as stream:json.dump(settings,stream,indent=2)
    settings=load(config)
    if Path(settings['public_pipeline']['native_library']).resolve()!=args.library.resolve():
        raise ValueError('existing configuration uses another kernel; update explicitly')
    seed=lock_proposal(store,settings)
    result=cycle(store,settings,seed['path'])
    print(json.dumps(dict(config=str(config),**result),ensure_ascii=False))


if __name__=='__main__':main()
