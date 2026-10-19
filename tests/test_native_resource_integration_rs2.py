"""Production-native RS2 IO attachment, independent from strategy admission."""
import pytest
import re

from test_native_resource_solutions import execute
from test_native_optimization_evidence import findings
from test_native_io_solution_rs2 import block_lines, text_trace_with_blocks, read_facts, facts_path


def attach_blocks(path, events):
    text_trace_with_blocks(path, block_lines(events))
    # Keep the issuing UI thread's real name and global event order. Calling
    # it worker-100 would replace the application's identity in the parser.
    lines = path.read_text(encoding='utf8').replace('worker-100', 'com.example.app-100').splitlines(keepends=True)
    lines.sort(key=lambda line: float(re.search(r' (\d+\.\d+): ', line)[1]))
    path.write_text(''.join(lines), encoding='utf8')


@pytest.mark.parametrize('kind', ['trace', 'fence-gap', 'startup'])
@pytest.mark.parametrize('platform', ['aosp', 'guest'])
def test_native_io_context_attaches_only_thread_and_scope_related_device_requests(tmp_path, kind, platform):
    shift = 1.02 if kind == 'startup' else 0
    def mutate(_, path):
        events = [(1.025+shift, 'block_rq_issue: 8,0 R 512 () 8192 + 8 [worker]', 100),
                  (1.055+shift, 'block_rq_complete: 8,0 R () 8192 + 8 [0]', 201),
                  (1.03+shift, 'block_rq_issue: 8,16 W 512 () 4096 + 8 [worker]', 300),
                  (1.05+shift, 'block_rq_complete: 8,16 W () 4096 + 8 [0]', 301)]
        attach_blocks(path, events)
    result = execute(tmp_path, 'io_access', kind=kind, platform=platform, mutate=mutate)
    contexts = [f['kernel_wait_context'] for f in findings(result)
                if f.get('kernel_wait_context', {}).get('block_requests')]
    assert contexts, 'production finding did not consume the native IO index'
    for context in contexts:
        assert [row['dev'] for row in context['block_requests']] == ['8:0']
        row = context['block_requests'][0]
        assert row['issuer_tid'] == 100 and row['complete_tid'] == 201
        assert row['device_role'] == 'block_device' and row['completion_observed']
        assert row['offset_bytes'] == 8192*512 and row['length_bytes'] == 8*512
        assert context['access_evidence']['block_family_present']
        assert not context['access_evidence']['block_requests_truncated']
        assert 'not_file_or_wait_owner_proof' in context['access_evidence']['association']
    for finding in findings(result):
        assert finding['primary_conclusion'] == finding['hypotheses'][0]


def test_uncompleted_request_keeps_unknown_end_in_production_context(tmp_path):
    def mutate(_, path):
        attach_blocks(path, [
            (1.025, 'block_rq_issue: 8,0 R 512 () 8192 + 8 [worker]', 100)])
    result = execute(tmp_path, 'io_access', mutate=mutate)
    rows = [row for f in findings(result) for row in f.get('kernel_wait_context', {}).get('block_requests', [])]
    assert rows and all(not row['completion_observed'] and 'end_ns' not in row for row in rows)
    facts = read_facts(facts_path(tmp_path))
    assert facts['block_request_quality']['count'] > 0
    assert not any('block_rq_' in row['reason'] for row in facts.get('quality', []))


def test_original_typed_block_measurement_stays_available(tmp_path):
    def mutate(_, path):
        attach_blocks(path, [
            (1.025, 'block_rq_issue: dev=8:0 sector=8192 nr_sector=8 rwbs=R bytes=512', 100),
            (1.055, 'block_rq_complete: dev=8:0 sector=8192 nr_sector=8 rwbs=R error=0', 201)])
    execute(tmp_path, 'io_access', mutate=mutate)
    facts = read_facts(facts_path(tmp_path))
    assert len(facts['io_intervals']) == 1
    assert facts['io_intervals'][0]['issuer_tid'] == 100
    assert facts['io_intervals'][0]['complete_tid'] == 201
    assert facts['block_requests'][0]['completion_observed']
