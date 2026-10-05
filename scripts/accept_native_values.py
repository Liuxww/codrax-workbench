"""Independent value/order comparison, retaining raw-container test failures."""
import argparse
import json
import os
from pathlib import Path
import sys

ROOT=Path(__file__).resolve().parents[1]


def main():
    parser=argparse.ArgumentParser();parser.add_argument('--source-root',default=str(ROOT))
    parser.add_argument('--library',required=True);parser.add_argument('--output',default='outputs/current-quality/native-values')
    args=parser.parse_args();os.environ['PERFSAGE_NATIVE_LIBRARY']=str(Path(args.library).resolve())
    sys.path.insert(0,str(Path(args.source_root).resolve()/'src'))
    from perfsage.native_trace import TextTraceSession,native_scheduler_facts
    from perfsage.synthetic_trace import SCENARIOS,write_trace
    output=Path(args.output).resolve();output.mkdir(parents=True,exist_ok=True);checks=[]
    wake_keys=('timestamp_ns','waker_tid','wakee_tid','source_line','exited_state','wait_start_ns','wait_start_line')
    for scenario in SCENARIOS:
        path=output/(scenario+'.trace');write_trace(path,20,scenario)
        reference=TextTraceSession(path,lexer_backend='python');native=native_scheduler_facts(path.read_bytes())
        if scenario in ('missing_wakeup','malformed'):
            checks.append(dict(scenario=scenario,ok=native['status']=='fallback',status=native['status']))
            continue
        expected={tid:[list(row) for row in index.rows] for tid,index in reference.states.items()}
        actual={tid:[list(row) for row in rows] for tid,rows in native['states'].items()}
        def edges(values):return {tid:[{key:row.get(key) for key in wake_keys} for row in rows] for tid,rows in values.items()}
        states=actual==expected;wakes=edges(native['wakes'])==edges(reference.wakes)
        checks.append(dict(scenario=scenario,ok=native['status']=='observed' and states and wakes,
                           states_equal=states,wakeup_edges_equal=wakes,status=native['status']))
    result=dict(ok=all(row['ok'] for row in checks),checks=checks,python=sys.version,
        caveat='Only sequence container representation is normalized; original exact-container tests remain separate.')
    (output/'summary.json').write_text(json.dumps(result,indent=2),encoding='utf8')
    print(json.dumps(result,indent=2));return 0 if result['ok'] else 1


if __name__=='__main__':raise SystemExit(main())
