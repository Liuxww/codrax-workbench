"""Real working-copy IO; synthetic input, explicit native-vs-orchestration checks."""
from contextlib import nullcontext
from pathlib import Path
from threading import Barrier, Event, Lock
import time
import pytest

from perfsage.source_identity import immutable_identity, fingerprint
from perfsage.vnext import case_working_set as copies
from perfsage.vnext import native_execution as execution
from perfsage.vnext.source_preparation import prepare_sources
from test_native_execution_n01 import _outcome
from test_native_unit_sources_production import TRACE


def jobs(root,count=4,files=1):
    root.mkdir()
    result=[]
    for unit in range(count):
        sources=[]
        for i in range(files):
            path=root/f'{unit}-{i}.ftrace';path.write_text(TRACE,encoding='utf-8')
            identity=immutable_identity(path,'shared',fingerprint(path.stat()))
            sources.append(dict(source_id=f's{unit}-{i}',path=str(path),size_bytes=path.stat().st_size,
                format='text_ftrace',sha256=identity['key'],file_identity=identity,side='target',status='observed'))
        manifest=dict(run_id='run',config={},sources=sources,metrics=[],local_scopes=[])
        request=execution._request(manifest,f'u{unit}','fp',dict(abi=1,artifact_sha256='a'*64))
        result.append(dict(batch=dict(sources=sources),request=request))
    return result


def wait_ready(owner,job):
    deadline=time.monotonic()+10
    while not owner.ready(job):
        assert time.monotonic()<deadline,'copy did not complete'
        time.sleep(.01)


def test_prefetch_interleaves_mounts_across_units_without_reordering_compute(tmp_path,monkeypatch):
    planned=jobs(tmp_path/'shared',16,8);run=tmp_path/'run';run.mkdir()
    order=[id(job) for job in planned]
    for index,job in enumerate(planned):
        for source in job['batch']['sources']:source['file_identity']['fingerprint'][0]=100+index//4
    release=Event();full=Event();lock=Lock();active={100+i:0 for i in range(4)}
    def blocked(root,batch,unit,source,*args):
        device=source['file_identity']['fingerprint'][0]
        with lock:
            active[device]+=1
            if all(count==8 for count in active.values()):full.set()
        assert release.wait(8)
        return source
    monkeypatch.setattr(copies,'_stage_source',blocked)
    with copies.WorkingSetPrefetch(run,planned,4,lambda:None,lambda job:True) as owner:
        try:
            assert full.wait(3),'the four-unit prefetch window must reach all four mounts'
            assert id(planned[0]) in owner.states,'keep the ordered head in the prefetch frontier'
            assert len(owner.states)==4
        finally:release.set()
    assert [id(job) for job in planned]==order


@pytest.mark.parametrize('mounts',[2,4])
def test_multiple_mounts_copy_concurrently_with_eight_turns_each(tmp_path,monkeypatch,mounts):
    planned=jobs(tmp_path/'shared',2,8*mounts);run=tmp_path/'run';run.mkdir()
    # The first mount is queued first. It must not occupy the second mount's
    # threads while all its copies are blocked on slow IO.
    for job in planned:
        for i,source in enumerate(job['batch']['sources']):
            source['file_identity']['fingerprint'][0]=100+i//8
    lock=Lock();release=Event();full=Event();active={100+i:0 for i in range(mounts)};peaks=dict(active)
    def blocked(root,batch,unit,source,*args):
        device=source['file_identity']['fingerprint'][0]
        with lock:
            active[device]+=1;peaks[device]=max(peaks[device],active[device])
            if sum(active.values())==8*mounts:full.set()
        try:
            assert release.wait(8)
            return source
        finally:
            with lock:active[device]-=1
    monkeypatch.setattr(copies,'_stage_source',blocked)
    with copies.WorkingSetPrefetch(run,planned,2,lambda:None,lambda job:True) as owner:
        try:assert full.wait(4),'multiple mounts must provide more than eight copy turns'
        finally:release.set()
        for job in planned:wait_ready(owner,job)
    assert peaks=={100+i:8 for i in range(mounts)}


@pytest.mark.parametrize('lanes,files',[(1,8),(8,1)])
def test_eight_real_copy_workers_with_bounded_lookahead(tmp_path,monkeypatch,lanes,files):
    planned=jobs(tmp_path/'shared',4*lanes,files);run=tmp_path/'run';run.mkdir()
    original=copies._stage_source;barrier=Barrier(8);lock=Lock();active=peak=started=0
    def observed(*args):
        nonlocal active,peak,started
        with lock:active+=1;peak=max(peak,active);started+=1;first=started<=8
        try:
            if first:barrier.wait(timeout=10)
            return original(*args)
        finally:
            with lock:active-=1
    monkeypatch.setattr(copies,'_stage_source',observed)
    width=lanes
    with copies.WorkingSetPrefetch(run,planned,lanes,lambda:None,lambda job:True) as owner:
        for job in planned[:width]:wait_ready(owner,job)
        assert peak==8 and len(owner.states)==width
        assert not (run/f'case-inputs/u{width}').exists()
        rows=owner.acquired_job(planned[0])
        assert owner.contains(planned[0]['batch']['sources'])
        assert owner.acquired(planned[0]['batch']['sources'])==rows
        assert all(Path(row['path']).read_text(encoding='utf-8')==TRACE for row in rows)
        copies.release_batch(run,'u0',rows,{})
        owner.release(planned[0]);wait_ready(owner,planned[width])
        assert not (run/'case-inputs/u0').exists() and not (run/f'case-inputs/u{width+1}').exists()
    assert not list((run/'case-inputs').glob('*/**/*.ftrace'))
    assert len(list((tmp_path/'shared').glob('*.ftrace')))==4*lanes*files


