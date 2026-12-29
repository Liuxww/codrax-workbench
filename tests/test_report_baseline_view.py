"""Saved baseline cards, including unpaired jank, reach offline reports."""
import json
import re

import pytest

from perfsage.reporting import ReportRenderer,ReportRenderError
from perfsage.vnext.frame_card_records import SCHEMA
from perfsage.vnext.frame_card_report import CardRecords,render_chunks
from perfsage.vnext.result_store import write_result


def card(identity):
    return dict(frame_key=identity,app_name='app',test_scene_name='case',atom_scene_operation='op',
        target=dict(function_name='doFrame '+identity,frame_duration_ms=40,
            trace_url='https://example.test/'+identity,analysis_results=[dict(
                root_cause='cause '+identity,status='supported',evidence='saved '+identity)]),
        baseline_match=dict(not_applicable=True))


def data():
    return dict(report_layout=dict(pages=['overview','frame'],has_baseline=True),
        overview=dict(version_comparison=dict(target_frame_count=1,baseline_frame_count=3,
            frame_count_delta=-2,frame_count_delta_ratio=-66.7),
            core_issues=[],issue_list=[],application_distribution=[],root_cause_distribution=[],
            operation_comparison=dict(status='available',rows=[])),
        frame=dict(overview=dict(target_frame_count=1,matched_frame_count=0,unmatched_frame_count=1,
            match_ratio=0,unmatched_ratio=100),items=[card('target')]))


def payload(html):
    return json.loads(re.search(r'const REPORT_DATA = (.*?);</script>',html,re.S)[1])


@pytest.mark.parametrize('target,matched,reference,expected,ratio',[
    (3,1,1,2,'66.7%'),(3,1,None,1,'33.3%'),(0,0,0,0,'0.0%')])
def test_frame_page_merges_operation_references(target,matched,reference,expected,ratio):
    source=data()
    overview=source['frame']['overview']
    overview.update(target_frame_count=target,matched_frame_count=matched)
    if reference is not None:overview['reference_frame_count']=reference
    html=ReportRenderer().render(source)
    page=html.split('<section id="page-frame"',1)[1].split('id="frameList"',1)[0]
    metric=page.split('已匹配基线</div>',1)[1].split('</article>',1)[0]
    assert f'<div class="metric-value">{expected}</div>' in metric
    assert ratio in metric
    assert '同操作参考' not in metric
    assert '<div class="metric-label">同操作参考</div>' not in page
    assert '<option value="reference">' not in page
    # Rendering combines display counts without changing saved matching facts.
    assert payload(html)['frame']['overview']==overview


def test_frame_page_counts_reviewed_reference_as_matched(tmp_path):
    source=data()
    frame=source['frame']
    frame['operation_matching_applied']=True
    frame['items']=[
        dict(card('matched'),baseline_match=dict(matched=True)),
        dict(card('reference'),frame_count=2,baseline_match=dict(matched=False,reference_only=True)),
        dict(card('unmatched'),baseline_match=dict(matched=False)),
    ]
    html=''.join(ReportRenderer().chunks(source,lazy_evidence=True,scratch_dir=tmp_path))
    shown=payload(html)['frame']
    assert shown['reviewed_match_counts']==dict(matched=3,unmatched=1)
    assert shown['items'][1]['baseline_match']==dict(matched=False,reference_only=True)
    page=html.split('<section id="page-frame"',1)[1].split('id="frameList"',1)[0]
    matched=page.split('已匹配基线</div>',1)[1].split('</article>',1)[0]
    assert '<div class="metric-value">3</div>' in matched
    assert '75.0%' in matched


