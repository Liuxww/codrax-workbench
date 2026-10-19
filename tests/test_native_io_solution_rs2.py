"""RS2 Agent 2: precise IO access facts and the adjacent-read change.

The fixtures are synthetic and never described as device attestations. Every
assertion goes through the production native ABI: text ftrace and HiTrace
binary input are decoded by the real C++ parser, and the persisted fact store
is reopened through the native fact-store ABI. No Python re-parses the Trace.
"""
import ctypes
import hashlib
import json
import os
import re
import subprocess
from copy import deepcopy
from pathlib import Path

import pytest

from perfsage.interval_ops import native_library
from test_native_optimization_evidence import findings, proposal
from test_native_parallel_1_sources_scopes import _execute, _source
from test_native_resource_solutions import execute
from test_sys_native_facts import capture, sw

# The store keeps the kernel's own field name for the issue byte count; the
# projection renames it to request_bytes (see io_access_fact_projection).

# --------------------------------------------------------------------------
# Persisted native fact store access (same ABI the production session uses).
# --------------------------------------------------------------------------


def _projector():
    library = native_library()
    for name in ('perfsage_facts_open', 'perfsage_facts_project', 'perfsage_facts_free'):
        if not hasattr(library, name):
            raise RuntimeError('native fact-store capability missing; rebuild the C++ library')
    open_facts = library.perfsage_facts_open
    open_facts.argtypes = [ctypes.c_char_p, ctypes.POINTER(ctypes.c_void_p)]
    open_facts.restype = ctypes.c_int
    project = library.perfsage_facts_project
    project.argtypes = [ctypes.c_void_p, ctypes.c_void_p, ctypes.c_size_t,
                        ctypes.POINTER(ctypes.c_char_p), ctypes.POINTER(ctypes.c_size_t)]
    project.restype = ctypes.c_int
    error = library.perfsage_facts_error
    error.restype = ctypes.c_char_p
    free = library.perfsage_facts_free
    free.argtypes = [ctypes.c_void_p]
    return open_facts, project, free, error


def facts_path(root):
    # The resource-solution fixture caches under <root>/facts; the native-unit
    # fixture caches per source under <root>/facts/<source_id>. Both are the
    # production recovery asset written by the native session.
    found = sorted(Path(root).rglob('facts.psfacts'))
    assert found, 'native fact store was not persisted'
    return found[0]


def read_facts(path):
    open_facts, project, free, error = _projector()
    handle = ctypes.c_void_p()
    if open_facts(str(path).encode('utf-8'), ctypes.byref(handle)):
        raise RuntimeError(error().decode('utf-8', 'replace'))
    try:
        output = ctypes.c_char_p()
        size = ctypes.c_size_t()
        if project(handle, None, 0, ctypes.byref(output), ctypes.byref(size)):
            raise RuntimeError(error().decode('utf-8', 'replace'))
        return json.loads(ctypes.string_at(output, size.value).decode('utf-8'))
    finally:
        free(handle)


def block_requests(root):
    return read_facts(facts_path(root)).get('block_requests') or []


# --------------------------------------------------------------------------
# Synthetic text IO frame (admitted D-IO mechanism) + optional block requests.
# --------------------------------------------------------------------------


def text_trace_with_blocks(path, lines):
    text = path.read_text(encoding='utf8')
    assert '\n' in text
    path.write_text(text + ''.join(lines), encoding='utf8')


def block_lines(events, *, tid=200):
    # Real printk layout: "%d,%d %s %u (%s) %llu + %u [%s]"
    lines = []
    for event in events:
        stamp, body = event[0], event[1]
        emitter = event[2] if len(event) > 2 else tid
        lines.append(f'worker-{emitter} ( 100) [001] .... {stamp:.9f}: {body}\n')
    return lines


def review_pread_snapshot(context, first, second):
    """Rewrite the reviewed source block so it contains exactly the two calls."""
    site = context['change_site']
    path = Path(site['snapshot_path'])
    path.write_text('// synthetic source mapping, never a real device attestation\n' +
                    f'{first}\n{second}\n', encoding='utf8')
    site['sha256'] = hashlib.sha256(path.read_bytes()).hexdigest()
    return site