def test_cifs_aliases_use_the_same_pool(tmp_path,monkeypatch):
    from types import SimpleNamespace
    mountinfo = (
        '22 1 0:71 / /mnt/203 rw - cifs //203/traces rw,addr=7.1.2.203\n'
        '23 1 0:72 / /mnt/7.1.2.203 rw - smb3 //7.1.2.203/traces rw,addr=7.1.2.203\n'
        '24 1 0:73 / /mnt/204 rw - cifs //204/traces rw,addr=7.1.2.204\n'
        '25 1 0:74 / /data rw - ext4 /dev/data rw\n'
    )
    planned=jobs(tmp_path/'shared',1,4);run=tmp_path/'run';run.mkdir()
    monkeypatch.setattr(copies, 'os', SimpleNamespace(name='posix', makedev=lambda major, minor: minor))
    monkeypatch.setattr(Path, 'read_text', lambda *args, **kwargs: mountinfo)
    for device, source in zip((71,72,73,74),planned[0]['batch']['sources']):
        source['file_identity']['fingerprint'][0]=device
    monkeypatch.setattr(copies, '_stage_source', lambda root,batch,unit,source,*args: source)
    with copies.WorkingSetPrefetch(run,planned,1,lambda:None,lambda job:True) as owner:
        keys=[copies._mount_key(source,owner.servers) for source in planned[0]['batch']['sources']]
        assert keys==[('cifs','7.1.2.203'),('cifs','7.1.2.203'),('cifs','7.1.2.204'),('device',74)]
        assert len(owner.copy_pools)==3
        wait_ready(owner,planned[0])


def test_ordered_consumers_keep_the_next_unit_in_the_copy_frontier(tmp_path):
    planned=jobs(tmp_path/'shared',4);run=tmp_path/'run';run.mkdir()
    for device,job in zip((17,17,18,19),planned):
        job['batch']['sources'][0]['file_identity']['fingerprint'][0]=device
    with copies.WorkingSetPrefetch(run,planned,2,lambda:None,lambda job:True,ordered=True) as owner:
        wait_ready(owner,planned[0]);wait_ready(owner,planned[1])
        assert not owner.ready(planned[2])
        owner.release(planned[0]);wait_ready(owner,planned[2])


def test_prefetched_copy_is_reused_without_comparing_original_contents(tmp_path):
    planned=jobs(tmp_path/'shared',2);run=tmp_path/'run';run.mkdir()
    with copies.WorkingSetPrefetch(run,planned,2,lambda:None,lambda job:True) as owner:
        wait_ready(owner,planned[0]);wait_ready(owner,planned[1])
        Path(planned[0]['batch']['sources'][0]['path']).write_bytes(b'changed')
        acquired=owner.acquired_job(planned[0])[0]
        assert acquired['status']=='observed'
        assert Path(acquired['path']).read_text(encoding='utf8')==TRACE
        owner.release(planned[1])  # A checkpoint may become reusable after read-ahead.
        assert not (run/'case-inputs/u1').exists()
    assert (run/'case-inputs/u0').exists()  # Claimed bytes remain until checkpoint commit.


def test_cancel_drains_copy_workers_before_removing_unconsumed_data(tmp_path,monkeypatch):
    planned=jobs(tmp_path/'shared',2,8);run=tmp_path/'run';run.mkdir()
    entered=Event();stop=Event();original=copies._stage_source
    def slow(*args):
        entered.set();assert stop.wait(10)
        return original(*args)
    monkeypatch.setattr(copies,'_stage_source',slow)
    with copies.WorkingSetPrefetch(run,planned,1,lambda:None,lambda job:True):
        assert entered.wait(5)
        stop.set()
    assert not list((run/'case-inputs').glob('*/**/*.copying'))
    assert not list((run/'case-inputs').glob('*/**/*.ftrace'))


