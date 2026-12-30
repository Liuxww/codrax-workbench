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
from test_native_window_facts import preview_with_verified_source_refs


class Header(ctypes.Structure):
    _fields_=[(k,ctypes.c_uint64) for k in ('line_start','line_length','name_start','name_length',
        'kind_start','kind_length','body_start','body_length')]+[
        (k,ctypes.c_int64) for k in ('timestamp_ns','tid','cpu')]+[
        (k,ctypes.c_uint32) for k in ('line_number','valid')]+[
        (k,ctypes.c_int64) for k in ('semantic_a','semantic_b','semantic_c','semantic_d')]+[
        (k,ctypes.c_int32) for k in ('semantic_kind','semantic_status','prev_state','success')]+[
        ('semantic_flags',ctypes.c_uint32)]


@pytest.mark.parametrize('entry,terminator', [
    ('perfsage_lex_ftrace', b''),
    ('perfsage_lex_ftrace', b'\n'),
    ('perfsage_lex_ftrace_headers', b''),
    ('perfsage_lex_ftrace_headers', b'\r\n'),
])
def test_hash_prefixed_thread_is_an_event(entry, terminator):
    library = ctypes.CDLL(os.environ['PERFSAGE_NATIVE_LIBRARY'])
    lex = getattr(library, entry)
    lex.argtypes = [ctypes.c_char_p, ctypes.c_size_t, ctypes.POINTER(Header),
                    ctypes.c_size_t, ctypes.c_size_t, ctypes.POINTER(ctypes.c_size_t)]
    event = (b'  #worker-22 (11) [004] .... 1.000001999: sched_switch: '
             b'prev_comm=app prev_pid=11 prev_state=S ==> next_comm=#worker next_pid=22')
    for line, expected in [(event, (1, 1)), (b'# tracer: nop', (0, 0)),
                           (b'#          |||| /     delay', (0, 0)),
                           (b'#worker malformed', (1, 0))]:
        data = line + terminator
        row, count = Header(), ctypes.c_size_t()
        assert lex(data, len(data), ctypes.byref(row), 1, 4096, ctypes.byref(count)) == 0
        assert (count.value, row.valid) == expected
        if row.valid:
            assert row.timestamp_ns == 1_000_001_000
            assert (row.tid, row.cpu) == (22, 4)
            assert data[row.name_start:row.name_start + row.name_length] == b'#worker'


@pytest.mark.parametrize('line', [
    b'app-100 (100) [000] .... 1.000001: sched_switch: prev_comm=app prev_pid=100 prev_state=R+ ==> next_comm=Acquire Fence next_pid=22',
    b'app-100 [001] .... 1.000001: sched_wakeup: comm=app pid=100 success=2 target_cpu=0',
    '  CPU worker-42 (42) [003] .... 2.000002: print: B|42|绘制  \r'.encode(),
    b'#worker-22 [004] .... 3.000003: print: E',
    b'#worker malformed', b'# tracer: nop', b'CPU: 2', b' \t\r', b'',
    b'app-100 [000] .... 1.000001: print: B|100|\xff', b'# tracer: nop\0',
])
def test_full_single_line_matches_batch_lexer(line):
    lex = ctypes.CDLL(os.environ['PERFSAGE_NATIVE_LIBRARY']).perfsage_lex_ftrace
    lex.argtypes = [ctypes.c_char_p, ctypes.c_size_t, ctypes.POINTER(Header),
                    ctypes.c_size_t, ctypes.c_size_t, ctypes.POINTER(ctypes.c_size_t)]

    def scan(data, capacity, limit, provide_output):
        row, count = Header(), ctypes.c_size_t(17)
        ctypes.memset(ctypes.byref(row), 0x5A, ctypes.sizeof(row))
        status = lex(data, len(data), ctypes.byref(row) if provide_output else None,
                     capacity, limit, ctypes.byref(count))
        return status, count.value, tuple(getattr(row, name) for name, _ in Header._fields_)

    # A final LF selects the existing batch scanner without adding a record.
    length = len(line.removesuffix(b'\r'))
    for args in [(1, length, True), (0, length, True), (1, length, False),
                 (1, max(0, length - 1), True)]:
        assert scan(line, *args) == scan(line + b'\n', *args), args


