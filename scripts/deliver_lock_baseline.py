"""External code Agent's reviewed implementation -> native checks -> receipt.

This command does not implement code or accept model commands. The external
Agent must first review sources and change the shared C++ implementation. A
review without the actual implemented handler fails its native behavior tests.
"""
import argparse
import json
from pathlib import Path
import sys

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'src'))


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--config',type=Path,required=True)
    p.add_argument('--baseline-id',required=True)
    p.add_argument('--candidate-id',required=True)
    p.add_argument('--review-file',type=Path,required=True)
    p.add_argument('--library',type=Path,required=True)
    args=p.parse_args()
    from perfsage.evolution.cli import load
    from perfsage.evolution.review import read_json,SourceVerifier
    from perfsage.evolution.store import EvolutionStore,digest
    from perfsage.evolution.pipeline import _write_owned,stage,evaluate
    from perfsage.evolution.baseline import record_agent_review
    settings=load(args.config);store=EvolutionStore(settings['workspace'])
    candidate=store.candidate(args.candidate_id)
    if candidate['status']!='source_verified_pending_behavior_review':raise ValueError('source gate has not passed')
    proposal=json.loads(candidate['payload']);review=read_json(args.review_file)
    handlers={'bionic_pi_owner_wait_chain_v1':('bionic','test_pthread_lock_baseline.py'),
              'oh_ffrt_lock_context_v1':('oh-ffrt','test_oh_lock_context.py')}
    if review.get('agent')!='external_codex' or review.get('handler') not in handlers:
        raise ValueError('reviewed registered native lock implementation required')
    mechanism,test_file=handlers[review['handler']]
    if any(SourceVerifier(settings).verify(e)['status']!='source_verified' for e in proposal['source_evidence']):
        raise ValueError('source revalidation failed')
    for field in ('claims','required_facts','counterexamples','tests'):
        rows=review.get(field)
        if not isinstance(rows,list) or not rows or any(not isinstance(v,str) or not v.strip() for v in rows):
            raise ValueError('review must explicitly specify '+field)
    proposal=dict(proposal,handler=review['handler'],reviewed_from=args.candidate_id,
        agent_review=review,**{field:review[field] for field in ('claims','required_facts','counterexamples','tests')})
    path=_write_owned(store,'agent-reviewed-proposals',digest(proposal),
        dict(schema='codrax-mechanism-candidates/1',proposals=[proposal]))
    check_script=ROOT/'scripts/check_lock_capability.py'
    tests=[ROOT/'tests'/test_file,ROOT/'tests/test_lock_wait_chain.py',
           ROOT/'tests/test_public_lifecycle.py',ROOT/'tests/test_deterministic_explanations.py',ROOT/'tests/test_public_mechanisms.py']
    settings=dict(settings,public_pipeline=dict(native_library=str(args.library.resolve()),
        checks=[dict(role=role,argv=[sys.executable,str(check_script),'--role',role,
            '--mechanism',mechanism,'--library','{kernel}','--result','{result}'],
            inputs=[str(check_script)]+[str(t) for t in tests]) for role in ('behavior','counterexample','performance')]))
    package=stage(store,settings,path)['stages'][0]
    if 'package_id' not in package:raise ValueError('implementation has no registered native handler')
    evaluated=evaluate(store,settings,package['package_id'])
    if evaluated['status']!='passed':
        print(json.dumps(dict(state='native_validation_failed',**evaluated)));raise SystemExit(1)
    result=record_agent_review(store,args.baseline_id,args.candidate_id,dict(agent='external_codex',
        disposition='implemented',reason=review['reason'],package_id=package['package_id'],
        evaluation_id=evaluated['evaluation_id'],review_digest=digest(review)))
    print(json.dumps(result,ensure_ascii=False))


if __name__=='__main__':main()