@pytest.mark.parametrize('separate_disk',[False,True])
def test_production_scheduler_limits_serial_prefetch_and_deletes_completed_units(tmp_path,monkeypatch,separate_disk):
    import json
    import shutil
    from perfsage import native_unit
    planned=jobs(tmp_path/'shared',3);run=tmp_path/'run';run.mkdir()
    storage={'shared_traces':str(tmp_path/'copy-disk')} if separate_disk else {}
    (run/'import.json').write_text(json.dumps({'_runtime_storage':storage}),encoding='utf-8')
    directory=copies.artifact_directory(run,'case-inputs')
    if separate_disk:assert tmp_path/'copy-disk' in directory.parents
    disk_usage=shutil.disk_usage;measured=[]
    def measure(path):
        measured.append(Path(path))
        return disk_usage(path)
    monkeypatch.setattr(shutil,'disk_usage',measure)
    successor=Event();original=copies._stage_source
    def copied(*args):
        result=original(*args)
        if args[2]=='u1':successor.set()
        return result
    monkeypatch.setattr(copies,'_stage_source',copied)
    def kernel(request,**kwargs):
        if request['unit_identity']=='u0':
            assert not successor.is_set()
            assert not (directory/'u1').exists()
            assert not (directory/'u2').exists()
        assert all(directory in Path(asset['path']).parents for asset in request['input_assets'])
        assert request['execution_slots']==1
        return _outcome(request)
    monkeypatch.setattr(native_unit,'execute',kernel)
    result=execution._execute_jobs(run,planned,dict(budgets=dict(max_trace_bytes=1024*1024)),1,
        nullcontext,lambda:False,resume=False)
    assert len(result)==3
    assert directory in measured
    assert not list(directory.glob('*/**/*.ftrace'))
    if separate_disk:assert not (run/'case-inputs').exists()


def test_staged_window_read_does_not_wait_for_compute_admission(tmp_path,monkeypatch):
    from perfsage import native_unit
    from perfsage.vnext import source_preparation

    planned=jobs(tmp_path/'shared',2);run=tmp_path/'run';run.mkdir()
    read_started=Event();successor_entered_compute=Event()
    read=source_preparation.read_window_inputs

    def delayed(sources,assets,**options):
        if sources[0]['source_id']=='s0-0':
            read_started.set()
            assert successor_entered_compute.wait(10)
        return read(sources,assets,**options)

    def compute(request,*,cancelled,window_inputs):
        assert window_inputs[0] is not None
        if request['unit_identity']=='u1':
            assert read_started.wait(10)
            successor_entered_compute.set()
        return _outcome(request)

    monkeypatch.setattr(source_preparation,'read_window_inputs',delayed)
    monkeypatch.setattr(native_unit,'execute',compute)
    result=execution._execute_jobs(run,planned,dict(budgets=dict(max_trace_bytes=1024*1024),frame_fact_window_ms=200),
        2,nullcontext,lambda:False,resume=False)
    assert len(result)==2


def test_reusable_units_do_not_create_an_external_copy_directory(tmp_path):
    import json
    planned=jobs(tmp_path/'shared',1);run=tmp_path/'run';run.mkdir()
    external=tmp_path/'copy-disk'
    (run/'import.json').write_text(json.dumps({'_runtime_storage':{'shared_traces':str(external)}}))
    with copies.WorkingSetPrefetch(run,planned,1,lambda:None,lambda job:False) as owner:
        assert owner.ready(planned[0])
    assert not external.exists()


def semantic_analysis(result):
    analysis=result['analysis']
    for finding in analysis['findings']:
        for record in (finding,finding.get('result',{})):
            measurements=record.get('resource_context',{}).get('resource_measurements',{})
            measurements.get('runnable_contention',{}).pop('elapsed_ns',None)
    return analysis


@pytest.mark.parametrize('format,split',[('text',1),('text',73),('text',4096),('sys',23)])
@pytest.mark.parametrize('window',[None,200,500])
def test_block_input_preserves_lines_pages_and_frame_results(tmp_path,format,split,window):
    from contextlib import ExitStack
    from perfsage import native_unit
    if format=='text':
        from test_native_text_window_facts import request
    else:
        from test_native_window_facts import request
        from perfsage.sys_trace import FILE_HEADER,SEGMENT_HEADER

    value=request(tmp_path,True,False) if format=='text' else request(tmp_path,True)
    value.update(frame_fact_window_ms=window,execution_slots=2)
    paths=[]
    for asset in value['input_assets']:
        path=Path(asset['path'])
        data=path.read_bytes()
        if format=='text':
            data=data.replace(b'\r\n',b'\n').rstrip(b'\n').replace(b'\n',b'\r\n')
            lines,remainder=divmod(4*1024*1024-split,8192)
            padding=(b'#'+b' '*8189+b'\r\n')*lines
            if remainder:padding+=b'#'+b' '*(remainder-3)+b'\r\n'
            data=padding+data
        else:
            # Force a raw page across a block boundary, then evict it before
            # the timestamp merge consumes its first event.
            pos=FILE_HEADER.size
            while True:
                kind,length=SEGMENT_HEADER.unpack_from(data,pos)
                pos+=SEGMENT_HEADER.size
                if kind==4:break
                pos+=length
            padding=256*1024-split-pos-SEGMENT_HEADER.size
            empty=5*1024*1024
            data=(data[:FILE_HEADER.size]+SEGMENT_HEADER.pack(32,padding)+bytes(padding)+
                  data[FILE_HEADER.size:]+SEGMENT_HEADER.pack(4,empty)+bytes(empty))
        path.write_bytes(data)
        paths.append(path)
    expected=semantic_analysis(native_unit.execute(value))
    assert expected['status']=='succeeded' and expected['findings']
    with ExitStack() as lease:
        inputs=native_unit.ConsumableInputs()
        for path in paths:
            moved=path.rename(path.with_suffix('.opened'))
            stream=lease.enter_context(moved.open('rb',buffering=0))
            inputs.append(native_unit.BlockInput(stream,moved.stat().st_size))
        actual=semantic_analysis(native_unit.execute(value,window_inputs=inputs))
        assert not inputs
    assert actual==expected