def adjacent_contract(offsets, lengths, *, results=None):
    results = results or lengths
    first = dict(dev='123:456', ino='0x123', file_generation='open-7/content-4',
                 offset=offsets[0], length=lengths[0], result=results[0])
    second = dict(dev='123:456', ino='0x123', file_generation='open-7/content-4',
                  offset=offsets[1], length=lengths[1], result=results[1])
    # The two bound native calls the fixture emits (printf B/E pairs at 1.01/1.08
    # and 1.09/1.17). Bindings are native call identities, never name guesses.
    calls = (dict(name='pread64', start_ns=1_010_000_000, end_ns=1_080_000_000),
             dict(name='pread64', start_ns=1_090_000_000, end_ns=1_170_000_000))
    return dict(schema='pread-reuse-contract/2', evidence_ref='reviewed-adjacent-access-records',
                file_semantics='immutable_regular_file_same_open_description_generation',
                call_mapping='bound_markers_enclose_only_corresponding_pread',
                read_effects='no_per_read_validation_or_observable_side_effects',
                buffer_effects='distinct_valid_nonoverlapping_destinations_first_unmodified',
                failure_semantics='repeat_validation_not_required_fallback_on_short_or_error',
                adjacency_semantics='contiguous_ordered_same_open_generation_no_overlap',
                dev='123:456', ino='0x123', file_generation='open-7/content-4',
                first_access=first, second_access=second, first_read=calls[0], second_read=calls[1],
                merge_buffer_bytes=sum(lengths),
                fd_expression='fd', first_buffer='bufA', second_buffer='bufB',
                first_result_expression='nA', second_result_expression='nB',
                merge_buffer='scratch', merge_result_expression='nMerge')


# --------------------------------------------------------------------------
# 1. Text ftrace positional decode
# --------------------------------------------------------------------------


def test_text_block_request_becomes_typed_device_range_fact(tmp_path):
    # The completion is emitted by a different thread, as an IRQ/worker would.
    events = [(1.30, 'block_rq_issue: 8,0 R 1024 () 8192 + 8 [worker]', 200),
              (1.31, 'block_rq_complete: 8,0 R () 8192 + 8 [0]', 201)]
    execute(tmp_path, 'io_access', mutate=lambda c, path: text_trace_with_blocks(path, block_lines(events)))
    rows = block_requests(tmp_path)
    assert len(rows) == 1, rows
    row = rows[0]
    # The request is a block-device range, never a file offset.
    assert row['dev'] == '8:0' and row['device_role'] == 'block_device'
    assert row['sector'] == 8192 and row['nr_sector'] == 8
    assert row['offset_bytes'] == 8192 * 512
    assert row['length_bytes'] == 8 * 512
    assert row['bytes'] == 1024
    assert row['direction'] == 0 and row['rwbs'] == 'R'
    assert row['status'] == 'complete' and row['completion_observed'] is True
    # Issue and completion are different threads and different observations.
    assert row['issuer_tid'] == 200 and row['complete_tid'] == 201
    assert row['error'] == 0
    facts = read_facts(facts_path(tmp_path))
    # Positional events enrich the new access facts, not the frozen legacy
    # measurement family (the old decoder only admitted explicit fields).
    assert facts.get('io_intervals') == []


def test_same_sector_on_two_devices_stays_two_requests(tmp_path):
    events = [(1.30, 'block_rq_issue: 8,0 W 512 () 4096 + 8 [worker]'),
              (1.31, 'block_rq_complete: 8,0 W () 4096 + 8 [0]'),
              (1.32, 'block_rq_issue: 8,16 W 512 () 4096 + 8 [worker]'),
              (1.33, 'block_rq_complete: 8,16 W () 4096 + 8 [0]')]
    execute(tmp_path, 'io_access', mutate=lambda c, path: text_trace_with_blocks(path, block_lines(events)))
    rows = block_requests(tmp_path)
    assert sorted(row['dev'] for row in rows) == ['8:0', '8:16']
    assert all(row['offset_bytes'] == 4096 * 512 for row in rows)
    assert all(row['direction'] == 1 for row in rows)


def test_undecodable_block_layout_stays_unknown_without_inventing_a_range(tmp_path):
    events = [(1.30, 'block_rq_issue: cannot-be-parsed')]
    execute(tmp_path, 'io_access', mutate=lambda c, path: text_trace_with_blocks(path, block_lines(events)))
    assert block_requests(tmp_path) == []


