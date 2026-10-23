"""ABBA smoke benchmark: synthetic native Trace batch with two concurrent agents.

Uses production native verification, but is NOT a 4000 real-Trace acceptance test.
Only synthetic reports/metadata and a local fake LLM are used; no network model.
"""
import argparse
import asyncio
import hashlib
import json
import os
from pathlib import Path
import statistics
import subprocess
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'src'))
TRACE = '''com.demo.app-10 ( 10) [000] .... 1.000000000: sched_switch: prev_pid=0 prev_prio=120 prev_state=R ==> next_pid=10 next_prio=120
com.demo.app-10 ( 10) [000] .... 1.001000000: tracing_mark_write: B|10|Choreographer#doFrame 42
com.demo.app-10 ( 10) [000] .... 1.002000000: tracing_mark_write: B|10|ShaderCompile
com.demo.app-10 ( 10) [000] .... 1.101000000: tracing_mark_write: E
com.demo.app-10 ( 10) [000] .... 1.121000000: tracing_mark_write: E
com.demo.app-10 ( 10) [000] .... 1.122000000: sched_switch: prev_pid=10 prev_prio=120 prev_state=S ==> next_pid=0 next_prio=120
idle-0 ( 0) [000] .... 1.200000000: sched_switch: prev_pid=0 prev_prio=120 prev_state=R ==> next_pid=11 next_prio=120
'''


def successful(record):
    execution=record['execution']
    return (execution.get('success') and execution.get('status')=='succeeded' and not record['exit_code']
            and not record['chat']['errors'] and (not record['chat_active'] or record['chat']['completed']>0))


def prepare(output, count):
    from perfsage.vnext.configuration import load_configuration
    from perfsage.workbench.storage import Store
    inputs = output / 'inputs'
    inputs.mkdir(parents=True)
    for index in range(count):
        (inputs / ('synthetic-%04d.ftrace' % index)).write_text('# synthetic-id: %d\n' % index + TRACE)
    configuration = load_configuration()
    for name in ('llm', 'codrax', 'trace_conversion', 'io_conversion'):
        configuration[name]['enabled'] = False
    configuration['trace_streamer'] = {'enabled': False}
    configuration['workers'] = 1
    config = output / 'analysis-config.json'
    config.write_text(json.dumps(configuration), encoding='utf-8')
    store = Store(output / 'synthetic-dialogue').initialize()
    project, job = 'prj-' + '1' * 32, 'job-' + '2' * 32
    with store.db(write=True) as db:
        db.execute('INSERT INTO projects(id,name,created) VALUES(?,?,?)', (project, 'synthetic', 0))
    report = store.project_dir(project) / 'report.html'
    report.parent.mkdir(parents=True, exist_ok=True)
    report.write_text('<h2>Synthetic ShaderCompile</h2>' + '<p>ShaderCompile 120ms; synthetic evidence only.</p>' * 20000)
    with store.db(write=True) as db:
        db.execute('INSERT INTO jobs(id,project_id,kind,request_key,request_digest,request,status,created,updated) VALUES(?,?,?,?,?,?,?,?,?)',
                   (job, project, 'analysis', 'synthetic', 'synthetic', '{}', 'completed', 0, 0))
        db.execute('INSERT INTO artifacts(id,job_id,project_id,name,path,media_type,access,sha256) VALUES(?,?,?,?,?,?,?,?)',
                   ('artifact-synthetic', job, project, 'report.html', str(report), 'text/html', 'report', hashlib.sha256(report.read_bytes()).hexdigest()))
    return inputs, config, store, job


