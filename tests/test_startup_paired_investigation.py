from pathlib import Path
from concurrent.futures import CancelledError
import pytest
from perfsage.startup_checkpoint import startup_identity
from perfsage.startup_report import _paired_startup_html


def setup(platform='aosp'):
    rows=[];facts={}
    for side,duration in [('target',100000),('baseline',20000)]:
        row=dict(side=side,trace_id=side,startup_id='launch',trace_path=side,
            platform=platform,application_name='com.example.app',thread_id=7,
            start_us=0,response_us=10000,first_frame_us=duration,complete_us=duration,
            milestone_evidence=dict(first_frame='observed',complete='observed'))
        rows.append(row)
        facts[str(Path(side).resolve())]=dict(start_us=0,end_us=duration,slices=[],thread_names={7:'com.example.app'},
            _trace_snapshot=dict(duration=duration),_startup_wait_config=dict(backend='python'))
    return rows,facts


def query(raw,queries,backend):
    duration=raw['duration']*1000
    assert queries[0]['include_trace_window'] is False
    return [dict(states_ns=dict(running=duration),unknown_ns=0,
        functions=[dict(id=1,parent_id=None,name='inflate',start_ns=0,end_ns=duration,
            states_ns=dict(running=duration),complete=True,scheduler_coverage_complete=True)],
        resource_context=dict(target_running_intervals=[dict(start_ns=0,end_ns=duration)]))]


















