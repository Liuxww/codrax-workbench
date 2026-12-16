"""Catalogue coverage is execution evidence, never a frame assignment."""
from contextlib import nullcontext
import json
import re

import pytest

from perfsage.vnext import completed_frames
from perfsage.vnext.frame_card_records import SCHEMA
from perfsage.vnext.frame_card_report import compose, render_chunks
from perfsage.vnext.operation_count_projection import operation_comparison
from perfsage.vnext.operation_coverage import execution_lookup, operation_execution_coverage
from perfsage.vnext.result_store import write_result
from perfsage.workbench.prepared_metadata import _annotate_operation_coverage
from test_report_baseline_view import card, payload


def catalogue(tmp_path):
    sources, scopes = [], []
    for side, run, size in [('target','A',10), ('baseline','A',4), ('target','B',3)]:
        root = tmp_path/side/('音乐_'+run)
        common = dict(side=side, source_id=side+run, data_directory=str(root),
                      test_case_name='音乐', test_case_execution_id=run)
        sources.append(dict(common, path=str(root/'hitrace'/'a.sys'), status='observed'))
        scopes.extend(dict(common, operation_name='滑动', operation_index=i, start_us=i*10, end_us=i*10+5)
                      for i in range(1,size+1))
    return sources, scopes


def test_same_case_compares_both_versions_and_other_executions_on_reuse(tmp_path):
    sources, scopes = catalogue(tmp_path)
    metadata = _annotate_operation_coverage(dict(scopes=scopes), sources)
    coverage = metadata['operation_execution_coverage']
    assert coverage['status']=='partial' and coverage['frame_alignment']=='not_checked'
    assert coverage['with_operation_catalog']==3 and not coverage['missing_case_executions']
    assert [(row['side'],row['test_case_execution_id'],row['missing_ranges'])
            for row in coverage['operation_index_coverage']]==[
                ('target','A',[]),('baseline','A',[[5,10]]),('target','B',[[4,10]])]
    warning, = metadata['warnings']
    assert warning['code']=='operation_execution_coverage_incomplete'
    assert len(warning['operation_index_gaps'])==2
    assert _annotate_operation_coverage(metadata,sources)==metadata
    target = operation_execution_coverage([s for s in sources if s['side']=='target'],scopes)
    assert target['operation_index_coverage'][1]['missing_ranges']==[[4,10]]


def test_sparse_indices_duplicates_foreign_sources_and_missing_indices(tmp_path):
    sources, scopes = catalogue(tmp_path)
    sources.append(dict(sources[-1],source_id='second'))
    scopes.extend([dict(scopes[-1]),dict(scopes[-1],source_id='second',operation_index=6),
                   dict(scopes[-1],source_id='other',operation_index=99)])
    scopes[1].pop('operation_index')
    scopes[2]['operation_index']=2
    scopes[3]['operation_index']=3
    other=dict(sources[0],source_id='other',path=str(tmp_path/'阅读_A'/'hitrace'/'b.sys'),test_case_name='阅读')
    sources.append(other)
    scopes.append(dict(other,operation_name='浏览',operation_index=100))
    coverage=operation_execution_coverage(sources,scopes)
    full,baseline,short,unrelated=coverage['operation_index_coverage']
    assert full['index_status']=='unknown' and not full['missing_ranges']
    assert baseline['reference_count']==10
    assert short['operation_indices']==[1,2,3,6] and short['missing_ranges']==[[4,5],[7,10]]
    assert unrelated['reference_count']==1 and not unrelated['missing_ranges']


def test_missing_catalog_keeps_distinct_status_and_does_not_fill_unobserved_indices(tmp_path):
    sources, scopes = catalogue(tmp_path)
    scopes = [s for s in scopes if s['source_id']=='targetA' and s['operation_index'] in (1,3,4)]
    coverage = operation_execution_coverage(sources,scopes)
    full, baseline, short = coverage['operation_index_coverage']
    assert full['index_status']=='complete' and full['reference_count']==3
    assert len(coverage['missing_case_executions'])==2
    for item in (baseline,short):
        assert item['index_status']=='missing_catalog'
        assert item['missing_ranges']==[[1,1],[3,4]]


def unbound(source, count, platform):
    sid=source['source_id']
    return dict(source_id=sid,side=source['side'],metric_kind='jank',observation_id=sid,count=count,
                scope=dict(application='app',test_case_name='音乐',test_case_execution_id=source['test_case_execution_id'],
                           report_platform=platform,operation_binding_reason='frame_outside_operation_intervals'),
                frame_card=dict(card(sid),test_scene_name='音乐',atom_scene_operation=''),frame_result_complete=True)


@pytest.mark.parametrize('platform',['aosp','harmony','guest'])
def test_unbound_counts_and_saved_cards_show_only_their_own_execution(tmp_path,platform):
    sources, scopes = catalogue(tmp_path)
    rows=[unbound(s,n,platform) for s,n in zip(sources,(1,2,3))]
    lookup=execution_lookup(operation_execution_coverage(sources,scopes))
    comparison=operation_comparison([*rows,rows[-1]],4,2,executions=lookup)
    assert comparison['count_comparison_available']
    operation,=comparison['rows']
    assert operation['atom_scene_operation']=='未提供操作'
    assert [(d['execution_id'],d['frame_count'],d['missing_ranges']) for d in operation['unbound_executions']]==[
        ('A',1,[]),('A',2,[[5,10]]),('B',3,[[4,10]])]
    manifest=dict(run_id='coverage',sources=sources,local_scopes=scopes,config={})
    request=dict(unit_identity='unit',analysis_fingerprint='fp',implementation={},manifest=manifest)
    result=dict(unit_identity='unit',analysis_fingerprint='fp',analysis=dict(status='succeeded',
        frame_result_schema='completed-frame-results/1',frame_card_schema=SCHEMA,
        sources=sources,findings=rows),receipt=dict(source_identities=sources))
    ref=completed_frames.save(tmp_path,request,result,nullcontext,lambda:False)
    report=compose(manifest,[ref],'fp',{},cancelled=lambda:False)
    try:
        path=tmp_path/'analysis.json'
        write_result(path,report)
        html=''.join(render_chunks(path))
        if platform=='aosp':
            rendered=payload(html)
        else:
            assert f'data-platform-report="{platform}"' in html
            rendered=json.loads(re.search(r'data-platform-payload>(.*?)</script>',html,re.S)[1])
        assert rendered['overview']['operation_comparison']==comparison
        frames=rendered['frame']
        assert [item['unbound_operation']['missing_ranges'] for item in frames['items']]==[[],[[4,10]]]
        assert frames['baseline_items'][0]['unbound_operation']['missing_ranges']==[[5,10]]
    finally:
        report['findings'].close()
