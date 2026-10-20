"""PREPARED_NOT_RUN. One fresh process per 1/N unique/replayed input sample."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import sys
import time
import psutil
from perfsage import native_unit

def main():
    ap=argparse.ArgumentParser()
    ap.add_argument('--n',type=int,required=True)
    ap.add_argument('--mode',choices=['unique','duplicate'],required=True)
    ap.add_argument('--expect-source-sha',required=True)
    a=ap.parse_args()
    if a.n<1:ap.error('n must be positive')
    lib=Path(os.environ['PERFSAGE_NATIVE_LIBRARY']).resolve()
    binding=json.loads(lib.with_suffix(lib.suffix+'.build.json').read_text('utf8'))
    assert hashlib.sha256(lib.read_bytes()).hexdigest()==binding['artifact_sha256']
    assert native_unit.implementation_identity()==dict(abi=1,artifact_sha256=binding['artifact_sha256'])
    for p,h in binding['sources'].items():assert hashlib.sha256(Path(p).read_bytes()).hexdigest()==h
    assert next(h for p,h in binding['sources'].items() if Path(p).name=='unit_population.cpp')==a.expect_source_sha
    refs=[]
    for i in range(a.n):
        refs.append(dict(schema='native-analysis-unit-receipt/1',unit_identity='unit-%d'%(i if a.mode=='unique' else 0),
            analysis_fingerprint='a01-v05-cost',kind='startup',source_identities=[],payload=dict(
                schema='native-analysis-unit-population-receipt/1',analysis_status='partial',complete=False,
                startup_calculations=dict(startups=[],startup_evidence_summary=dict(schema='startup-evidence-summary/1')))))
    req=dict(schema='native-analysis-unit-reduce/1',receipts=refs,
        frozen_input=dict(kind='startup',analysis_fingerprint='a01-v05-cost'))
    process=psutil.Process();rss_before=process.memory_info().rss
    started=time.perf_counter();result=native_unit.reduce(req);elapsed=time.perf_counter()-started
    expected=a.n if a.mode=='unique' else 1
    assert result['unit_count']==expected and len(result['receipt_index'])==expected
    assert result['analysis_depth_summary']['counts'] is None
    if sys.platform=='win32':peak=process.memory_info().peak_wset
    else:
        import resource
        peak=resource.getrusage(resource.RUSAGE_SELF).ru_maxrss*(1 if sys.platform=='darwin' else 1024)
    print(json.dumps(dict(schema='a01-r13-v05-local-cost/1',n=a.n,unique_units=expected,mode=a.mode,
        wall_seconds=elapsed,rss_before=rss_before,process_peak_bytes=peak,
        input_json_bytes=len(json.dumps(req,ensure_ascii=False,separators=(',',':')).encode()),
        output_json_bytes=len(json.dumps(result,ensure_ascii=False,separators=(',',':')).encode()),
        library_sha256=binding['artifact_sha256'],population_sha256=a.expect_source_sha,
        note='Local actual C ABI including binding serialization; process peak includes setup; not end-to-end Trace throughput.')))

if __name__=='__main__':main()
