"""Generate synthetic ftrace inputs and run the real startup pipeline."""
import argparse
import json
from pathlib import Path
import sys

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'src'))
from perfsage.vnext import tasks
from perfsage.vnext.configuration import load_configuration
from perfsage.diagnostics import configure_debug_logging


class DemoProvider:
    def __init__(self,root):
        self.root=Path(root)

    def scan_startups(self):
        self.root.mkdir(parents=True,exist_ok=True)
        records=[]
        for app_index,app in enumerate(('阅读器','地图')):
            for side in ('target','baseline'):
                for batch in range(3):
                    base_pid=1000+app_index*100+batch
                    events=[]
                    trace_id='%s-%d-%d' % (side,app_index,batch)
                    path=self.root/(trace_id+'.ftrace')
                    for iteration in range(2):
                        pid=base_pid+iteration*10000
                        tid=pid+10
                        worker,service=pid+20,pid+30
                        thread_names={pid:app,tid:'RenderThread',worker:'StartupWorker',service:'ConfigService'}
                        i=batch*2+iteration
                        origin=(10+iteration*5)*1000000
                        target=side=='target'
                        cold=(i<4 if target else i<2)
                        hot=i==5
                        response=origin+(75+i*3+(6 if target else 0))*1000
                        first=response+(440+i*17+(90 if target and app_index==0 else -80 if target else 0))*1000
                        complete=first+(190+i*8)*1000
                        records.append(dict(side=side,trace_id=trace_id,startup_id=side+'-'+str(i+1),
                            application_name=app,trace_path=str(path.resolve()),thread_id=pid,
                            start_us=origin,response_us=response,first_frame_us=first,complete_us=complete,
                            startup_type='hot')) # Deliberately wrong label: analysis must use facts.

                        def line(ts,thread,event,body,cpu=0):
                            name=thread_names.get(thread,'idle')
                            events.append((ts,len(events),'%s-%d [%03d] .... %.6f: %s: %s\n' %
                                           (name,thread,cpu,ts/1000000,event,body)))

                        def span(name,begin,duration,thread=pid,cpu=0,process=None):
                            line(begin,thread,'tracing_mark_write','B|%d|%s' % (pid if process is None else process,name),cpu)
                            line(begin+duration,thread,'tracing_mark_write','E',cpu)

                        def switch(ts,prev,nxt,state='R',cpu=0):
                            prevname=thread_names.get(prev,'swapper')
                            nextname=thread_names.get(nxt,'swapper')
                            line(ts,prev,'sched_switch','prev_comm=%s prev_pid=%d prev_prio=120 prev_state=%s ==> next_comm=%s next_pid=%d next_prio=120' %
                                 (prevname,prev,state,nextname,nxt),cpu)

                        line(origin-1000,0,'tracing_mark_write','C|0|boundary|0')
                        switch(origin,pid,pid)
                        switch(origin,tid,tid,cpu=1)
                        cursor=response+10000
                        if cold:
                            span('bindApplication',cursor,(95+i*7)*1000)
                            cursor+=(100+i*7)*1000
                        if not hot:
                            span('activityStart',cursor,24000)
                            cursor+=30000
                        span('activityResume',cursor,12000)
                        cursor+=17000
                        decode=(45+(i%3)*13+(48+i*4 if target else 0))*1000
                        span('decodeStartupConfig',cursor,decode)
                        def dependency(server,begin,wait,transaction,function,cpu):
                            proc=pid if server==worker else 50000
                            line(begin,pid,'binder_transaction','transaction=%d dest_node=1 dest_proc=%d dest_thread=%d reply=0 flags=0x0 code=0x1' % (transaction,proc,server))
                            switch(begin+500,pid,0,state='S')
                            line(begin+1000,server,'binder_transaction_received','transaction=%d' % transaction,cpu)
                            switch(begin+1100,0,server,cpu=cpu)
                            span(function,begin+1500,wait-3000,thread=server,cpu=cpu,process=proc)
                            line(begin+wait-1000,server,'binder_transaction','transaction=%d dest_node=1 dest_proc=%d dest_thread=%d reply=1 flags=0x0 code=0x1' % (transaction+1,pid,pid),cpu)
                            line(begin+wait-500,server,'sched_wakeup','comm=%s pid=%d prio=120 target_cpu=000' % (app,pid),cpu)
                            switch(begin+wait,0,pid)
                            line(begin+wait+100,pid,'binder_transaction_received','transaction=%d' % (transaction+1))
                            switch(begin+wait+500,server,0,state='S',cpu=cpu)
                        first_wait=(30+i if target else 8+i*.5)*1000
                        dependency(worker,cursor+5000,first_wait,100+iteration*10,'readStartupIndex',2)
                        dependency(service,cursor+9000+first_wait,12000 if target else 4000,
                                   104+iteration*10,'queryLaunchConfig',3)
                        count=(3+i%3 if target else 1+i%2)
                        cursor+=decode+6000
                        for call in range(count):
                            span('inflateContent',cursor,(7+call*2+i)*1000)
                            cursor+=(10+call*2+i)*1000
                        span('DrawFrame',first-40000,(24+i)*1000,thread=tid,cpu=1)
                        span('loadPageContent',first+20000,(100+i*9+(20 if target else 0))*1000)
                        switch(complete+1000,pid,0,state='S')
                        switch(complete+1000,tid,0,state='S',cpu=1)
                        line(complete+20000,0,'tracing_mark_write','C|0|boundary|0')
                    path.write_text(''.join(item[2] for item in sorted(events)),encoding='utf-8')
        (self.root/'metadata.json').write_text(json.dumps(records,ensure_ascii=False,indent=2),encoding='utf-8')
        return records


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output',type=Path,default=ROOT/'outputs/startup_aggregate_sample')
    parser.add_argument('--workers',type=int,default=4)
    args=parser.parse_args()
    configure_debug_logging()
    records=DemoProvider(args.output/'inputs').scan_startups()
    rows=[dict(row=index,trace=record['trace_path'],side=record['side'],
               application_name=record['application_name'],start_ms=record['start_us']/1000,
               end_ms=record['complete_us']/1000)
          for index,record in enumerate(records,1)]
    config=load_configuration();config['workers']=args.workers
    task=tasks.submit_window_task(args.output/'tasks','startup-window-demo',rows,
                                  kind='startup',configuration=config)
    result=tasks.execute_task(args.output/'tasks',task['run_id'])
    print(json.dumps(result,ensure_ascii=False,indent=2))
    return 0 if result['status'] in ('completed','partial') else 1


if __name__=='__main__':
    raise SystemExit(main())