# --------------------------------------------------------------------------
# 2. HiTrace binary (SYS) typed fields
# --------------------------------------------------------------------------


def sys_trace(tmp_path):
    rows = [(0, 'sched_switch', 1, sw(0, 1)),
            (1, 'print', 1, dict(buf='B|1|Choreographer#doFrame 42')),
            (10_000_000, 'block_rq_issue', 1,
             dict(dev='8:0', sector=8192, nr_sector=8, rwbs='R', bytes=4096, comm='app')),
            (20_000_000, 'block_rq_complete', 2,
             dict(dev='8:0', sector=8192, nr_sector=8, rwbs='R', error=-5)),
            (25_000_000, 'block_rq_issue', 1,
             dict(dev='8:0', sector=9000, nr_sector=4, rwbs='RA', bytes=2048, comm='app')),
            (30_000_000, 'block_rq_error', 2,
             dict(dev='8:0', sector=8192, nr_sector=8, rwbs='R', error=-5)),
            (40_000_000, 'code_first_fault', 1, dict()),
            (50_000_000, 'print', 1, dict(buf='E'))]
    return capture(tmp_path / 'io.sys', [(t, k, tid, f) for t, k, tid, f in rows])


def test_sys_binary_block_request_uses_typed_fields(tmp_path):
    trace = sys_trace(tmp_path)
    source = _source('sys-io', trace, format='openharmony_sys', platform='aosp')
    _execute(tmp_path, [source])
    rows = block_requests(tmp_path)
    completed = [row for row in rows if row['status'] == 'complete']
    assert completed, rows
    row = completed[0]
    assert row['dev'] == '8:0' and row['sector'] == 8192 and row['nr_sector'] == 8
    assert row['offset_bytes'] == 8192 * 512 and row['length_bytes'] == 8 * 512
    assert row['bytes'] == 4096
    assert row['rwbs'] == 'R' and row['direction'] == 0
    # The completion arrives on another thread; it is not the issuer.
    assert row['issuer_tid'] == 1 and row['complete_tid'] == 2
    issue = [item for item in rows if item['status'] == 'issued']
    assert issue and issue[0]['sector'] == 9000 and 'end_ns' not in issue[0]
    assert issue[0]['length_bytes'] == 4 * 512 and issue[0]['bytes'] == 2048
    assert issue[0]['direction'] == 0  # read-ahead is still a read request
    orphan = [item for item in rows if item['status'] == 'complete_without_issue']
    assert orphan and orphan[0]['error'] == -5


# --------------------------------------------------------------------------
# 3. Missing endpoints, ambiguity and range limits
# --------------------------------------------------------------------------


def test_unpaired_issue_keeps_range_and_never_fabricates_latency(tmp_path):
    events = [(1.30, 'block_rq_issue: 8,0 R 512 () 16384 + 4 [worker]')]
    execute(tmp_path, 'io_access', mutate=lambda c, path: text_trace_with_blocks(path, block_lines(events)))
    rows = block_requests(tmp_path)
    assert len(rows) == 1 and rows[0]['status'] == 'issued'
    assert rows[0]['completion_observed'] is False and 'end_ns' not in rows[0]
    facts = read_facts(facts_path(tmp_path))
    # The original amortisation still only uses decodable issue/complete pairs.
    assert all(interval.get('end_ns') for interval in facts.get('io_intervals') or []
               if interval.get('relation_kind') == 'typed_block_issue_complete')


def test_ambiguous_duplicate_issues_are_not_paired_or_averaged(tmp_path):
    events = [(1.30, 'block_rq_issue: 8,0 W 512 () 2048 + 8 [worker]'),
              (1.31, 'block_rq_issue: 8,0 W 512 () 2048 + 8 [worker]'),
              (1.32, 'block_rq_complete: 8,0 W () 2048 + 8 [0]')]
    execute(tmp_path, 'io_access', mutate=lambda c, path: text_trace_with_blocks(path, block_lines(events)))
    rows = block_requests(tmp_path)
    assert [row['status'] for row in rows] == ['completion_ambiguous', 'completion_ambiguous']
    assert all('end_ns' not in row for row in rows)
    facts = read_facts(facts_path(tmp_path))
    assert not [interval for interval in facts.get('io_intervals') or []
                if interval.get('sector') == 2048 and interval.get('end_ns')]


