"""Native text acquisition uses the same window controller as SYS."""
import copy
import hashlib
import ctypes
import os
import pytest
from perfsage import native_unit
from perfsage.vnext.native_execution import _request
from test_native_frame_matching_m02 import actual_m02_candidate
from test_native_parallel_1_sources_scopes import _config,_source
from test_native_frame_matching_parity import _trace


class Header(ctypes.Structure):
    _fields_=[(k,ctypes.c_uint64) for k in ('line_start','line_length','name_start','name_length',
        'kind_start','kind_length','body_start','body_length')]+[
        (k,ctypes.c_int64) for k in ('timestamp_ns','tid','cpu')]+[
        (k,ctypes.c_uint32) for k in ('line_number','valid')]+[
        (k,ctypes.c_int64) for k in ('semantic_a','semantic_b','semantic_c','semantic_d')]+[
        (k,ctypes.c_int32) for k in ('semantic_kind','semantic_status','prev_state','success')]+[
        ('semantic_flags',ctypes.c_uint32)]


@pytest.mark.parametrize('payload',[
    b'sched_switch: prev_comm=app prev_pid=100 prev_prio=120 prev_state=R ==> next_comm=idle next_pid=0 next_prio=120',
    b'sched_switch: prev_pid=100 prev_state=bad next_pid=0',
    b'sched_wakeup: comm=app pid=100 success=1 target_cpu=0',
    b'sched_wakeup: comm=app pid=100 success=2 target_cpu=0',
    b'print: B|100|Work',b'print: E'])
def test_payload_decode_reuses_header_and_preserves_scheduler_integrity(payload):
    lib=ctypes.CDLL(os.environ['PERFSAGE_NATIVE_LIBRARY'])
    args=[ctypes.c_char_p,ctypes.c_size_t,ctypes.POINTER(Header),ctypes.c_size_t,
          ctypes.c_size_t,ctypes.POINTER(ctypes.c_size_t)]
    lib.perfsage_lex_ftrace.argtypes=args;lib.perfsage_lex_ftrace_headers.argtypes=args
    lib.perfsage_decode_ftrace_payload.argtypes=[ctypes.c_char_p,ctypes.c_size_t,ctypes.POINTER(Header)]
    line=b'app-100 (100) [000] .... 1.000000000: '+payload
    expected=Header();actual=Header();count=ctypes.c_size_t()
    assert lib.perfsage_lex_ftrace(line,len(line),ctypes.byref(expected),1,4096,ctypes.byref(count))==0
    assert lib.perfsage_lex_ftrace_headers(line,len(line),ctypes.byref(actual),1,4096,ctypes.byref(count))==0
    # Destroy the timestamp syntax after admission: payload decoding must not
    # try to discover/parse the header a second time.
    poisoned=line.replace(b'1.000000000',b'x.xxxxxxxxx')
    assert lib.perfsage_decode_ftrace_payload(poisoned,len(poisoned),ctypes.byref(actual))==0
    for field,_ in Header._fields_:
        if not field.startswith('semantic') and field not in ('prev_state','success'):
            assert getattr(actual,field)==getattr(expected,field),field
    if payload.startswith(b'sched_'):
        for field in ('semantic_kind','semantic_status','semantic_flags','semantic_a','semantic_b',
                      'semantic_c','semantic_d','prev_state','success'):
            assert getattr(actual,field)==getattr(expected,field),field
    else:assert actual.semantic_kind==0  # Marker semantics belong to Builder.
    malformed=line[:actual.body_start]+b'\xff'+line[actual.body_start+1:]
    assert lib.perfsage_decode_ftrace_payload(malformed,len(malformed),ctypes.byref(actual))==5
    actual.body_length=len(line)+1
    assert lib.perfsage_decode_ftrace_payload(line,len(line),ctypes.byref(actual))==1


