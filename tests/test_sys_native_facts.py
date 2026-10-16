"""Complete native SYS facts versus the explicit pre-migration oracle."""
import ctypes
import hashlib
import struct
from concurrent.futures import ThreadPoolExecutor

import pytest
from perfsage.native_facts import NativeFacts,snapshot
from perfsage.sys_trace import FILE_HEADER,SEGMENT_HEADER,PAGE_HEADER,EVENT_HEADER,PAGE_SIZE
from perfsage.trace_pipeline_vnext import snapshot as oracle_snapshot,query_snapshot


def capture(path,events,names=None,processes=None):
    schemas={}
    for _,kind,_,fields in events:
        schema=schemas.setdefault(kind,{})
        for key,value in fields.items():schema[key]='char' if isinstance(value,str) else 'int'
    formats=[];layouts={}
    for code,(kind,fields) in enumerate(schemas.items(),100):
        offset=8;layout=[]
        declarations=[' field:unsigned short common_type; offset:0; size:2; signed:0;',
                      ' field:int common_pid; offset:4; size:4; signed:1;']
        for key,typ in fields.items():
            width=256 if typ=='char' else 8
            declarations.append(' field:%s %s; offset:%d; size:%d; signed:1;' %
                                ('char' if typ=='char' else 'long',key,offset,width))
            layout.append((key,typ,offset,width));offset+=width
        formats.append(('name: %s\nID: %d\nformat:\n%s\nprint fmt: ignored\n' % (kind,code,'\n'.join(declarations))).encode())
        layouts[kind]=(code,layout,offset)
    pages=[];page=bytearray(PAGE_SIZE);position=PAGE_HEADER.size;base=1_000_000_000
    def flush():
        PAGE_HEADER.pack_into(page,0,base,position-PAGE_HEADER.size,0);pages.append(bytes(page))
    for stamp,kind,tid,fields in events:
        code,layout,size=layouts[kind];payload=bytearray(size);struct.pack_into('<H2xi',payload,0,code,tid)
        for key,typ,offset,width in layout:
            value=fields.get(key,'' if typ=='char' else 0)
            if typ=='char':
                data=value.encode();assert len(data)<width;payload[offset:offset+len(data)]=data
            else:struct.pack_into('<q',payload,offset,value)
        length=EVENT_HEADER.size+((size+3)&~3)
        if position+length>PAGE_SIZE:flush();page=bytearray(PAGE_SIZE);position=PAGE_HEADER.size
        EVENT_HEADER.pack_into(page,position,stamp,len(payload));position+=EVENT_HEADER.size
        page[position:position+size]=payload;position+=(size+3)&~3
    flush()
    names=names or {1:'main',2:'RenderThread',99:'udk-irq-1'}
    processes=processes or {1:1,2:1,99:99}
    segments=[(1,b''.join(formats)),(2,''.join('%d %s\n'%item for item in names.items()).encode()),
              (3,''.join('%d %d\n'%item for item in processes.items()).encode()),(4,b''.join(pages))]
    path.write_bytes(FILE_HEADER.pack(0x1234,1,1,2)+b''.join(SEGMENT_HEADER.pack(k,len(data))+data for k,data in segments))
    return path


def sw(prev,nxt,state='R'):
    return dict(prev_pid=prev,next_pid=nxt,prev_state=state,prev_prio=120,next_prio=120)


def events():
    rows=[(0,'sched_switch',1,sw(0,1)),(1,'print',1,dict(buf='B|1|Choreographer#doFrame 42|M0538')),
        (2,'print',1,dict(buf='B|1|work')),(3,'print',1,dict(buf='E')),
        (4,'sched_switch',1,sw(1,0,'S')),(5,'sched_wakeup',99,dict(pid=1,success=1)),
        (7,'sched_switch',1,sw(0,1)),(8,'print',1,dict(buf='B|1|shader compile')),(9,'print',1,dict(buf='E')),
        (10,'binder_transaction',1,dict(transaction=7,dest_proc=1,dest_thread=2,reply=0,flags=0)),
        (11,'binder_transaction_received',2,dict(transaction=7)),
        (12,'block_rq_issue',1,dict(dev='8:0',sector=12,nr_sector=8)),
        (13,'block_rq_complete',2,dict(dev='8:0',sector=12,nr_sector=8)),
        (14,'sched_switch',1,sw(1,0,'D')),(15,'sched_blocked_reason',1,dict(pid=1,caller='0x123',io_wait=1)),
        (16,'sched_waking',2,dict(pid=1)),(17,'sched_switch',1,sw(0,1)),
        (18,'mm_filemap_add_to_page_cache',1,dict(dev='8:0',ino=42,order=2)),
        (19,'irq_handler_entry',1,dict(irq=3)),(20,'irq_handler_exit',1,dict(irq=3)),
        (21,'softirq_entry',1,dict(vec=9)),(22,'softirq_exit',1,dict(vec=9)),
        (23,'ipi_entry',1,dict(reason='reschedule')),(24,'ipi_exit',1,dict(reason='reschedule')),
        (25,'cpu_idle',1,dict(cpu_id=1,state=0)),(26,'cpu_idle',1,dict(cpu_id=1,state=-1)),
        (27,'cpu_frequency',1,dict(cpu_id=0,state=2000000)),
        (28,'cpu_frequency_limits',1,dict(cpu_id=0,min=1000000,max=2500000)),
        (29,'sched_pi_setprio',1,dict(pid=1,newprio=100)),(30,'print',1,dict(buf='E')),
        (31,'print',1,dict(buf='S|1|animation|-17|I39')),(32,'print',2,dict(buf='F|1|animation|-17|I39')),
        (33,'trace_event_clock_sync',1,dict(realtime_ts=1790000000000)),
        (34,'task_newtask',1,dict(pid=3)),(35,'sched_process_exit',3,dict(pid=3)),
        (36,'sched_switch',1,sw(1,0,'R'))]
    return [(t*1_000_000,k,tid,f) for t,k,tid,f in rows]