@pytest.mark.parametrize('comparable',[True, False])
def test_comparison_exclusions_keep_cards_outside_both_ratios(comparable):
    from perfsage.vnext.legacy_report_adapter import _assemble_report, _project_frames
    from perfsage.vnext.report_models import FrameCauseSummary, GroupCases, ReportAccounting, ReportTotals
    from perfsage.vnext.summary_frame_review import project_frame_review
    from test_report_io_projection import finding

    business=dict(finding(), observation_id='h', scope=dict(frame_comparison_basis='business_step_only'))
    missing=dict(finding(), observation_id='g', comparison=dict(frame_match=dict(
        status='unmatched', comparison_exclusion='missing_operation', reason_summary='基线未执行此操作')))
    rows={'h':business, 'g':missing}
    source=data()
    frames=_project_frames(rows.values(),rows,set(rows),source['report_layout'],{},{},{})
    assert frames[0]['baseline_match']['comparison_exclusion']=='business_step_only'
    assert frames[1]['baseline_match']['reason']=='基线未执行此操作'
    assert all(f['baseline_match']['not_applicable'] and not f['baseline_match']['matched'] for f in frames)
    key=tuple(frames[1].get(k) for k in ('frame_key','app_name','test_scene_name','atom_scene_operation'))
    review={key:dict(operation_match=dict(candidates=[dict(frame_id=12)],basis='single_control'))}
    assert project_frame_review(frames[1],review) is frames[1]
    if comparable:
        frames.extend([dict(card('paired'),baseline_match=dict(matched=True)),
                       dict(card('unmatched'),baseline_match=dict(matched=False))])
    report=_assemble_report(result={}, profile=source['report_layout'], comparison_summary={},
        totals=ReportTotals(len(frames),1,len(frames),0), frames=frames, group_cases=GroupCases([],{}),
        roots=FrameCauseSummary([],[]), accounting=ReportAccounting([]))
    overview=report['frame']['overview']
    assert overview['target_frame_count']==report['overview']['version_comparison']['target_frame_count']==len(frames)
    assert overview['comparable_frame_count']==len(frames)-2 and overview['excluded_frame_count']==2
    assert overview['comparison_exclusions']=={'business_step_only':1,'missing_operation':1}
    assert overview['matched_frame_count']==overview['unmatched_frame_count']==int(comparable)
    assert overview['match_ratio']==overview['unmatched_ratio']==(50 if comparable else None)
    source['frame']=report['frame']
    html=ReportRenderer().render(source)
    page=html.split('<section id="page-frame"',1)[1].split('id="frameList"',1)[0]
    assert '2 帧不参与匹配' in page
    assert page.count('50.0%' if comparable else '无可比帧')==2
    assert len(payload(html)['frame']['items'])==len(frames)


@pytest.mark.parametrize('available',[False,True])
def test_saved_cards_publish_independent_baseline_inventory(tmp_path,available):
    source=data()
    source['overview']['operation_execution_coverage']=dict(operation_index_coverage=[
        dict(side=side,source_ids=[side],test_case_execution_id='internal',display_execution_id=label)
        for side,label in [('target','T-17'),('baseline','B-21')]])
    rows=[dict(observation_id=side,source_id=side,side=side,metric_kind='jank',count=count,frame_card=card(side))
        for side,count in [('target',1),('baseline',3)]]
    rows.append(dict(observation_id='normal',side='baseline',metric_kind='jank_reference',count=0,frame_card=card('normal')))
    value=dict(frame_card_schema=SCHEMA,report_layout=source['report_layout'],overview=source['overview'],
        frame_page_overview=source['frame']['overview'],findings=rows)
    if available:value['baseline_frame_cards_available']=True
    path=tmp_path/'analysis.json';write_result(path,value)
    def project(value):
        if 'target' in value:return dict(value,target=dict(value['target'],trace_url='scrubbed'))
        return value
    shown=payload(''.join(render_chunks(path,projection=project)))['frame']
    assert len(shown['items'])==1
    assert shown['items'][0]['frame_key']=='target'
    assert shown['items'][0]['display_execution_id']=='T-17'
    assert shown['baseline_items_available'] is available
    if available:
        assert [row['frame_key'] for row in shown['baseline_items']]==['baseline']
        baseline=shown['baseline_items'][0]
        assert baseline['display_execution_id']=='B-21'
        assert baseline['frame_count']==3
        assert baseline['target']['analysis_results'][0]['evidence']=='saved baseline'
        assert baseline['target']['trace_url']=='scrubbed'
    else:assert 'baseline_items' not in shown