def request(tmp_path,paired,container_names):
    sources=[]
    for side,duration in [('target',.08)]+([('baseline',.01)] if paired else []):
        path=tmp_path/(side+'.ftrace')
        # Keep a proven predecessor; distinct timestamps avoid the helper's
        # lexical tie ordering of B/E records at the same timestamp.
        _trace(path,[(0,.999,.000999999,()),(1,1.,duration,('Work',))])
        prefix='com.example.app-100 (100) [000] .... '
        noise=''.join(prefix+f'{.1+i*.001:.9f}: print: B|100|outside\n'+prefix+f'{.1005+i*.001:.9f}: print: E\n' for i in range(30))
        text=noise+path.read_text('utf8')
        if container_names:text=text.replace('com.example.app-100','container-main-100')
        path.write_text(text,encoding='utf8')
        sources.append(_source(side,path,side=side,sha256=hashlib.sha256(path.read_bytes()).hexdigest()))
    config=_config();config['frame_platform']='aosp'
    manifest=dict(run_id='text-window',config=config,sources=sources,metrics=[],local_scopes=[])
    result=_request(manifest,'text-window-unit','text-fp',native_unit.implementation_identity(),output_profile='report')
    result.update(input_assets=[dict(s,cache_directory=str(tmp_path/(s['source_id']+'-full'))) for s in sources],
                  final_frame_results=True,frame_cards_only=True)
    return result


def semantic(value):
    if isinstance(value,dict):
        return {k:semantic(v) for k,v in value.items()
                if k not in ('source_call_ids','source_call_id','call_id','id','parent_id','parent_event_id','index_entries')
                and not (k=='source_ids' and isinstance(v,list) and all(isinstance(x,int) for x in v))}
    if isinstance(value,list):return [semantic(v) for v in value]
    return value


@pytest.mark.parametrize('paired',[False,True])
@pytest.mark.parametrize('container_names',[False,True])
@pytest.mark.parametrize('window_ms',[200,500])
def test_text_window_preserves_roots_matches_and_kernel_names(tmp_path,paired,container_names,window_ms):
    full=request(tmp_path,paired,container_names);expected=native_unit.execute(full)
    bounded=copy.deepcopy(full);bounded['frame_fact_window_ms']=window_ms
    for asset in bounded['input_assets']:asset['cache_directory']+='-window'
    actual=native_unit.execute(bounded)
    old=[f for f in expected['analysis']['findings'] if f['side']=='target' and f['metric_kind']=='jank']
    new=[f for f in actual['analysis']['findings'] if f['side']=='target' and f['metric_kind']=='jank']
    assert len(old)==len(new)==1
    for a,b in zip(old,new):
        for key in ('start_ns','end_ns','states_ns','unknown_ns','comparison','primary_conclusion','frame_trace_window'):
            assert semantic(a[key])==semantic(b[key]),key
    assert not list(tmp_path.glob('*-window/facts.psfacts'))
    assert any(row['application']=='com.example.app' for row in actual['analysis']['frame_count_summary'])


def test_text_no_frames_keeps_empty_window_valid(tmp_path):
    bounded=request(tmp_path,False,False);bounded['frame_fact_window_ms']=500
    path=tmp_path/'target.ftrace';text=path.read_text('utf8').replace('Choreographer#doFrame','ordinary')
    path.write_text(text,encoding='utf8');sha=hashlib.sha256(path.read_bytes()).hexdigest()
    bounded['input_assets'][0]['sha256']=sha;bounded['manifest']['sources'][0]['sha256']=sha
    result=native_unit.execute(bounded)
    assert result['analysis']['findings']==[]


@pytest.mark.parametrize('stamp',['0.700000000','1.400000000'])
def test_200ms_window_skips_payload_retained_by_legacy_500ms(tmp_path,stamp):
    bounded=request(tmp_path,False,False)
    path=tmp_path/'target.ftrace'
    # Not a catalogue event: the first pass only reads this event's header.
    # Both timestamps are outside +/-200ms but inside +/-500ms of the frame.
    with path.open('ab') as stream:
        stream.write(('com.example.app-100 (100) [000] .... '+stamp+
                      ': cpu_frequency: state=').encode()+b'\xff cpu_id=0\n')
    sha=hashlib.sha256(path.read_bytes()).hexdigest()
    bounded['input_assets'][0]['sha256']=sha
    bounded['manifest']['sources'][0]['sha256']=sha
    bounded['frame_fact_window_ms']=200
    actual=native_unit.execute(bounded)
    assert any(row['metric_kind']=='jank' for row in actual['analysis']['findings'])
    assert all(row.get('status')!='failed' for row in actual['analysis']['sources'])
    bounded['frame_fact_window_ms']=500
    legacy=native_unit.execute(bounded)
    assert legacy['analysis']['findings']==[]
    source=legacy['analysis']['sources'][0]
    assert source['status']=='failed'
    assert 'payload decoding failed' in source['error']
