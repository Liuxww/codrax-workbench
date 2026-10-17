"""Actual process-crash recovery, partial input, budget and incremental checks."""
import argparse
import json
import os
from pathlib import Path
import re
import subprocess
import sys

ROOT=Path(__file__).resolve().parents[1]


def main():
    parser=argparse.ArgumentParser();parser.add_argument('--source-root',default=str(ROOT))
    parser.add_argument('--output',default=str(ROOT/'outputs/current-quality/lifecycle'))
    parser.add_argument('--crash-child',action='store_true');args=parser.parse_args()
    source=Path(args.source_root).resolve();sys.path.insert(0,str(source/'src'))
    from perfsage.synthetic_trace import write_trace
    from perfsage.vnext import engine
    from perfsage.vnext.catalog import Catalog
    output=Path(args.output).resolve();output.mkdir(parents=True,exist_ok=True)
    if args.crash_child:
        run=engine.create_run([output/'a.trace'],output/'crash-workspace',metrics=output/'first.json',workers=1)
        (output/'crash-run.json').write_text(json.dumps(str(run)),encoding='utf8')
        from perfsage import native_unit
        native_unit.execute=lambda *a,**kw:os._exit(77)
        engine.analyze_run(run,workers=1);raise AssertionError('crash injection not reached')
    for name,cycles in [('a',2),('b',3)]:
        path=output/(name+'.trace');write_trace(path,cycles,'running')
        def stretch(match):
            stamp=int(match.group(1))*1_000_000+int(match.group(2))
            stamp=1_000_000+(stamp-1_000_000)*1000
            return '%d.%06d:'%(stamp//1_000_000,stamp%1_000_000)
        path.write_text(re.sub(r'(\d+)\.(\d{6}):',stretch,path.read_text(encoding='utf8')),encoding='utf8')
    records=[dict(record_id=name,side='target',metric_kind='jank',metric_definition_id='lifecycle-frame/1',
        definition_revision='1',count=1,scope={'application':'synthetic','platform':'aosp'},
        locations=[dict(trace_id=name+'.trace',thread_id=10,unit='us',start=1_001_000,end=1_095_000)]) for name in ('a','b')]
    for filename,selected in [('first.json',records[:1]),('both.json',records)]:
        (output/filename).write_text(json.dumps({'records':selected}),encoding='utf8')
    checks={};details={}
    with (output/'crash.log').open('w',encoding='utf8') as log:
        process=subprocess.run([sys.executable,str(Path(__file__).resolve()),'--source-root',str(source),
            '--output',str(output),'--crash-child'],stdout=log,stderr=subprocess.STDOUT)
    crash=Path(json.loads((output/'crash-run.json').read_text(encoding='utf8')))
    restored=engine.analyze_run(crash,workers=1,resume=True)
    checks['crash_exit_and_resume']=process.returncode==77 and restored['status']=='succeeded'
    details['crash']=dict(exitcode=process.returncode,run=str(crash),status=restored['status'])
    workspace=output/'incremental-workspace'
    first=engine.create_run([output/'a.trace'],workspace,metrics=output/'first.json',workers=1)
    initial=engine.analyze_run(first,workers=1)
    second=engine.create_run([output/'a.trace',output/'b.trace'],workspace,metrics=output/'both.json',workers=1,
        history_runs=[initial['run_id']])
    incremental=engine.analyze_run(second,workers=1)
    old_ids={f['observation_id'] for f in initial['findings']};new_ids={f['observation_id'] for f in incremental['findings']}
    new_jank={f['observation_id'] for f in incremental['findings'] if f.get('metric_kind')=='jank'}
    checks['incremental_observation_identity']=old_ids<=new_ids and len(new_jank)==2
    checks['explicit_history_preserves_problem']=any(g['history'].get('match_status')=='exact' for g in incremental['groups'])
    catalog=Catalog(workspace/'catalog.sqlite')
    details['incremental']=dict(first=str(first),second=str(second),old_observations=sorted(old_ids),new_observations=sorted(new_ids),
        problems=[catalog.problem_snapshot(g['problem_id']) for g in incremental['groups']])
    broken=output/'broken.sys';broken.write_bytes(b'\x00synthetic-invalid-binary')
    partial=engine.create_run([output/'a.trace',broken],output/'partial-workspace',metrics=output/'first.json',workers=1)
    partial_result=engine.analyze_run(partial,workers=1)
    checks['partial_preserves_valid_observation']=any(f['observation_id'] for f in partial_result['findings']) and partial_result['status']!='succeeded'
    details['partial']=dict(run=str(partial),status=partial_result['status'],coverage=partial_result['coverage'])
    config=output/'budget.json';config.write_text(json.dumps({'budgets':{'max_events_per_trace':3}}),encoding='utf8')
    budget=engine.create_run([output/'a.trace'],output/'budget-workspace',metrics=output/'first.json',workers=1,config_path=config)
    budget_result=engine.analyze_run(budget,workers=1)
    checks['budget_cannot_claim_complete_success']=budget_result['status']!='succeeded'
    details['budget']=dict(run=str(budget),status=budget_result['status'],coverage=budget_result['coverage'],
        sources=budget_result['sources'])
    result=dict(ok=all(checks.values()),checks=checks,details=details,source_root=str(source),python=sys.version)
    (output/'summary.json').write_text(json.dumps(result,indent=2),encoding='utf8')
    print(json.dumps(dict(ok=result['ok'],checks=checks),indent=2));return 0 if result['ok'] else 1


if __name__=='__main__':raise SystemExit(main())
