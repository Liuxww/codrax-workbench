"""Explain saved-report contract drift without updating fixtures or running analysis.

Historical presentation functions are accepted only when all reconstructed
payload hashes match the existing immutable provenance. This is a diagnostic,
never a replacement or an exception list for the frozen regression tests.
"""
import argparse
import ast
import copy
import hashlib
import json
from pathlib import Path
import runpy
import subprocess
import sys

ROOT=Path(__file__).resolve().parents[1]


def diagnose():
    sys.path[:0]=[str(ROOT/'src'),str(ROOT/'tests')]
    from perfsage.vnext import legacy_report_adapter as adapter
    fixture=runpy.run_path(str(ROOT/'tests/test_report_adapter_contracts.py'))
    compare=runpy.run_path(str(ROOT/'scripts/verify_native_unit_production.py'))['difference_summary']
    saved=fixture['saved_explanation_fixture']()
    reference=saved['provenance']['source']
    if not reference.startswith('git-'):raise ValueError('frozen report has no Git provenance')
    revision=reference[4:]
    path='src/perfsage/vnext/legacy_report_adapter.py'
    source=subprocess.check_output(['git','show',revision+':'+path],cwd=ROOT).decode('utf8')
    tree=ast.parse(source)
    tree.body=[node for node in tree.body if isinstance(node,(ast.FunctionDef,ast.AsyncFunctionDef))]
    namespace=dict(adapter.__dict__)
    exec(compile(tree,'historical-saved-report-functions','exec'),namespace)
    records=[]
    for name,value in fixture['input_cases']().items():
        historical=saved['cases'][name]
        namespace['_project_frames']=lambda *a,**kw:copy.deepcopy(historical['frame_items'])
        before=namespace['adapt'](value,explanation_source=lambda *a,**kw:{})
        if fixture['digest'](before)!=saved['provenance']['original_report_hashes'][name]:
            raise ValueError('historical reconstruction differs from frozen provenance: '+name)
        actual=adapter.adapt(value,frame_projector=fixture['saved_frame_projector'](name))
        cause_diffs=[]
        frames=adapter.adapt(value)['frame']['items']
        if len(frames)!=len(historical['frame_items']):raise ValueError('frame population changed: '+name)
        for i,(old,new) in enumerate(zip(historical['frame_items'],frames)):
            old_causes=old['target'].get('analysis_results',[])
            new_causes=new['target'].get('analysis_results',[])
            if len(old_causes)!=len(new_causes):raise ValueError('cause population changed: '+name)
            for j,(old_cause,new_cause) in enumerate(zip(old_causes,new_causes)):
                original_fields={k:new_cause[k] for k in old_cause}
                diff=compare(old_cause,original_fields)
                if not diff['equivalent']:cause_diffs.append(dict(frame=i,cause=j,diff=diff))
        records.append(dict(case=name,historical_hash=fixture['digest'](before),
            current_hash=fixture['digest'](actual),diff=compare(before,actual),original_cause_diffs=cause_diffs))
    immutable={str(p.relative_to(ROOT)):hashlib.sha256(p.read_bytes()).hexdigest() for p in (
        ROOT/'tests/fixtures/report_adapter_refactor_golden.json',
        ROOT/'tests/fixtures/report_saved_explanations_4539b29.json')}
    return dict(schema='codrax-report-contract-diagnostics/1',reference_revision=revision,
        reference_payload_hashes_verified=True,frozen_files=immutable,cases=records)


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output',required=True,type=Path)
    args=parser.parse_args()
    result=diagnose()
    args.output.parent.mkdir(parents=True,exist_ok=True)
    args.output.write_text(json.dumps(result,ensure_ascii=False,indent=2,allow_nan=False),encoding='utf8')
    print(json.dumps(dict(output=str(args.output),cases=len(result['cases']),
        historical_hashes_verified=result['reference_payload_hashes_verified'],
        drifted_payloads=sum(not r['diff']['equivalent'] for r in result['cases']),
        cases_with_original_cause_drift=sum(bool(r['original_cause_diffs']) for r in result['cases']))))
    return 0


if __name__=='__main__':raise SystemExit(main())