def test_completion_without_issue_is_recorded_but_never_paired(tmp_path):
    events = [(1.30, 'block_rq_complete: 8,0 R () 20480 + 4 [0]')]
    execute(tmp_path, 'io_access', mutate=lambda c, path: text_trace_with_blocks(path, block_lines(events)))
    rows = block_requests(tmp_path)
    assert len(rows) == 1 and rows[0]['status'] == 'complete_without_issue'
    assert rows[0]['complete_tid'] == 200
    facts = read_facts(facts_path(tmp_path))
    assert not [interval for interval in facts.get('io_intervals') or []
                if interval.get('sector') == 20480]


def test_sector_outside_signed_byte_range_stays_unobserved(tmp_path):
    events = [(1.30, 'block_rq_issue: 8,0 R 512 () 18014398509481984 + 8 [worker]')]
    execute(tmp_path, 'io_access', mutate=lambda c, path: text_trace_with_blocks(path, block_lines(events)))
    rows = block_requests(tmp_path)
    assert len(rows) == 1 and 'offset_bytes' not in rows[0]
    assert rows[0]['sector'] > 0 and rows[0]['length_bytes'] == 8 * 512
    facts = read_facts(facts_path(tmp_path))
    assert any('signed_integer_range' in issue['reason']
               for issue in facts['block_request_quality']['samples'])


def test_nanosecond_endpoints_are_preserved_exactly(tmp_path):
    events = [(1.300000017, 'block_rq_issue: 8,0 R 512 () 300 + 1 [worker]'),
              (1.300000017 + 0.000000123, 'block_rq_complete: 8,0 R () 300 + 1 [0]')]
    execute(tmp_path, 'io_access', mutate=lambda c, path: text_trace_with_blocks(path, block_lines(events)))
    row = block_requests(tmp_path)[0]
    assert row['start_ns'] % 1 == 0 and row['end_ns'] % 1 == 0
    assert row['end_ns'] - row['start_ns'] == 123


# --------------------------------------------------------------------------
# 4. Page-cache association is not an access request
# --------------------------------------------------------------------------


def test_page_cache_fill_is_not_projected_as_a_read_request(tmp_path):
    execute(tmp_path, 'io_access')
    facts = read_facts(facts_path(tmp_path))
    assert (facts.get('block_requests') or []) == []
    assert facts.get('filemap_events'), 'the association fact must still be present'
    # The dev/ino association keeps the level-1 IO root cause and the level-2
    # file identity; nothing claims a request offset or a byte result.
    p = proposal(execute(tmp_path / 'second', 'io_access'), 'io_access')
    assert p['research_level'] == 2
    assert p['code_changes'][0]['access_arguments_origin'] == 'caller_reviewed_not_inferred_from_mm_file'


def test_dev_ino_without_path_mapping_keeps_the_io_root_cause(tmp_path):
    analysis = execute(tmp_path, 'io_access', mutate=lambda c, _: c['pread_reuse'].update(dev='9:9'))
    causes = [cause for finding in findings(analysis) for cause in finding.get('hypotheses', [])]
    assert any(cause.get('root_cause_id') == 'io_blocking' for cause in causes)
    assert proposal(analysis, 'io_access')['research_level'] == 1


# --------------------------------------------------------------------------
# 5. Persistence round trip and corruption
# --------------------------------------------------------------------------


def test_block_request_facts_survive_a_persisted_round_trip(tmp_path):
    events = [(1.30, 'block_rq_issue: 8,0 W 1024 () 512 + 16 [worker]'),
              (1.31, 'block_rq_complete: 8,0 W () 512 + 16 [0]')]
    execute(tmp_path, 'io_access', mutate=lambda c, path: text_trace_with_blocks(path, block_lines(events)))
    first = read_facts(facts_path(tmp_path))
    second = read_facts(facts_path(tmp_path))
    assert first['block_requests'] == second['block_requests']
    assert first['block_requests'][0]['length_bytes'] == 16 * 512
    assert first['block_requests'][0]['direction'] == 1


