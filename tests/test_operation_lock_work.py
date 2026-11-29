import json

from perfsage.vnext.operation_summary import _investigation_facts, compose_operation_summary
from perfsage.vnext.summary_investigation_json import read_investigation


def test_operation_groups_paired_locks_and_keeps_evidence_links(tmp_path):
    def sample(index, wait_site):
        clips, frame_pair, lock, frames = [], {}, {'groups': []}, {}
        for side, wire, tid, holder, lo, wait in (
            ('baseline', 'baseline', 100, 300, 12, 29.9),
            ('target', 'current', 110, 730, 24, 40.9),
        ):
            path = tmp_path / f'{side}-{index}.systrace'
            source = f'{side}-{index}'
            ns = lo * 1_000_000_000
            end_ns = ns + 50_000_000
            clips.append(dict(side=side, source_id=source, path=str(path), export_start_ns=ns, export_end_ns=end_ns))
            frames[side] = dict(source_id=source, thread_id=tid, start_ns=ns, end_ns=end_ns,
                                vsync_id=900+index, observation_id=source, report_frame_keys=[source+'-card'])
            frame_pair[wire] = dict(tid=tid, start_ns=ns, end_ns=end_ns, frame_id=900+index)
            lock[wire] = dict(source=str(path), kind='monitor_contention', observation_id=f'{source}-lock',
                              wait_site=wait_site, holder_site='Store.commit(Store.java:12)',
                              waiter_tid=tid, holder_tid=holder, holder_source='contention_payload',
                              observed_wait_ms=wait, lock_span=dict(start_ts=lo, end_ts=lo+.045, line_start=9, line_end=27))
        artifact = tmp_path / f'root-causes-{index}.json'
        artifact.write_text(json.dumps(dict(artifact_schema_version=1, status='unavailable',
            comparison_report=dict(schema_version=1, comparisons=[], verified_evidence=dict(
                frame_pair=frame_pair, lock_holder_work=[lock])))), encoding='utf-8')
        return dict(comparison_id=f'pair-{index}', investigation_id=f'investigation-{index}',
                    target_observation_id=frames['target']['observation_id'], target_frame=frames['target'],
                    baseline_frames=[frames['baseline']], status='succeeded', context_basis='paired_frame',
                    answer_markdown='# 回答\n\n锁持有者身份未证实。', investigation_json=read_investigation(artifact, clips))

    first = sample(1, 'Ui.refresh(Ui.java:10)')
    second = sample(2, 'Ui.refresh(Ui.java:10)')
    different = sample(3, 'Ui.prefetch(Ui.java:20)')
    unrelated = dict(first, comparison_id='another-frame',
                     target_frame=dict(first['target_frame'], thread_id=999))
    analysis = dict(frame_comparisons=[first, first, second, different, unrelated])
    facts, coverage = _investigation_facts(analysis, lambda: None)
    assert [fact['linked_samples'] for fact in facts if fact['kind'] == 'paired_lock'] == ['2 帧对', '1 帧对']
    assert all(fact['kind'] != 'investigation_excerpt' for fact in facts)
    assert len({fact['topic'] for fact in facts if fact['kind'] == 'paired_lock'}) == 2
    assert coverage['with_structured_evidence'] == 3
    row = compose_operation_summary({'operation_evidence': {'summary_html': '<p>现有统计</p>'}},
                                    None, lambda: None, has_baseline=True, investigation=analysis)
    groups = row['operation_evidence']['codrax_lock_groups']
    assert [group['wait_site'] for group in groups] == ['Ui.refresh(Ui.java:10)', 'Ui.prefetch(Ui.java:20)']
    assert [[item['comparison_id'] for item in group['samples']] for group in groups] == [['pair-1', 'pair-2'], ['pair-3']]
    evidence = groups[0]['samples'][0]
    assert evidence['delta_ns'] == 11_000_000
    assert evidence['target']['frame_keys'] == ['target-1-card']
    assert evidence['baseline']['lock_lines'] == (9, 27)
