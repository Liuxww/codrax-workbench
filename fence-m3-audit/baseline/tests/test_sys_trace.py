import struct
import logging
import pytest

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