def test_lexer_checks_each_byte_in_ascii_runs_and_exact_integer_limits():
    lex = ctypes.CDLL(os.environ['PERFSAGE_NATIVE_LIBRARY']).perfsage_lex_ftrace
    lex.argtypes = [ctypes.c_char_p, ctypes.c_size_t, ctypes.POINTER(Header),
                    ctypes.c_size_t, ctypes.c_size_t, ctypes.POINTER(ctypes.c_size_t)]
    row, count = Header(), ctypes.c_size_t()

    def scan(line):
        return lex(line, len(line), ctypes.byref(row), 1, 4096, ctypes.byref(count))

    prefix = b'worker-42\t( 42 ) [007]\t....\t12.000123456: print: B|42|'
    for offset in range(8):
        start = prefix + b'x' * (8 + offset)
        for invalid in (b'\x00', b'\xff', b'\xc0\x80', b'\xed\xa0\x80', b'\xf4\x90\x80\x80'):
            assert scan(start + invalid + b'y' * 16) == 5
        assert scan(start + '绘制🙂'.encode() + b'y' * 16) == 0
        assert row.valid and row.timestamp_ns == 12_000_123_000
    switch = (b'app-1 [001] .... 1.1: sched_switch: prev_pid=1\tprev_prio=-2 '
              b'prev_state=R+ ==> next_pid=')
    assert scan(switch + b'9223372036854775807') == 0
    assert (row.semantic_status, row.semantic_b, row.semantic_c, row.prev_state) == (1, 2**63-1, -2, 2)
    for bad in (b'9223372036854775808', b'+1', b'11x', b'', b'7 next_pid=7'):
        assert scan(switch + bad) == 0 and row.semantic_status == 2


def test_text_event_storage_clears_optional_fields_and_preserves_comm(tmp_path):
    from test_native_unit_sources_production import execute
    from test_native_io_solution_rs2 import facts_path, read_facts

    info = '0xfff,0,0x0,0'
    switch = ('sched_switch: prev_comm=Render Thread prev_pid=10 prev_prio=-2 prev_state=R+ '
              '==> next_comm=Render Thread next_pid=10')
    events = [switch + ' next_prio=120 next_info=' + info,
              'print: B|10|' + '绘' * 400, 'print: E', switch,
              'sched_wakeup: comm=ignored pid=21 success=0 target_cpu=0',
              'sched_waking: comm="新 Worker" pid=21 prio=110 target_cpu=2']
    text = ''.join(f'container-10 (10) [000] .... 1.{n:06d}: {event}\n'
                   for n, event in enumerate(events, 1))
    execute(tmp_path, text=text)
    facts = read_facts(facts_path(tmp_path))
    assert facts['thread_names']['10'] == 'Render Thread'
    assert facts['thread_names']['21'] == '新 Worker'
    assert facts['functions']['10'][0]['name'] == '绘' * 400
    assert facts['next_info']['10'] == [[1_000_001_000, info, 1], [1_000_004_000, '', 4]]
    assert [(p[1], p[2]) for p in facts['priorities']['10']] == [(-2, 1), (120, 1), (-2, 4)]
    assert [wake['source_line'] for wake in facts['wakes']['21']] == [6]


def test_last_kernel_name_wins_and_conflicting_header_pid_stays_unknown(tmp_path):
    from test_native_unit_sources_production import execute
    from test_native_io_solution_rs2 import facts_path, read_facts

    text = (
        'host-20 (10) [000] .... 1.000000: sched_waking: comm=Old pid=20 prio=120 target_cpu=000\n'
        'host-20 (11) [000] .... 1.001000: print: B|10|工作\n'
        'host-20 (10) [000] .... 1.002000: print: E\n'
        'host-20 (10) [000] .... 1.003000: sched_wakeup: comm=新名称 pid=20 prio=-2 target_cpu=000\n'
        'host-20 (10) [000] .... 1.004000: sched_wakeup: comm=ignored pid=20 success=0 target_cpu=000\n'
        'other-21 (10) [000] .... 1.005000: print: B|21|work\n'
        'other-21 (10) [000] .... 1.006000: print: E\n'
    )
    execute(tmp_path, text=text)
    facts = read_facts(facts_path(tmp_path))
    assert facts['thread_names']['20'] == '新名称'
    assert '20' not in facts['thread_process_ids']
    assert facts['thread_process_ids']['21'] == 10
    assert facts['functions']['20'][0]['name'] == '工作'


