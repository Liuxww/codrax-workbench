"""Compare unchanged cross-frame decisions with and without fact reuse.

Input is an existing saved analysis, not a new Trace parse. Repetition increases
cohort size synthetically; it is not production throughput measurement.
"""
import argparse
import json
from pathlib import Path
from time import perf_counter
from perfsage.vnext.result_store import read_result
from perfsage.vnext import cross_frame_anomaly as anomaly


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('source');parser.add_argument('output')
    parser.add_argument('--repeat',type=int,default=1)
    args=parser.parse_args()
    result=read_result(args.source);rows=result['findings']*args.repeat
    factory=anomaly._AnomalyFacts;measurements=[];expected={}
    try:
        for cached in (False,True):
            anomaly._AnomalyFacts=factory if cached else lambda:None
            for paired in (False,True):
                start=perf_counter();patterns=anomaly.discover(rows,paired)
                seconds=perf_counter()-start
                if not cached:expected[paired]=patterns
                else:assert patterns==expected[paired],'cross-frame output changed'
                measurements.append(dict(cached=cached,paired=paired,seconds=seconds,
                                         patterns=len(patterns)))
    finally:anomaly._AnomalyFacts=factory
    output=Path(args.output);output.parent.mkdir(parents=True,exist_ok=True)
    measured=dict(source=args.source,repeat=args.repeat,findings=len(rows),equal=True,
                  measurements=measurements)
    output.write_text(json.dumps(measured,indent=2),encoding='utf8')
    print(json.dumps(measured,indent=2))


if __name__=='__main__':main()
