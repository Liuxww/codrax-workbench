"""Native SYS ABI substitutes only binary decoding, not root decisions."""
import struct
import types
import pytest
from perfsage import sys_trace
from perfsage.native_sys import decoder_library
from perfsage.native_trace import TextTraceSession
from test_sys_trace import write_sys


@pytest.fixture(autouse=True)
def require_decoder():
    if decoder_library() is None:pytest.skip('rebuild native SYS decoder first')


def test_native_sys_scheduler_facts_match_reference(tmp_path):
    path=write_sys(tmp_path/'sample.sys')
    python_context={};cpp_context={}
    expected=list(sys_trace.iter_event_records(path,identity_context=python_context))
    actual=list(sys_trace.iter_event_records(path,backend='cpp',identity_context=cpp_context))
    assert actual==expected
    assert {key:cpp_context[key] for key in python_context}==python_context
    assert cpp_context['sys_decoder_backend']=='cpp'
    reference=TextTraceSession(path,lexer_backend='python')
    native=TextTraceSession(path,lexer_backend='cpp')
    assert native.names==reference.names
    assert native.thread_process_ids==reference.thread_process_ids
    assert {k:v.rows for k,v in native.states.items()}=={k:v.rows for k,v in reference.states.items()}


def test_full_snapshot_substitution_keeps_analysis_facts(tmp_path):
    from perfsage.trace_pipeline_vnext import snapshot, file_digest
    path=write_sys(tmp_path/'snapshot.sys')
    identity=file_digest(path)
    expected=snapshot(path,identity,dict(lexer_backend='python'))
    actual=snapshot(path,identity,dict(lexer_backend='cpp'))
    for facts in (expected,actual):
        for key in ('extractor_backend','scheduler_backend','marker_backend'):
            facts.pop(key,None)
    assert actual==expected


def test_incompatible_binary_is_rejected_before_row_access(monkeypatch):
    from perfsage import native_sys
    old_library=types.SimpleNamespace()
    monkeypatch.setattr(native_sys.ctypes,'CDLL',lambda path:old_library)
    assert native_sys.decoder_library() is None
    with pytest.raises(sys_trace.SysTraceError,match='rebuild'):
        native_sys.decoder_library(required=True)


def capture(tmp_path):
    fields=[('unsigned short','common_type',0,2,0),('int','common_pid',4,4,1),
            ('unsigned long','caller',8,8,0),('int','pid',16,4,1),
            ('char text[8]','value',20,8,0),('__data_loc char[]','cmd',28,4,0)]
    metadata='name: sample\nID: 9\nformat:\n'
    metadata+=''.join(' field:%s %s; offset:%d; size:%d; signed:%d;\n'%f for f in fields)
    metadata+='print fmt: ignored\n'
    pages=[]
    for cpu in range(3):
        page=bytearray(sys_trace.PAGE_SIZE);sys_trace.PAGE_HEADER.pack_into(page,0,1000,0,cpu)
        cursor=sys_trace.PAGE_HEADER.size
        for i in range(25):
            data=bytearray(40);struct.pack_into('<H',data,0,9 if i%7 else 99)
            struct.pack_into('<iQi',data,4,42,0xabcdef,-i)
            data[20:25]=b'a\xffb\x00z';struct.pack_into('<I',data,28,(8<<16)|32)
            data[32:40]='图片'.encode()+b'\0\0'
            if i==11:data=data[:30]  # malformed string locator, then recover
            sys_trace.EVENT_HEADER.pack_into(page,cursor,(i%5)+cpu,len(data));cursor+=6
            page[cursor:cursor+len(data)]=data;cursor+=(len(data)+3)&~3
        pages.append(bytes(page))
    segments=[(1,metadata.encode()),(2,b'42 main\n'),(3,b'42 42\n'),(4,b''.join(pages))]
    path=tmp_path/'fields.sys'
    path.write_bytes(sys_trace.FILE_HEADER.pack(0x1234,1,1,6)+b''.join(sys_trace.SEGMENT_HEADER.pack(k,len(v))+v for k,v in segments))
    return path


def test_unicode_pointer_located_fields_and_regressed_cpu_order(tmp_path):
    path=capture(tmp_path)
    assert list(sys_trace.iter_event_records(path,backend='cpp'))==list(sys_trace.iter_event_records(path))


@pytest.mark.parametrize('backend',['python','cpp'])
def test_native_budget_and_generator_close(tmp_path,backend):
    path=write_sys(tmp_path/'budget.sys')
    rows=sys_trace.iter_event_records(path,max_events=1,backend=backend)
    assert next(rows)[0]==1
    with pytest.raises(sys_trace.SysTraceError,match='trace event budget exceeded'):next(rows)
    with pytest.raises(sys_trace.SysTraceError,match='invalid HiTrace segment size'):
        list(sys_trace.iter_event_records(path,max_segment_bytes=4,backend=backend))
    rows=sys_trace.iter_event_records(path,backend=backend);next(rows);rows.close()
    path.unlink()


@pytest.mark.parametrize('backend',['python','cpp'])
@pytest.mark.parametrize('budget',[0,-1])
def test_nonpositive_budget_preserves_reference_rejection(tmp_path,backend,budget):
    path=write_sys(tmp_path/'empty-budget.sys')
    with pytest.raises(sys_trace.SysTraceError,match='trace event budget exceeded'):
        list(sys_trace.iter_event_records(path,max_events=budget,backend=backend))
