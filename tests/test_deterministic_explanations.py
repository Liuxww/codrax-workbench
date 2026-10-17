"""Critical-path investigations and frozen first-cause semantics."""
from copy import deepcopy
from pathlib import Path
import runpy

import pytest

from perfsage.analysis.explanations import investigate, append_explanations, mark_explanations
from perfsage.vnext.legacy_report_adapter import adapt

MS=1_000_000


def fixture(name='JSON.parse',state='running'):
    row,facts=runpy.run_path(str(Path(__file__).with_name('test_startup_wait_analysis.py')))['fixture']()
    raw=facts['_trace_snapshot']
    raw['functions']['10']=[dict(id=0,parent_id=None,name=name,start_ns=0,end_ns=20*MS,source_lines=[1,2])]
    raw['states']['10']=[[0,20*MS,state,1,2,0]];raw['wakes']={}
    raw['priorities']={'10':[[0,120]],'20':[[0,130]]}
    return row,facts,raw




def linked(family,identity='task-a',**fields):
    kinds={'task':'await_result','ipc':'await_result','presentation':'frame_submission',
        'input':'input_frame','runtime':'gc_pause','resource_limit':'resource_limit'}
    return dict(family=family,id=identity,evidence_refs=['trace:1','trace:2'],
        relationship=dict(kind=kinds[family],waiting_thread_id=10,identity=identity,
            intervals=[dict(start_ns=0,end_ns=20*MS)]),**fields)


def roots(f):
    return {c['root_cause_id']:c for c in investigate(f)['causes']}








def task():
    return linked('task',submitted_ns=0,ready_ns=3*MS,start_ns=8*MS,end_ns=20*MS,worker_tid=20)












def ipc():
    return linked('ipc',identity='request-a',sent_ns=0,received_ns=2*MS,start_ns=5*MS,
        end_ns=15*MS,reply_received_ns=20*MS,reply_to='request-a',worker_tid=20)
















def test_append_is_idempotent_and_preserves_original_object():
    first=dict(root_cause='供给不足',root_cause_id='cpu_supply',rank=1,evidence='original')
    new=dict(root_cause='JSON解析耗时',root_cause_id='json_parse',rank=99,evidence='more')
    result=append_explanations([first],[new,new])
    assert result[0] is first and result[0]==first and result[1]['rank']==2
    assert append_explanations(result,[new])==result


def test_unknown_placeholder_retained_without_valid_supplement():
    first=dict(root_cause='原因未明确',root_cause_id='unknown',rank=1)
    assert append_explanations([first],[])==[first]
    candidate=dict(root_cause='候选机制',root_cause_id='candidate',status='insufficient')
    assert append_explanations([first],[candidate])[0] is first


def test_supplements_replace_only_unknown_placeholder_without_mutation():
    first=dict(root_cause='原因未明确',root_cause_id='unknown',rank=1)
    causes=[dict(root_cause='图片解码',root_cause_id='decode'),
            dict(root_cause='shader编译',root_cause_id='shader')]
    result=append_explanations([first],causes)
    assert [item['root_cause'] for item in result]==['图片解码','shader编译']
    assert [item['rank'] for item in result]==[1,2]
    assert first['rank']==1 and all('rank' not in item for item in causes)
    assert append_explanations(result,causes)==result
















