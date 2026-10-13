"""Compare complete matching decisions on saved real frames without changing history."""
import argparse
import json
from pathlib import Path
from statistics import median
import sys
from time import perf_counter
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'src'))
from perfsage import sequence_kernel
from perfsage.interaction_alignment import InteractionFrameMatcher


class FrozenHistory:
    def snapshot(self,rows):return {}
    def observe(self,rows):pass


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('facts',type=Path);parser.add_argument('output',type=Path)
    parser.add_argument('--repeat',type=int,default=3)
    args=parser.parse_args()
    if args.output.exists():parser.error('preserve previous measurements')
    target=json.loads((args.facts/'target-facts.json').read_text(encoding='utf8'))
    baseline=json.loads((args.facts/'baseline-facts.json').read_text(encoding='utf8'))
    selected={'%s::%s'%(r['trace_path_id'],r['function_name']) for r in target['frames'] if r['function_cost']>=33.3}
    originals=sequence_kernel.weighted_lcs,sequence_kernel.ordered_pairs
    measurements=[];outputs=[]
    try:
        for native in (False,True):
            sequence_kernel.weighted_lcs=originals[0] if native else lambda *args:None
            sequence_kernel.ordered_pairs=originals[1] if native else lambda *args:None
            samples=[]
            for _ in range(args.repeat):
                start=perf_counter()
                result=InteractionFrameMatcher(marker_statistics=FrozenHistory()).match_target_frames(
                    target['frames'],baseline['frames'],selected,target['events'],baseline['events'])
                samples.append(perf_counter()-start)
            outputs.append(result);measurements.append(dict(native=native,seconds=median(samples)))
        assert outputs[0]==outputs[1],'matching output changed'
    finally:sequence_kernel.weighted_lcs,sequence_kernel.ordered_pairs=originals
    result=dict(target_frames=len(target['frames']),baseline_frames=len(baseline['frames']),
        selected=len(selected),equal=True,history='same empty frozen history, not modified',measurements=measurements)
    args.output.parent.mkdir(parents=True,exist_ok=True)
    args.output.write_text(json.dumps(result,indent=2),encoding='utf8');print(json.dumps(result,indent=2))


if __name__=='__main__':main()
