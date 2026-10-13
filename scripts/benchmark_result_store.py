"""Measure derived-result storage only; never modifies source Trace/results."""
import argparse
import json
from pathlib import Path
import time
import tracemalloc
from perfsage.vnext.result_store import read_result,write_result,ResultReader


def measure(action):
    tracemalloc.start();start=time.perf_counter();value=action()
    elapsed=time.perf_counter()-start;peak=tracemalloc.get_traced_memory()[1]
    tracemalloc.stop()
    return value,dict(seconds=elapsed,peak_bytes=peak)


def main():
    parser=argparse.ArgumentParser();parser.add_argument('source');parser.add_argument('output')
    args=parser.parse_args();source=Path(args.source);output=Path(args.output)
    output.mkdir(parents=True,exist_ok=False)
    value=read_result(source);plain=output/'plain.json';indexed=output/'indexed.json'
    def plain_write():
        with plain.open('w',encoding='utf8') as stream:json.dump(value,stream,ensure_ascii=False,separators=(',',':'))
    _,pw=measure(plain_write);_,iw=measure(lambda:write_result(indexed,value))
    old,pr=measure(lambda:read_result(plain));new,ir=measure(lambda:read_result(indexed))
    assert old==new
    keys=('coverage','stage_metrics','analysis_fingerprint','sources','constraint_revision')
    old,ps=measure(lambda:read_result(plain,keys));new,ins=measure(lambda:read_result(indexed,keys));assert old==new
    ids=[value['findings'][0]['observation_id']] if value.get('findings') else []
    old,pf=measure(lambda:list(ResultReader(plain).iter_findings(ids)))
    new,inf=measure(lambda:list(ResultReader(indexed).iter_findings(ids)));assert old==new
    result=dict(source=str(source),findings=len(value.get('findings',[])),equal=True,
        plain=dict(bytes=plain.stat().st_size,write=pw,read=pr,summary=ps,selected=pf),
        indexed=dict(bytes=indexed.stat().st_size,write=iw,read=ir,summary=ins,selected=inf))
    (output/'measurement.json').write_text(json.dumps(result,indent=2),encoding='utf8')
    print(json.dumps(result,indent=2))


if __name__=='__main__':main()
