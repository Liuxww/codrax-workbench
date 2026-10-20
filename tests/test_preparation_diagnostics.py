"""Preparation diagnostics reach the real gated worker attempt log."""
import json
from pathlib import Path
import re
import time

import pytest

from test_workbench_inputs import environment,admit,TRACE
from test_prepared_metadata import install_tools
from perfsage.workbench import input_progress,inputs
from perfsage.workbench.contracts import WorkbenchError


def test_diagnostics_throttle_progress_and_finish_failed_or_cancelled(monkeypatch,caplog):
    stamp=[100.0]
    monkeypatch.setattr(input_progress.time,'monotonic',lambda:stamp[0])
    with input_progress.PreparationStage('test',dataset_id='synthetic') as stage:
        for count in range(100):stage.update(finished=count)
        stamp[0]=105.1;stage.update(finished=100)
        stamp[0]=106.0
    messages=[record.message for record in caplog.records]
    assert len(messages)==3
    assert 'status=started' in messages[0] and 'status=running' in messages[1]
    assert 'status=completed elapsed_s=6.000' in messages[2]
    for code in ('cancelled','input_changed'):
        with pytest.raises(WorkbenchError):
            with input_progress.PreparationStage('test_failure'):
                raise WorkbenchError(code,409)
        assert ('status=cancelled' if code=='cancelled' else 'status=failed') in caplog.records[-1].message
        assert 'error_code='+code in caplog.records[-1].message


def test_progress_diagnostics_do_not_log_url_query_or_parent_paths(caplog):
    with input_progress.InputProgress(None,dataset_id='test') as reporter:
        reporter.report('input_hash',0,1,'https://host/private/file.sys?token=secret')
    text='\n'.join(record.message for record in caplog.records)
    assert "current_file='file.sys'" in text
    assert 'secret' not in text and 'host' not in text and 'private' not in text


@pytest.mark.parametrize('mode',['completed','file_limit_exceeded','cancelled'])
def test_real_worker_log_contains_preparation_stages_counts_and_outcome(environment,mode):
    from perfsage.workbench.processes import ProcessTree,worker_command
    store,root=environment;tools=install_tools(store,root.parent/'tools')
    case=root/'music_1'
    for name,data in [('hitrace/one.sys',TRACE),('casesteptime/case_stepinfo.txt',b'[]'),('inode/map.data',b'{}'),('notes.txt',b'ignored')]:
        path=case/name;path.parent.mkdir(parents=True,exist_ok=True);path.write_bytes(data)
    dataset=admit(store,[dict(root_id='root',relative_path='.')],dict(max_files=1) if mode=='file_limit_exceeded' else None)
    if mode=='cancelled':
        tool=tools/'scope_catalog.py'
        tool.write_text('import time;time.sleep(7)\n'+tool.read_text())
    with store.db(write=True) as db:
        db.execute("INSERT INTO jobs(id,project_id,creator,kind,dataset_id,request_key,request_digest,request,status,attempt,projection,created,updated) VALUES('prepare-log','project','user','prepare',?,'key','digest','{}','running',1,?,0,0)",
                   (dataset,json.dumps(dict(allocated_workers=2))))
    logs=store.root/'logs';logs.mkdir(exist_ok=True);path=logs/'prepare-log-1.log'
    tree=ProcessTree(worker_command(store,'prepare-log',1,'synthetic-gate'),log_path=path)
    try:
        tree.release('synthetic-gate')
        if mode=='cancelled':
            deadline=time.monotonic()+15
            while time.monotonic()<deadline:
                text=path.read_text(encoding='utf8',errors='replace')
                if 'stage=operation_sequence status=started' in text:break
                if tree.process.poll() is not None:pytest.fail('worker exited before cancellation checkpoint: '+text)
                time.sleep(.05)
            else:pytest.fail('worker did not enter operation_sequence')
            with store.db(write=True) as db:db.execute("UPDATE jobs SET cancel_requested=1 WHERE id='prepare-log'")
        assert tree.process.wait(timeout=35)==0
    finally:
        if tree.process.poll() is None:tree.terminate()
        tree.close()
    text=path.read_text(encoding='utf8',errors='replace')
    assert 'stage=input_preparation status=started' in text
    assert 'job_id=prepare-log attempt=1 dataset_id=dataset' in text
    assert re.search(r'stage=input_discovery status=(completed|failed) elapsed_s=\d+\.\d+',text)
    assert 'found_operations=1' in text and 'found_inode=1' in text and 'found_sys=1' in text
    assert 'filtered_files=1' in text
    if mode=='completed':
        stages=['input_discovery','input_identity','operation_sequence','scope_catalog','inode_mapping','input_registration']
        positions=[text.index('stage='+stage+' status=started') for stage in stages]
        assert positions==sorted(positions)
        assert 'stage=input_preparation status=completed elapsed_s=' in text
        assert 'stage=input_registration status=completed' in text
    else:
        assert 'error_code='+mode in text
        status='cancelled' if mode=='cancelled' else 'failed'
        assert 'stage=input_preparation status='+status in text
    with store.db() as db:
        row=db.execute("SELECT status FROM jobs WHERE id='prepare-log'").fetchone()
    assert row['status']==('failed' if mode=='file_limit_exceeded' else mode)