def test_binder_pairing_breaks_ties_without_reordering_source_events(tmp_path):
    from test_native_unit_sources_production import execute
    from test_native_io_solution_rs2 import facts_path, read_facts

    # Two CPUs report a receive first in file order. Only the private pairing
    # order may place the matching send first at the same microsecond.
    execute(tmp_path, text=(
        'rx-20 (20) [001] .... 1.000002100: binder_transaction_received: transaction=7\n'
        'tx-10 (10) [000] .... 1.000001000: binder_transaction: transaction=8 dest_proc=20\n'
        'tx-10 (10) [000] .... 1.000002900: binder_transaction: transaction=7 dest_proc=20\n'
        'rx-20 (20) [001] .... 1.000003000: binder_transaction_received: transaction=8\n'))
    facts = read_facts(facts_path(tmp_path))
    assert [event['source_line'] for event in facts['binder_events']] == [2, 1, 3, 4]
    assert [(pair['transaction'], pair['evidence_lines']) for pair in facts['binder_pairs']['pairs']] == [
        (7, [3, 1]), (8, [2, 4])]
    assert facts['binder_pairs']['ambiguous'] == []


def test_ftrace_export_treats_hash_prefixed_thread_as_timed_event(tmp_path):
    library = ctypes.CDLL(os.environ['PERFSAGE_NATIVE_LIBRARY'])
    export = library.perfsage_ftrace_export_text
    export.argtypes = [ctypes.c_char_p, ctypes.c_char_p, ctypes.c_void_p, ctypes.c_size_t,
                       *([ctypes.c_uint64] * 4), ctypes.c_void_p, ctypes.c_void_p]
    source, output = tmp_path / 'source.ftrace', tmp_path / 'window.ftrace'
    header = b'# tracer: nop\n'
    event = b'#worker-22 (11) [004] .... 1.000000: sched_wakeup: pid=11\n'
    outside = event.replace(b'1.000000', b'2.000000')
    source.write_bytes(header + event + outside + b'#worker malformed\n')
    window = (ctypes.c_int64 * 2)(1_000_000_000, 2_000_000_000)
    stats = (ctypes.c_uint64 * 6)()
    assert export(str(source).encode(), str(output).encode(), window, 1,
                  4096, 10, 4096, 4096, None, stats) == 0
    assert output.read_bytes() == header + event
    assert (stats[1], stats[2], stats[3]) == (1, 1, 1)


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


def request(tmp_path,paired,container_names,platform='aosp'):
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
        if platform=='guest':text=text.replace('B|100|','B|3100|')
        if platform=='harmony':text=text.replace('Choreographer#doFrame ','H:ReceiveVsync name:WM_app vsyncId:')
        path.write_text(text,encoding='utf8')
        sources.append(_source(side,path,side=side,platform=platform,sha256=hashlib.sha256(path.read_bytes()).hexdigest()))
    config=_config();config['frame_platform']=platform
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


