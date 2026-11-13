from contextlib import contextmanager, nullcontext
from copy import deepcopy
import hashlib
import json
from pathlib import Path

import pytest

from perfsage import native_unit, report_recovery
from perfsage.vnext import native_checkpoints as checkpoints, native_execution as execution
from test_native_execution_n01 import _job, _outcome


def test_native_checkpoint_writes_payload_once_before_gate_without_readback(tmp_path,monkeypatch):
    request=_job()['request'];outcome=_outcome(request)
    outcome['analysis']['evidence']=['中文证据'*20000]*3
    expected=checkpoints._encode(outcome)
    inside=[False];writes=[];original=report_recovery.os.fdopen
    class Writer:
        def __init__(self,stream):self.stream=stream
        def __getattr__(self,key):return getattr(self.stream,key)
        def __enter__(self):return self
        def __exit__(self,*args):self.stream.close()
        def write(self,data):
            assert not inside[0], 'large payload was written under the publication gate'
            writes.append(len(data));return self.stream.write(data)
        def read(self,*args):pytest.fail('a prepared checkpoint must not be copied back')
    monkeypatch.setattr(report_recovery.os,'fdopen',lambda fd,mode,**kwargs:
        Writer(original(fd,mode,**kwargs)) if mode=='w+b' else original(fd,mode,**kwargs))
    @contextmanager
    def gate():
        assert not (tmp_path/'unit.json').exists()
        inside[0]=True
        try:yield
        finally:inside[0]=False
    reference=checkpoints._save_outcome(tmp_path,request,outcome,gate,lambda:False)
    # The small reference is now also prepared outside the fence. Account for
    # every byte of both final files, retaining the no-copy/no-readback check.
    reference_path=tmp_path/'unit.reference.json'
    assert sum(writes)==len(expected)+reference_path.stat().st_size and max(writes)<=65536
    assert json.loads(reference_path.read_text(encoding='utf8'))==reference
    assert (tmp_path/'unit.json').read_bytes()==expected
    assert reference['bytes']==len(expected) and reference['sha256']==hashlib.sha256(expected).hexdigest()
    assert checkpoints._load_outcome(reference)==outcome
    assert not list(tmp_path.glob('*.tmp'))


@pytest.mark.parametrize('status,eligible',[('succeeded',[]),('succeeded',['obs']),('partial',['obs']),('failed',[])])
def test_only_execution_diagnostics_are_omitted_and_recovery_is_complete(tmp_path,status,eligible):
    request=_job()['request'];outcome=_outcome(request,status)
    outcome['diagnostics']={'measurements':['runtime-only'*1000]}
    outcome['extension']={'future':'keep'}
    outcome['continuation'].update(assets=[{'source_id':'s','path':'recovery.psfacts'}],population={'used':True})
    outcome['continuation']['investigation'].update(eligible_observation_ids=eligible,dependency_queries={'obs':{'frontier':[1]}})
    before=deepcopy(outcome)
    reference=checkpoints._save_outcome(tmp_path,request,outcome,nullcontext,lambda:False)
    saved=checkpoints._load_outcome(reference)
    assert 'diagnostics' not in saved
    assert saved=={key:value for key,value in outcome.items() if key!='diagnostics'}
    assert reference['continuation_observation_ids']==eligible
    assert checkpoints._resume_state(reference)==dict(previous=outcome['continuation'],completed_analysis=outcome['analysis'])
    assert outcome==before


def test_legacy_complete_outcome_is_still_readable(tmp_path):
    request=_job()['request'];outcome=_outcome(request);outcome['diagnostics']={'legacy':True}
    reference=checkpoints._save_outcome(tmp_path,request,outcome,nullcontext,lambda:False)
    raw=checkpoints._encode(outcome);(tmp_path/'unit.json').write_bytes(raw)
    reference.update(bytes=len(raw),sha256=hashlib.sha256(raw).hexdigest())
    assert checkpoints._load_outcome(reference)==outcome


