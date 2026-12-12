"""Fault classification at file locks, converted artifacts and frame replay."""
from contextlib import nullcontext
import errno
import os
from pathlib import Path
import sqlite3
import subprocess
import sys

import pytest

from perfsage.vnext import task_publication as publication, trace_converter as conversion
from perfsage.vnext import completed_frames as frames, frame_card_records, native_execution
from perfsage.native_unit import NativeUnitRejected
from test_completed_frames_concurrency import case
from test_remaining_input_reuse import converter


@pytest.mark.parametrize('code',[errno.EIO,errno.EBADF])
@pytest.mark.parametrize('kind',['publication','pool','parser'])
def test_lock_permanent_error_is_not_contention(tmp_path,monkeypatch,code,kind):
    from perfsage import codrax_capacity,parse_admission
    if os.name=='nt':
        import msvcrt as lock
        operation='locking'
    else:
        import fcntl as lock
        operation='flock'
    calls=[]
    def fail(*args):
        calls.append(args)
        raise OSError(code,'injected lock error')
    monkeypatch.setattr(lock,operation,fail)
    monkeypatch.setattr(publication,'sleep',lambda _:pytest.fail('unexpected retry'))
    monkeypatch.setattr(parse_admission.time,'sleep',lambda _:pytest.fail('unexpected retry'))
    if kind=='pool':
        gate=codrax_capacity.endpoint_pool_slot([dict(path='test')],directory=tmp_path,deep=True)
    elif kind=='parser':
        gate=parse_admission.admit(__file__,dict(directory=tmp_path,slots=1))
    else:
        gate=publication.PublicationGate(tmp_path,'unit').hold()
    with pytest.raises(OSError) as error:
        with gate:pytest.fail('unexpected grant')
    assert error.value.errno==code and len(calls)==1


def test_parser_later_lock_error_releases_earlier_slot(tmp_path,monkeypatch):
    from perfsage import parse_admission
    slots=[]
    def probe(path):
        if path.name=='1.lock':raise OSError(errno.EIO,'slot device error')
        slots.append(publication.open_slot(path))
        return slots[-1]
    monkeypatch.setattr(parse_admission,'open_slot',probe)
    with pytest.raises(OSError,match='slot device error'):
        with parse_admission.admit(__file__,dict(directory=tmp_path,slots=2)):
            pytest.fail('unexpected grant')
    assert len(slots)==2 and all(slot.closed for slot in slots)


def test_lock_process_contention_and_release(tmp_path):
    gate=publication.PublicationGate(tmp_path,'unit')
    script="""from perfsage.vnext.task_publication import PublicationGate
import sys
with PublicationGate(sys.argv[1],'unit').hold():
    print('ready',flush=True)
    sys.stdin.readline()
"""
    env=dict(os.environ,PYTHONPATH=str(Path(publication.__file__).resolve().parents[2]))
    with subprocess.Popen([sys.executable,'-B','-c',script,str(tmp_path)],env=env,
                          stdin=subprocess.PIPE,stdout=subprocess.PIPE,text=True) as child:
        try:
            assert child.stdout.readline().strip()=='ready'
            with pytest.raises(TimeoutError,match='publication lock timed out') as error:
                with gate.hold(timeout_seconds=0):pytest.fail('unexpected grant')
            assert isinstance(error.value.__cause__,OSError)
        finally:
            child.communicate('\n',timeout=15)
    with gate.hold(timeout_seconds=0),gate.hold(timeout_seconds=0):
        assert child.returncode==0


@pytest.mark.parametrize('fault',['read','metadata','stat','budget','bug'])
def test_cache_failure_keeps_artifact_and_receipt(tmp_path,monkeypatch,fault):
    source,config,calls=converter(tmp_path)
    args=(source,'a'*64,config,tmp_path/'converted')
    output=Path(conversion.convert(*args,1048576)['path'])
    receipt=output.with_name(output.name+'.metadata.json')
    original=(output.read_bytes(),receipt.read_bytes())
    method='stat' if fault=='stat' else 'open'
    base=getattr(Path,method)
    target=Path(conversion._native_path(receipt)) if fault=='metadata' else output
    failure={'stat':OSError(errno.EIO,'device failed'),'bug':RuntimeError('bug'),
             'budget':ValueError('budget')}.get(fault,PermissionError('denied'))
    def inject(path,*a,**kw):
        if path==target and fault!='budget':raise failure
        return base(path,*a,**kw)
    with monkeypatch.context() as m:
        m.setattr(Path,method,inject)
        m.setattr(conversion.subprocess,'Popen',lambda *a,**kw:pytest.fail('unexpected conversion'))
        with pytest.raises(type(failure)) as error:
            conversion.convert(*args,source.stat().st_size if fault=='budget' else 1048576)
        if fault!='budget':assert error.value is failure
    assert (output.read_bytes(),receipt.read_bytes())==original and calls.read_text()=='1'


