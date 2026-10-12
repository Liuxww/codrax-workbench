from copy import deepcopy

from perfsage.report_cause_identity import cause_cluster_key
from perfsage.frame_data import FrameDataAdapter
from perfsage.report_service import build_frame_report_data
from perfsage.vnext.legacy_report_adapter import adapt, _aggregate_frame_causes
from test_vnext_single_dataset_report import _result


def test_dynamic_numbers_and_hex_ids_do_not_split_cause_identity():
    assert cause_cluster_key('task id[123]高负载') == cause_cluster_key('task id[456]高负载')
    assert cause_cluster_key('DrawFrames 123高负载') == cause_cluster_key('DrawFrames 456高负载')
    assert cause_cluster_key('Handler {0xabc123}高负载') == cause_cluster_key('Handler {0xdef456}高负载')
    assert cause_cluster_key('GLES2高负载') != cause_cluster_key('GLES3高负载')
    assert cause_cluster_key('task id[123]高负载') != cause_cluster_key('other id[123]高负载')
    assert cause_cluster_key('task id[123]高负载') != cause_cluster_key('task id[123]锁竞争')


def test_vnext_overview_merges_numbers_without_rewriting_frame_evidence():
    result = _result()
    for index, finding in enumerate(result['findings']):
        name = 'task id[%d]' % (123 + index)
        finding['hypotheses'] = [dict(status='supported', mechanism='function_load',
            function=name, function_detail=dict(name=name, calls=1, exclusive_running_ns=20_000_000))]
    result['groups'] = [dict(id='load', status='supported', mechanism='function_load',
        members=['observation-0', 'observation-1'], affected_metric_count=2)]
    original = deepcopy(result)
    report = adapt(result)
    roots = report['overview']['root_cause_distribution']
    assert len(roots) == 1 and roots[0]['affected_frames'] == 2
    assert roots[0]['total_frame_ratio'] == 100
    titles = [frame['target']['root_cause'] for frame in report['frame']['items']]
    assert set(titles) == {'task id[123]高负载', 'task id[124]高负载'}
    assert result == original
    # Repeated projection of one frame never inflates membership.
    frames = report['frame']['items']
    summary = _aggregate_frame_causes(frames + frames, {f['observation_id']: f for f in result['findings']}, 2)
    assert summary.distribution[0]['affected_frames'] == 2


def test_legacy_overview_deduplicates_numeric_variants_within_and_across_frames():
    rows = []
    for index in range(2):
        row = dict(trace_path_id='trace', function_name='frame-%d' % index,
            app_name='app', test_scene_name='scene', atom_scene_operation='operation', function_cost=40)
        for rank in (1, 2):
            row.update({f'codrax_cause_{rank}': 'task id[%d]高负载' % (123 + index * 10 + rank),
                f'root_cause_id_{rank}': 'cause-%d-%d' % (index, rank),
                f'perfsage_category_{rank}': 'phase_high_load', f'evidence_{rank}': 'original evidence',
                f'codrax_impact_ms_{rank}': 12, f'cause_source_{rank}': 'codrax_validated'})
        rows.append(row)
    analysis = FrameDataAdapter().build(rows)
    original = [[cause.name for cause in frame.causes] for frame in analysis.frames]
    report = build_frame_report_data(analysis)
    roots = report['overview']['root_cause_distribution']
    assert len(roots) == 1 and roots[0]['affected_frames'] == 2
    assert roots[0]['total_frame_ratio'] == 100
    assert [[cause.name for cause in frame.causes] for frame in analysis.frames] == original
