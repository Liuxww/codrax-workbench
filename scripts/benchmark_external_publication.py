"""Compare complete publication on existing real-derived results, without parsing."""
import argparse
from copy import deepcopy
from collections import Counter
import json
from pathlib import Path
import statistics
from time import perf_counter
import tracemalloc
from perfsage.vnext.result_store import read_result,write_result,ResultReader
from perfsage.vnext.result_writer import update_fields
from perfsage.vnext.report import render_chunks,render_saved_chunks
from perfsage.vnext.artifact_io import write_text_chunks


def old_full_read(path):
    with path.open(encoding='utf8') as stream:value=json.load(stream)
    metadata=value.pop('_codrax_storage');pool=value.pop('_codrax_pool')
    paths=value['_codrax_index'].get('paths',metadata['paths']);counts=Counter()
    for path in paths:
        rows=value
        for key in path:rows=rows[key]
        counts.update(index for tag,index in rows if tag==1)
    for path in paths:
        target=value
        for key in path[:-1]:target=target[key]
        rows=[]
        for tag,index in target[path[-1]]:
            if tag==0:rows.append(index);continue
            counts[index]-=1;rows.append(deepcopy(pool[index]) if counts[index] else pool[index])
        target[path[-1]]=rows
    value.pop('_codrax_index');value.pop('_codrax_index_start');return value


def measure(action):
    tracemalloc.start();start=perf_counter();value=action()
    result={'seconds':perf_counter()-start,'peak_bytes':tracemalloc.get_traced_memory()[1]}
    tracemalloc.stop();return value,result


def projection(path):
    html=path.read_text(encoding='utf8');marker='const REPORT_DATA = '
    return json.JSONDecoder().raw_decode(html[html.index(marker)+len(marker):])[0]


def main():
    parser=argparse.ArgumentParser();parser.add_argument('source');parser.add_argument('output')
    args=parser.parse_args();out=Path(args.output);out.mkdir(parents=True,exist_ok=False)
    value=read_result(args.source);indexed=out/'indexed.json'
    _,writing=measure(lambda:write_result(indexed,value))
    results={}
    for name,action in [('previous_expansion',lambda:old_full_read(indexed)),('current_expansion',lambda:read_result(indexed))]:
        print(name,flush=True);samples=[]
        for _ in range(3):
            restored,cost=measure(action);assert restored==value;samples.append(cost)
        results[name]={'seconds':statistics.median(row['seconds'] for row in samples),'peak_bytes':max(row['peak_bytes'] for row in samples)}
    print('report_in_memory',flush=True)
    # Include the full saved-result read in the baseline, as the external lane
    # also reads its result. Otherwise retained input memory is unfairly omitted.
    _,old=measure(lambda:write_text_chunks(out/'old.html',lambda:render_chunks(read_result(args.source))))
    print('report_external',flush=True)
    _,new=measure(lambda:write_text_chunks(out/'new.html',lambda:render_saved_chunks(indexed)))
    assert projection(out/'old.html')==projection(out/'new.html')
    graph=value.get('task_graph') or {};updated=deepcopy(graph)
    for node in updated.get('nodes') or []:
        if node.get('kind')=='render':node['status']='succeeded'
    _,updating=measure(lambda:update_fields(indexed,{'task_graph':updated}))
    assert read_result(indexed)==dict(value,task_graph=updated)
    result=dict(source=args.source,findings=len(value.get('findings') or []),equal=True,
        write=writing,metadata_update=updating,read=results,report={'in_memory':old,'external':new})
    (out/'measurement.json').write_text(json.dumps(result,indent=2),encoding='utf8')
    print(json.dumps(result,indent=2),flush=True)


if __name__=='__main__':main()