@pytest.mark.parametrize('window',[None,200,500])
def test_block_input_cancel_and_retry(tmp_path,window):
    from perfsage import native_unit
    from test_native_text_window_facts import request
    value=request(tmp_path,False,False)
    value['frame_fact_window_ms']=window
    path=Path(value['input_assets'][0]['path'])
    with path.open('rb',buffering=0) as stream:
        inputs=native_unit.ConsumableInputs([native_unit.BlockInput(stream,path.stat().st_size)])
        with pytest.raises(native_unit.NativeUnitCancelled):
            native_unit.execute(value,window_inputs=inputs,cancelled=lambda:True)
        assert stream.tell()==0
        retry=native_unit.ConsumableInputs([native_unit.BlockInput(stream,path.stat().st_size)])
        assert native_unit.execute(value,window_inputs=retry)['analysis']['status']=='succeeded'
        assert not retry


@pytest.mark.parametrize('window',[200,500])
def test_text_replay_coalesces_selected_spans_around_a_gap(tmp_path,window):
    from perfsage import native_unit
    from test_native_text_window_facts import request
    value=request(tmp_path,False,False)
    value['frame_fact_window_ms']=window
    path=Path(value['input_assets'][0]['path'])
    # The limit ends exactly on the first span boundary. Its lookahead
    # crosses into the next span, followed by a long out-of-window gap.
    limit=b'worker-8 [000] .... 0.001001: cpu_frequency_limits: min=500 max=1000 cpu_id=4\n'
    clock=b'worker-8 [000] .... 0.001003: clock_set_rate: ipafreq_c1 state=1000 cpu_id=1\n'
    gap=b'worker-8 [000] .... 0.002000: vendor_probe: payload='+b'a'*1024+b'\r\n'
    prefix=b'#'+b' '*(16384-len(limit)-2)+b'\n'+limit+clock
    path.write_bytes(prefix+gap*160+path.read_bytes())
    expected=semantic_analysis(native_unit.execute(value))
    assert expected['status']=='succeeded' and expected['findings']
    with path.open('rb',buffering=0) as stream:
        inputs=native_unit.ConsumableInputs([native_unit.BlockInput(stream,path.stat().st_size)])
        actual=semantic_analysis(native_unit.execute(value,window_inputs=inputs))
    assert actual==expected


@pytest.mark.parametrize('shared,window',[(False,None),(True,None),(False,200),(True,200),(False,500)])
def test_large_text_production_input_lifetime(tmp_path,monkeypatch,shared,window):
    from perfsage import native_unit
    from perfsage.source_identity import KIND,LOCAL_KIND
    from test_native_text_window_facts import request
    data=request(tmp_path,False,False)
    data.pop('input_assets')
    data['frame_fact_window_ms']=window
    sources=data['manifest']['sources']
    source,=sources
    path=Path(source['path'])
    path.write_bytes((b'#'+b' '*8190+b'\n')*1024+path.read_bytes())
    identity=immutable_identity(path,'input',fingerprint(path.stat()),kind=KIND if shared else LOCAL_KIND)
    source.update(file_identity=identity,size_bytes=path.stat().st_size,sha256=identity['key'])
    config=data['manifest']['config']
    run=tmp_path/'run';run.mkdir()
    original=native_unit.execute
    opened=[]
    def checked(value,*,cancelled,window_inputs,**options):
        item,=window_inputs
        if shared:
            assert len(item)==source['size_bytes']
            path.unlink()
        else:
            assert isinstance(item,native_unit.BlockInput)
            opened.append(item.stream)
        outcome=original(value,cancelled=cancelled,window_inputs=window_inputs,**options)
        assert not window_inputs
        return outcome
    monkeypatch.setattr(native_unit,'execute',checked)
    refs=execution._execute_jobs(run,[dict(request=data,batch=dict(sources=sources))],
        config,1,nullcontext,lambda:False,resume=False)
    assert refs[0]['frames']>0
    if not shared:assert len(opened)==1 and opened[0].closed


