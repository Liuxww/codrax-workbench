"""Single-version publication shares native operation counts with comparison."""
from contextlib import nullcontext

import pytest

from perfsage.vnext import completed_frames
from perfsage.vnext.contracts import stable_id
from perfsage.vnext.frame_card_records import SCHEMA
from perfsage.vnext.frame_card_report import compose, render_chunks
from perfsage.vnext.result_store import write_result
from test_operation_count_projection import row
from test_report_baseline_view import card, payload


def test_single_version_without_operation_rows_does_not_request_model(monkeypatch,tmp_path):
    from types import SimpleNamespace
    from perfsage.vnext import operation_agent_summary as summaries
    monkeypatch.setattr(summaries.version_summary,'_eligible',lambda *args:True)
    monkeypatch.setattr(summaries.version_summary,'add_summary',lambda context,result,**kwargs:result)
    def unexpected(*args):
        raise AssertionError('empty single version must not request a model')
    monkeypatch.setattr(summaries,'model_settings',unexpected)
    result=dict(report_layout=dict(has_baseline=False),overview=dict(operation_comparison=dict(rows=[])))
    assert summaries.add_summaries(SimpleNamespace(manifest={},run=tmp_path),result)==result


def test_first_publication_creates_single_version_summary_for_each_platform(tmp_path, monkeypatch):
    from perfsage.vnext import run_publication
    from perfsage.vnext.run_pipeline import AnalysisContext

    config = dict(report_summary_scope='version', analysis_intensity='low', frame_platform='auto')
    context = AnalysisContext(tmp_path, dict(run_id='run', config=config), config, 1, 'native', 'fp', None, 0)
    platforms = ('harmony', 'guest', 'aosp')
    reports = {platform: dict(overview=dict(operation_comparison=dict(status='available', rows=[])))
               for platform in platforms}
    result = dict(frame_card_schema=SCHEMA, report_layout=dict(has_baseline=False), platform_reports=reports)
    monkeypatch.setattr(run_publication, 'persist_analysis', lambda context, validated, **kwargs: validated.result)

    published = run_publication._publish_platform_reports(context, result, [], lambda: False)

    for platform in platforms:
        summary = published['platform_reports'][platform]['overview']['agent_version_summary']
        assert summary['status'] == 'succeeded', (platform, summary)
        assert summary['html'].startswith('<div class="version-result"><div class="version-lead">')
        assert '<h3>版本总结</h3>' not in summary['html']
        assert (tmp_path/'platforms'/platform/'version-summary'/'single-version-evidence.json').is_file()


def test_single_agent_uses_version_layout_with_current_scope_and_evidence():
    from perfsage.vnext.single_version_summary import _render

    packet=dict(total_frames=4,operation_count=2,complete=False,unexplained_frames=1,
                findings=[],io_observations=[])
    issues=('<section lang="zh-CN"><p>测量占用较高</p><ol><li class="version-issue">'
            '<a href="#" data-version-operation-row="1">查看操作</a></li></ol></section>')
    html=_render(packet,version=True,version_issues=issues)
    assert html.startswith('<div class="version-result"><div class="version-lead"><strong>共 4 帧丢帧，分布在 2 项操作。</strong>')
    assert '<p class="scope-note">采集或统计覆盖不完整。' in html
    assert '各项帧数和时长不可相加' not in html
    assert html.count(issues)==1
    assert html.index(issues)<html.index('data-version-evidence')<html.index('另有 1 帧')
    assert '基线' not in html and '净增' not in html
    assert '<details class="version-scope single-version-evidence"' in html


@pytest.mark.parametrize('status', ['succeeded', 'partial'])
def test_single_version_composes_and_renders_operation_counts(tmp_path, status):
    sources=[dict(source_id='source-target',side='target',status='observed')]
    manifest=dict(run_id='single',sources=sources,config={})
    rows=[dict(row(identity,'target',operation,count),frame_card=card(identity),frame_result_complete=True)
          for identity,operation,count in [('open','Open',2),('scroll','Scroll',5)]]
    request=dict(unit_identity='unit',analysis_fingerprint='fp',implementation={},manifest=manifest)
    result=dict(unit_identity='unit',analysis_fingerprint='fp',analysis=dict(status=status,
        frame_result_schema='completed-frame-results/1',frame_card_schema=SCHEMA,
        sources=sources,findings=rows),receipt=dict(source_identities=sources))
    ref=completed_frames.save(tmp_path,request,result,nullcontext,lambda:False)
    report=compose(manifest,[ref],'fp',{},cancelled=lambda:False)
    try:
        comparison=report['overview']['operation_comparison']
        assert [(r['atom_scene_operation'],r['target_count']) for r in comparison['rows']]==[
            ('Scroll',5),('Open',2)]
        assert comparison['count_comparison_available'] is (status=='succeeded')
        expected_rows=[dict(r,operation_id=stable_id('operation',('App','Case',r['atom_scene_operation'])))
                       for r in comparison['rows']]
        expected_links=sorted((r['operation_id'],r['target_count']) for r in expected_rows)
        # Historical saved reports can recover this table without reanalysis.
        for legacy in (False,True):
            overview=dict(report['overview'])
            if legacy:overview.pop('operation_comparison')
            path=tmp_path/('legacy.json' if legacy else 'analysis.json')
            write_result(path,dict(report,overview=overview))
            html=''.join(render_chunks(path))
            rendered=payload(html)['overview']
            assert rendered['operation_comparison']==dict(comparison,rows=expected_rows)
            links=[(link['operation_id'],link['target_count'])
                   for app in rendered['application_comparison']['rows'] for link in app['operations']]
            assert sorted(links)==expected_links
            panel=html.split('id="operationComparisonPanel"',1)[1].split('</section>',1)[0]
            assert '操作丢帧数量' in panel
            assert '<th>丢帧数量 ↓</th>' in panel
            assert '<th>基线丢帧</th>' not in panel
            assert '<th>差值 ↓</th>' not in panel
            assert '<th>操作分析</th>' in panel
            assert 'id="operationAnalysisDialog"' in panel
    finally:
        report['findings'].close()