def test_publication_retains_both_versions():
    class Source:
        references=[{}]
        def iter_records(self,index):
            yield dict(side='target',frame_card=card('target'))
            yield dict(side='baseline',frame_card=card('unpaired'))
    assert [row['side'] for row in CardRecords(Source())]==['target','baseline']


def test_baseline_inventory_excludes_matched_jank_references(tmp_path):
    source=data()
    # Fifty matched baseline janks also have separate reference cards for
    # target comparisons. They are not fifty additional detected frames.
    baselines=[dict(observation_id='baseline-'+str(i),side='baseline',metric_kind='jank',count=1,
        frame_card=card('baseline-'+str(i))) for i in range(140)]
    references=[dict(observation_id='reference-'+str(i),side='baseline',metric_kind='jank_reference',count=1,
        frame_card=card('reference-'+str(i))) for i in range(50)]
    source['overview']['version_comparison']['baseline_frame_count']=140
    value=dict(frame_card_schema=SCHEMA,report_layout=source['report_layout'],overview=source['overview'],
        frame_page_overview=source['frame']['overview'],baseline_frame_cards_available=True,
        findings=references+[dict(observation_id='target',side='target',metric_kind='jank',count=1,
            frame_card=card('target'))]+baselines)
    path=tmp_path/'analysis.json';write_result(path,value)
    shown=payload(''.join(render_chunks(path)))
    assert len(shown['frame']['baseline_items'])==shown['overview']['version_comparison']['baseline_frame_count']==140
    assert [item['frame_key'] for item in shown['frame']['baseline_items']]==[row['observation_id'] for row in baselines]
    assert [item['frame_key'] for item in shown['frame']['items']]==['target']


@pytest.mark.parametrize('target_label,expected',[
    ('shared',[('shared',1,110,100),('baseline only',0,20,0),('原因待确认',0,10,0)]),
    ('cause target',[('cause target',1,0,100),('shared',0,110,0),('baseline only',0,20,0),
                     ('原因待确认',0,10,0)]),
],ids=['shared-first-cause','stale-overview-title'])
def test_reopening_saved_report_repairs_incomplete_baseline_root_distribution(tmp_path,monkeypatch,target_label,expected):
    from perfsage import native_unit
    source=data()
    source['overview']['root_cause_distribution']=[dict(root_cause='shared',affected_frames=1,
        total_frame_ratio=100,baseline_count=110,aggregation_basis='displayed_first_conclusion')]
    source['overview']['version_comparison']['baseline_frame_count']=140
    # The saved overview may have grouped the target under a stale title.
    target=card('target')
    target['target']['analysis_results'][0]['root_cause']=target_label
    rows=[]
    for index,label in enumerate(['shared']*110+['baseline only']*20+[None]*10):
        identity='baseline-'+str(index);page=card(identity)
        page['target']['analysis_results']=[dict(root_cause=label)] if label else []
        rows.append(dict(observation_id=identity,side='baseline',metric_kind='jank',count=1,frame_card=page))
    value=dict(frame_card_schema=SCHEMA,report_layout=source['report_layout'],overview=source['overview'],
        frame_page_overview=source['frame']['overview'],baseline_frame_cards_available=True,
        findings=[dict(observation_id='target',side='target',metric_kind='jank',count=1,
            frame_card=target)]+rows)
    path=tmp_path/'analysis.json';write_result(path,value)
    saved=path.read_bytes()
    def forbidden(*a,**kw):raise AssertionError('reopening a saved report must not reanalyse Trace')
    monkeypatch.setattr(native_unit,'execute',forbidden)
    shown=payload(''.join(render_chunks(path)))
    roots=shown['overview']['root_cause_distribution']
    assert sum(row['baseline_count'] for row in roots)==len(shown['frame']['baseline_items'])==140
    assert shown['overview']['root_cause_distribution_basis']=='single_frame_first_conclusion'
    assert [(r['root_cause'],r['affected_frames'],r['baseline_count'],r['total_frame_ratio'])
            for r in roots]==expected
    assert sum(row['affected_frames'] for row in roots)==1
    assert path.read_bytes()==saved


