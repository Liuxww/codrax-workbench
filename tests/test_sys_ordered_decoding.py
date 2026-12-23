import hashlib
import random
import struct
from pathlib import Path

import pytest

from perfsage.sys_trace import (
    EventFormat, Field, FILE_HEADER, SEGMENT_HEADER, PAGE_HEADER, EVENT_HEADER, PAGE_SIZE, SysTraceError,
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


def test_window_scheduler_bound_and_exact_byte_budget_agree(tmp_path):
    from test_native_window_facts import request
    from test_shared_working_prefetch import semantic_analysis
    from perfsage import native_unit

    unit = request(tmp_path, False)
    unit['frame_fact_window_ms'] = 200
    path = Path(unit['input_assets'][0]['path'])

    def run(limit):
        unit['manifest']['config']['budgets']['max_record_bytes'] = limit
        with path.open('rb', buffering=0) as stream:
            blocks = native_unit.ConsumableInputs([native_unit.BlockInput(stream, path.stat().st_size)])
            return semantic_analysis(native_unit.execute(unit, window_inputs=blocks))

    # prev_state has a 256-byte declared width but only one byte of text.
    # A tight budget therefore forces exact formatting, including the catalogue.
    exact = run(256)
    bound = run(65536)
    assert exact['findings'] and exact['sources'][0]['status'] == 'observed'
    assert bound['findings'] == exact['findings']
    assert bound['frame_count_summary'] == exact['frame_count_summary']


@pytest.mark.parametrize('layout', ['equal', 'late_earlier_page', 'late_bad_stamp'])
def test_block_catalogue_and_window_replay_match_global_page_order(tmp_path, layout):
    from perfsage import native_unit
    from test_native_window_facts import request
    from test_shared_working_prefetch import semantic_analysis

    unit=request(tmp_path, False)
    unit['frame_fact_window_ms']=200
    path=Path(unit['input_assets'][0]['path'])
    data=path.read_bytes()
    pos=FILE_HEADER.size
    while True:
        kind, size=SEGMENT_HEADER.unpack_from(data, pos)
        if kind==4:
            break
        pos+=SEGMENT_HEADER.size+size
    start=pos+SEGMENT_HEADER.size
    assert start+size==len(data)
    # Split the fixture into one record per page. The old frame's end and
    # the next frame's begin at the same timestamp straddle a block batch.
    pages=[]
    for stamp, cpu, body in _ordered_records(data, [(start, size)]):
        page=bytearray(PAGE_SIZE)
        PAGE_HEADER.pack_into(page, 0, stamp, EVENT_HEADER.size+((len(body)+3)&~3), cpu)
        EVENT_HEADER.pack_into(page, PAGE_HEADER.size, 0, len(body))
        offset=PAGE_HEADER.size+EVENT_HEADER.size
        page[offset:offset+len(body)]=body
        pages.append(page)
    split=next(i for i, page in enumerate(pages) if b'Choreographer#doFrame 42' in page)
    assert PAGE_HEADER.unpack_from(pages[split-1])[0]==PAGE_HEADER.unpack_from(pages[split])[0]
    if layout=='late_earlier_page':
        # The first batch has already consumed events when this page arrives.
        pages.append(pages.pop(0))
    if layout=='late_bad_stamp':
        # The full directory validates first timestamps before payload lengths.
        EVENT_HEADER.pack_into(pages[0], PAGE_HEADER.size, 0, PAGE_SIZE)
        PAGE_HEADER.pack_into(pages[-1], 0, (1<<64)-1, 8, 0)
        EVENT_HEADER.pack_into(pages[-1], PAGE_HEADER.size, 1, 2)
    raw=b''.join(pages[:split])+bytes((512-split)*PAGE_SIZE)+b''.join(pages[split:])
    binary=data[:pos]+SEGMENT_HEADER.pack(4,len(raw))+raw
    path.write_bytes(binary)
    digest=hashlib.sha256(binary).hexdigest()
    unit['manifest']['sources'][0]['sha256']=unit['input_assets'][0]['sha256']=digest
    with path.open('rb',buffering=0) as stream:
        blocks=native_unit.ConsumableInputs([native_unit.BlockInput(stream,path.stat().st_size)])
        if layout=='late_bad_stamp':
            for inputs in (None,blocks):
                failure=native_unit.execute(unit,window_inputs=inputs)['analysis']['sources'][0]
                assert failure['status']=='failed'
                assert 'HiTrace event timestamp overflow' in failure['error']
            return
        expected=semantic_analysis(native_unit.execute(unit))
        actual=semantic_analysis(native_unit.execute(unit,window_inputs=blocks))
        assert expected['findings'] and not blocks
        assert actual==expected


@pytest.mark.parametrize('wake', ['sched_wakeup', 'sched_waking', 'sched_wakeup_new', 'explicit_success'])
@pytest.mark.parametrize('snapshot', [False, True], ids=['block', 'snapshot'])
def test_block_window_keeps_gap_transitions_frequency_and_selected_call_lines(tmp_path, wake, snapshot):
    from perfsage import native_unit
    from test_native_window_facts import request
    from test_shared_working_prefetch import semantic_analysis
    from test_sys_native_facts import capture

    unit=request(tmp_path, False)
    unit['frame_fact_window_ms']=200
    path=Path(unit['input_assets'][0]['path'])
    rows=[
        (0,'sched_switch',1,dict(prev_tid=0,next_tid=1,pstate=0)),
        (10_000,'sched_switch',1,dict(prev_tid=1,next_tid=0,pstate=1)),
        (20_000,'cpu_frequency_limits',0,dict(cpu_id=0,min=500000,max=2000000)),
        (30_000,'cpu_frequency',0,dict(cpu_id=0,state=1500000)),
        (40_000,'sched_wakeup' if wake=='explicit_success' else wake,0,
         dict(pid=1,success=1) if wake=='explicit_success' else dict(pid=1)),
    ]
    # Several complete runs entirely outside the selected window, followed by
    # a run which straddles its start and must use the original event merger.
    # 400 short scheduler events would exceed the original 1024-word run
    # when stored as triples. Interleave full-width records in the same run.
    rows.extend((50_000+i*1000,'sched_switch',2,dict(prev_tid=2 if i%2 else 0,
                 next_tid=0 if i%2 else 2,pstate=i%2)) for i in range(400))
    rows.append((450_000,'sched_waking',2,dict(pid=70000)))
    rows.append((451_000,'sched_switch',2,dict(prev_tid=0,next_tid=2,pstate=2048)))
    rows.append((452_000,'sched_switch',2,dict(prev_tid=2,next_tid=0,pstate=1)))
    rows.extend((500_000+i*1000,'vendor_sample',1,dict(value=i)) for i in range(9000))
    rows.extend([
        (810_000_000,'sched_switch',1,dict(prev_tid=0,next_tid=1,pstate=0)),
        (999_000_000,'print',1,dict(buf='B|1|Choreographer#doFrame 41')),
        (1_000_000_000,'print',1,dict(buf='E')),
        (1_000_000_000,'print',1,dict(buf='B|1|Choreographer#doFrame 42')),
        (1_001_000_000,'print',1,dict(buf='B|1|Work')),
    ])
    rows.extend((1_002_000_000+i*1000,'vendor_sample',1,dict(value=i)) for i in range(2100))
    rows.extend([
        (1_079_000_000,'print',1,dict(buf='E')),
        (1_080_000_000,'print',1,dict(buf='E')),
        (1_200_000_000,'sched_switch',1,dict(prev_tid=1,next_tid=0,pstate=1)),
        (3_000_000_000,'cpu_frequency',0,dict(cpu_id=0,state=1000000)),
    ])
    capture(path,rows,names={1:'com.example.app',2:'RenderThread'},processes={1:1,2:1})
    digest=hashlib.sha256(path.read_bytes()).hexdigest()
    unit['manifest']['sources'][0]['sha256']=unit['input_assets'][0]['sha256']=digest
    expected=semantic_analysis(native_unit.execute(unit))
    with path.open('rb',buffering=0) as stream:
        size=path.stat().st_size
        source=native_unit.Snapshot(stream,size,lambda: None) if snapshot else native_unit.BlockInput(stream,size)
        blocks=native_unit.ConsumableInputs([source])
        actual=semantic_analysis(native_unit.execute(unit,window_inputs=blocks))
        assert not blocks
    assert any(row.get('metric_kind')=='jank' for row in expected['findings'])
    assert actual==expected
