"""Agent 1 parser/fact contracts through the actual single native execution."""
import ctypes

import pytest

from perfsage.native_analysis import execute
from perfsage.native_facts import NativeFacts
from test_native_fact_contract_followup import _trace


WINDOW=dict(source=0,tid=1,start_ns=1_000_000_000,end_ns=1_100_000_000)


def trace(path):
    return _trace(path,[
        (0,'sched_switch',1,dict(prev_pid=0,next_pid=1,prev_state='R')),
        (1_000_000,'print',1,dict(buf=b'B|1|worker-\xff')),
        (99_000_000,'print',1,dict(buf=b'E')),
        (100_000_000,'sched_switch',1,dict(prev_pid=1,next_pid=0,prev_state='S')),
    ])


def test_parser_contract_is_used_without_python_fact_delivery(tmp_path,monkeypatch):
    path=trace(tmp_path/'native.sys')
    import perfsage.sys_trace as decoder
    import perfsage.native_trace as legacy
    def forbidden(*args,**kwargs):pytest.fail('parser integration returned intermediate facts to Python')
    monkeypatch.setattr(decoder,'_metadata',forbidden)
    monkeypatch.setattr(legacy,'TextTraceSession',forbidden)
    for method in ('build','project','save','thread','state_source'):
        monkeypatch.setattr(NativeFacts,method,forbidden)
    result=execute([dict(path=path,identity='source',dataset_identity='target-A',execution_identity='run-2')],[WINDOW])
    row=result['results'][0]
    assert row['primary_conclusion']['function']=='worker-\ufffd'
    assert row['primary_conclusion']['status']=='supported'
    assert row['states_ns']['running']==100_000_000
    assert row['unknown_ns']==0
    assert result['source_metrics'][0]['event_count']==4
    assert row['dataset_identity']=='target-A' and row['execution_identity']=='run-2'


@pytest.mark.parametrize('invalid',['format_utf8','timestamp','event_budget'])
def test_parser_rejection_cannot_publish_a_conclusion(tmp_path,invalid):
    if invalid=='format_utf8':
        path=_trace(tmp_path/'invalid.sys',[(0,'print',1,dict(buf='B|1|x'))],format_suffix=b'\xff')
        pattern='UTF-8'
    elif invalid=='timestamp':
        path=_trace(tmp_path/'invalid.sys',[(0,'print',1,dict(buf='B|1|x'))],base=1<<63)
        pattern='signed 64-bit'
    else:
        path=trace(tmp_path/'invalid.sys');pattern='event budget'
    source=dict(path=path,identity='source')
    if invalid=='event_budget':source['max_events']=1
    with pytest.raises(ValueError,match=pattern):execute([source],[WINDOW])


def test_persisted_facts_and_registered_context_keep_the_same_scope(tmp_path):
    path=trace(tmp_path/'durable.sys');artifact=tmp_path/'facts.psfacts'
    with NativeFacts.build(path) as parsed:
        context=parsed.thread(1)
        expected=parsed.project()
        parsed.save(artifact)
    with NativeFacts.open(artifact) as loaded:
        assert loaded.project()==expected
        measured=loaded.thread(1).query([(WINDOW['start_ns'],WINDOW['end_ns'])])
        assert measured.totals.tolist()==context.query([(WINDOW['start_ns'],WINDOW['end_ns'])]).totals.tolist()
    actual=execute([dict(path=path,identity='durable')],[WINDOW])['results'][0]
    assert actual['states_ns']['running']==int(measured.totals[0,0])
    assert actual['unknown_ns']==int(measured.totals[0,5])


def test_closed_fact_handle_is_rejected_before_entering_native_code(tmp_path):
    parsed=NativeFacts.build(trace(tmp_path/'closed.sys'))
    parsed.close();parsed.close()
    operations=[lambda:parsed.project(),lambda:parsed.save(tmp_path/'closed.psfacts'),
        lambda:parsed.thread(1),lambda:parsed.state_source(lambda tid:None),lambda:parsed.__enter__()]
    for operation in operations:
        with pytest.raises(ValueError,match='closed'):operation()


def test_cancelled_parse_does_not_poison_the_following_source(tmp_path):
    path=trace(tmp_path/'cancel.sys')
    with pytest.raises(ValueError,match='cancelled'):
        execute([dict(path=path,identity='source')],[WINDOW],cancelled=ctypes.c_uint32(1))
    result=execute([dict(path=path,identity='source')],[WINDOW])
    assert result['results'][0]['primary_conclusion']['status']=='supported'
