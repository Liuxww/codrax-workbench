"""Real complete-unit source concurrency preserves ordered facts and recovery."""
import copy
import ctypes
import hashlib
import json
from pathlib import Path
import re
from threading import Thread
import time

import psutil
import pytest

from perfsage import native_unit
from perfsage.vnext.configuration import load_configuration
from perfsage.vnext.native_execution import _request
from test_native_unit_sources_production import TRACE


def request(tmp_path, count=7):
    config=load_configuration()
    config['jank_detection']['mode']='frame_duration'
    config['trace_streamer']={'enabled':False}
    config['llm']={'enabled':False}
    config['codrax']={'enabled':False}
    sources=[]
    for index in range(count):
        path=tmp_path/('source-%d.ftrace'%index)
        path.write_text(TRACE,encoding='utf-8')
        sources.append(dict(source_id='s%d'%index,path=str(path),format='text_ftrace',
            sha256=hashlib.sha256(path.read_bytes()).hexdigest(),side='target',status='observed'))
    manifest=dict(run_id='source-parallel-test',config=config,sources=sources,metrics=[],local_scopes=[])
    data=_request(manifest,'unit','fp',native_unit.implementation_identity())
    data['input_assets']=[dict(row,cache_directory=str(tmp_path/('facts-'+row['source_id']))) for row in sources]
    return data


def run(data, workers):
    result=native_unit.execute(dict(data,execution_slots=workers))
    result['diagnostics'].pop('elapsed_ms',None)
    return result


def test_complete_output_input_order_and_recovery_match_serial(tmp_path):
    data=request(tmp_path)
    before=copy.deepcopy(data)
    hashes={row['path']:hashlib.sha256(Path(row['path']).read_bytes()).hexdigest()
            for row in data['manifest']['sources']}
    serial=run(data,1)
    assert serial['diagnostics']['scopes']>0
    for workers in (2,4,24):
        assert run(data,workers)==serial
    recovered=dict(data,input_assets=serial['continuation']['assets'])
    warm=run(recovered,1)
    for workers in (2,4,24):
        assert run(recovered,workers)==warm
    assert data==before
    assert hashes=={path:hashlib.sha256(Path(path).read_bytes()).hexdigest() for path in hashes}
    assert [row['source_id'] for row in serial['analysis']['sources']]==['s%d'%i for i in range(7)]


@pytest.mark.parametrize('case',['shared_cache','cache_alias','missing','unsupported','budget','invalid'])
def test_serial_barriers_and_source_failures_keep_complete_results(tmp_path,case):
    data=request(tmp_path)
    if case in ('shared_cache','cache_alias'):
        directory=tmp_path/'shared'
        data['input_assets'][1]['cache_directory']=str(directory)
        data['input_assets'][2]['cache_directory']=str(directory if case=='shared_cache' else directory/'child'/'..')
    elif case=='missing':data['input_assets'][2]['path']=str(tmp_path/'missing.ftrace')
    elif case=='unsupported':
        path=tmp_path/'unknown.bin';path.write_bytes(b'unknown')
        data['input_assets'][2].update(path=str(path),format='unknown')
    elif case=='budget':data['manifest']['config']['budgets']['max_events_per_trace']=1
    else:Path(data['input_assets'][2]['path']).write_bytes(b'')
    serial=run(data,1)
    assert run(data,4)==serial


@pytest.mark.parametrize('case',['asset_index','duplicate_asset','platform'])
def test_whole_unit_error_priority_and_no_later_cache_publication(tmp_path,case):
    data=request(tmp_path)
    if case=='asset_index':data['input_assets'][1]['source_index']=99
    elif case=='duplicate_asset':data['input_assets'].append(copy.deepcopy(data['input_assets'][1]))
    else:data['manifest']['config']['frame_platform']='invalid-platform'
    def failure(workers):
        with pytest.raises(native_unit.NativeUnitRejected) as caught:run(data,workers)
        return str(caught.value)
    assert failure(4)==failure(1)
    assert not Path(data['input_assets'][2]['cache_directory']).exists()


def test_cancel_during_native_source_workers_joins_and_preserves_inputs(tmp_path):
    data=request(tmp_path,4)
    lines=TRACE.splitlines()
    # Real monotonically increasing events: a repeated timestamp fixture is
    # rejected immediately and cannot demonstrate cancellation during parsing.
    payload=''.join(re.sub(r' \d+\.\d+:', ' %d.%09d:'%divmod(1_000_000_000+index*1000,1_000_000_000),
        lines[index%len(lines)])+'\n' for index in range(105000))
    for source,asset in zip(data['manifest']['sources'],data['input_assets']):
        Path(source['path']).write_text(payload,encoding='utf-8')
        source['sha256']=asset['sha256']=hashlib.sha256(Path(source['path']).read_bytes()).hexdigest()
    encoded=json.dumps(dict(data,execution_slots=4),separators=(',',':')).encode('utf-8')
    library=native_unit.available_library()
    call=library.perfsage_execute_analysis_unit
    call.argtypes=(ctypes.c_char_p,ctypes.c_size_t,ctypes.POINTER(ctypes.c_uint32),ctypes.POINTER(native_unit._Result))
    call.restype=ctypes.c_int
    free=library.perfsage_analysis_unit_result_free
    free.argtypes=(ctypes.c_void_p,)
    process=psutil.Process();before=process.num_threads();cpu_before=sum(process.cpu_times()[:2])
    flag=ctypes.c_uint32();result=native_unit._Result();codes=[]
    worker=Thread(target=lambda:codes.append(call(encoded,len(encoded),ctypes.byref(flag),ctypes.byref(result))))
    worker.start();deadline=time.monotonic()+20;observed=False
    try:
        while worker.is_alive() and time.monotonic()<deadline:
            if process.num_threads()>=before+3 and sum(process.cpu_times()[:2])-cpu_before>=.02:
                observed=True;break
            time.sleep(.002)
        flag.value=1
        worker.join(20)
        assert not worker.is_alive()
        detail=None
        if not observed and result.data:
            detail=json.loads(ctypes.string_at(result.data,result.size)).get('analysis',{}).get('sources')
        assert observed, ('test must cancel after native source threads actually started',codes,detail)
        assert codes==[5]
        assert process.num_threads()<=before
        for source in data['manifest']['sources']:
            assert hashlib.sha256(Path(source['path']).read_bytes()).hexdigest()==source['sha256']
        assert not list(tmp_path.glob('facts-*/*.tmp-*'))
    finally:
        flag.value=1
        worker.join()
        if result.owner:free(result.owner)