@pytest.mark.parametrize('container_names', [False, True], ids=['app', 'container'])
@pytest.mark.parametrize('case', ['sparse', 'dense', 'bad-frequency', 'wide', 'ipa-boundary', 'long-gap', 'over-budget', 'snapshot'])
def test_block_gap_replays_scheduler_resources_and_integrity_in_source_order(tmp_path, container_names, case):
    from test_shared_working_prefetch import semantic_analysis

    value = request(tmp_path, False, container_names)
    value['frame_fact_window_ms'] = 200
    path = tmp_path / 'target.ftrace'
    # Close the runnable interval inside the selected range using the switch at
    # 0.9 s. Everything before the padding is outside the selected range.
    prefix = b'container-main-100 (100) [000] .... ' if container_names else b'com.example.app-100 (100) [000] .... '
    frequency = b'cpu_frequency: state=1200000 cpu_id=0'
    if case == 'bad-frequency':
        frequency = frequency.replace(b'1200000', b'\xff')
    rows = [
        b'capturing trace... done', b'TRACE:', b'# tracer: nop',
        prefix + b'0.001000: sched_switch: prev_comm=idle prev_pid=0 prev_prio=120 prev_state=R+'
                 b' ==> next_comm=com.example.app next_pid=100 next_prio=-2 next_info=1,0,0',
        prefix + b'0.001010: thermal_power_cpu_limit: cpus=01 freq=1200000',
        prefix + b'0.001020: cpu_frequency_limits: min=500 max=1200000 cpu_id=0',
        prefix + b'0.001030: clock_set_rate: ipafreq_c1 state=1200000 cpu_id=1',
        prefix + b'0.001040: sched_switch: prev_comm=com.example.app prev_pid=100 prev_prio=-2'
                 b' prev_state=S ==> next_comm=Idle Thread next_pid=0 next_prio=120',
        prefix + b'0.001050: ' + frequency,
        prefix + b'0.001060: sched_wakeup: comm=com.example.app pid=100 success=0 target_cpu=0',
        prefix + b'0.001070: sched_waking: comm=com.example.app pid=100 prio=120 target_cpu=0',
        prefix + b'0.001080: cpu_idle: state=\xff cpu_id=0',
    ]
    if case == 'wide':
        rows.append(b'worker-22 [65536] .... 0.001090: sched_waking: comm=worker pid=22 prio=90 target_cpu=0')
    if case == 'dense':
        rows.extend([prefix + b'0.001100: ' + frequency] * 32)
    if case == 'snapshot':
        # Cross both 16 KiB span and 256 KiB compressed block boundaries.
        # A resource-dense middle span must discard only its own transitions.
        wake = prefix + b'0.001100: sched_waking: comm=worker pid=300 prio=120 target_cpu=0'
        rows.extend([wake] * 1600)
        rows.extend([prefix + b'0.001100: ' + frequency] * 40)
        rows.extend([wake] * 1600)
    if case == 'long-gap':
        value['manifest']['config']['budgets']['max_record_bytes']=131072
    if case in ('ipa-boundary', 'long-gap', 'over-budget'):
        # Force the next row to begin an indexed gap following a raw span.
        # Only the matching IPA row can affect the preceding limit sample.
        rows.append(prefix + b'0.001100: cpu_frequency_limits: min=500 max=1300000 cpu_id=0 pad=' + b'x'*17000)
        rows.append(prefix + (b'0.001120: clock_set_rate: ipafreq_c2 state=1300000 cpu_id=2'
                              if case == 'ipa-boundary' else b'0.001120: vendor_probe: data=' + b'y'*65536))
    rows.extend([prefix + b'0.002000: vendor_probe: value=' + b'x' * 1024] * 40)
    data = b'\r\n'.join(rows + [path.read_bytes().rstrip(b'\r\n')])
    path.write_bytes(data)
    value['manifest']['sources'][0]['sha256'] = value['input_assets'][0]['sha256'] = hashlib.sha256(data).hexdigest()
    buffer = ctypes.create_string_buffer(data, len(data))
    expected = semantic_analysis(native_unit.execute(value, window_inputs=[buffer]))
    # Downloaded version files reach the native file mapping without a supplied buffer.
    assert semantic_analysis(native_unit.execute(value)) == expected
    with path.open('rb', buffering=0) as stream:
        source = (native_unit.Snapshot(stream, len(data), lambda: None) if case == 'snapshot'
                  else native_unit.BlockInput(stream, len(data)))
        inputs = native_unit.ConsumableInputs([source])
        actual = semantic_analysis(native_unit.execute(value, window_inputs=inputs))
        assert not inputs
    assert actual == expected
    if case == 'over-budget':
        assert actual['sources'][0]['status'] == 'budget_exhausted'
    elif case == 'bad-frequency':
        assert actual['sources'][0]['status'] == 'failed'
        assert 'payload decoding failed' in actual['sources'][0]['error']
    else:
        assert actual['sources'][0]['status'] == 'observed'
        assert any(row['metric_kind'] == 'jank' for row in actual['findings'])