def test_corrupted_fact_store_is_rejected_by_the_native_loader(tmp_path):
    execute(tmp_path, 'io_access')
    path = facts_path(tmp_path)
    data = bytearray(path.read_bytes())
    data[len(data) // 2] ^= 0xff
    path.write_bytes(bytes(data))
    open_facts, _, _, error = _projector()
    handle = ctypes.c_void_p()
    assert open_facts(str(path).encode('utf-8'), ctypes.byref(handle)) != 0
    assert 'integrity check failed' in error().decode('utf-8', 'replace')


# --------------------------------------------------------------------------
# 6. Adjacent range merge (pread-reuse-contract/2)
# --------------------------------------------------------------------------


def merge_execute(tmp_path, *, offsets=(4096, 4608), lengths=(512, 1024),
                  mutate=None, results=None, kind='trace', render=False):
    first = f'nA = pread(fd, bufA, {lengths[0]}, {offsets[0]});'
    second = f'nB = pread(fd, bufB, {lengths[1]}, {offsets[1]});'
    # The synthetic frame is shifted by 1.02s for the startup fixture; bindings
    # are the native call identities of that same shifted frame.
    shift = 1.02 if kind == 'startup' else 0.0
    first_read = dict(name='pread64', start_ns=round((1.01 + shift) * 1e9),
                      end_ns=round((1.08 + shift) * 1e9))
    second_read = dict(name='pread64', start_ns=round((1.09 + shift) * 1e9),
                       end_ns=round((1.17 + shift) * 1e9))

    def apply(context, path):
        review_pread_snapshot(context, first, second)
        context['pread_reuse'] = adjacent_contract(offsets, lengths, results=results)
        context['pread_reuse']['first_read'] = first_read
        context['pread_reuse']['second_read'] = second_read
        if mutate:
            mutate(context, path)
    return execute(tmp_path, 'io_access', mutate=apply, kind=kind, render=render)


def test_adjacent_reads_produce_a_bounded_single_read_change(tmp_path):
    analysis = merge_execute(tmp_path)
    p = proposal(analysis, 'io_access')
    assert p['research_level'] == 2, p['solution_evidence_reason']
    change = p['code_changes'][0]
    assert change['merge_offset'] == 4096 and change['merge_length'] == 1536
    assert change['first_length'] == 512 and change['second_length'] == 1024
    assert change['access_arguments_origin'] == 'caller_reviewed_not_inferred_from_mm_file'
    assert 'pread(fd, scratch, 1536, 4096);' in change['after']
    assert 'if (nMerge == 1536)' in change['after']
    assert 'memcpy(bufB, scratch + 512, 1024);' in change['after']
    assert 'else' in change['after'] and 'nB = pread(fd, bufB, 1024, 4608);' in change['after']
    assert p['expected_effect']['estimated_gain_ns'] is None
    assert p['solution_evidence_refs'] and p['unresolved_gaps'] == []
    # The original first cause and statistics are untouched.
    assert all(f['primary_conclusion'] == f['hypotheses'][0] for f in findings(analysis))


@pytest.mark.parametrize('case,mutate', [
    ('gap', lambda c, _: c['pread_reuse']['second_access'].update(offset=4100)),
    ('overlap', lambda c, _: c['pread_reuse']['second_access'].update(offset=4300)),
    ('reverse', lambda c, _: c['pread_reuse']['second_access'].update(offset=3500)),
    ('other_generation', lambda c, _: c['pread_reuse']['second_access'].update(file_generation='open-8/content-5')),
    ('other_device', lambda c, _: c['pread_reuse']['second_access'].update(dev='9:9')),
    ('short_second', lambda c, _: c['pread_reuse']['second_access'].update(result=1023)),
    ('unreviewed_scratch', lambda c, _: c['pread_reuse'].update(merge_buffer_bytes=1024)),
    ('shared_name', lambda c, _: c['pread_reuse'].update(merge_buffer='bufA')),
    ('unknown_adjacency', lambda c, _: c['pread_reuse'].update(adjacency_semantics='nearby')),
    ('mutable_file', lambda c, _: c['pread_reuse'].update(
        file_semantics='mutable_regular_file_same_open_description_generation')),
])
def test_adjacent_is_not_automatically_mergeable(tmp_path, case, mutate):
    p = proposal(merge_execute(tmp_path, mutate=mutate), 'io_access')
    assert p['research_level'] == 1, case
    assert p['solution_evidence_reason'] != 'native_io_file_calls_and_reviewed_adjacent_exact_ranges'


@pytest.mark.parametrize('offsets,lengths', [
    ((4096, 4608), (1048576, 1)),
    ((9007199254740991, 9007199254740991), (1, 1)),
])
def test_merge_range_is_bounded_before_generating_code(tmp_path, offsets, lengths):
    p = proposal(merge_execute(tmp_path, offsets=offsets, lengths=lengths), 'io_access')
    assert p['research_level'] == 1


@pytest.mark.parametrize('kind', ['trace', 'fence-gap', 'startup'])
def test_adjacent_reads_share_the_common_frame_fence_and_startup_mechanism(tmp_path, kind):
    p = proposal(merge_execute(tmp_path / kind, kind=kind), 'io_access')
    assert p['research_level'] == 2, (kind, p['solution_evidence_reason'])
    assert p['diagnosis_thread_id'] == 100
    assert p['code_changes'][0]['merge_length'] == 1536


def test_adjacent_reads_on_the_render_thread_keep_its_real_responsible_thread(tmp_path):
    p = proposal(merge_execute(tmp_path, render=True), 'io_access')
    assert p['research_level'] == 2, p['solution_evidence_reason']
    # The render thread owns the work, not the main thread of the same process.
    assert p['diagnosis_thread_id'] == 101


def test_repeat_contract_version_one_is_unchanged(tmp_path):
    analysis = execute(tmp_path, 'io_access')
    p = proposal(analysis, 'io_access')
    assert p['research_level'] == 2
    change = p['code_changes'][0]
    assert change['offset'] == 4096 and change['length'] == 512
    assert 'merge_length' not in change
    assert 'memcpy(bufB, bufA, 512);' in change['after']


def test_generated_merge_preserves_bytes_results_and_error_fallback(tmp_path):
    analysis = merge_execute(tmp_path)
    after = proposal(analysis, 'io_access')['code_changes'][0]['after']
    compiler = Path(__file__).resolve().parents[1] / '.toolchain/LLVM/bin/clang++.exe'
    assert compiler.is_file(), 'native acceptance requires the configured compiler'
    code = '''#include <cstring>
#include <cstdlib>
#include <cassert>
using std::memcpy;
int calls=0,mode=0;
long long pread(int fd,char* dst,int len,int off) {
    assert(fd==7);++calls;
    if (len==1536) {
        assert(off==4096);
        std::memset(dst,42,len);
        return mode==0?1536:(mode==1?1024:-1);
    }
    assert((len==512&&off==4096)||(len==1024&&off==4608));
    std::memset(dst,7+len,len);
    return len==512?512:(mode==1?1023:-1);
}
int main(int argc,char** argv) {
    mode=argc>1?std::atoi(argv[1]):0;
    int fd=7;char bufA[512]={},bufB[1024]={},scratch[1536]={};long long nA=0,nB=0,nMerge=0;
''' + after + '''
    if (mode==0) {assert(nA==512&&nB==1024&&calls==1);assert(bufA[0]==42&&bufB[0]==42&&bufB[1023]==42);}
    else if (mode==1) {assert(calls==3);assert(nA==512&&nB==1023);}
    else {assert(calls==3);assert(nA==512&&nB==-1);}
}
'''
    path = tmp_path / 'merge.cpp'
    path.write_text(code, encoding='utf8')
    exe = tmp_path / 'merge.exe'
    environment = dict(os.environ)
    environment['PATH'] = str(compiler.parent) + os.pathsep + environment.get('PATH', '')
    result = subprocess.run([str(compiler), '-std=c++17', '-O2', '-Wall', '-Wextra', '-Werror',
                             str(path), '-o', str(exe)],
                            capture_output=True, text=True, env=environment, timeout=120)
    assert result.returncode == 0, result.stdout + result.stderr
    for mode in ('0', '1', '2'):
        run = subprocess.run([str(exe), mode], capture_output=True, text=True, env=environment, timeout=30)
        assert run.returncode == 0, run.stdout + run.stderr