async def benchmark(args):
    import psutil
    from langchain_core.language_models.fake_chat_models import FakeMessagesListChatModel
    from langchain_core.messages import AIMessage
    import langchain_openai
    from perfsage.workbench import agent_chat, agent_queries
    inputs, config, store, job = prepare(args.output, args.trace_count)
    agent_chat.load_dependencies()
    class LocalModel(FakeMessagesListChatModel):
        def bind_tools(self, tools, **kwargs):return self
        async def _agenerate(self, messages, stop=None, run_manager=None, **kwargs):
            await asyncio.sleep(args.model_latency)
            return self._generate(messages, stop=stop)
    original = langchain_openai.ChatOpenAI
    langchain_openai.ChatOpenAI = lambda **kwargs: LocalModel(responses=[
        AIMessage(content='', tool_calls=[dict(name='list_resources', args={}, id='resources')]),
        AIMessage(content='', tool_calls=[dict(name='read_report', args={'job_id':job,'question':'ShaderCompile'}, id='report')]),
        AIMessage(content='Synthetic evidence: ShaderCompile 120ms.')])
    async def resources():
        return await asyncio.to_thread(agent_queries.resources, store, lambda *a:None, job, 'synthetic')
    async def read_report(job_id, question):
        return await asyncio.to_thread(agent_queries.read_report, store, lambda *a:None, job_id, question)
    model = dict(enabled=True, endpoints=[dict(url='http://unused.invalid/v1/chat/completions', model='synthetic', api_key='synthetic')])
    records = []
    try:
        for number, active in enumerate((False, True, True, False)):
            destination = args.output / ('round-%d' % number)
            destination.mkdir()
            counts = {'completed':0,'errors':0}
            stop = asyncio.Event()
            async def chat_load():
                while not stop.is_set():
                    try:
                        async for event in agent_chat.reply({'enabled':True,'mcp_servers':{}},model,'synthetic report question',[],
                            'inquiry',{'list_resources':resources,'read_report':read_report},lambda:None):
                            if event['type']=='result':counts['completed']+=1
                    except Exception:
                        counts['errors']+=1
                        return
            command = [sys.executable, str(ROOT/'scripts/verify_native_unit_production.py'),str(inputs),
                '--child','native','--library',str(args.library),'--config',str(config),'--workers','1','--output',str(destination)]
            started = time.perf_counter()
            with (destination/'native.log').open('wb') as log:
                process = subprocess.Popen(command, stdout=log, stderr=log,
                                           creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
                chat_tasks = [asyncio.create_task(chat_load()) for _ in range(2)] if active else []
                peak_native, peak_parent = 0, 0
                host_cpu=[]
                psutil.cpu_percent()
                try:
                    while process.poll() is None:
                        try:peak_native=max(peak_native,psutil.Process(process.pid).memory_info().rss)
                        except psutil.Error:pass
                        peak_parent=max(peak_parent,psutil.Process().memory_info().rss)
                        host_cpu.append(psutil.cpu_percent())
                        await asyncio.sleep(.02)
                finally:
                    stop.set()
                    for task in chat_tasks:task.cancel()
                    await asyncio.gather(*chat_tasks,return_exceptions=True)
                    if process.poll() is None:
                        process.terminate();process.wait(timeout=30)
            execution_path=destination/'execution.json'
            execution=json.loads(execution_path.read_text()) if execution_path.exists() else {'success':False}
            record=dict(round=number,chat_active=active,wall_seconds=time.perf_counter()-started,
                native_peak_rss=peak_native,agent_host_peak_rss=peak_parent,chat=counts,execution=execution,
                exit_code=process.returncode,host_cpu_mean=statistics.mean(host_cpu) if host_cpu else None)
            records.append(record)
            print(json.dumps({'round':number,'chat_active':active,'native_seconds':execution.get('elapsed_seconds'),
                'success':execution.get('success'),'chat':counts}),flush=True)
            if not successful(record):
                break
    finally:
        langchain_openai.ChatOpenAI=original
    result=dict(schema='perfsage-agent-isolation-smoke/1',synthetic=True,trace_count=args.trace_count,
        native_sha256=hashlib.sha256(args.library.read_bytes()).hexdigest(),rounds=records,
        protocol='ABBA; fresh native processes; warm OS caches; fake local LLM; 2 agents; production read handlers',
        model_latency_seconds=args.model_latency,logical_cpus=psutil.cpu_count(),
        production_4000_acceptance=False)
    if len(records)==4 and all(successful(row) for row in records):
        baseline=statistics.median(row['execution']['elapsed_seconds'] for row in records if not row['chat_active'])
        concurrent=statistics.median(row['execution']['elapsed_seconds'] for row in records if row['chat_active'])
        result.update(baseline_seconds=baseline,concurrent_seconds=concurrent,elapsed_ratio=concurrent/baseline)
    (args.output/'result.json').write_text(json.dumps(result,indent=2),encoding='utf-8')
    return 0 if len(records)==4 and all(successful(row) for row in records) else 1


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output',type=Path,required=True)
    parser.add_argument('--library',type=Path,required=True)
    parser.add_argument('--trace-count',type=int,default=32)
    parser.add_argument('--model-latency',type=float,default=.2)
    args=parser.parse_args()
    args.output=args.output.resolve();args.library=args.library.resolve()
    if args.output==ROOT or ROOT in args.output.parents:parser.error('Runtime output must be outside the Git tree')
    if args.output.exists() or not args.library.is_file() or not 1<=args.trace_count<=4000 or not 0<=args.model_latency<=10:parser.error('Use a new output directory, existing library, 1..4000 synthetic traces and 0..10s model latency')
    args.output.mkdir(parents=True)
    return asyncio.run(benchmark(args))


if __name__=='__main__':raise SystemExit(main())