@pytest.mark.parametrize('container_names', [False, True], ids=['app', 'container'])
@pytest.mark.parametrize('wake', ['sched_waking', 'sched_wakeup', 'sched_wakeup_new'])
def test_block_selected_scheduler_matches_original_rows(tmp_path, container_names, wake):
    from test_shared_working_prefetch import semantic_analysis

    value = request(tmp_path, False, container_names)
    value['frame_fact_window_ms'] = 200
    path = tmp_path / 'target.ftrace'
    rows = path.read_text('utf8').splitlines()
    at = next(i for i, row in enumerate(rows) if '1.080000000:' in row)
    app = 'container-main' if container_names else 'com.example.app'
    prefix = f'{app}-100 (100) [000] .... '
    worker = 'worker-300 (300) [000] .... '
    # Begin a new span inside the frame. Mix canonical transitions with a
    # wide TID, a multiword name and a delta exceeding 65535 microseconds.
    rows[at:at] = [
        prefix + '1.009000: vendor_probe: value=' + 'x'*17000,
        prefix + f'1.010000: sched_switch: prev_comm={app} prev_pid=100 prev_prio=-2 prev_state=S'
                 ' ==> next_comm=worker next_pid=300 next_prio=120 next_info=1,0,0',
        worker + f'1.015000: {wake}: comm={app} pid=100 prio=-2 target_cpu=0',
        worker + '1.016000: sched_waking: comm=other pid=70000 prio=120 target_cpu=0',
        worker + f'1.020000: sched_switch: prev_comm=worker prev_pid=300 prev_prio=120 prev_state=R+'
                 f' ==> next_comm={app} next_pid=100 next_prio=-2',
        prefix + '1.021000: sched_wakeup: comm=Idle Thread pid=300 success=0 target_cpu=0',
        prefix + '1.079000: sched_waking: comm=worker pid=300 prio=120 target_cpu=0',
    ]
    data = '\r\n'.join(rows).encode()
    path.write_bytes(data)
    value['manifest']['sources'][0]['sha256'] = value['input_assets'][0]['sha256'] = hashlib.sha256(data).hexdigest()
    expected = semantic_analysis(native_unit.execute(value, window_inputs=[ctypes.create_string_buffer(data, len(data))]))
    with path.open('rb', buffering=0) as stream:
        inputs = native_unit.ConsumableInputs([native_unit.BlockInput(stream, len(data))])
        actual = semantic_analysis(native_unit.execute(value, window_inputs=inputs))
        assert not inputs
    assert actual == expected
    assert actual['sources'][0]['status'] == 'observed'
    assert any(row['metric_kind'] == 'jank' for row in actual['findings'])


def test_text_recovery_rejects_identity_before_hash_prefix_fix(tmp_path):
    native_request = request(tmp_path, False, False)
    for key in ('output_profile', 'final_frame_results', 'frame_cards_only'):
        native_request.pop(key)
    cold = native_unit.execute(native_request)
    asset = cold['continuation']['assets'][0]
    assert asset['identity']['parser'].pop('text_header_grammar') == 'event-before-metadata/1'
    native_request['input_assets'] = [asset]
    rejected = native_unit.execute(native_request)['analysis']
    assert rejected['sources'][0]['status'] == 'failed'
    assert 'identity does not match' in rejected['sources'][0]['error']


@pytest.mark.parametrize('platform',['aosp','guest','harmony'])
def test_preview_positions_select_original_thread_records(tmp_path,platform):
    full=request(tmp_path,False,False,platform)
    lines=(tmp_path/'target.ftrace').read_text('utf8').splitlines()
    pid=3100 if platform=='guest' else 100
    for ms,first in [(None,31),(200,1),(500,1)]:
        q=copy.deepcopy(full)
        if ms:
            q['frame_fact_window_ms']=ms
            q['input_assets'][0]['cache_directory']+=f'-{ms}'
        finding,=native_unit.execute(q)['analysis']['findings']
        track,=[t for t in finding['frame_trace_window']['tracks'] if t['kind']=='slice']
        assert track['thread_id']==100
        outer,child=track['events']
        assert [outer['source_call_index'],child['source_call_index']]==[first,first+1]
        assert outer['parent_event_id'] is None and child['parent_event_id']==outer['id']
        for event,begin,end in [(outer,64,67),(child,65,66)]:
            assert (event['source_line'],event['source_end_line'])==(begin,end)
            assert lines[begin-1].endswith(f"print: B|{pid}|{event['name']}")
            assert lines[end-1].endswith('print: E')
        preview=semantic(preview_with_verified_source_refs(finding))
        if ms is None:expected=preview
        else:assert preview==expected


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
        for key in ('start_ns','end_ns','states_ns','unknown_ns','comparison','primary_conclusion'):
            assert semantic(a[key])==semantic(b[key]),key
        assert semantic(preview_with_verified_source_refs(a))==semantic(preview_with_verified_source_refs(b))
    assert not list(tmp_path.glob('*-window/facts.psfacts'))
    assert any(row['application']=='com.example.app' for row in actual['analysis']['frame_count_summary'])


