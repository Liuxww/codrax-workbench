import copy
import json
import re
from pathlib import Path

import pytest

from perfsage.reporting import ReportRenderer, _compact_trace_marks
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
