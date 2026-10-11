"""Real SYS adapter checks, not a fabricated cross-version accuracy test."""
import argparse
from collections import defaultdict
from hashlib import sha256
import json
from pathlib import Path
import sys

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'src'))
from perfsage.trace_streamer import prepare,TraceStreamerIndex
from perfsage.frame_animation_context import scene_identity
from perfsage.vnext.legacy_frame_matching import _frame_rows


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('--trace',action='append',required=True)
    parser.add_argument('--tool',required=True)
    parser.add_argument('--output',type=Path,required=True)
    args=parser.parse_args();args.output.mkdir(parents=True,exist_ok=True)
    summaries=[]
    for number,filename in enumerate(args.trace):
        source=Path(filename).resolve();digest=sha256()
        with source.open('rb') as stream:
            for chunk in iter(lambda:stream.read(4*1024*1024),b''):digest.update(chunk)
        print('解析并验证鸿蒙帧入口：'+source.name,flush=True)
        db=prepare(source,digest.hexdigest(),args.output/('temporary-'+str(number)),dict(executable=args.tool,timeout_seconds=300))
        with TraceStreamerIndex(db) as index:
            names=index.thread_names();pids=index.thread_process_ids();functions=defaultdict(list)
            candidates={int(tid) for tid,name in names.items() if 'photos' in name or 'amap' in name}
            for row in index.iter_functions():
                if row['owner_tid'] not in candidates and not (row['async_marker'] and scene_identity(row['function_name'])):continue
                functions[str(row['owner_tid'])].append(dict(id=row['id'],parent_id=row['parent_id'],name=row['function_name'],
                    start_ns=row['start_ns'],end_ns=row['end_ns'],async_marker=row['async_marker']))
            raw=dict(functions=dict(functions),thread_names=names,thread_process_ids=pids)
            applications=[]
            for tid in sorted(candidates):
                scope=dict(app_name=names[str(tid)],test_scene_name='adapter_check',test_scene_trial_id='1',operation_ordinal='1')
                frames=_frame_rows(raw,dict(source_id=source.name),{tid},scope)
                if not frames:continue
                assert all(f['_frame_platform']=='harmony' for f in frames)
                assert all('render_frame' not in f for f in frames)
                applications.append(dict(thread_id=tid,trace_thread_name=names[str(tid)],frame_count=len(frames),
                    frames_with_vsync=sum(f['_vnext_vsync_id'] is not None for f in frames),
                    frames_with_animation_context=sum(bool(f.get('_animation_context')) for f in frames),
                    samples=[dict(name=f['function_name'],relative_ms=(f['_vnext_start_ns']-index.bounds[0])/1e6,
                        duration_ms=f['function_cost'],vsync_id=f['_vnext_vsync_id']) for f in frames[:3]]))
            summaries.append(dict(trace=source.name,applications=applications,
                validation='real_frame_adapter_only_not_cross_version_accuracy'))
            print(json.dumps(summaries[-1],ensure_ascii=False),flush=True)
    (args.output/'harmony-frame-adapter-review.json').write_text(json.dumps(summaries,ensure_ascii=False,indent=2),encoding='utf-8')


if __name__=='__main__':main()