@pytest.mark.parametrize('platform',['harmony','guest','aosp'])
def test_reopening_old_difference_overview_counts_standalone_cards(tmp_path,platform):
    source=data()
    source['overview']['root_cause_distribution']=[dict(root_cause='旧差异标题',affected_frames=1,baseline_count=0)]
    target=card('target')
    target.update(baseline_match=dict(matched=True),conclusion_mode='difference',
                  difference_results=[dict(root_cause='旧差异标题',rank=1)])
    rows=[dict(observation_id=side,side=side,metric_kind='jank',scope=dict(report_platform=platform),
               count=count,frame_card=page) for side,count,page in (
                   ('target',1,target),('baseline',3,card('baseline')))]
    value=dict(frame_card_schema=SCHEMA,report_layout=source['report_layout'],overview=source['overview'],
        frame_page_overview=source['frame']['overview'],baseline_frame_cards_available=True,findings=rows)
    if platform in ('harmony','guest'):
        value['platform_reports']={platform:dict(overview=value['overview'],frame_page_overview=value['frame_page_overview'])}
    path=tmp_path/'analysis.json';write_result(path,value)
    html=''.join(render_chunks(path))
    if platform in ('harmony','guest'):
        assert f'data-platform-report="{platform}"' in html
        shown=json.loads(re.search(r'<script type="application/json" data-platform-payload>(.*?)</script>',html,re.S)[1])
    else:
        shown=payload(html)
    assert '各按单帧分析的首条结论统计' not in html
    assert 'frameViewDescription' not in html and '图例附基线' not in html
    assert [(r['root_cause'],r['affected_frames'],r['baseline_count'])
            for r in shown['overview']['root_cause_distribution']]==[('cause target',1,0),('cause baseline',0,3)]
    assert shown['frame']['items'][0]['difference_results'][0]['root_cause']=='旧差异标题'


def test_two_version_evidence_sidecars_do_not_collide(tmp_path):
    value=data()
    for field,identity in [('items','target'),('baseline_items','baseline')]:
        value['frame'][field]=[dict(card(identity+str(i)),trace_evidence=dict(
            title=identity,target=dict(start_ns=0,end_ns=1,threads=[]))) for i in range(256)]
    html=''.join(ReportRenderer().chunks(value,lazy_evidence=True,scratch_dir=tmp_path))
    frame=payload(html)['frame']
    identities=[frame[field][0]['trace_evidence']['_codrax_lazy_evidence']
        for field in ('items','baseline_items')]
    assert identities[0]!=identities[1]
    for identity in identities:assert 'id="'+identity+'"' in html


def test_baseline_cards_use_same_validation():
    value=data();value['frame']['baseline_items']=[dict(frame_key='invalid')]
    with pytest.raises(ReportRenderError,match='target must be an object'):
        ReportRenderer().render(value)


def test_reverse_report_keeps_current_and_control_trace_links(tmp_path):
    source=data()
    scope=dict(test_case_name='case',test_case_execution_id='1',operation_name='op')
    reverse=dict(card('b'),comparison_direction='baseline_to_target',baseline_match=dict(matched=True),
                 baseline=dict(card('t')['target'],source_id='t',frame_status='jank'))
    sources=[dict(source_id=sid,side=side,path=f'/{sid}.sys',report_operations=[['case','1','op']])
             for side,sid in [('target','t'),('target','t2'),('baseline','b')]]
    rows=[dict(observation_id=key,source_id=key,side=side,metric_kind='jank',scope=scope,count=1,frame_card=page)
          for side,key,page in [('target','t',card('t')),('baseline','b',reverse)]]
    path=tmp_path/'analysis.json'
    write_result(path,dict(frame_card_schema=SCHEMA,report_layout=source['report_layout'],overview=source['overview'],
        sources=sources,frame_page_overview=source['frame']['overview'],baseline_frame_cards_available=True,findings=rows))
    saved,=payload(''.join(render_chunks(path)))['frame']['baseline_items']
    assert saved['comparison_direction']=='baseline_to_target'
    assert [r['source_id'] for r in saved['target_traces']]==['b']
    assert {r['source_id'] for r in saved['baseline_traces']}=={'t','t2'}
    assert saved['baseline']['source_id']=='t'
