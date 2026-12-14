"""Beijing CLI budgets and bounded process cleanup, independent of host timezone."""
from datetime import datetime
from contextlib import nullcontext
import logging
from pathlib import Path
import subprocess
import sys
from types import SimpleNamespace

import pytest

from perfsage import codrax_runtime
from perfsage.vnext import agent_report
from perfsage.vnext.agent_report import invoke_report


@pytest.mark.parametrize('utc,expected',[
    ('2026-11-19T00:59:59+00:00',3600),
    ('2026-11-19T01:00:00+00:00',4500),
    ('2026-11-19T13:59:59+00:00',4500),
    ('2026-11-19T14:00:00+00:00',3600),
    ('2026-11-19T16:00:00+00:00',3600),
])
def test_beijing_boundaries(monkeypatch,utc,expected):
    class Clock:
        @staticmethod
        def now(tz):return datetime.fromisoformat(utc).astimezone(tz)
    monkeypatch.setattr(codrax_runtime,'datetime',Clock)
    assert codrax_runtime.invocation_timeout_seconds()==expected
    assert codrax_runtime.invocation_timeout_seconds(float('inf'))==expected
    assert codrax_runtime.invocation_timeout_seconds(10)==10


@pytest.mark.parametrize('watchdog',[False,True])
def test_unbounded_caller_times_out_reaps_tree_and_allows_next_call(tmp_path,monkeypatch,caplog,watchdog):
    import psutil
    from perfsage.workbench import processes
    trees=[];original=processes.ProcessTree
    def tree(*args,**kwargs):
        result=original(*args,**kwargs);trees.append(result);return result
    monkeypatch.setattr(processes,'ProcessTree',tree)
    budgets=[]
    def budget(limit):budgets.append(limit);return 30 if watchdog else 10
    monkeypatch.setattr(codrax_runtime,'invocation_timeout_seconds',budget)
    monkeypatch.setattr(agent_report,'DEEP_STALL_TIMEOUT_SECONDS',10)
    monkeypatch.setenv('PERFSAGE_CODRAX_CAPACITY_DIR',str(tmp_path/'slots'))
    endpoint=dict(id='bounded',path=sys.executable)
    directory=tmp_path/'slow';directory.mkdir()
    child_pid=directory/'child.pid'
    def slow(*args):
        script=("import subprocess,sys,time; from pathlib import Path; "
            "p=subprocess.Popen([sys.executable,'-c','import time; time.sleep(120)']); "
            "Path(%r).write_text(str(p.pid)); "%str(child_pid))
        if watchdog:
            script+="\nfor tick in range(600):\n print(f'› Investigate · still waiting for the model · {tick}s elapsed',flush=True); time.sleep(.2)\n"
        else:
            script+="time.sleep(120)"
        return ['-c',script]
    with caplog.at_level(logging.WARNING):
        error=agent_report.CodraxStalledError if watchdog else TimeoutError
        message='no progress for 10.0 seconds' if watchdog else 'exceeded 10.0 seconds'
        with pytest.raises(error,match=message):
            invoke_report(endpoint,directory,{},None,lambda:False,argument_builder=slow,task_name='test',
                watch_progress=watchdog)
    assert budgets==[None]  # Exactly once, at launch; never refreshed by polling.
    assert trees[0].process.poll() is not None and trees[0].stopped()
    assert child_pid.is_file()
    try:
        psutil.Process(int(child_pid.read_text())).wait(timeout=5)
    except psutil.NoSuchProcess:
        pass
    assert ('without_progress_seconds=' if watchdog else 'timeout_seconds=10') in caplog.text
    assert 'UTC+08:00' in caplog.text
    if watchdog:
        assert 'still waiting for the model' in (tmp_path/'slow/agent.log').read_text('utf8')
    monkeypatch.setattr(codrax_runtime,'invocation_timeout_seconds',lambda limit:20)
    directory=tmp_path/'next';directory.mkdir()
    def success(endpoint,packet,html,md,request):
        return ['-c',"from pathlib import Path; Path(%r).write_text('<p>ok</p>'); Path(%r).write_text('ok')"%(str(html),str(md))]
    result=invoke_report(endpoint,directory,{},None,lambda:False,argument_builder=success,task_name='next')
    assert Path(result['markdown_path']).read_text()=='ok'