@pytest.mark.parametrize('header',[(' ' * 65536)+'[000]', '[4294967297]'],ids=['wide-line','wide-cpu'])
def test_window_text_index_preserves_wide_headers(tmp_path,header):
    full=request(tmp_path,False,False)
    path=tmp_path/'target.ftrace'
    text=path.read_text('utf8').replace('[000]',header)
    path.write_bytes(text.replace('\n','\r\n').rstrip().encode())
    full['manifest']['config']['budgets']['max_record_bytes']=131072
    digest=hashlib.sha256(path.read_bytes()).hexdigest()
    full['manifest']['sources'][0]['sha256']=full['input_assets'][0]['sha256']=digest
    expected=native_unit.execute(full)['analysis']['findings']
    full['frame_fact_window_ms']=200
    full['input_assets'][0]['cache_directory']+='-window'
    actual=native_unit.execute(full)['analysis']['findings']
    assert len(expected)==len(actual)==1
    for key in ('start_ns','end_ns','states_ns','primary_conclusion'):
        assert semantic(actual[0][key])==semantic(expected[0][key]),key
    assert semantic(preview_with_verified_source_refs(actual[0]))==semantic(preview_with_verified_source_refs(expected[0]))


def test_text_no_frames_keeps_empty_window_valid(tmp_path):
    bounded=request(tmp_path,False,False);bounded['frame_fact_window_ms']=500
    path=tmp_path/'target.ftrace';text=path.read_text('utf8').replace('Choreographer#doFrame','ordinary')
    path.write_text(text,encoding='utf8');sha=hashlib.sha256(path.read_bytes()).hexdigest()
    bounded['input_assets'][0]['sha256']=sha;bounded['manifest']['sources'][0]['sha256']=sha
    result=native_unit.execute(bounded)
    assert result['analysis']['findings']==[]


@pytest.mark.parametrize('missing_side',['target','baseline','both'])
@pytest.mark.parametrize('window_ms',[200,500])
def test_window_jank_without_local_thread_name_keeps_counts(tmp_path,missing_side,window_ms):
    bounded=request(tmp_path,True,False)
    # Both populations contain a jank so a missing baseline name also reaches
    # the count projector, independently of the target-side failure.
    baseline=tmp_path/'baseline.ftrace'
    _trace(baseline,[(0,.999,.000999999,()),(1,1.,.09,('Work',))])
    digest=hashlib.sha256(baseline.read_bytes()).hexdigest()
    bounded['manifest']['sources'][1]['sha256']=bounded['input_assets'][1]['sha256']=digest
    bounded['frame_fact_window_ms']=window_ms
    expected=native_unit.execute(bounded)['analysis']
    expected_bounds=[(row['start_ns'],row['end_ns']) for row in expected['findings']
                     if row['side']=='target' and row['metric_kind']=='jank']
    # The frame emitter is still identified by TID when the trace supplies only
    # placeholder thread names, including inside the selected fact window.
    for source,asset in zip(bounded['manifest']['sources'],bounded['input_assets']):
        if missing_side not in ('both',source['side']):continue
        path=tmp_path/(source['side']+'.ftrace')
        path.write_text(path.read_text('utf8').replace('com.example.app','<...>'),encoding='utf8')
        source['sha256']=asset['sha256']=hashlib.sha256(path.read_bytes()).hexdigest()
    actual=native_unit.execute(bounded)['analysis']
    counts=actual['frame_count_summary']
    assert sum(row['count'] for row in counts if row['side']=='target')==1
    assert sum(row['count'] for row in counts if row['side']=='baseline')==1
    assert all(source['status']=='observed' for source in actual['sources'])
    target=[row for row in actual['findings'] if row['side']=='target' and row['metric_kind']=='jank']
    assert len(target)==1
    assert [(row['start_ns'],row['end_ns']) for row in target]==expected_bounds
    assert target[0]['primary_conclusion']
    for side in ('target','baseline'):
        application='' if missing_side in (side,'both') else 'com.example.app'
        assert any(row['side']==side and row['application']==application and row['count']==1 for row in counts)


@pytest.mark.parametrize('stamp',['0.700000000','1.400000000'])
def test_200ms_window_skips_payload_retained_by_legacy_500ms(tmp_path,stamp):
    bounded=request(tmp_path,False,False)
    path=tmp_path/'target.ftrace'
    # Not a catalogue event: the first pass only reads this event's header.
    # Both timestamps are outside +/-200ms but inside +/-500ms of the frame.
    # Idle remains window-local; frequency now intentionally survives clipping.
    with path.open('ab') as stream:
        stream.write(('com.example.app-100 (100) [000] .... '+stamp+
                      ': cpu_idle: state=').encode()+b'\xff cpu_id=0\n')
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
