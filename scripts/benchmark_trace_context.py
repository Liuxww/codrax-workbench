"""Registered vs legacy queries on unchanged real facts, including cold setup."""
import argparse
import json
from pathlib import Path
from statistics import median
from time import perf_counter
from unittest.mock import patch

from perfsage.aosp_frame_identity import frame_id
from perfsage.fact_query_index import FactQueryIndex
from perfsage.trace_pipeline_vnext import snapshot, file_digest, query_snapshot
from perfsage.analysis import rules


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('traces', type=Path, nargs='+')
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--repeat', type=int, default=5)
    args = parser.parse_args()
    if args.output.exists():
        parser.error('use a fresh output; reference measurements are preserved')
    measurements = []
    for path in args.traces:
        raw = snapshot(path, file_digest(path))
        raw['_analysis_platform'] = 'zhuoyitong'
        frames = [(int(tid), row) for tid, rows in raw['functions'].items() for row in rows
                  if frame_id(row.get('name')) is not None and row.get('marker_complete', True)]
        frames.sort(key=lambda pair: -(pair[1]['end_ns']-pair[1]['start_ns']))
        queries = [dict(thread_id=tid, start_time_us=max(raw.get('first_ns',0),row['start_ns']-20_000_000)//1000,
            end_time_us=(row['end_ns']+999)//1000, frame_vsync_id=frame_id(row['name']),
            include_frame_trace=True, analysis_depth='deep') for tid,row in frames[:12]]
        times = {False:[], True:[]}; outputs = {}; cold = {}
        for native in (False, True):
            raw['_fact_query_index'] = FactQueryIndex()
            with patch.object(FactQueryIndex,'native_thread',return_value=None) if not native else patch.dict({},{}):
                begin = perf_counter()
                outputs[native] = query_snapshot(raw,queries,'numpy')
                cold[native] = perf_counter()-begin
                for _ in range(args.repeat):
                    begin=perf_counter(); outputs[native] = query_snapshot(raw,queries,'numpy')
                    # Include the complete Running boundary, not just native arithmetic.
                    for query, result in zip(queries, outputs[native]):
                        rules._rank_running_functions(result['functions'],
                            result['resource_context'].get('target_running_intervals'),{},
                            result['states_ns']['running'],{})
                    times[native].append(perf_counter()-begin)
        assert outputs[False] == outputs[True], str(path)
        measurements.append(dict(trace=path.name,queries=len(queries),equal=True,
            legacy_cold_seconds=cold[False],registered_cold_seconds=cold[True],
            legacy_warm_seconds=median(times[False]),registered_warm_seconds=median(times[True])))
    result=dict(measurements=measurements,caveat='real bounded queries and Running ranking; excludes parsing and report; no OS-cache flush')
    args.output.parent.mkdir(parents=True,exist_ok=True)
    args.output.write_text(json.dumps(result,indent=2),encoding='utf-8')
    print(json.dumps(result,indent=2))


if __name__ == '__main__':
    main()
