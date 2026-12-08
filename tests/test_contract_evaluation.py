import json

from perfsage.vnext.contract_evaluation import (
    audit_report_counts, evaluate_cases, measured_paired_deltas, rollup_reviewed_cases,
)
from perfsage.vnext.contract_replay import replay_status
from perfsage.vnext.importer import digest


def test_matching_attachment_with_timeout_stays_in_denominator(tmp_path):
    attachment = tmp_path / 'trace.ftrace'
    attachment.write_bytes(b'same bytes')
    scope = dict(source_id='trace', source_version=digest(attachment), platform='guest',
                 thread_id=21, start_ns=10, end_ns=30)
    native = tmp_path / 'analysis.json'
    native.write_text(json.dumps({'findings': [dict(scope, observation_id='obs',
                                                    completion_source_sha256=scope['source_version'],
                                                    conclusions=[])]}))
    request = dict(scope=scope, coverage=dict(start_ns=0, end_ns=40), observation_id='obs',
                   attachment=str(attachment), assistance='blind')
    case = dict(case_id='c1', workbench=dict(request, artifact=str(native), run_status='completed'),
                agent=dict(request, run_status='timeout'))
    result = evaluate_cases([case])
    assert result['requested_cases'] == result['comparable_cases'] == 1
    assert result['completed_cases'] == {'workbench': 1, 'agent': 0}
    assert result['run_status_counts']['agent'] == {'timeout': 1}
    changed = tmp_path / 'other.ftrace'
    changed.write_bytes(b'different bytes')
    case['agent']['attachment'] = str(changed)
    assert evaluate_cases([case])['cases'][0]['exclusion_reasons'] == ['attachment_identity_unverified']


def test_reviewed_rollup_unions_overlapping_segments_without_mixing_instances():
    scope = dict(source_id='trace', source_version='digest', platform='openharmony',
                 thread_id=11, start_ns=100, end_ns=200)
    arm = dict(scope=scope, run_status='completed', result=dict(status='available', roots=[{}]))
    results = dict(cases=[dict(case_id='c1', workbench=arm, agent=arm, execution_id='e1', scenario_id='s1')])
    base = dict(case_id='c1', status='supported', finding_index=0, evidence_refs=['trace#line=8'],
                category='database_wait')
    reviews = [
        dict(base, arm='agent', problem_id='first', attributed_intervals_ns=[dict(start_ns=120, end_ns=160)]),
        dict(base, arm='workbench', problem_id='first', attributed_intervals_ns=[dict(start_ns=130, end_ns=180)]),
        dict(base, arm='agent', problem_id='second'),
    ]
    first, second = rollup_reviewed_cases(results, reviews)['groups']
    assert (first['frame_count'], first['execution_count'], first['scenario_count'], first['attributed_ns']) == (1, 1, 1, 60)
    assert second['attributed_ns'] is None


def test_paired_delta_requires_measured_baseline_and_matched_frame():
    frame = dict(comparison_status='attribution_allowed', selection={'selection_grade': 'matched'},
                 deltas={'running': {'baseline_status': 'measured_zero', 'delta_ns': 40},
                         'sleep': {'baseline_status': 'assumed_zero', 'delta_ns': 40}})
    assert measured_paired_deltas(frame) == {'running': frame['deltas']['running']}
    frame['selection']['selection_grade'] = 'reference_only'
    assert measured_paired_deltas(frame) == {}


def test_independent_replay_requires_two_observed_measurements():
    zero = dict(status='excluded', measured_ns=0)
    assert replay_status(zero, zero) == 'consistent'
    assert replay_status(zero, dict(zero, measured_ns=10)) == 'different'
    assert replay_status(zero, dict(status='insufficient')) == 'insufficient'


def test_report_audit_rejects_duplicate_physical_frame_across_operations():
    frame = dict(side='target', source_id='capture', thread_id=10, start_ns=1, end_ns=8, jank=1)
    ledger = dict(raw={'target': 1, 'baseline': 0}, frames=[frame])
    row = dict(atom_scene_operation='operation', target_count=1, baseline_count=0, frame_count_delta=1,
               operation_evidence={'comparison_ledger': ledger})
    overview = dict(operation_comparison=dict(count_comparison_available=True, rows=[row]),
                    version_comparison=dict(target_frame_count=1, baseline_frame_count=0, frame_count_delta=1))
    assert audit_report_counts({'overview': overview})['status'] == 'consistent'
    overview['operation_comparison']['rows'].append(dict(row, atom_scene_operation='another operation'))
    result = audit_report_counts({'overview': overview})
    assert result['status'] == 'different'
    assert result['operations'][1]['errors'] == ['duplicate_physical_frame', 'operation_count_mismatch']
