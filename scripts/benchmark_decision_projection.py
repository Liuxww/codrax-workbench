"""Compare semantic native modules on saved real facts, excluding parsing."""
import argparse
from contextlib import ExitStack
import json
from pathlib import Path
from statistics import median
from time import perf_counter
from unittest.mock import patch
from perfsage.analysis import decision_kernel, rules
from perfsage.analysis.decision_models import StateDecision, StateEvidence
from perfsage.analysis.scheduler_patterns import scheduler_transitions
from perfsage.vnext.result_store import read_result


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('source',type=Path)
    parser.add_argument('output',type=Path)
    parser.add_argument('--repeat',type=int,default=7)
    args=parser.parse_args()
    if args.output.exists():parser.error('choose a fresh measurement path')
    findings=list(read_result(args.source)['findings'])
    facts=[row.get('result') or {} for row in findings]
    def load_queries():
        return [rules.exclusive_function_load(f.get('functions') or [],
            (f.get('resource_context') or {}).get('target_running_intervals') or []) for f in facts]
    def decisions():
        output=[]
        for finding,fact in zip(findings,facts):
            comparison=finding.get('comparison') or {}
            duration=max((fact.get('states_ns') or {}).values(),default=0)
            loads=rules._rank_running_functions(fact.get('functions') or [],
                (fact.get('resource_context') or {}).get('target_running_intervals'),comparison,duration,{})
            output.append(rules._select_running_function(loads,comparison,duration,{},StateDecision('function_load','candidate','original')))
        return output
    def states():
        return [scheduler_transitions([(r['start_ns'],r['end_ns'],'running') for r in
            (f.get('resource_context') or {}).get('target_running_intervals') or []],0,2**50) for f in facts]
    def running_scopes():
        output=[]
        for finding,fact in zip(findings,facts):
            states=fact.get('states_ns') or {}
            comparison=finding.get('comparison') or {}
            evidence=StateEvidence(finding,fact,states,comparison,comparison.get('resource_delta') or {},
                states.get('running',0),fact.get('unknown_ns',0),{},{})
            output.append(rules._analyze_running(evidence,StateDecision('function_load','candidate','original')))
        return output
    measurements=[]
    for label,call in (('exclusive_load_projection',load_queries),('running_decision',decisions),
                       ('scheduler_transition_projection',states),('complete_running_scope',running_scopes)):
        results={};elapsed={False:[],True:[]}
        for iteration in range(args.repeat):
            for native in ((False,True) if iteration%2==0 else (True,False)):
                with ExitStack() as stack:
                    if not native:
                        for name in ('_call','select_states','running_branch','wait_branch','runnable_branch'):
                            stack.enter_context(patch.object(decision_kernel,name,lambda *a,**k:None))
                        stack.enter_context(patch.object(decision_kernel,'supports',lambda *a:False))
                    begin=perf_counter();result=call()
                    elapsed[native].append(perf_counter()-begin)
                    results[native]=result
        for native in (False,True):
            measurements.append(dict(module=label,native=native,seconds=median(elapsed[native])))
        assert results[False]==results[True],label
    result=dict(equal=True,source=str(args.source),findings=len(findings),measurements=measurements,
        caveat='saved real fact projections only; not whole-task throughput; includes Python ABI packing')
    args.output.parent.mkdir(parents=True,exist_ok=True)
    args.output.write_text(json.dumps(result,indent=2),encoding='utf8')
    print(json.dumps(result,indent=2))


if __name__=='__main__':main()
