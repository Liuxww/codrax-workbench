import random
import struct

import pytest

from perfsage.sys_trace import (
    EventFormat, Field, PAGE_HEADER, EVENT_HEADER, PAGE_SIZE, SysTraceError,
    _body, _compile_event_decoder, _field_value, _integer, _ordered_records,
    _semantic_marker, _semantic_scheduler,
)


@pytest.mark.parametrize('name', ['sched_switch', 'sched_waking', 'print', 'resource'])
@pytest.mark.parametrize('payload', [b'\x00'*32, b'\xff'*32, b'\x00'*5])
def test_bound_event_decoder_matches_generic_fields_and_validation(name, payload):
    event=EventFormat(1,name,(
        Field('int','common_pid',0,4,True),
        Field('int','pid',4,4,False),
        Field('char[8]','buf',8,8,False),
        Field('__data_loc char[]','text',16,4,False),
        Field('void *','caller',20,8,False),
        # Last duplicate wins without moving its insertion order.
        Field('int','pid',28,4,True),
    ))
    def generic():
        fields={field.name:field for field in event.fields}
        pid=_integer(payload,fields['common_pid'])
        values={f.name:_field_value(payload,f) for f in event.fields
                if not f.name.startswith('common_')}
        body=_body(payload,event,values)
        return pid,body,_semantic_scheduler(name,values),_semantic_marker(name,body)
    try:
        expected=generic()
    except SysTraceError as error:
        with pytest.raises(SysTraceError,match=str(error)):
            _compile_event_decoder(event)(payload)
    else:
        assert _compile_event_decoder(event)(payload)==expected


@pytest.mark.parametrize('field', [None, Field('int','common_pid',-1,4,True),
                                  Field('int','common_pid',0,3,False)])
def test_missing_or_unsupported_common_pid_keeps_generic_contract(field):
    event=EventFormat(1,'resource',() if field is None else (field,))
    decode=_compile_event_decoder(event)
    if field is None:
        assert decode(b'')==(0,'',None,None)
    else:
        with pytest.raises(SysTraceError) as expected:_integer(b'1234',field)
        with pytest.raises(SysTraceError) as actual:decode(b'1234')
        assert str(actual.value)==str(expected.value)


@pytest.mark.parametrize('body', ['B|42|draw|M0538', 'E', 'S|42|decode|7',
                                 'F|42|decode|7', 'C|42|inputconsumer|1',
                                 'B|bad|name', 'B|42|name|extra', ''])
def test_compiled_marker_keeps_original_buffer_and_semantics(body):
    data=body.encode('utf-8')+b'\0'
    event=EventFormat(1,'print',(Field('char[]','buf',0,len(data),False),))
    assert _compile_event_decoder(event)(data)==(0,body,None,_semantic_marker('print',body))


def test_page_merge_keeps_equal_and_regressed_timestamp_order():
    rng=random.Random(604)
    pages=[]; descriptors=[]
    for page_index in range(35):
        page=bytearray(PAGE_SIZE)
        base=rng.randrange(0,5)
        cpu=page_index%4
        entries=[(rng.randrange(1,12),struct.pack('<HI',17,page_index*100+i))
                 for i in range(rng.randrange(1,20))]
        # Deliberately unsorted deltas: preserve the physical-page cursor
        # behavior instead of silently sorting damaged input.
        PAGE_HEADER.pack_into(page,0,base,0,cpu)
        cursor=PAGE_HEADER.size
        records=[]
        for delta,body in entries:
            EVENT_HEADER.pack_into(page,cursor,delta,len(body))
            cursor+=EVENT_HEADER.size
            page[cursor:cursor+len(body)]=body
            records.append((base+delta,page_index*PAGE_SIZE+cursor,len(body),
                            (page_index+1)*PAGE_SIZE,base,cpu))
            cursor+=(len(body)+3)&~3
        descriptors.append((records[0][0],page_index,records))
        pages.append(page)
    data=b''.join(pages)
    pending=sorted(descriptors);active=[];expected=[]
    while pending or active:
        while pending and (not active or pending[0][0]<=min(item[0][0] for item in active)):
            _,_,records=pending.pop(0)
            active.append((records[0],records[1:]))
        head,tail=min(active,key=lambda item:item[0])
        active.remove((head,tail))
        stamp,cursor,length,_,_,cpu=head
        expected.append((stamp,cpu,data[cursor:cursor+length]))
        if tail:active.append((tail[0],tail[1:]))
    assert list(_ordered_records(data,[(0,len(data))]))==expected


def test_successor_overflow_is_reported_after_current_event():
    page=bytearray(PAGE_SIZE)
    PAGE_HEADER.pack_into(page,0,0,0,0)
    cursor=PAGE_HEADER.size
    EVENT_HEADER.pack_into(page,cursor,1,2)
    cursor+=EVENT_HEADER.size
    page[cursor:cursor+2]=b'ab'
    EVENT_HEADER.pack_into(page,cursor+4,2,PAGE_SIZE)
    records=_ordered_records(page,[(0,PAGE_SIZE)])
    assert next(records)==(1,0,b'ab')
    with pytest.raises(SysTraceError,match='raw event exceeds page'):
        next(records)