def test_conversion_rebuild_publishes_only_verified_output(tmp_path,monkeypatch):
    source,config,calls=converter(tmp_path)
    args=(source,'a'*64,config,tmp_path/'converted',1048576)
    output=Path(conversion.convert(*args)['path'])
    receipt=output.with_name(output.name+'.metadata.json')
    output.write_bytes(b'')
    script=Path(config['args'][0])
    valid=script.read_bytes()
    script.write_text("import sys;open(sys.argv[2],'wb').write(b'invalid')")
    with pytest.raises(ValueError,match='no supported ftrace'):
        conversion.convert(*args)
    assert output.read_bytes()==b'' and receipt.exists()
    script.write_bytes(valid)
    with monkeypatch.context() as m:
        def fail(*args):raise OSError('receipt failure')
        m.setattr(conversion,'atomic_json',fail)
        with pytest.raises(OSError,match='receipt failure'):conversion.convert(*args)
    assert output.stat().st_size and not receipt.exists()
    assert conversion.convert(*args)['cache_hit'] and calls.read_text()=='11'


@pytest.mark.parametrize('route',['local','shared','version','callback','changed'])
def test_complete_replay_scans_once_and_skips_tokens(tmp_path,monkeypatch,route):
    from types import SimpleNamespace
    request,outcome=case(0)
    source=dict(source_id='s',status='observed',path=__file__)
    lifecycle=None
    if route=='version':
        source['acquisition_ref']='download'
        def prefetch(jobs,workers,check,needed):
            assert not needed(jobs[0])
            return nullcontext()
        lifecycle=SimpleNamespace(prefetch=prefetch,residency_limit=1<<30)
    elif route!='local':
        source['file_identity']=dict(kind='immutable_shared/1')
    request.update(kind='trace',final_frame_results=True,frame_cards_only=True,continuation={},
                   manifest=dict(run_id='r',sources=[source]))
    for row in outcome['analysis']['findings']:
        row.update(source_id='s',thread_id=2,start_ns=1,end_ns=2)
    expected=frames.save(tmp_path,request,outcome,nullcontext,lambda:False)
    reads=[];callbacks=[]
    original=frames.load
    def observed(*args,**kw):
        reads.append(1)
        return original(*args,**kw)
    monkeypatch.setattr(frames,'load',observed)
    monkeypatch.setattr(frame_card_records,'resume_row',lambda *a:pytest.fail('unused token'))
    if route=='changed':
        from perfsage.vnext import case_working_set
        original_init=case_working_set.WorkingSetPrefetch.__init__
        def replace_after_check(self,*args,**kwargs):
            original_init(self,*args,**kwargs)
            outcome['analysis']['updated']=True
            expected.update(frames.save(tmp_path,request,outcome,nullcontext,lambda:False))
        monkeypatch.setattr(case_working_set.WorkingSetPrefetch,'__init__',replace_after_check)
    job=dict(request=request,batch=dict(sources=[source]))
    callback=(lambda job,result:callbacks.append(result)) if route=='callback' else None
    result=native_execution._execute_jobs(tmp_path,[job],{},1,nullcontext,lambda:False,
        resume=True,parallel=False,lifecycle=lifecycle,on_unit=callback)
    assert result==[expected]
    assert callbacks==([outcome] if callback else [])
    assert len(reads)==(2 if route in ('changed','callback') else 1)


@pytest.mark.parametrize('partial',['unfinished','missing_header','missing_row'])
def test_partial_replay_only_materializes_tokens_at_compute(tmp_path,partial):
    request,outcome=case(0)
    request.update(frame_cards_only=True,manifest=dict(sources=[dict(source_id='s')]))
    first,second=outcome['analysis']['findings']
    for row in (first,second):row.update(source_id='s',thread_id=2,start_ns=1,end_ns=2)
    if partial=='unfinished':second['frame_result_complete']=False
    ref=frames.save(tmp_path,request,outcome,nullcontext,lambda:False)
    with sqlite3.connect(ref['path']) as db:
        if partial=='missing_header':db.execute('DELETE FROM completed_unit')
        if partial=='missing_row':db.execute('DELETE FROM frame_result WHERE ordinal=1')
    db.close()
    assert frames.load(tmp_path,request,tokens='none')==(None,[])
    complete,tokens=frames.load(tmp_path,request,tokens='partial')
    assert complete is None
    assert [token['completed_result_payload'] for token in tokens]==(
        [first,second] if partial=='missing_header' else [first])
    assert frames.load(tmp_path,request)==(None,tokens)


def test_corrupt_partial_rejected_even_during_prefetch(tmp_path):
    request,outcome=case(0)
    ref=frames.save(tmp_path,request,outcome,nullcontext,lambda:False)
    with sqlite3.connect(ref['path']) as db:
        db.execute('DELETE FROM completed_unit')
        db.execute("UPDATE frame_result SET data='{}'")
    db.close()
    with pytest.raises(NativeUnitRejected,match='checksum'):
        frames.load(tmp_path,request,tokens='none')


@pytest.mark.parametrize('damaged',[False,True])
def test_bad_receipt_only_rebuilds_invalid_content(tmp_path,damaged):
    source,config,calls=converter(tmp_path)
    args=(source,'a'*64,config,tmp_path/'converted',1048576)
    original=conversion.convert(*args)
    output=Path(original['path'])
    output.with_name(output.name+'.metadata.json').write_text('{')
    if damaged:output.write_bytes(b'\x00invalid')
    result=conversion.convert(*args)
    assert result['cache_hit']==(not damaged)
    assert result['sha256']==original['sha256']
    assert calls.read_text()==('11' if damaged else '1')