@pytest.mark.parametrize('window',[None,200,500])
def test_large_text_lease_and_short_read(tmp_path,window):
    from contextlib import ExitStack
    from perfsage import native_unit
    from perfsage.vnext.source_preparation import read_window_inputs
    from test_native_text_window_facts import request
    value=request(tmp_path,False,False)
    value['frame_fact_window_ms']=window
    path=Path(value['input_assets'][0]['path'])
    size=9*1024*1024
    with path.open('ab') as f:f.truncate(size)
    with ExitStack() as lease:
        buffers=read_window_inputs(value['manifest']['sources'],value['input_assets'],
            reservation=size,max_trace_bytes=size,cancelled=lambda:False,stream_lease=lease)
        source,=buffers
        assert isinstance(source,native_unit.BlockInput)
        assert source.stream.tell()==0 and source.size==size
        path.write_bytes(b"")
        analysis=native_unit.execute(value,window_inputs=native_unit.ConsumableInputs(buffers))['analysis']
        assert analysis['status']=='failed'
        assert analysis['sources'][0]['status']=='failed'
        assert 'short sequential Trace read' in analysis['sources'][0]['error']
    assert source.stream.closed


@pytest.mark.parametrize('format',['text_ftrace','openharmony_sys'])
@pytest.mark.parametrize('window',[None,200])
def test_window_native_borrows_prepared_bytes_without_reopening_source(tmp_path,format,window):
    from perfsage import native_unit
    from perfsage.vnext.source_preparation import read_window_inputs

    if format=='text_ftrace':
        from test_native_text_window_facts import request
        value=request(tmp_path,True,False)
    else:
        from test_native_window_facts import request
        value=request(tmp_path,True)
    value.update(frame_fact_window_ms=window,execution_slots=2)
    baseline=semantic_analysis(native_unit.execute(value))
    assert baseline['status']=='succeeded'
    assets=value['input_assets']
    buffers=read_window_inputs(value['manifest']['sources'],assets,reservation=1024*1024,
                               max_trace_bytes=1024*1024,cancelled=lambda:False)
    assert all(buffer is not None for buffer in buffers)
    for asset in assets:Path(asset['path']).unlink()
    assert semantic_analysis(native_unit.execute(value,window_inputs=buffers))==baseline
    assert all(buffer is not None for buffer in buffers)
    notifications=[]
    class RecordedInputs(native_unit.ConsumableInputs):
        def consumed(self,index):
            super().consumed(index)
            notifications.append(index)
    count=len(buffers)
    private=RecordedInputs(buffers)
    buffers.clear()
    assert semantic_analysis(native_unit.execute(value,window_inputs=private))==baseline
    assert not private
    assert notifications[-1]==count
    released=list(range(count)) if window is None else []
    assert sorted(notifications[:-1])==released


def test_shared_input_budget_covers_reads_and_native_borrowing(tmp_path,monkeypatch):
    from perfsage import native_unit
    from perfsage.vnext import source_preparation
    from perfsage.workbench.compute_pool import ComputeClient, ComputePool

    planned=jobs(tmp_path/'shared',1)
    run=tmp_path/'run'
    run.mkdir()
    weight=planned[0]['batch']['sources'][0]['size_bytes']
    pool=ComputePool(1,input_capacity=weight)
    pool.start()
    pool.register('analysis',(1,'analysis'))
    pool.register('other',(2,'other'))
    analysis=ComputeClient(pool.address,'analysis',1)
    other=ComputeClient(pool.address,'other',1)
    read=source_preparation.read_window_inputs
    observed=[]

    def checked_read(*args,**kwargs):
        assert pool._call(lambda:pool.input_used)==weight
        assert pool._call(lambda:pool.compute.used)==0
        observed.append('read')
        return read(*args,**kwargs)

    def kernel(request,*,cancelled,window_inputs=None):
        observed.append('buffer' if window_inputs else 'mapping')
        if window_inputs:
            assert window_inputs[0] is not None
            with other.reserve_input(weight,lambda:None) as free:
                assert free==0
        return _outcome(request)

    def execute():
        return execution._execute_jobs(run,planned,dict(budgets=dict(max_trace_bytes=1024*1024),
            frame_fact_window_ms=200),1,nullcontext,lambda:False,resume=False,compute_admission=analysis)

    monkeypatch.setattr(source_preparation,'read_window_inputs',checked_read)
    monkeypatch.setattr(native_unit,'execute',kernel)
    try:
        assert len(execute())==1
        assert pool._call(lambda:pool.input_used)==0
        with other.reserve_input(weight,lambda:None) as retained:
            assert retained==weight
            assert len(execute())==1
        assert observed==['read','buffer','mapping']
        assert pool._call(lambda:pool.input_used)==0
    finally:
        pool.close()


@pytest.mark.parametrize('mode',['same_device','other_device','budget_denied','outgrown',
                                 'larger_fits','smaller_fits','local_cap'])
