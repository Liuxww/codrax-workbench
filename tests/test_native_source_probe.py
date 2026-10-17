"""Read-only probe acceptance through the production complete-unit ABI."""
import json
from pathlib import Path

import pytest

from perfsage import native_unit
from perfsage.vnext import engine


TRACE=(
    'app-10 ( 10) [000] .... 1.000000: sched_switch: prev_comm=other prev_pid=20 prev_prio=120 prev_state=R ==> next_comm=app next_pid=10 next_prio=120\n'
    'app-10 ( 10) [000] .... 1.001000: tracing_mark_write: B|10|Choreographer#doFrame 1\n'
    'app-10 ( 10) [000] .... 1.020000: tracing_mark_write: E|10\n'
    'app-10 ( 10) [000] .... 1.030000: sched_switch: prev_comm=app prev_pid=10 prev_prio=120 prev_state=S ==> next_comm=other next_pid=20 next_prio=120\n')




def _metrics(tmp_path,name):
    path=tmp_path/'metrics.json'
    path.write_text(json.dumps({'records':[dict(record_id='probe-metric',metric_kind='jank',
        metric_definition_id='external',definition_revision='r1',side='target',count=1,
        locations=[dict(trace_id=name,unit='us',start=1001000,end=1020000)])]}),encoding='utf-8')
    return path