@pytest.mark.parametrize('failure',['encoding','continuation','cancelled','gate'])
def test_failed_preparation_keeps_previous_checkpoint_and_removes_private_file(tmp_path,failure):
    request=_job()['request'];outcome=_outcome(request)
    target=tmp_path/'unit.json';target.write_bytes(b'previous')
    if failure=='encoding':outcome['analysis']['invalid']=object()
    if failure=='continuation':outcome['continuation']=None
    @contextmanager
    def gate():
        if failure=='gate':raise RuntimeError('owner changed')
        yield
    with pytest.raises((TypeError,native_unit.NativeUnitRejected,native_unit.NativeUnitCancelled,RuntimeError)):
        checkpoints._save_outcome(tmp_path,request,outcome,gate,lambda:failure=='cancelled')
    assert target.read_bytes()==b'previous' and not list(tmp_path.glob('*.tmp'))
    assert not (tmp_path/'unit.reference.json').exists()


def test_first_and_replayed_callbacks_receive_the_same_durable_fields(tmp_path,monkeypatch):
    monkeypatch.setattr(execution,'prepare_sources',lambda *args,**kwargs:([dict(source_id='s',path='prepared')],[]))
    monkeypatch.setattr(execution,'release_sources',lambda *args:None)
    monkeypatch.setattr(execution,'_source_snapshot_error',lambda source:None)
    calls=[];callbacks=[]
    def execute(request,**kwargs):
        calls.append(True);outcome=_outcome(request);outcome['diagnostics']={'runtime':True};return outcome
    monkeypatch.setattr(native_unit,'execute',execute)
    for resume in (False,True):
        execution._execute_jobs(tmp_path,[_job()],dict(budgets=dict(max_trace_bytes=1024)),2,
            nullcontext,lambda:False,resume=resume,on_unit=lambda job,outcome:callbacks.append(outcome))
    assert len(calls)==1 and len(callbacks)==2 and callbacks[0]==callbacks[1]
    assert 'diagnostics' not in callbacks[0]


def test_committed_reference_callback_avoids_readback_and_replays_after_callback_failure(tmp_path,monkeypatch):
    monkeypatch.setattr(execution,'prepare_sources',lambda *a,**k:([dict(source_id='s',path='prepared')],[]))
    monkeypatch.setattr(execution,'release_sources',lambda *a:None)
    monkeypatch.setattr(execution,'_source_snapshot_error',lambda source:None)
    calls=[];references=[]
    def compute(request,**kwargs):calls.append(True);return _outcome(request)
    monkeypatch.setattr(native_unit,'execute',compute)
    monkeypatch.setattr(execution,'_load_outcome',lambda *a,**k:pytest.fail('reference callback must not reread the complete outcome'))
    def committed(job,reference):
        assert Path(reference['path']).is_file()
        references.append(reference)
        if len(references)==1:raise RuntimeError('owner lost after native commit')
    config=dict(budgets=dict(max_trace_bytes=1024))
    with pytest.raises(RuntimeError,match='owner lost'):
        execution._execute_jobs(tmp_path,[_job()],config,1,nullcontext,lambda:False,
            resume=False,on_checkpoint=committed)
    result=execution._execute_jobs(tmp_path,[_job()],config,1,nullcontext,lambda:False,
        resume=True,on_checkpoint=committed)
    assert len(calls)==1 and references[0]==references[1]==result[0]


@pytest.mark.parametrize('failures',[2,6])
def test_prepared_commit_keeps_existing_windows_retry_policy(tmp_path,monkeypatch,failures):
    target=tmp_path/'receipt';target.write_bytes(b'old');original=report_recovery.os.replace;calls=[]
    def replace(source,destination):
        assert target.read_bytes()==b'old';calls.append(1)
        if len(calls)<=failures:
            error=PermissionError('sharing denied');error.winerror=32;raise error
        original(source,destination)
    monkeypatch.setattr(report_recovery.os,'replace',replace)
    monkeypatch.setattr(report_recovery.time,'sleep',lambda seconds:None)
    def commit():
        with report_recovery.staged_binary(target) as (stream,publish):
            stream.write(b'new');publish()
    if failures==6:
        with pytest.raises(PermissionError):commit()
        assert target.read_bytes()==b'old'
    else:
        commit();assert target.read_bytes()==b'new'
    assert len(calls)==min(failures+1,6) and not list(tmp_path.glob('*.tmp'))