def test_report_invocation_suppresses_duplicate_agent_dump(tmp_path,monkeypatch):
    monkeypatch.delenv('CODRAX_DISABLE_OUTPUT_DUMP',raising=False)

    def report_args(endpoint,packet,html,markdown,request):
        return ['-c',"import os; from pathlib import Path; assert os.environ['CODRAX_DISABLE_OUTPUT_DUMP']=='1'; "
                "Path(%r).write_text('<p>answer</p>'); Path(%r).write_text('answer')"%(str(html),str(markdown))]

    report=invoke_report(dict(id='test',path=sys.executable),tmp_path,{},90,lambda:False,
                         argument_builder=report_args,task_name='test',endpoint_admitted=True)
    assert Path(report['markdown_path']).read_text()=='answer'
    assert Path(report['html_path']).read_text()=='<p>answer</p>'


@pytest.mark.parametrize('advances',[False,True])
def test_watchdog_rearms_only_when_progress_advances(tmp_path,monkeypatch,advances):
    from perfsage.workbench import processes

    now=0.0
    log=tmp_path/'agent.log'
    log.write_text('⇢ Investigate · Round 99 calling trace_query\n',encoding='utf8')
    schedule=[(1,'→ Investigating\n'),
        (2,'⇢ Investigate · Round 1 calling trace_query\n'),
        (3,'⇢ Investigate · Round 1 calling trace_query\n'),
        (4,'⇢ Investigate · Round %d calling trace_query\n'%(2 if advances else 1))]
    monkeypatch.setattr(agent_report,'time',SimpleNamespace(monotonic=lambda:now))
    monkeypatch.setattr(agent_report,'DEEP_STALL_TIMEOUT_SECONDS',3)
    monkeypatch.setattr(codrax_runtime,'running',lambda *args:nullcontext())

    class Process:
        stdin=SimpleNamespace(close=lambda:None)
        returncode=None
        def poll(self):
            return self.returncode
        def wait(self, timeout):
            nonlocal now
            now+=timeout
            if schedule and now>=schedule[0][0]:
                with log.open('a',encoding='utf8') as out:
                    out.write(schedule.pop(0)[1])
            if now>=6:
                (tmp_path/'report.html').write_text('<p>finished</p>',encoding='utf8')
                self.returncode=0
                return 0
            raise subprocess.TimeoutExpired('test-agent',timeout)

    process=Process()
    monkeypatch.setattr(processes,'ProcessTree',lambda *args,**kwargs:SimpleNamespace(
        pid=123,process=process,sample=lambda:None,terminate=lambda:None,close=lambda:None))
    def run():
        return invoke_report(dict(id='test',path=sys.executable),tmp_path,{},20,lambda:False,
            argument_builder=lambda *args:[],task_name='test',endpoint_admitted=True,
            watch_progress=True,preserve_original=True)
    if advances:
        assert run()['endpoint_id']=='test'
    else:
        with pytest.raises(agent_report.CodraxStalledError):
            run()
        assert now==5


def test_watchdog_recognises_trace_counters_and_semantic_milestone():
    from perfsage.workbench.inquiry_log import investigation_progress

    def project(line):
        return investigation_progress(line.encode('utf8'))

    first=project('进度：阶段=准备输入 状态=进行中 路径=first clip.ftrace 字节=100/100 记录=20')
    second=project('进度：阶段=准备输入 状态=进行中 路径=first clip.ftrace 字节=100/100 记录=30')
    other=project('进度：阶段=准备输入 状态=进行中 路径=second clip.ftrace 字节=1/100')
    assert first[0]==second[0] and first[1][0]==second[1][0] and second[1][1]==30
    assert other[0][0]!=first[0][0]
    heartbeat='› Investigate · Round 1 · still waiting for the model · %ss elapsed'
    assert project(heartbeat%30) is None
    marker=' · semantic model output received; generation continues'
    assert project((heartbeat%30)+marker)==project((heartbeat%60)+marker)


def test_combined_explorer_line_advances_by_round_only():
    from perfsage.workbench.inquiry_log import investigation_progress
    for n in (1, 17):
        line = f'  ⋯ 探索 · 第 {n} 轮 正在核对区间。  ⇢ 探索 · 第 {n} 轮 调用 2 个工具 trace_query x2'
        assert investigation_progress(line.encode()) == (('exploration round', n),)
