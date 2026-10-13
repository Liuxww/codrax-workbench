"""Compare the complete startup locator with only its byte sieve replaced."""
import argparse
import json
from pathlib import Path
from statistics import median
import sys
from time import perf_counter

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'src'))
from perfsage import line_filter_kernel
from perfsage.startup_auto import scan_startups


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('output',type=Path)
    parser.add_argument('traces',nargs='+',type=Path)
    parser.add_argument('--repeat',type=int,default=3)
    args=parser.parse_args()
    if args.output.exists():parser.error('preserve measurements; choose a fresh output')
    original=line_filter_kernel.build
    probe=original((b'probe',))
    if probe is None:parser.error('new native line-filter kernel unavailable')
    probe.close();measurements=[]
    try:
        for trace in args.traces:
            results=[];times=[]
            for native in (False,True):
                line_filter_kernel.build=original if native else lambda patterns:None
                samples=[]
                for _ in range(args.repeat):
                    started=perf_counter();result=scan_startups(trace);samples.append(perf_counter()-started)
                results.append(result);times.append(median(samples))
            if results[0]!=results[1]:raise AssertionError('complete startup records differ: '+str(trace))
            measurements.append(dict(trace=trace.name,reference_seconds=times[0],native_seconds=times[1],
                                     launches=len(results[0]),equal=True))
    finally:line_filter_kernel.build=original
    args.output.parent.mkdir(parents=True,exist_ok=True)
    args.output.write_text(json.dumps(dict(measurements=measurements,
        caveat='complete locator only; excludes detailed parsing, root investigation and report; OS caches not cleared'),indent=2),encoding='utf8')
    print(json.dumps(measurements,indent=2),flush=True)


if __name__=='__main__':main()
