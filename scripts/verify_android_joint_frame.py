"""Read-only real ftrace verification of the shared Android frame scope."""
import argparse
import json
import sys
from pathlib import Path
from time import perf_counter

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'src'))
from perfsage.trace_pipeline_vnext import snapshot, file_digest, query_snapshot
from perfsage.aosp_frame_identity import frame_id
from perfsage.interval_ops import StateDurationOperator
from perfsage.analysis.pipeline import analyze_observation
from perfsage.analysis.results import _hypothesis_title
from perfsage.vnext import window_analysis
from perfsage.vnext.engine import _configuration


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('traces',nargs='+',type=Path)
    parser.add_argument('--output',type=Path,required=True)
    args=parser.parse_args();results=[]
    for path in args.traces:
        started=perf_counter();raw=snapshot(path,file_digest(path))
        raw['_analysis_platform']='zhuoyitong'
        main_frames=[(int(tid),row) for tid,rows in raw['functions'].items() for row in rows
                     if frame_id(row.get('name')) is not None and row.get('marker_complete',True)]
        main_frames.sort(key=lambda item:-(item[1]['end_ns']-item[1]['start_ns']))
        validated=[]
        for tid,frame in main_frames[:12]:
            start=max(raw.get('first_ns',0),frame['start_ns']-20_000_000)
            end=frame['end_ns']
            query=dict(thread_id=tid,start_time_us=start//1000,end_time_us=(end+999)//1000,
                _attributed_interval_ns=(start,end),analysis_depth='deep',include_frame_trace=True,
                frame_vsync_id=frame_id(frame['name']))
            fact=query_snapshot(raw,[query],'numpy')[0]
            scope=fact.get('android_frame_scope')
            if scope is None:continue
            expected={state:0 for state in ('running','runnable','sleep','d','io')};unknown=0
            for participant in scope['thread_states']:
                for state,value in participant['states_ns'].items():expected[state]+=value
                unknown+=participant['unknown_ns']
            assert expected==fact['states_ns'] and unknown==fact['unknown_ns']
            assert sum(expected.values())+unknown==scope['total_thread_duration_ns']
            assert {row['thread_id'] for row in fact['functions']}<={tid,scope['render_thread_id']}
            # Independently measure the complete main interval. Only observed
            # internal renderer waits are removed, and only from Sleep.
            measured=StateDurationOperator(raw['states'][str(tid)],tuple(expected)).query([(start,end)],'numpy')[0]
            retained_main={state:sum(row['states_ns'][state] for row in scope['thread_states']
                                    if row['thread_id']==tid) for state in expected}
            for index,state in enumerate(expected):
                assert retained_main[state]==int(measured[index])-(scope['excluded_main_render_wait_ns'] if state=='sleep' else 0)
            observation=dict(observation_id='verify',thread_id=tid,start_ns=start,end_ns=end,result=fact)
            hypotheses=analyze_observation(observation,observation)[0]
            cached=json.loads(json.dumps(fact))
            cached_observation=dict(observation,result=cached)
            assert analyze_observation(cached_observation,cached_observation)[0]==hypotheses
            validated.append(dict(frame=frame['name'],main_thread_id=tid,render_thread_id=scope['render_thread_id'],
                duration_ms=(end-start)/1e6,excluded_wait_ms=scope['excluded_main_render_wait_ns']/1e6,
                states_ms={state:value/1e6 for state,value in expected.items()},
                conclusions=[_hypothesis_title(row) for row in hypotheses],
                pre_frame_calls=sum(row['start_ns']<frame['start_ns'] and row.get('thread_id')==tid
                                    for row in fact['functions'])))
        assert validated, 'No exact-ID main/render pair verified: '+str(path)
        # Exercise the actual Fence window entry, not only the query facade.
        chosen=validated[0]
        tid,frame=next((tid,row) for tid,row in main_frames if tid==chosen['main_thread_id'] and row['name']==chosen['frame'])
        config=_configuration(None);config['_workspace']=str(args.output.parent/'window-workspace')
        windows=window_analysis._analyze_one_trace(path,[dict(row=2,local_trace=str(path),
            application_name=raw['thread_names'].get(str(tid),''),
            start_ms=frame['start_ns']/1e6,end_ms=frame['end_ns']/1e6)],
            'fence-gap',config,'numpy',frame_platform='aosp')
        candidates=[item for row in windows for item in row.get('details') or []]
        joint_candidates=[item for item in candidates if (item.get('result') or {}).get('android_frame_scope')]
        assert joint_candidates, 'Fence entry did not compose frame participants: '+str(path)+' '+repr([
            dict(status=row.get('status'),conclusion=row.get('conclusion'),frame_count=row.get('frame_count'),
                 decision=row.get('frame_decision'),details=[dict(frame=x.get('frame'),keys=list(x.get('result') or {}))
                     for x in row.get('details') or []]) for row in windows])
        assert not any(item.get('frame',{}).get('role')=='render_thread' for item in candidates)
        results.append(dict(trace=path.name,elapsed_seconds=round(perf_counter()-started,3),
                            checked=len(validated),frames=validated,
                            window_results=len(windows),window_candidates=len(candidates),
                            joint_window_candidates=len(joint_candidates)))
    args.output.parent.mkdir(parents=True,exist_ok=True)
    args.output.write_text(json.dumps(results,ensure_ascii=False,indent=2),encoding='utf8')
    print(json.dumps(results,ensure_ascii=False))


if __name__=='__main__':main()
