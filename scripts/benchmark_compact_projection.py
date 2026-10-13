"""Compare identical native facts with/without local decoding reuse."""
import argparse
import gc
import hashlib
import inspect
import json
from pathlib import Path
import sys
from time import perf_counter
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'src'))
from perfsage import native_trace,trace_pipeline_vnext as pipeline


def reference_string(index,offset,length):
    if offset+length>index.string_size:raise native_trace.TraceExtractionError('compact-index string is out of bounds')
    start=index.string_offset+offset
    return index._map[start:start+length].decode('utf8','replace')


def digest(value):
    checksum=hashlib.sha256()
    for piece in json.JSONEncoder(sort_keys=True,separators=(',',':')).iterencode(value):
        checksum.update(piece.encode('utf8'))
    return checksum.hexdigest()


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('trace',type=Path);parser.add_argument('output',type=Path)
    args=parser.parse_args()
    if args.output.exists():parser.error('choose a fresh owned workspace')
    args.output.mkdir(parents=True)
    index_path=args.output/'facts.psidx'
    print('stage=build_index',flush=True)
    with native_trace.build_compact_trace_index(args.trace,index_path):pass
    source=inspect.getsource(pipeline.compact_snapshot)
    source=source.replace('fields=decoded_fields.get(body)','fields=None').replace('if len(body)<=128:','if False:')
    namespace=dict(pipeline.__dict__);exec(compile(source,'<reference-decoding>','exec'),namespace)
    reference=namespace['compact_snapshot'];original=native_trace.CompactTraceIndex._string
    measurements=[]
    try:
        for native,function in ((False,reference),(True,pipeline.compact_snapshot)):
            native_trace.CompactTraceIndex._string=original if native else reference_string
            with native_trace.CompactTraceIndex(index_path,args.trace) as index:
                stamp=perf_counter();facts=function(index);elapsed=perf_counter()-stamp
            checksum=digest(facts)
            measurements.append(dict(cached=native,seconds=elapsed,digest=checksum,
                state_rows=sum(len(rows) for rows in facts['states'].values()),
                functions=sum(len(rows) for rows in facts['functions'].values()),events=facts['event_count']))
            print(json.dumps(measurements[-1]),flush=True)
            del facts;gc.collect()
    finally:native_trace.CompactTraceIndex._string=original
    assert measurements[0]['digest']==measurements[1]['digest']
    result=dict(equal=True,measurements=measurements,caveat='one local run; excludes native parsing and hashing')
    (args.output/'measurement.json').write_text(json.dumps(result,indent=2),encoding='utf8')


if __name__=='__main__':main()
