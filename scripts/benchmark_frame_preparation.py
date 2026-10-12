"""Compare indexed frame preparation with HEAD, using existing compact facts.

Read-only inputs; does not parse a Trace, publish a report or alter baselines.
"""
import argparse
import ast
from collections import defaultdict
import json
from pathlib import Path
import subprocess
import sys
from time import perf_counter

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'src'))
from perfsage.native_trace import CompactTraceIndex
from perfsage.vnext import legacy_frame_matching as matching
from perfsage import frame_behavior_context as behavior,frame_render_context as rendering
from perfsage.frame_function_index import FrameFunctionIndex


def original(module,relative,name,**overrides):
    source=subprocess.check_output(['git','show','HEAD:'+relative],cwd=str(ROOT)).decode('utf-8')
    node=next(n for n in ast.parse(source).body if isinstance(n,ast.FunctionDef) and n.name==name)
    namespace=dict(module.__dict__,**overrides)
    exec(compile(ast.Module(body=[node],type_ignores=[]),'<HEAD-'+name+'>','exec'),namespace)
    return namespace[name]


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--index',type=Path,required=True)
    parser.add_argument('--facts',type=Path,required=True)
    parser.add_argument('--repeat',type=int,default=3)
    args=parser.parse_args()
    if args.repeat<1:parser.error('repeat must be positive')
    meta=json.loads(args.facts.read_text(encoding='utf-8'))['meta']
    selected={meta['main_tid']}|set(meta['render_tids']);functions=defaultdict(list)
    with CompactTraceIndex(args.index) as index:
        names=index.thread_names();pids=index.thread_process_ids()
        for row in index.iter_functions():
            if row['owner_tid'] in selected:
                functions[str(row['owner_tid'])].append(dict(id=row['id'],parent_id=row.get('parent_id'),
                    name=row['function_name'],start_ns=row['start_ns'],end_ns=row['end_ns']))
    raw=dict(functions=dict(functions),thread_names=names,thread_process_ids=pids)
    scope=dict(app_name='com.tencent.qqmusic',test_scene_name='review',test_scene_trial_id='1',operation_ordinal='1')
    source=dict(source_id='benchmark',path=meta['path'])
    old_enrich=original(behavior,'src/perfsage/frame_behavior_context.py','enrich_frames')
    old_render=original(rendering,'src/perfsage/frame_render_context.py','attach_render_context',enrich_frames=old_enrich)
    old_frames=original(matching,'src/perfsage/vnext/legacy_frame_matching.py','_frame_rows')
    current_enrich,current_render=behavior.enrich_frames,rendering.attach_render_context
    try:
        behavior.enrich_frames,rendering.attach_render_context=old_enrich,old_render
        started=perf_counter()
        for _ in range(args.repeat):before=old_frames(raw,source,{meta['main_tid']},scope)
        old_seconds=perf_counter()-started
    finally:
        behavior.enrich_frames,rendering.attach_render_context=current_enrich,current_render
    started=perf_counter();accelerator=FrameFunctionIndex(raw['functions'])
    for _ in range(args.repeat):
        after=matching._frame_rows(raw,source,{meta['main_tid']},scope,function_index=accelerator)
    new_seconds=perf_counter()-started
    assert before==after,'frame facts or matching inputs changed'
    print(json.dumps(dict(frames=len(after),function_rows=sum(map(len,functions.values())),repeat=args.repeat,
        before_seconds=round(old_seconds,4),after_seconds=round(new_seconds,4),
        speedup=round(old_seconds/max(new_seconds,1e-9),3),outputs_equal=True,
        scope='frame preparation only; excludes parsing and root investigation'),ensure_ascii=False))


if __name__=='__main__':main()
