"""Complete native SYS facts versus the explicit pre-migration oracle."""
import ctypes
import hashlib
import struct
from concurrent.futures import ThreadPoolExecutor

import pytest
from perfsage.sys_trace import FILE_HEADER,SEGMENT_HEADER,PAGE_HEADER,EVENT_HEADER,PAGE_SIZE


@pytest.mark.parametrize('binary',[False,True])
def test_batch_crops_match_individual_streams(tmp_path,caplog,binary):
    from perfsage.native_trace_text import TraceWindowEmpty,export_window,export_windows
    from perfsage.native_unit import NativeUnitCancelled

    second=1_000_000_000
    if binary:
        path=capture(tmp_path/'capture.sys',[
            (10,'print',10,dict(buf='B|10|draw')),
            (20,'custom_event',10,dict(value=7)),
            (30,'print',10,dict(buf='E')),
            (60,'print',11,dict(buf='B|11|commit'))],names={10:'worker',11:'render'})
        path.write_bytes(path.read_bytes().replace(b'value; offset:8;',b'value; offset:9;'))
    else:
        path=tmp_path/'capture.ftrace'
        path.write_bytes(b'# clock_sync: boot\n'
            b'worker-10 [000] .... 1.000000010: tracing_mark_write: B|10|draw\n'
            b'# clock_sync: event\n'
            b'worker-10 [000] .... 1.000000030: tracing_mark_write: E\n'
            b'render-11 [000] .... 1.000000060: tracing_mark_write: B|11|commit\n')
    source=dict(path=str(path),format='openharmony_sys' if binary else 'text_ftrace')
    windows=[(tmp_path/f'batch-{i}.ftrace',second+a,second+b)
             for i,(a,b) in enumerate(((30,40),(10,40),(60,61),(80,90)))]
    caplog.set_level('INFO',logger='perfsage.native_trace_text')
    result=export_windows(source,windows)
    assert isinstance(result[-1],TraceWindowEmpty) and not windows[-1][0].exists()
    readings=[record.message for record in caplog.records if record.message.startswith('stage=trace_export_batch')]
    assert len(readings)==1 and 'windows=4 source_passes=1' in readings[0]
    for i,((path,start,end),receipt) in enumerate(zip(windows[:-1],result)):
        reference=tmp_path/f'single-{i}.ftrace'
        assert receipt==export_window(source,reference,start,end)
        assert path.read_bytes()==reference.read_bytes()
    blocked=tmp_path/'file-instead-of-directory'
    blocked.write_text('keep this file')
    partial=export_windows(source,[(blocked/'clip.ftrace',*windows[0][1:]),windows[1]])
    assert isinstance(partial[0],OSError) and partial[1]==result[1]
    with pytest.raises(NativeUnitCancelled):export_windows(source,windows,cancelled=lambda:True)
    assert not list(tmp_path.glob('*.part'))


def capture(path,events,names=None,processes=None,cpus=None):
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
    cpus=[0]*len(events) if cpus is None else cpus
    assert len(cpus)==len(events)
    current_cpu=cpus[0] if cpus else 0
    def flush():
        PAGE_HEADER.pack_into(page,0,base,position-PAGE_HEADER.size,current_cpu);pages.append(bytes(page))
    for (stamp,kind,tid,fields),cpu in zip(events,cpus):
        if cpu!=current_cpu:
            flush();page=bytearray(PAGE_SIZE);position=PAGE_HEADER.size;current_cpu=cpu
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










