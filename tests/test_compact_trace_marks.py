import copy
import json
import re
from pathlib import Path

import pytest

from perfsage.reporting import ReportRenderer, _compact_trace_marks
from perfsage.report_html_projection import project_frame_fields
from perfsage.vnext.external_rows import JsonRows


ROOT=Path(__file__).resolve().parents[1]


def evidence(count=180):
    marks=[dict(id=f'state:100:{i}',source_id='trace-source-A',thread_id=100,
                refkind=None,rank=1,label='主线程IO阻塞',
                ranges=[dict(start_ms=i,end_ms=i+.5)]) for i in range(count)]
    return dict(target=dict(duration_ms=count,source_id='trace-source-A',evidence_events=marks,
        tracks=[dict(thread_key='100',kind='state',events=[dict(id=mark['id'],name='IO',
            start_ms=i,end_ms=i+.5) for i,mark in enumerate(marks)])]))


def test_exact_references_share_only_repeated_fields():
    source=evidence();before=copy.deepcopy(source)
    packed=_compact_trace_marks(source)
    group=packed['target']['evidence_events'][0]
    assert len(packed['target']['evidence_events'])==1
    assert group['label']=='主线程IO阻塞' and group['thread_id']==100
    assert group['events'][0]==dict(id='state:100:0',ranges=[dict(start_ms=0,end_ms=.5)])
    assert group['events'][-1]['id']=='state:100:179'
    assert packed['target']['tracks'] is source['target']['tracks']
    assert source==before
    assert len(json.dumps(packed)) < len(json.dumps(source))*.7
    assert _compact_trace_marks(packed) is packed


def test_identity_order_unknown_fields_and_sparse_marks():
    source=evidence(6);marks=source['target']['evidence_events']
    marks[0]['extra']='only first event'
    marks[2]['thread_id']=200
    marks[3]['source_id']='trace-source-B'
    marks[4]['rank']=2
    marks[5]['label']='锁等待'
    source['baseline']=copy.deepcopy(source['target'])
    packed=_compact_trace_marks(source)
    for side in ('target','baseline'):
        rows=packed[side]['evidence_events']
        assert len(rows)==5
        assert rows[0]['events'][0]['extra']=='only first event'
        assert 'extra' not in rows[0]['events'][1]
        assert rows[1:]==marks[2:]
    assert _compact_trace_marks(evidence(1))['target']['evidence_events']==evidence(1)['target']['evidence_events']


def test_cpu_groups_keep_clips_and_html_sensitive_labels():
    source=evidence(2)
    for mark in source['target']['evidence_events']:
        mark['label']='CPU调度延迟</script> & 中文'
    packed=_compact_trace_marks(source)
    group=packed['target']['evidence_events'][0]
    assert group['label']=='CPU调度延迟</script> & 中文'
    assert [row['ranges'] for row in group['events']]==[
        row['ranges'] for row in source['target']['evidence_events']]


def test_dense_marks_fold_for_any_cause_without_crossing_thread_or_counting_gaps():
    def track(tid, offset):
        return dict(thread_id=tid, thread_key=str(tid), kind='slice', events=[
            dict(id=f'{tid}:{i}', start_ms=left + offset, end_ms=right + offset)
            for i, (left, right) in enumerate([(1, 2), (1.5, 3), (4, 5), (15, 16)])
        ])

    tracks = [track(10, 0), track(20, 0)]
    marks = [dict(id=event['id'], rank=4, label='普通函数', thread_id=row['thread_id'])
             for row in tracks for event in row['events']]
    window = dict(duration_ms=100, source_id='trace', tracks=tracks, evidence_events=marks)
    card = dict(target={}, baseline={}, trace_evidence=dict(target=window, baseline=window))
    original = copy.deepcopy(card)
    projected = project_frame_fields(card)
    for side in ('target', 'baseline'):
        compact = projected['trace_evidence'][side]
        assert [mark['id'] for mark in compact['evidence_events']] == ['10:3', '20:3']
        for row in compact['tracks']:
            tid = row['thread_id']
            assert row['evidence_groups'] == [dict(rank=4, label='普通函数',
                ranges=[[1, 5, 3, 3, [[f'{tid}:0', 1, 2], [f'{tid}:1', 1.5, 3], [f'{tid}:2', 4, 5]]]])]
            assert len(row['events']) == 4
    assert project_frame_fields(projected) == projected
    assert card == original