def clean(raw):
    return {key:value for key,value in raw.items() if not key.startswith('_') and key not in
            ('extractor_backend','scheduler_backend','marker_backend')}


@pytest.mark.parametrize('damage',[False,True])
def test_all_families_match_reference(tmp_path,damage):
    rows=events()
    if damage:
        rows.extend([(37_000_000,'print',1,dict(buf='E')),(38_000_000,'print',1,dict(buf='B|1|unclosed')),
                     (39_000_000,'irq_handler_exit',1,dict(irq=4)),(40_000_000,'cpu_idle',1,dict(cpu_id=0,state=2)),
                     (41_000_000,'print',1,dict(buf='F|1|orphan|5'))])
    path=capture(tmp_path/'all.sys',rows)
    digest=hashlib.sha256(path.read_bytes()).hexdigest()
    expected=oracle_snapshot(path,digest,dict(lexer_backend='python'))
    actual=snapshot(path,digest,tmp_path/'facts',dict(max_events=1000))
    assert clean(actual)==clean(expected)
    with NativeFacts.open(actual['_native_fact_path']) as reopened:
        assert clean(reopened.project())==clean(expected)


def test_native_kernel_receives_parser_context_directly(tmp_path):
    path=capture(tmp_path/'kernel.sys',events())
    digest=hashlib.sha256(path.read_bytes()).hexdigest()
    expected=oracle_snapshot(path,digest,dict(lexer_backend='python'))
    actual=snapshot(path,digest,tmp_path/'facts',dict(max_events=1000))
    queries=[dict(thread_id=1,start_time_us=1_000_000,end_time_us=1_036_000,analysis_depth='deep')]
    reference=query_snapshot(expected,queries,'cpp')
    with NativeFacts.open(actual['_native_fact_path']) as parsed:
        measured=parsed.thread(1).query([(1_000_000_000,1_036_000_000)])
        assert dict(zip(('running','runnable','sleep','d','io'),map(int,measured.totals[0,:5])))==reference[0]['states_ns']


def test_budgets_cancel_and_owned_kernel_lifetime(tmp_path):
    path=capture(tmp_path/'budget.sys',events())
    with pytest.raises(ValueError,match='event budget'):NativeFacts.build(path,max_events=2)
    with pytest.raises(ValueError,match='byte budget'):NativeFacts.build(path,max_bytes=1)
    with pytest.raises(ValueError,match='cancelled'):NativeFacts.build(path,cancelled=ctypes.c_uint32(1))
    with NativeFacts.build(path) as source:context=source.thread(1)
    assert context.query([(1_000_000_000,1_036_000_000)]).totals[0,0]>0


def test_present_adapter_and_concurrent_sources(tmp_path):
    rows=events()+[(37_000_000,'present_event',1,dict(display_id='primary',active_sequence='one',slot_index=2,refresh_hz='119.5'))]
    path=capture(tmp_path/'present.sys',rows);adapter=dict(event_names=['present_event'])
    digest=hashlib.sha256(path.read_bytes()).hexdigest()
    expected=oracle_snapshot(path,digest,dict(lexer_backend='python',present_fence_adapter=adapter))
    def run(_):
        with NativeFacts.build(path,present_fence_adapter=adapter) as source:return clean(source.project())
    with ThreadPoolExecutor(2) as pool:assert list(pool.map(run,range(2)))==[clean(expected)]*2


def test_corrupt_persistent_facts_are_rejected(tmp_path):
    path=tmp_path/'broken.psfacts';path.write_bytes(b'PSFACT1')
    with pytest.raises(ValueError):NativeFacts.open(path)