def test_direct_shared_snapshot_never_maps_the_original(tmp_path,monkeypatch,mode):
    from perfsage import native_unit
    from perfsage.workbench.compute_pool import ComputeClient, ComputePool
    from threading import current_thread
    from perfsage.vnext import source_preparation

    planned=jobs(tmp_path/'shared',1,2)
    job=planned[0];sources=job['batch']['sources']
    job['request'].update(final_frame_results=True)
    if mode=='other_device':
        sources[0]['file_identity']['fingerprint'][0]+=1
    if mode=='outgrown':
        with Path(sources[-1]['path']).open('ab') as f:f.write(b'additional bytes')
    if mode in ('larger_fits','smaller_fits','local_cap'):
        path=Path(sources[1]['path'])
        with path.open('ab') as f:f.write(b'additional bytes')
        identity=immutable_identity(path,'shared',fingerprint(path.stat()))
        sources[1].update(size_bytes=path.stat().st_size,file_identity=identity,sha256=identity['key'])
    kept={'outgrown':0,'larger_fits':1,'smaller_fits':0,'local_cap':1}.get(mode)
    run=tmp_path/'run';run.mkdir()
    weight=sum(s['size_bytes'] for s in sources)
    grant=sources[kept]['size_bytes'] if mode in ('larger_fits','smaller_fits','local_cap') else weight
    if mode=='local_cap':
        monkeypatch.setattr(execution,'admission_memory_status',lambda *_:dict(available_bytes=2*grant,budget_bytes=None))
    pool=ComputePool(1,input_capacity=0 if mode=='budget_denied' else grant)
    pool.start()
    pool.register('analysis',(1,'analysis'))
    analysis=ComputeClient(pool.address,'analysis',1)
    read=source_preparation.read_window_inputs
    reads=[]
    def checked_read(*args,**kwargs):
        assert pool._call(lambda:pool.input_used)==grant
        assert pool._call(lambda:pool.compute.used)==0
        reads.append(current_thread().name)
        return read(*args,**kwargs)

    def kernel(request,*,cancelled,window_inputs=None):
        assets=request['input_assets']
        if kept is not None:
            assert pool._call(lambda:pool.input_used)==grant
            assert bytes(window_inputs[kept])==Path(sources[kept]['path']).read_bytes()
            assert window_inputs[1-kept] is None
            assert not assets[kept].get('local_copy_identity')
            copy=assets[1-kept]
            assert copy['local_copy_identity'] and run/'case-inputs/u0' in Path(copy['path']).parents
            assert Path(copy['path']).read_bytes()==Path(sources[1-kept]['path']).read_bytes()
        elif mode in ('same_device','other_device'):
            assert all(bytes(b)==Path(s['path']).read_bytes() for s,b in zip(sources,window_inputs))
            assert pool._call(lambda:pool.input_used)==weight
            assert not (run/'case-inputs/u0').exists()
        else:
            assert all(run/'case-inputs/u0' in Path(a['path']).parents for a in assets)
            assert all(a.get('local_copy_identity') for a in assets)
            assert window_inputs is None
        result=_outcome(request)
        result['analysis'].update(findings=[],frame_result_schema='completed-frame-results/1')
        return result

    monkeypatch.setattr(source_preparation,'read_window_inputs',checked_read)
    monkeypatch.setattr(native_unit,'execute',kernel)
    try:
        config=dict(budgets=dict(max_trace_bytes=1024*1024),frame_fact_window_ms=200)
        refs=execution._execute_jobs(run,planned,config,1,nullcontext,lambda:False,
            resume=False,compute_admission=analysis)
        assert refs[0]['frames']==0
        assert pool._call(lambda:pool.input_used)==0
        if mode=='budget_denied':assert not reads
        else:assert len(reads)==1 and reads[0].startswith('shared-copy')
        assert not (run/'case-inputs/u0').exists()
        assert all(Path(s['path']).is_file() for s in sources)
    finally:
        pool.close()


def test_direct_shared_buffer_refills_before_prior_frame_persistence(tmp_path,monkeypatch):
    from perfsage import native_unit
    from perfsage.vnext import completed_frames, source_preparation
    from perfsage.workbench.compute_pool import ComputeClient, ComputePool

    planned=jobs(tmp_path/'shared',3)
    for job in planned:job['request']['final_frame_results']=True
    run=tmp_path/'run';run.mkdir()
    weight=planned[0]['batch']['sources'][0]['size_bytes']
    pool=ComputePool(2,input_capacity=2*weight)
    pool.start();pool.register('analysis',(1,'analysis'))
    compute=ComputeClient(pool.address,'analysis',2)
    returned=Event();successor=Event()
    read=source_preparation.read_window_inputs
    save=completed_frames.save

    def snapshot(sources,*args,**kwargs):
        if sources[0]['source_id']=='s2-0':
            assert returned.is_set()
            successor.set()
        return read(sources,*args,**kwargs)
    def kernel(request,*,cancelled,window_inputs):
        assert window_inputs[0] is not None
        result=_outcome(request)
        result['analysis'].update(findings=[],frame_result_schema='completed-frame-results/1')
        returned.set()
        return result
    def slow_save(*args):
        assert successor.wait(8),'copy frontier waited for the completed-frame writer'
        return save(*args)
    monkeypatch.setattr(source_preparation,'read_window_inputs',snapshot)
    monkeypatch.setattr(native_unit,'execute',kernel)
    monkeypatch.setattr(completed_frames,'save',slow_save)
    try:
        refs=execution._execute_jobs(run,planned,dict(budgets=dict(max_trace_bytes=1024*1024),
            frame_fact_window_ms=200),2,nullcontext,lambda:False,resume=False,compute_admission=compute)
        assert [r['unit_identity'] for r in refs]==['u0','u1','u2']
        assert pool._call(lambda:pool.input_used)==0
    finally:
        pool.close()


