"""Operator-owned native acceptance command, not an agent-provided test result."""
import argparse
import json
import os
from pathlib import Path
import sys
import time

ROOT=Path(__file__).resolve().parents[1]
sys.path[:0]=[str(ROOT/'src'),str(ROOT/'tests')]


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('--role',required=True,choices=('behavior','counterexample','performance'))
    parser.add_argument('--library',required=True,type=Path)
    parser.add_argument('--result',required=True,type=Path)
    parser.add_argument('--mechanism',choices=('art','bionic','oh-ffrt'),default='art')
    args=parser.parse_args()
    os.environ.pop('PERFSAGE_EVOLUTION_CONFIG',None) # Explicitly test the packaged handler, before deployment admission.
    os.environ.pop('PERFSAGE_EVOLUTION_SNAPSHOT',None)
    os.environ['PERFSAGE_NATIVE_LIBRARY']=str(args.library.resolve())
    from perfsage.evolution.implementation import file_digest
    from perfsage.analysis.public_lifecycle import Source
    from perfsage.interval_ops import native_library
    library=native_library()
    if library.perfsage_public_lifecycle_locks_abi()!=1:raise RuntimeError('Lock handler ABI missing')
    begin=time.perf_counter();metrics={}
    if args.role!='performance':
        import pytest
        selected=['tests/test_lock_wait_chain.py','tests/test_java_lock_owners.py']
        expression=('owner_running or sleeping_owner or startup_entry or owner_other_states' if args.role=='behavior' else
                    'unproven_owner or clipping or cycle or invalidates or external_scenario or sentinel or runtime_thread')
        if args.mechanism=='bionic':
            selected=['tests/test_pthread_lock_baseline.py']
            expression='positive or sleep_continues' if args.role=='behavior' else 'counterexample or version_gate or scope_and_budget'
        elif args.mechanism=='oh-ffrt':
            selected=['tests/test_oh_lock_context.py']
            expression='positive' if args.role=='behavior' else 'counterexample or gate_default or context_selection'
        code=pytest.main([*selected,'-q','-k',expression,'--tb=short','-p','no:cacheprovider',
            '--basetemp',str(args.result.with_suffix('.tmp')),'--junitxml',str(args.result.with_suffix('.xml'))])
        passed=code==0;metrics['pytest_exit_code']=int(code)
    else:
        count=2000
        raw=dict(thread_process_ids={'10':100,'20':100,'100':100},
            thread_lifecycles={str(t):[dict(start_ns=0,end_ns=None,incarnation=1)] for t in (10,20,100)},
            functions={'10':[dict(name='Lock contention on A lock (owner tid: 20)',start_ns=i*10000,end_ns=i*10000+9000) for i in range(count)]},
            states={'10':[[i*10000,i*10000+9000,'sleep',1,2,0] for i in range(count)]},
            wakes={'10':[dict(wait_start_ns=i*10000,timestamp_ns=i*10000+9000,waker_tid=20) for i in range(count)]})
        binding=None
        if args.mechanism=='bionic':
            from perfsage.evolution.applicability import CapabilityBinding
            binding=CapabilityBinding('acceptance-fixture','bionic_pi_owner_wait_chain_v1',file_digest(args.library),True,'native_handler_acceptance_only',0)
            for row in raw['functions']['10']:row['name']='Contending for pthread mutex owned by tid: 20'
        elif args.mechanism=='oh-ffrt':
            from perfsage.evolution.applicability import CapabilityBinding
            binding=CapabilityBinding('acceptance-fixture','oh_ffrt_lock_context_v1',file_digest(args.library),True,'native_handler_acceptance_only',0)
            raw['functions']={'10':[],'20':[]};raw['states']={};raw['wakes']={}
            for i in range(count):
                left=i*10000;gid=str(i+1)
                raw['functions']['10'].extend([dict(name='P '+gid,start_ns=left,end_ns=left+1),
                    dict(name='FFWK|'+gid,start_ns=left+7000,end_ns=left+7001)])
                raw['functions']['20'].extend([dict(name='FFRTwork|'+gid,start_ns=left+1000,end_ns=left+3000),
                    dict(name='FFBKmtx|'+gid,start_ns=left+2000,end_ns=left+2001),
                    dict(name='FFRTwork|'+gid,start_ns=left+9000,end_ns=left+9500)])
        started=time.perf_counter();source=Source(raw,capability_binding=binding);registered=time.perf_counter()-started;started=time.perf_counter()
        if args.mechanism=='oh-ffrt':
            hits=sum(sum('lock_resumption_context' in t for t in source.query(20,i*10000+9000,i*10000+9500)['task_lifecycles']) for i in range(100))
        else:hits=sum(len(source.query(10,i*10000,i*10000+9000)['records']) for i in range(100))
        queried=time.perf_counter()-started
        metrics=dict(records=count,registration_seconds=registered,query_seconds=queried,hits=hits,
            limits=dict(registration_seconds=10,query_seconds=5),scope='bounded synthetic source probe, not task throughput')
        passed=hits==100 and registered<10 and queried<5
    report=dict(schema='codrax-lock-capability-check/1',role=args.role,mechanism=args.mechanism,kernel_digest=file_digest(args.library),
        status='passed' if passed else 'failed',seconds=time.perf_counter()-begin,metrics=metrics)
    with args.result.open('x',encoding='utf8') as stream:json.dump(report,stream,indent=2)
    if not passed:raise SystemExit(1)


if __name__=='__main__':main()
