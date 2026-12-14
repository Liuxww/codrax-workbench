"""Exercise the audit with real report projection and native mechanism counts."""
import json
from pathlib import Path
import subprocess
import sys

import pytest

from perfsage.vnext.result_store import write_result


def run_audit(tmp_path, *, fingerprint='same', expected=2, duplicate=False):
    cause = dict(root_cause_id='function_load', root_cause='measure 15', function='measure',
                 root_cause_scope='frame_thread', status='supported')
    frames = [
        dict(record_kind='frame', observation_id=str(i), source_id=sid, side=side,
             start_ns=i*100, end_ns=i*100+90, thread_id=1, metric_kind=kind, count=1,
             application='app', scope=dict(application_environment='guest'),
             conclusions=[dict(cause, root_cause=f'measure {i}')])
        for i, (sid, side, kind) in enumerate([
            ('t1', 'target', 'jank'), ('t2', 'target', 'jank'),
            ('b', 'baseline', 'jank'), ('b', 'baseline', 'jank_reference')])]
    findings = [dict(f, frame_card=dict(frame_key=f['observation_id'],
                     target=dict(analysis_results=f['conclusions']))) for f in frames]
    if duplicate:
        findings.append(findings[0])
    overview = dict(problem_aggregation_basis='displayed_first_conclusion',
                    version_comparison=dict(target_frame_count=2, baseline_frame_count=1),
                    root_cause_distribution=[dict(root_cause='measure 0', affected_frames=expected,
                                                  baseline_count=1)])
    write_result(tmp_path/'analysis.json', dict(analysis_fingerprint='same', overview=overview,
                                               sources=['t1', 't2', 'b'], findings=findings))
    header = dict(analysis_fingerprint=fingerprint, operation=dict(operation_id='op'))
    path = tmp_path/'input.jsonl'
    path.write_text(''.join(json.dumps(row)+'\n' for row in [header, *frames]), encoding='utf8')
    script = Path(__file__).resolve().parents[1]/'scripts/audit_problem_baseline.py'
    return subprocess.run([sys.executable, '-B', str(script), str(tmp_path), '--inputs', str(path),
                           '--output', str(tmp_path/'audit.json')], capture_output=True, text=True)


def test_audit_keeps_displayed_counts_separate_from_mechanism_members(tmp_path):
    result = run_audit(tmp_path)
    assert result.returncode == 0, result.stderr
    audit = json.loads((tmp_path/'audit.json').read_bytes())
    assert audit['outside_operation_inputs'] == []
    assert set(audit['report_members']['measure {n}']) == {'0', '1', '2'}
    operation = audit['operations']['op']
    assert operation['reversal_equal']
    assert operation['counts'] == {'target': 1, 'baseline': 1}
    assert sorted(len(g['frames']) for g in operation['groups'].values()) == [2, 2]


@pytest.mark.parametrize('options,reason', [
    ({'fingerprint': 'other'}, 'different analysis'),
    ({'expected': 3}, 'distribution differ'),
    ({'duplicate': True}, 'duplicate jank observation'),
])
def test_audit_rejects_conflicting_evidence(tmp_path, options, reason):
    result = run_audit(tmp_path, **options)
    assert result.returncode != 0 and reason in result.stderr, result.stderr
    assert not (tmp_path/'audit.json').exists()