def test_direct_shared_snapshot_cancel_releases_input_lease_and_retries(tmp_path,monkeypatch):
    from perfsage import native_unit
    from perfsage.vnext import source_preparation
    from perfsage.workbench.compute_pool import ComputeClient, ComputePool

    planned=jobs(tmp_path/'shared',1)
    planned[0]['request']['final_frame_results']=True
    source=planned[0]['batch']['sources'][0]
    run=tmp_path/'run';run.mkdir()
    pool=ComputePool(1,input_capacity=source['size_bytes'])
    pool.start();pool.register('analysis',(1,'analysis'))
    compute=ComputeClient(pool.address,'analysis',1)
    stop=Event()
    read=source_preparation.read_window_inputs
    def cancel(*args,**kwargs):
        stop.set()
        return read(*args,**kwargs)
    def kernel(request,*,cancelled,window_inputs):
        assert bytes(window_inputs[0])==Path(source['path']).read_bytes()
        result=_outcome(request)
        result['analysis'].update(findings=[],frame_result_schema='completed-frame-results/1')
        return result
    config=dict(budgets=dict(max_trace_bytes=1024*1024),frame_fact_window_ms=200)
    monkeypatch.setattr(native_unit,'execute',kernel)
    try:
        monkeypatch.setattr(source_preparation,'read_window_inputs',cancel)
        with pytest.raises(native_unit.NativeUnitCancelled):
            execution._execute_jobs(run,planned,config,1,nullcontext,stop.is_set,
                resume=False,compute_admission=compute)
        assert pool._call(lambda:pool.input_used)==0
        assert not (run/'case-inputs/u0').exists()
        stop.clear()
        monkeypatch.setattr(source_preparation,'read_window_inputs',read)
        refs=execution._execute_jobs(run,planned,config,1,nullcontext,stop.is_set,
            resume=True,compute_admission=compute)
        assert refs[0]['frames']==0
    finally:
        pool.close()


@pytest.mark.parametrize('format',['text_ftrace','openharmony_sys'])
@pytest.mark.parametrize('partial',[False,True])
def test_direct_shared_raw_native_window_survives_original_removal(tmp_path,monkeypatch,format,partial):
    from perfsage import native_unit
    if format=='text_ftrace':
        from test_native_text_window_facts import request
        data=request(tmp_path,True,False)
    else:
        from test_native_window_facts import request
        data=request(tmp_path,True)
    sources=data['manifest']['sources']
    for source in sources:
        path=Path(source['path'])
        identity=immutable_identity(path,'shared',fingerprint(path.stat()))
        source.update(file_identity=identity,size_bytes=path.stat().st_size,sha256=identity['key'])
    data.pop('input_assets')
    config=data['manifest']['config']
    config['frame_fact_window_ms']=200
    if partial:
        cap=max(s['size_bytes'] for s in sources)
        monkeypatch.setattr(execution,'admission_memory_status',lambda *_:dict(available_bytes=2*cap,budget_bytes=None))
    run=tmp_path/'run';run.mkdir()
    original=native_unit.execute
    observed=[]
    def checked(request,*,cancelled,window_inputs,**options):
        assert sum(b is None for b in window_inputs)==int(partial)
        for asset,buf in zip(request['input_assets'],window_inputs):
            assert bool(asset.get('local_copy_identity'))==(buf is None)
        for source in sources:Path(source['path']).unlink()
        outcome=original(request,cancelled=cancelled,window_inputs=window_inputs,**options)
        assert not window_inputs
        document=native_unit.decode_frame_cards(outcome,cancelled) if isinstance(outcome,bytes) else outcome
        assert document['analysis']['status']=='succeeded'
        observed.extend(document['analysis']['findings'])
        return outcome
    monkeypatch.setattr(native_unit,'execute',checked)
    refs=execution._execute_jobs(run,[dict(request=data,batch=dict(sources=sources))],
        config,1,nullcontext,lambda:False,resume=False)
    assert observed and refs[0]['frames']>0


