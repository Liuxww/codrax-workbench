"""Compare checkpoint pooling and incremental reduction using real findings.

The shard-count stress component repeats derived records, not Trace parsing
or real business executions. It is explicitly not a full task throughput test.
"""
import argparse
import ast
from dataclasses import fields
import json
from pathlib import Path
import subprocess
import sys
from time import perf_counter
import tracemalloc

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'src'))
from perfsage.vnext import case_checkpoint as cp
from perfsage.vnext.checkpoint_evidence import encode,decode
from perfsage.vnext.run_pipeline import PreparedFacts,DeepEvidence,InvestigationResults
from perfsage.vnext.artifact_io import write_json


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--analysis',type=Path,required=True)
    parser.add_argument('--output',type=Path,required=True)
    parser.add_argument('--shards',type=int,default=4)
    args=parser.parse_args()
    if args.output.exists():parser.error('preserve previous measurement')
    if args.shards<1:parser.error('positive shard count required')
    result=json.loads(args.analysis.read_text(encoding='utf8'))
    facts={field.name:{} for field in fields(PreparedFacts)
        if field.name not in ('raw_by_source','source_by_id','fact_query_cache')}
    facts.update(contract={},sources=result['sources'],metrics=result['metrics'],observations=[],
        external_frame_resolution=[],fence_quality=[],stage_metrics=[],fragment_plan={'inventory':{}},
        has_baseline=True,fact_query_metrics=[])
    evidence={field.name:{} for field in fields(DeepEvidence)};evidence['deep_ids']=[]
    investigation={field.name:{} for field in fields(InvestigationResults)
        if field.name!='investigation_cache'}
    investigation.update(findings=result['findings'],decisions=result.get('decisions',[]),
        optimizations=result.get('optimizations',[]),cache_metrics=[])
    receipt=dict(budgets={},max_threads_per_metric=1,facts=facts,evidence=evidence,investigation=investigation)
    checkpoint=dict(receipt=receipt,fingerprint='benchmark',batch_id='benchmark')
    out=args.output.parent;started=perf_counter();write_json(out/'plain.json',checkpoint)
    plain_write=perf_counter()-started
    started=perf_counter();packed=encode(checkpoint);write_json(out/'pooled.json',packed)
    pool_write=perf_counter()-started
    plain_blob=(out/'plain.json').read_text(encoding='utf8')
    pool_blob=(out/'pooled.json').read_text(encoding='utf8')
    started=perf_counter();old=json.loads(plain_blob)['receipt'];plain_read=perf_counter()-started
    started=perf_counter();new=decode(json.loads(pool_blob));pool_read=perf_counter()-started
    assert old==new
    source=subprocess.check_output(['git','show','HEAD:src/perfsage/vnext/case_checkpoint.py'],cwd=str(ROOT)).decode('utf8')
    node=next(row for row in ast.parse(source).body if isinstance(row,ast.FunctionDef) and row.name=='combine')
    namespace=dict(cp.__dict__);exec(compile(ast.Module(body=[node],type_ignores=[]),'<materialized-reduction>','exec'),namespace)
    manifest=dict(sources=result['sources'],metrics=result['metrics'])
    measurements=[];values=[]
    for implementation,streaming in ((namespace['combine'],False),(cp.combine,True)):
        tracemalloc.start();started=perf_counter()
        receipts=(json.loads(plain_blob)['receipt'] for _ in range(args.shards))
        value=implementation(receipts if streaming else list(receipts),manifest,[])
        elapsed=perf_counter()-started;_,peak=tracemalloc.get_traced_memory();tracemalloc.stop()
        measurements.append(dict(streaming=streaming,elapsed_s=elapsed,peak_allocated_bytes=peak));values.append(value)
    assert values[0]==values[1],'reduction changed derived population'
    write_json(args.output,dict(pooling=dict(plain_bytes=len(plain_blob.encode('utf8')),
        pooled_bytes=len(pool_blob.encode('utf8')),plain_write_s=plain_write,pooled_write_s=pool_write,
        plain_read_s=plain_read,pooled_read_s=pool_read,equal=True),reduction=measurements,
        shards=args.shards,real_findings=len(result['findings']),equal=True,
        scope='real derived evidence; repeated shards are synthetic; tracemalloc is not process RSS'))
    print(args.output,flush=True)


if __name__=='__main__':main()
