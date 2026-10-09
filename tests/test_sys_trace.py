import struct
import logging
import pytest

from perfsage.native_trace import TextTraceSession
import perfsage.native_trace as native_trace
from perfsage.sys_trace import (FILE_HEADER,SEGMENT_HEADER,PAGE_HEADER,EVENT_HEADER,
                                PAGE_SIZE,probe,event_time_bounds_ns,_semantic_scheduler,
                                _semantic_marker)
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
    assert session.thread_process_ids=={1:1,2:1}
    assert session.states[2].rows==[(1_000_000_010,1_000_000_030,'running',1,2,0)]


@pytest.mark.parametrize('valid',[True,False])
def test_sys_detection_reads_only_container_headers(tmp_path,monkeypatch,valid):
    import io
    from pathlib import Path
    from perfsage.vnext.importer import detect
    payload=FILE_HEADER.pack(0x1234 if valid else 0,1,1,2)
    payload+=SEGMENT_HEADER.pack(1,2*1024*1024)+b'x'*(2*1024*1024)
    path=tmp_path/'capture.sys'
    path.write_bytes(payload)
    reads=[]
    original=Path.open
    class RecordedStream(io.BytesIO):
        def read(self,size=-1):
            reads.append(size)
            return super().read(size)
    def opened(self,*args,**kwargs):
        if self==path:return RecordedStream(payload)
        return original(self,*args,**kwargs)
    monkeypatch.setattr(Path,'open',opened)
    assert detect(path)==('openharmony_sys' if valid else 'openharmony_sys_invalid')
    assert reads==([FILE_HEADER.size,SEGMENT_HEADER.size] if valid else [FILE_HEADER.size])


def test_sys_reader_receives_configured_event_and_segment_budgets(tmp_path,monkeypatch):
    path=write_sys(tmp_path/'capture.sys')
    original=native_trace.iter_sys_event_records
    budgets=[]
    def recorded(*args,**kwargs):
        budgets.append({key:value for key,value in kwargs.items() if key!='identity_context'})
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


@pytest.mark.parametrize('code,state',[(0,'R'),(1,'S'),(2,'D'),(0x10,'X'),(0x100,'R+')])
def test_hm_scheduler_state_codes(code,state):
    result=_semantic_scheduler('sched_switch',dict(prev_tid='1',next_tid='2',
        pprio='20',nprio='21',pstate=str(code)))
    assert result==dict(prev_pid=1,next_pid=2,prev_prio=20,next_prio=21,prev_state=state)


def test_hm_marker_metadata_is_not_part_of_name_or_async_cookie():
    assert _semantic_marker('print','B|15255|H:OnVsyncEvent now:157299990549|I39')==dict(
        action='B',pid=15255,name='H:OnVsyncEvent now:157299990549')
    assert _semantic_marker('print','B|15255|H:MarshRSTransactionData '
        'transactionFlag:[15255,6]|M0538')==dict(action='B',pid=15255,
        name='H:MarshRSTransactionData transactionFlag:[15255,6]')
    assert _semantic_marker('print','S|15255|task|cookie-1|M0538')==dict(
        action='S',pid=15255,name='task',cookie='cookie-1')


def test_hm_binary_interleaved_cpu_pages_produce_nonzero_window_states(tmp_path):
    from perfsage.trace_pipeline_vnext import snapshot,query_snapshot,file_digest
    # Exercise the HM field aliases and numeric state used in the real capture.
    hm_format=FORMAT.replace(b'prev_comm',b'pname').replace(b'next_comm',b'nname')
    hm_format=hm_format.replace(b'prev_pid',b'prev_tid').replace(b'next_pid',b'next_tid')
    hm_format=hm_format.replace(b'prev_prio',b'pprio').replace(b'next_prio',b'nprio')
    hm_format=hm_format.replace(b'char prev_state[8]; offset:32; size:8; signed:1;',
        b'__u16 pstate; offset:32; size:2; signed:0;')
    wake_format=b'''name: sched_wakeup
ID: 43
format:
 field:unsigned short common_type; offset:0; size:2; signed:0;
 field:int common_pid; offset:4; size:4; signed:1;
 field:int pid; offset:8; size:4; signed:1;
print fmt: ignored
'''
    def switch(prev,nxt,state):
        data=bytearray(event(prev,nxt,'',prev));struct.pack_into('<H',data,32,state)
        return bytes(data)
    def wake():
        return struct.pack('<H2xii',43,3,1)
    def page(cpu,entries):
        data=bytearray(PAGE_SIZE);base=1_000_000_000
        payload=b''.join(EVENT_HEADER.pack(ms*1_000_000,len(row))+row for ms,row in entries)
        PAGE_HEADER.pack_into(data,0,base,len(payload),cpu)
        data[PAGE_HEADER.size:PAGE_HEADER.size+len(payload)]=payload
        return bytes(data)
    # CPU 0's first page spans across CPU 1 wakeups; its second page is stored first.
    pages=page(0,[(30,switch(1,2,2)),(50,switch(2,1,0)),(60,switch(1,2,1))])
    pages+=page(0,[(0,switch(1,2,1)),(20,switch(2,1,0x100))])
    pages+=page(1,[(10,wake()),(40,wake())])
    path=tmp_path/'hm.sys'
    segments=[(1,hm_format+wake_format),(2,b'1 main\n2 worker\n3 waker\n'),(4,pages)]
    path.write_bytes(FILE_HEADER.pack(0x1234,1,1,4)+b''.join(
        SEGMENT_HEADER.pack(kind,len(data))+data for kind,data in segments))
    raw=snapshot(path,file_digest(path),dict(lexer_backend='python'))
    result,=query_snapshot(raw,[dict(thread_id=1,start_time_us=1_000_000,
        end_time_us=1_060_000,analysis_depth='shallow')],'python')
    assert result['states_ns']==dict(running=20_000_000,runnable=20_000_000,
        sleep=10_000_000,d=10_000_000,io=0)
    assert result['unknown_ns']==0