def test_component_merge_requires_matching_marks_and_duration():
    first = dict(root_cause_id='io_blocking', rank=1)
    build = dict(root_cause_id='harmony_custom_build', impact_duration_ns=1000, rank=2)
    cpu = dict(root_cause_id='oh_ui_build_execution', impact_duration_ns=1000, rank=3)
    other = dict(root_cause_id='other', rank=4)
    mark = dict(id='build', thread_id=10, ranges=[dict(start_ms=1, end_ms=2)])
    window = dict(evidence_events=[dict(mark, rank=2), dict(mark, rank=3)],
                  evidence_causes=[dict(rank=1), dict(rank=2), dict(rank=3), dict(rank=4)])
    card = dict(target=dict(analysis_results=[first, build, cpu, other]), trace_evidence=dict(target=window))
    projected = project_frame_fields(card)
    assert [row['report_rank'] for row in projected['target']['analysis_results']] == [1, 2, 3]
    assert [row['rank'] for row in projected['target']['analysis_results']] == [1, 2, 4]
    assert [row['rank'] for row in projected['trace_evidence']['target']['evidence_causes']] == [1, 2, 3]
    assert len(projected['trace_evidence']['target']['evidence_events']) == 1
    window['evidence_events'][1] = dict(mark, rank=3, thread_id=11)
    assert len(project_frame_fields(card)['target']['analysis_results']) == 4


def test_dependency_io_reduces_repeated_wakes_before_serializing():
    def edge(identity, stamp, target_event, owners):
        return dict(id=identity, kind='wakeup', source_thread='20', target_thread='10',
                    source_event_id='worker', target_event_id=target_event, target_ms=stamp,
                    root_decision_ids=owners)

    window = dict(
        duration_ms=100, source_id='trace', main_thread_key='10',
        tracks=[
            dict(thread_key='10', kind='state', events=[dict(id='wait-a'), dict(id='wait-b')]),
            dict(thread_key='20', kind='state', events=[dict(id='worker'), dict(id='context')]),
        ],
        relations=[edge('early', 4, 'wait-a', ['io']), edge('late', 8, 'wait-b', ['io']),
                   edge('shared', 4, 'wait-a', ['io', 'other'])],
        preview_selection=dict(schema='native-preview-selection/1', authoritative=True,
                               fixed_thread_ids=[10], causal_thread_ids=[20],
                               relation_ids=['early', 'late', 'shared']),
    )
    cause = dict(root_cause_id='io_blocking', rank=1, native_decision_id='io',
                 sleep_detail=dict(blocker_thread_id=20))
    card = dict(target=dict(analysis_results=[cause]), trace_evidence=dict(target=window))
    compact = project_frame_fields(card)['trace_evidence']['target']
    assert compact['preview_selection']['relation_ids'] == ['late', 'shared']
    assert [row['id'] for row in compact['relations']] == ['late', 'shared']
    assert compact['tracks'][1]['events'] == [dict(id='worker')]
    assert len(window['tracks'][1]['events']) == 2
    # The frame ledger uses the earlier wake too. The legacy decision rank
    # must not discard it or the worker's measured scheduler context.
    window['relations'][0]['source_lines'] = [42, 45]
    card['target']['frame_attribution'] = dict(entry_blockers=dict(
        sleep=[dict(wake_paths=[[1000, 4000, [10, 20, 42, 45]]])]))
    projected = project_frame_fields(card)['trace_evidence']['target']
    assert projected['preview_selection']['relation_ids'] == ['early', 'late', 'shared']
    assert len(projected['tracks'][1]['events']) == 2


@pytest.mark.parametrize('storage',['inline','external','lazy'])
def test_production_renderer_compacts_inline_disk_rows_and_lazy_sidecars(tmp_path,storage):
    data=json.loads((ROOT/'sample_report_data.json').read_text(encoding='utf-8'))
    item=dict(data['frame']['items'][0],trace_evidence=evidence(4))
    count=256 if storage=='lazy' else 1
    rows=JsonRows(directory=tmp_path) if storage=='external' else None
    try:
        if rows is not None:
            rows.append_row(item);items=rows
        else:items=[item]*count
        data['frame']['items']=items
        html=''.join(ReportRenderer().chunks(data,lazy_evidence=storage=='lazy',scratch_dir=tmp_path))
        payload=json.loads(re.search(r'const REPORT_DATA = (.*?);</script>',html,re.S)[1])
        saved=payload['frame']['items'][0]['trace_evidence']
        if storage=='lazy':
            key=saved['_codrax_lazy_evidence']
            saved=json.loads(re.search(r'id="'+key+r'">(.*?)</script>',html,re.S)[1])
        assert len(saved['target']['evidence_events'])==1
        assert len(saved['target']['evidence_events'][0]['events'])==4
        assert len(item['trace_evidence']['target']['evidence_events'])==4
    finally:
        if rows is not None:rows.close()
