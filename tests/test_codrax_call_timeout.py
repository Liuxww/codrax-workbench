"""Beijing CLI budgets and bounded process cleanup, independent of host timezone."""
from datetime import datetime
import logging
from pathlib import Path
import sys

import pytest

from perfsage import codrax_runtime
from perfsage.vnext.agent_report import invoke_report


@pytest.mark.parametrize('utc,expected',[
    ('2026-11-19T00:59:59+00:00',2700),
    ('2026-11-19T01:00:00+00:00',3600),
    ('2026-11-19T13:59:59+00:00',3600),
    ('2026-11-19T14:00:00+00:00',2700),
    ('2026-11-19T16:00:00+00:00',2700),
])
def test_beijing_boundaries(monkeypatch,utc,expected):
    class Clock:
        @staticmethod
        def now(tz):return datetime.fromisoformat(utc).astimezone(tz)
    monkeypatch.setattr(codrax_runtime,'datetime',Clock)
    assert codrax_runtime.invocation_timeout_seconds()==expected
    assert codrax_runtime.invocation_timeout_seconds(float('inf'))==expected
    assert codrax_runtime.invocation_timeout_seconds(10)==10


def test_unbounded_caller_times_out_reaps_tree_and_allows_next_call(tmp_path,monkeypatch,caplog):
    import psutil
    from perfsage.workbench import processes
    trees=[];original=processes.ProcessTree
    def tree(*args,**kwargs):
        result=original(*args,**kwargs);trees.append(result);return result
    monkeypatch.setattr(processes,'ProcessTree',tree)
    budgets=[]
    def budget(limit):budgets.append(limit);return 2
    monkeypatch.setattr(codrax_runtime,'invocation_timeout_seconds',budget)
    monkeypatch.setenv('PERFSAGE_CODRAX_CAPACITY_DIR',str(tmp_path/'slots'))
    endpoint=dict(id='bounded',path=sys.executable)
    directory=tmp_path/'slow';directory.mkdir()
    child_pid=directory/'child.pid'
    def slow(*args):
        return ['-c',"import subprocess,sys,time; from pathlib import Path; "
            "p=subprocess.Popen([sys.executable,'-c','import time; time.sleep(120)']); "
            "Path(%r).write_text(str(p.pid)); time.sleep(120)"%str(child_pid)]
    with caplog.at_level(logging.WARNING):
        with pytest.raises(TimeoutError,match='exceeded 2.0 seconds'):
            invoke_report(endpoint,directory,{},None,lambda:False,argument_builder=slow,task_name='test')
    assert budgets==[None]  # Exactly once, at launch; never refreshed by polling.
    assert trees[0].process.poll() is not None and trees[0].stopped()
    assert child_pid.is_file() and not psutil.pid_exists(int(child_pid.read_text()))
    assert 'timeout_seconds=2' in caplog.text and 'UTC+08:00' in caplog.text
    directory=tmp_path/'next';directory.mkdir()
    def success(endpoint,packet,html,md,request):
        return ['-c',"from pathlib import Path; Path(%r).write_text('<p>ok</p>'); Path(%r).write_text('ok')"%(str(html),str(md))]
    result=invoke_report(endpoint,directory,{},None,lambda:False,argument_builder=success,task_name='next')
    assert Path(result['markdown_path']).read_text()=='ok'
