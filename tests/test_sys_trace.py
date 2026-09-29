import struct
import logging

from perfsage.native_trace import TextTraceSession
import perfsage.native_trace as native_trace
from perfsage.sys_trace import (FILE_HEADER,SEGMENT_HEADER,PAGE_HEADER,EVENT_HEADER,
                                PAGE_SIZE,probe,event_time_bounds_ns)
from perfsage.vnext.importer import scan
from perfsage.vnext.engine import create_run,analyze_run


FORMAT='''name: sched_switch
ID: 42
format:
 field:unsigned short common_type; offset:0; size:2; signed:0;
 field:unsigned char common_flags; offset:2; size:1; signed:0;
 field:unsigned char common_preempt_count; offset:3; size:1; signed:0;
 field:int common_pid; offset:4; size:4; signed:1;
 field:char prev_comm[16]; offset:8; size:16; signed:1;
 field:pid_t prev_pid; offset:24; size:4; signed:1;
 field:int prev_prio; offset:28; size:4; signed:1;
 field:char prev_state[8]; offset:32; size:8; signed:1;
 field:char next_comm[16]; offset:40; size:16; signed:1;
 field:pid_t next_pid; offset:56; size:4; signed:1;
 field:int next_prio; offset:60; size:4; signed:1;
print fmt: ignored
'''.encode()


def event(prev,nxt,state,emitter):
    data=bytearray(64)
    struct.pack_into('<HBBi',data,0,42,0,0,emitter)
    data[8:12]=b'main';struct.pack_into('<ii',data,24,prev,120)
    data[32:32+len(state)]=state.encode()
    data[40:46]=b'worker';struct.pack_into('<ii',data,56,nxt,110)
    return bytes(data)


def write_sys(path):
    rows=[]
    for delta,data in ((10,event(1,2,'S',1)),(30,event(2,1,'R',2))):
        rows.append(EVENT_HEADER.pack(delta,len(data))+data)
    payload=b''.join(rows);page=bytearray(PAGE_SIZE)
    PAGE_HEADER.pack_into(page,0,1_000_000_000,len(payload),0)
    page[PAGE_HEADER.size:PAGE_HEADER.size+len(payload)]=payload
    segments=[]
    for kind,data in ((1,FORMAT),(2,b'1 main\n2 worker\n'),(3,b'1 1\n2 1\n'),(4,bytes(page))):
        segments.append(SEGMENT_HEADER.pack(kind,len(data))+data)
    path.write_bytes(FILE_HEADER.pack(0x1234,1,1,2)+b''.join(segments))
    return path


def test_sys_is_detected_and_streamed_directly(tmp_path):
    path=write_sys(tmp_path/'capture.sys')
    assert probe(path)['cpu_count']==1
    assert event_time_bounds_ns(path)==(1_000_000_010,1_000_000_030)
    source,=scan([path])
    assert source.format=='openharmony_sys' and source.status=='observed'
    session=TextTraceSession(path,lexer_backend='python')
    assert session.source_format=='openharmony_sys'
    assert session.names[1]=='main' and session.names[2]=='worker'
    assert session.states[2].rows==[(1_000_000_010,1_000_000_030,'running',1,2,0)]


def test_sys_reader_receives_configured_event_and_segment_budgets(tmp_path,monkeypatch):
    path=write_sys(tmp_path/'capture.sys')
    original=native_trace.iter_sys_event_records
    budgets=[]
    def recorded(*args,**kwargs):
        budgets.append(kwargs)
        yield from original(*args,**kwargs)
    monkeypatch.setattr(native_trace,'iter_sys_event_records',recorded)
    TextTraceSession(path,lexer_backend='python',max_events=3,max_bytes=8192)
    assert budgets==[{'max_events':3,'max_segment_bytes':8192}]


def test_sys_skips_one_truncated_cmd_event_and_keeps_later_scheduler_facts(tmp_path,caplog):
    path=tmp_path/'truncated-cmd.sys'
    cmd_format='''name: sched_process_exec
ID: 43
format:
 field:unsigned short common_type; offset:0; size:2; signed:0;
 field:int common_pid; offset:4; size:4; signed:1;
 field:char cmd[16]; offset:8; size:16; signed:1;
print fmt: ignored
'''.encode()
    bad=bytearray(12);struct.pack_into('<Hi',bad,0,43,1)
    rows=[EVENT_HEADER.pack(5,len(bad))+bytes(bad)]
    rows.extend(EVENT_HEADER.pack(delta,len(data))+data for delta,data in (
        (10,event(1,2,'S',1)),(30,event(2,1,'R',2))))
    payload=b''.join(rows);page=bytearray(PAGE_SIZE)
    PAGE_HEADER.pack_into(page,0,1_000_000_000,len(payload),0)
    page[PAGE_HEADER.size:PAGE_HEADER.size+len(payload)]=payload
    segments=[]
    for kind,data in ((1,FORMAT+cmd_format),(2,b'1 main\n2 worker\n'),
                      (3,b'1 1\n2 1\n'),(4,bytes(page))):
        segments.append(SEGMENT_HEADER.pack(kind,len(data))+data)
    path.write_bytes(FILE_HEADER.pack(0x1234,1,1,2)+b''.join(segments))
    with caplog.at_level(logging.WARNING,logger='perfsage.sys_trace'):
        session=TextTraceSession(path,lexer_backend='python')
    assert session.states[2].rows==[(1_000_000_010,1_000_000_030,'running',2,3,0)]
    assert 'event string field exceeds record: cmd' in caplog.text
    assert 'skipped malformed event records total=1' in caplog.text


def test_vnext_analyzes_sys_without_conversion_artifact(tmp_path):
    path=write_sys(tmp_path/'capture.sys')
    run=create_run([path],tmp_path/'workspace',workers=1)
    result=analyze_run(run,workers=1)
    assert result['coverage']['analyzed']==1
    assert result['sources'][0]['format']=='openharmony_sys'
    assert 'conversion' not in result['sources'][0]
    assert not (tmp_path/'workspace'/'stage-cache'/'converted-traces').exists()
