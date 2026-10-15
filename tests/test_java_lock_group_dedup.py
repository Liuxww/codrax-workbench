"""All Java wait paths use one evidence-derived group identity."""
from copy import deepcopy

import pytest

from perfsage.analysis.explanations import append_explanations
from perfsage.analysis.lock_owners import (classify_java_lock_cause, java_lock_events,
                                         lock_group_key, split_java_lock_cause)


def marker(lock='InternTable', start=0):
    return dict(name='Lock contention on %s lock (owner tid: 42)' % lock,
                start_ns=start, end_ns=start+4_000_000, thread_id=7)


def cause(root, markers, **fields):
    return dict(root_cause_id=root, root_cause=root, evidence=root,
                impact_duration_ms=4, trace_markers=markers, **fields)


@pytest.mark.parametrize('root', ['lock_contention', 'android_monitor_wait'])
def test_produced_single_group_uses_marker_key_without_mutating_input(root):
    row=cause(root,[marker()])
    before=deepcopy(row)
    classified=classify_java_lock_cause(row)
    assert classified['lock_group']==list(lock_group_key(java_lock_events(row['trace_markers'])[0]))
    assert classified['root_cause_id']==root
    assert row==before
    assert classify_java_lock_cause(classified)==classified


@pytest.mark.parametrize('primary_root,extra_root', [
    ('lock_contention','android_monitor_wait'),
    ('android_monitor_wait','lock_contention'),
    ('scheduler_repeated_art_runtime_lock_abc','android_monitor_wait')])
def test_same_group_across_paths_preserves_first_root_and_impact(primary_root,extra_root):
    primary=cause(primary_root,[marker()],rank=1)
    extra=cause(extra_root,[marker(start=6_000_000)],lock_wait_event_count=2,
                wait_intervals_ns=[dict(start_ns=0,end_ns=10_000_000)])
    extra['impact_duration_ms']=10
    before=deepcopy([primary,extra])
    output=append_explanations([primary],[extra])
    assert len(output)==1
    assert output[0]['root_cause_id']=='art_runtime_lock' and output[0]['rank']==1
    assert output[0]['original_root_cause_id']==primary_root
    assert output[0]['impact_duration_ms']==4
    assert output[0]['lock_wait_event_count']==2
    assert len(output[0]['trace_markers'])==2
    assert len(output[0]['lock_events'])==2
    assert append_explanations(output,[extra])==output
    assert [primary,extra]==before


def test_existing_duplicate_groups_are_collapsed_without_new_causes():
    first=cause('lock_contention',[marker()],rank=1)
    second=cause('android_monitor_wait',[marker(start=6_000_000)],rank=2)
    output=append_explanations([first,second],[])
    assert len(output)==1 and output[0]['root_cause_id']=='art_runtime_lock'
    assert len(output[0]['trace_markers'])==2
    assert append_explanations(output,[])==output


def test_distinct_groups_share_public_root_id_and_keep_all_lock_events():
    primary=cause('lock_contention',[marker()])
    extra=cause('lock_contention',[marker('thread list')])
    output=append_explanations([primary],[extra])
    assert len(output)==1 and output[0]['root_cause_id']=='art_runtime_lock'
    assert len(output[0]['lock_groups'])==2 and len(output[0]['lock_events'])==2
    assert append_explanations(output,[extra])==output


def test_single_group_retains_measured_impact_and_mixed_group_splits_without_fake_attribution():
    single=cause('android_monitor_wait',[marker(),marker(start=6_000_000)])
    split=split_java_lock_cause(single)
    assert len(split)==1 and split[0]['impact_duration_ms']==4
    mixed=cause('android_monitor_wait',[marker(),marker('thread list')])
    mixed['lock_group']=['art_runtime_lock','stale lock']
    assert 'lock_group' not in classify_java_lock_cause(mixed)
    groups=split_java_lock_cause(mixed)
    assert len(groups)==2
    assert all(row['impact_duration_ms'] is None for row in groups)
    assert all(len(row['lock_events'])==1 for row in groups)
    assert all(split_java_lock_cause(row)==[row] for row in groups)


def test_explicit_kernel_lock_is_not_grouped_or_split_by_java_markers():
    row=cause('lock_contention',[marker(),marker('thread list')],lock_kind='kernel_lock')
    assert classify_java_lock_cause(row) is row
    assert split_java_lock_cause(row)==[row]


def test_existing_mixed_supplementary_path_and_new_path_share_groups():
    old=cause('android_monitor_wait',[marker(),marker('thread list')])
    extra=cause('android_monitor_wait',[marker()])
    output=append_explanations([old],[extra],preserve_primary=False)
    assert len(output)==1 and len(output[0]['lock_groups'])==2
    assert len(output[0]['lock_events'])==2
    assert append_explanations(output,[extra],preserve_primary=False)==output


def test_frame_mechanism_producer_and_primary_report_emit_group():
    from test_vnext_frame_mechanisms import _finding, _function, _result
    from perfsage.analysis.mechanisms import frame_mechanism_hypotheses
    from perfsage.vnext.legacy_report_adapter import adapt
    event=marker()
    event['end_ns']=20_000_000
    function=_function(event['name'],0,20_000_000,thread_id=7,
                       states_ns={'sleep':20_000_000},
                       state_intervals_ns={'sleep':[(0,20_000_000)]})
    finding=_finding('android',[function])
    finding['thread_id']=7
    produced=frame_mechanism_hypotheses(finding)
    assert produced[0]['root_cause_id']=='android_monitor_wait'
    assert produced[0]['lock_group']==['art_runtime_lock','InternTable lock']
    finding['hypotheses']=[dict(status='supported',mechanism='lock_contention',
        wait_detail=dict(lock_kind='java_monitor',marker=event['name'],caller=event['name'],
                         impact_duration_ns=20_000_000))]
    roots=adapt(_result(finding))['frame']['items'][0]['target']['analysis_results']
    assert len(roots)==1
    assert roots[0]['root_cause_id']=='art_runtime_lock'
    assert roots[0]['original_root_cause_id']=='lock_contention'
    assert roots[0]['lock_group']==produced[0]['lock_group']
