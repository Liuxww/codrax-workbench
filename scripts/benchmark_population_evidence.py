"""Measure cohort reduction/validation using existing real-derived facts.

Repeated receipts are synthetic load, not independent Trace executions. The
compatibility full-return expansion is checked after the measured validation.
"""
import argparse
from dataclasses import fields
import hashlib
import json
from pathlib import Path
from time import perf_counter
import tracemalloc
from perfsage.vnext.case_checkpoint import combine
from perfsage.vnext.run_pipeline import PreparedFacts,DeepEvidence,InvestigationResults
from perfsage.vnext.population_evidence import PopulationEvidence
from perfsage.vnext.result_store import read_result
from perfsage.vnext.engine import _validate_population_findings,_group_validated_findings
from perfsage.vnext.application_scope import build_resource_lenses
from perfsage.vnext.behavior_patterns import retrieve


def digest_rows(rows):
    digest=hashlib.sha256()
    for row in rows:digest.update(json.dumps(row,sort_keys=True,separators=(',',':')).encode('utf8'))
    return digest.hexdigest()


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('source');parser.add_argument('output');parser.add_argument('--shards',type=int,default=4)
    args=parser.parse_args();out=Path(args.output);out.mkdir(parents=True,exist_ok=False)
    result=read_result(args.source)
    facts={field.name:{} for field in fields(PreparedFacts)
        if field.name not in ('raw_by_source','source_by_id','fact_query_cache')}
    facts.update(contract={},sources=result['sources'],metrics=result['metrics'],observations=[],
        external_frame_resolution=[],fence_quality=[],stage_metrics=[],fragment_plan={'inventory':{}},
        has_baseline=True,fact_query_metrics=[])
    evidence={field.name:{} for field in fields(DeepEvidence)};evidence['deep_ids']=[]
    investigation={field.name:{} for field in fields(InvestigationResults) if field.name!='investigation_cache'}
    investigation.update(findings=result['findings'],decisions=result.get('decisions',[]),
        optimizations=result.get('optimizations',[]),cache_metrics=[])
    receipt=dict(budgets={},max_threads_per_metric=1,facts=facts,evidence=evidence,investigation=investigation)
    path=out/'receipt.json';path.write_text(json.dumps(receipt),encoding='utf8')
    manifest=dict(sources=result['sources'],metrics=result['metrics'])
    representatives=result.get('representative_plan') or {}
    del result,receipt,investigation,facts,evidence
    def receipts():
        for _ in range(args.shards):
            with path.open(encoding='utf8') as stream:yield json.load(stream)
    measurements=[];previous=None
    for external in (False,True):
        with PopulationEvidence(out) as storage:
            tracemalloc.start();start=perf_counter()
            _,facts,_,investigation=combine(receipts(),manifest,[],
                finding_projector=storage.add if external else None)
            findings=investigation.findings
            population=_validate_population_findings(findings,representatives,{},True)
            groups=_group_validated_findings(findings,population.validated_signatures,{},investigation.optimizations)
            lenses=build_resource_lenses(findings,True);behavior=retrieve(findings)
            cost=dict(external=external,seconds=perf_counter()-start,
                peak_bytes=tracemalloc.get_traced_memory()[1]);tracemalloc.stop()
            expanded=storage.iter_expanded() if external else findings
            fingerprint=(digest_rows(expanded),population,groups,lenses,behavior)
            if previous is not None:assert fingerprint==previous,'population decisions or facts changed'
            else:previous=fingerprint
            measurements.append(cost)
            del facts,investigation,findings,population,groups,lenses,behavior
    measured=dict(source=args.source,shards=args.shards,equal=True,measurements=measurements,
        scope='repeated real-derived receipts; compatibility expansion excluded from timed validation')
    (out/'measurement.json').write_text(json.dumps(measured,indent=2),encoding='utf8')
    print(json.dumps(measured,indent=2),flush=True)


if __name__=='__main__':main()
