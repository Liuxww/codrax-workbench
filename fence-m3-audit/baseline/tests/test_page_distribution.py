from copy import deepcopy
from perfsage.vnext.page_distribution import page_distribution


def metric(identity,side='target',page='Home',count=1,app='com.example.app'):
    return dict(metric_id=identity,side=side,metric_kind='jank',count=count,
                scope=dict(application=app,page_name=page))


def test_pages_count_authoritative_jank_metrics_once_and_preserve_inputs():
    rows=[metric('t'),metric('t'),metric('b','baseline'),metric('normal',count=0),
          metric('missing',page=None),metric('other',app='com.other.app')]
    before=deepcopy(rows)
    assert page_distribution(rows,[])==[
        dict(app_name='com.example.app',page_name='Home',target_count=1,baseline_count=1),
        dict(app_name='com.other.app',page_name='Home',target_count=1,baseline_count=0)]
    assert rows==before


def test_missing_page_is_not_invented_and_findings_only_fill_metadata():
    rows=[dict(metric_id='t',side='target',metric_kind='jank',count=1)]
    findings=[dict(metric('t'),observation_id='one'),dict(metric('t'),observation_id='two')]
    assert page_distribution(rows,findings)[0]['target_count']==1
    assert page_distribution([],findings)[0]['target_count']==1
    assert page_distribution([metric('t',page=None)],findings)==[]


def test_page_table_only_appears_with_observed_pages_and_escapes_names():
    from perfsage.vnext.legacy_report_adapter import adapt
    from perfsage.reporting import ReportRenderer
    from pathlib import Path
    rows=[metric('t',page='<script>Home</script>')]
    result=dict(metrics=rows,ledgers=dict(by_metric_kind=dict(jank=dict(target=2,baseline=0))))
    report=adapt(result,explanation_source=lambda *args,**kwargs:{})
    assert report['overview']['page_coverage']['target_count']==1
    html=ReportRenderer(project_root=Path(__file__).resolve().parents[1]).render(report)
    assert '丢帧页面分布' in html and '&lt;script&gt;Home&lt;/script&gt;' in html
    assert 'page_distribution' not in adapt({},explanation_source=lambda *args,**kwargs:{})['overview']
