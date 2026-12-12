"""Retired pages must have neither producers nor a saved-report revival path."""
from copy import deepcopy
from pathlib import Path

import pytest

from perfsage.vnext.report import _render_projected


def test_saved_report_projects_only_visible_rows_and_shell(tmp_path,monkeypatch):
    from contextlib import nullcontext
    from perfsage.vnext import external_report,report
    raw={'findings':[{'private':'unused'}]}
    data={'frame':{'items':[{'frame_key':'a'}]}}
    (tmp_path/'saved.json').write_text('{}',encoding='utf8')
    monkeypatch.setattr(external_report,'project_report',lambda *args,**kwargs:nullcontext((data,raw)))
    def project(row):
        assert row is not raw
        return dict(row,projected=True)
    def render(page,*args,**kwargs):
        assert page['projected']
        assert list(page['frame']['items'])==[dict(frame_key='a',projected=True)]
        yield 'rendered'
    monkeypatch.setattr(report,'_render_projected',render)
    assert list(report.render_saved_chunks(tmp_path/'saved.json',projection=project))==['rendered']


PAGE_FIELDS = (
    'root_cause_evidence', 'root_version_comparison', 'saved_core_evidence',
    'unified_scope_previews', 'progressive_diagnosis', 'cross_scope_mining',
    'solutions', 'application_resource_previews', 'application_function_running',
    'application_special_jank', 'comparison_work_measurements',
)


@pytest.mark.parametrize('mode', ['single_dataset', 'comparison'])
def test_old_saved_report_has_only_core_pages(monkeypatch, mode):
    from perfsage.reporting import ReportRenderer
    seen = {}

    def chunks(self, data, **kwargs):
        seen.update(deepcopy(data))
        yield 'core'

    monkeypatch.setattr(ReportRenderer, 'chunks', chunks)
    data = dict(report_layout={'pages': ['overview', 'root-cause', 'application', 'operation', 'frame']},
                frame={'items': []}, overview={})
    data.update({key: {'old': 'retired page payload'} for key in PAGE_FIELDS})
    result = dict(analysis_mode=mode, root_cause_categories={'old': True})
    original = deepcopy(result)
    assert ''.join(_render_projected(data, result, None)) == 'core'
    assert seen['report_layout']['pages'] == ['overview', 'frame']
    assert not set(PAGE_FIELDS).intersection(seen)
    assert result == original


def test_real_template_does_not_load_retired_pages_or_scripts():
    import json
    root = Path(__file__).resolve().parents[1]
    data = json.loads((root / 'sample_report_data.json').read_text('utf8'))
    data['report_layout'] = dict(data.get('report_layout') or {},
                                pages=['overview', 'root-cause', 'application', 'frame'])
    html = ''.join(_render_projected(data, {}, None))
    assert 'id="page-overview"' in html and 'id="page-frame"' in html
    assert 'id="page-root-cause"' not in html and 'id="page-application"' not in html
    assert 'CodraxRootCauseEvidence' not in html
    assert 'unifiedApplicationDashboard' not in html
    assert 'data-page-target="root-cause"' not in html
    assert 'data-page-target="application"' not in html
    assert 'id="page-test-case"' not in html
    assert 'PerfSageFrameTimeline' not in html
    assert '.scope-comparison' not in html


def test_page_only_files_are_physically_deleted():
    root = Path(__file__).resolve().parents[1]
    for name in (
        'native/unit_work_evidence.cpp',
        'src/perfsage/vnext/root_cause_report.py',
        'src/perfsage/vnext/root_category_projection.py',
        'src/perfsage/vnext/report_version_comparison.py',
        'src/perfsage/vnext/application_trace_projection.py',
        'src/perfsage/vnext/application_function_projection.py',
        'src/perfsage/vnext/saved_core_evidence_report.py',
        'templates/pages/application.html', 'templates/pages/root_cause.html',
        'templates/partials/root_saved_evidence.html', 'static/root_cause_evidence.js',
        'templates/pages/test_case.html', 'static/frame_timeline.js',
        'static/scope_comparison.css',
    ):
        assert not (root / name).exists(), name


@pytest.mark.parametrize('has_baseline,target,baseline,expected',[
    (True,'V105','V100','V105 vs V100'),
    (True,'V105、V106','V100、V101','V105、V106 vs V100、V101'),
    (False,'V105','V100','V105'),
    (True,'release <105>','baseline & 100','release &lt;105&gt; vs baseline &amp; 100'),
])
def test_version_summary_title_uses_selected_names(has_baseline,target,baseline,expected):
    import json
    from jinja2 import Environment,FileSystemLoader,select_autoescape
    root=Path(__file__).resolve().parents[1]
    data=json.loads((root/'sample_report_data.json').read_text('utf8'))
    data['report_layout']={'has_baseline':has_baseline}
    data['overview']['version_comparison'].update(target_version_name=target,baseline_version_name=baseline)
    data['overview']['agent_version_summary']={'status':'succeeded','html':'<p>saved summary</p>'}
    env=Environment(loader=FileSystemLoader(root/'templates'),autoescape=select_autoescape())
    html=env.get_template('pages/overview.html').render(report_data=data,layout=data['report_layout'])
    title='版本丢帧总结 · '+expected
    assert f'<h2>{title} · codrax agent</h2>' in html
    assert f'<iframe title="{title}"' in html
    if not has_baseline:assert ' vs ' not in html
