"""Read-only comparison of scheduler-label scan algorithms on existing facts."""
import argparse
import inspect
import json
from pathlib import Path
import sys
from time import perf_counter

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'src'))
from perfsage import trace_thread_names as module


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('trace')
    parser.add_argument('analysis',type=Path)
    args=parser.parse_args()
    result=json.loads(args.analysis.read_text(encoding='utf8'))
    sources={row['source_id'] for row in result['sources']
             if Path(row['path']).resolve()==Path(args.trace).resolve()}
    tids={int(track['thread_key']) for row in result['findings'] if row['source_id'] in sources
          for track in (row.get('result') or {}).get('frame_trace_window',{}).get('tracks',[])
          if str(track.get('thread_key','')).isdigit()}
    source=inspect.getsource(module.recover_thread_names)
    lines=source.splitlines()
    for index,line in enumerate(lines):
        if line.lstrip().startswith('pattern=re.compile'):
            lines[index]=line[:len(line)-len(line.lstrip())]+"pattern=re.compile(rb'(prev|next)_pid=(\\d+)')"
    namespace=dict(module.__dict__)
    exec('\n'.join(lines),namespace)
    candidate=namespace['recover_thread_names']
    samples=[]
    for functions in ((module.recover_thread_names,candidate),(candidate,module.recover_thread_names)):
        outputs=[];timings=[]
        for function in functions:
            started=perf_counter();outputs.append(function(args.trace,tids,{}))
            timings.append(perf_counter()-started)
        assert outputs[0]==outputs[1], 'thread labels changed'
        samples.append(dict(order='original,candidate' if functions[0] is module.recover_thread_names else 'candidate,original',
                            seconds=timings))
    print(json.dumps(dict(tids=len(tids),equal=True,samples=samples)))


if __name__=='__main__':main()