@pytest.mark.parametrize('separate_disk',[False,True])
def test_real_native_analysis_matches_existing_serial_working_copy(tmp_path,monkeypatch,separate_disk):
    import json
    from perfsage import native_unit
    from perfsage.vnext.configuration import load_configuration
    planned=jobs(tmp_path/'shared',1);run=tmp_path/'run';run.mkdir();job=planned[0]
    if separate_disk:
        (run/'import.json').write_text(json.dumps({'_runtime_storage':{'shared_traces':str(tmp_path/'copy-disk')}}))
    directory=copies.artifact_directory(run,'case-inputs')
    config=load_configuration();config['trace_streamer']={'enabled':False}
    from test_sys_native_facts import capture, events
    source=job['batch']['sources'][0]
    path=capture(tmp_path/'shared/native.sys',events())
    identity=immutable_identity(path,'shared',fingerprint(path.stat()))
    source.update(path=str(path),format='openharmony_sys',file_identity=identity,
                  sha256=identity['key'],size_bytes=path.stat().st_size)
    job['request']['manifest']['config']=config
    def analyze(staged=None):
        assets,_=prepare_sources(run,'u0',job['batch']['sources'],max_trace_bytes=1024*1024,
            event_names=[],trace_conversion=None,trace_streamer=None,cancelled=lambda:False,staged_sources=staged)
        return native_unit.execute(dict(job['request'],implementation=native_unit.implementation_identity(),input_assets=assets))['analysis']
    baseline=analyze()
    assert baseline['sources'][0]['status']=='observed'
    copies.remove_owned(directory.parent,directory/'u0')
    import shutil
    cache=run/'native-facts'
    cache.resolve().relative_to(tmp_path.resolve())
    if cache.exists():shutil.rmtree(cache)
    with copies.WorkingSetPrefetch(run,planned,1,lambda:None,lambda job:True) as owner:
        wait_ready(owner,job)
        staged=owner.acquired_job(job)
        assert directory in Path(staged[0]['path']).parents
        monkeypatch.setattr(copies,'_stage_source',lambda *args:pytest.fail('prefetched source copied twice'))
        assert analyze(staged)==baseline


def test_retire_unconsumed_batch_drains_writer_before_deletion(tmp_path,monkeypatch):
    from threading import Thread
    planned=jobs(tmp_path/'shared',1);run=tmp_path/'run';run.mkdir()
    entered=Event();finish=Event();written=Event();retired=Event();errors=[]
    original=copies._stage_source;remove=copies.remove_owned
    def slow(*args):
        entered.set();assert finish.wait(5)
        try:return original(*args)
        finally:written.set()
    def checked_remove(*args):
        assert written.is_set(),'deleted a directory with an active writer'
        return remove(*args)
    monkeypatch.setattr(copies,'_stage_source',slow)
    monkeypatch.setattr(copies,'remove_owned',checked_remove)
    with copies.WorkingSetPrefetch(run,planned,1,lambda:None,lambda job:True) as owner:
        assert entered.wait(5)
        def retire():
            try:owner.release(planned[0])
            except BaseException as error:errors.append(error)
            finally:retired.set()
        thread=Thread(target=retire);thread.start()
        try:
            assert not retired.wait(.05)
        finally:
            finish.set();thread.join(5)
        assert retired.is_set() and not errors
        assert owner.resident==0
        assert not (run/'case-inputs/u0').exists()


def test_retained_failed_units_do_not_refund_storage_or_deadlock_next_copy(tmp_path,monkeypatch):
    from types import SimpleNamespace
    import shutil
    from perfsage.vnext.source_lifecycle import SourceCapacityError
    planned=jobs(tmp_path/'shared',3);run=tmp_path/'run';run.mkdir()
    size=planned[0]['batch']['sources'][0]['size_bytes']
    monkeypatch.setattr(shutil,'disk_usage',lambda path:SimpleNamespace(free=2*size))
    with copies.WorkingSetPrefetch(run,planned,2,lambda:None,lambda job:True) as owner:
        for job in planned[:2]:
            wait_ready(owner,job);owner.acquired_job(job);owner.release(job)
        assert owner.resident==2*size
        with pytest.raises(SourceCapacityError,match='retained by failed units'):
            owner.ready(planned[2])


def test_cancel_after_partial_file_write_removes_unconsumed_copy(tmp_path):
    from threading import current_thread, local
    from perfsage.vnext.execution_control import check_cancelled
    planned=jobs(tmp_path/'shared',1);run=tmp_path/'run';run.mkdir()
    source=planned[0]['batch']['sources'][0];path=Path(source['path'])
    path.write_text(TRACE*100,encoding='utf-8')
    identity=immutable_identity(path,'shared',fingerprint(path.stat()))
    source.update(size_bytes=path.stat().st_size,file_identity=identity,sha256=identity['key'])
    partial=Event();stop=Event();state=local()
    def check():
        if current_thread().name.startswith('shared-copy'):
            state.calls=getattr(state,'calls',0)+1
            if state.calls==3:
                partial.set();assert stop.wait(5)
            check_cancelled(stop.is_set)
    with copies.WorkingSetPrefetch(run,planned,1,check,lambda job:True):
        assert partial.wait(5)
        assert any(path.stat().st_size>0 for path in (run/'case-inputs').glob('**/*.copying'))
        stop.set()
    assert not list((run/'case-inputs').glob('**/*.copying'))
    assert not list((run/'case-inputs').glob('**/*.ftrace'))
