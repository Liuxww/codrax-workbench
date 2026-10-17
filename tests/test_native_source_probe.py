"""Read-only probe acceptance through the production complete-unit ABI."""
import json
from pathlib import Path

import pytest

from perfsage import native_unit
from perfsage.vnext import engine
from perfsage.vnext.native_probe import probe_inputs


TRACE=(
    'app-10 ( 10) [000] .... 1.000000: sched_switch: prev_comm=other prev_pid=20 prev_prio=120 prev_state=R ==> next_comm=app next_pid=10 next_prio=120\n'
    'app-10 ( 10) [000] .... 1.001000: tracing_mark_write: B|10|Choreographer#doFrame 1\n'
    'app-10 ( 10) [000] .... 1.020000: tracing_mark_write: E|10\n'
    'app-10 ( 10) [000] .... 1.030000: sched_switch: prev_comm=app prev_pid=10 prev_prio=120 prev_state=S ==> next_comm=other next_pid=20 next_prio=120\n')


def _forbid_legacy(monkeypatch):
    def forbidden(*args,**kwargs):
        raise AssertionError('probe re-entered the retired Python fact path')
    monkeypatch.setattr(engine,'_snapshot_source',forbidden,raising=False)
    monkeypatch.setattr(engine,'query_snapshot',forbidden,raising=False)
    import perfsage.trace_pipeline_vnext as pipeline
    monkeypatch.setattr(pipeline,'snapshot',forbidden)
    monkeypatch.setattr(pipeline,'query_snapshot',forbidden)


def _metrics(tmp_path,name):
    path=tmp_path/'metrics.json'
    path.write_text(json.dumps({'records':[dict(record_id='probe-metric',metric_kind='jank',
        metric_definition_id='external',definition_revision='r1',side='target',count=1,
        locations=[dict(trace_id=name,unit='us',start=1001000,end=1020000)])]}),encoding='utf-8')
    return path


def test_actual_native_probe_uses_one_source_unit_and_no_root_decisions(tmp_path,monkeypatch):
    _forbid_legacy(monkeypatch)
    first=tmp_path/'one.ftrace';second=tmp_path/'two.ftrace'
    first.write_text(TRACE,encoding='utf-8');second.write_text(TRACE,encoding='utf-8')
    invoke=native_unit.execute;requests=[]
    def observed(request,**kwargs):
        assert request['planning_mode']=='source_probe'
        assert len(request['manifest']['sources'])==1
        result=invoke(request,**kwargs)
        assert not result['analysis'].get('findings')
        assert not result['analysis'].get('groups')
        assert result['continuation']['investigation']['eligible_observation_ids']==[]
        requests.append(request)
        return result
    monkeypatch.setattr(native_unit,'execute',observed)
    home=tmp_path/'owned-probe'
    result=probe_inputs([first,second],metrics=_metrics(tmp_path,first.name),work_directory=home)
    assert result['schema']=='perfsage-vnext-probe/1'
    assert result['summary']['supported']==2
    assert result['metric_probe']['matched']==1
    assert len(requests)==2
    assert not requests[0]['manifest']['metrics']
    assert requests[-1]['manifest']['metrics']
    assert list(home.iterdir())==[]
    source=result['sources'][0]
    assert source['clock']['first_ns']==1000000000
    assert source['clock']['last_ns']==1030000000
    assert source['identity']['thread_count']>=1
    assert source['extractor_backend']=='cpp_fact_store'
    assert 'scheduler_intervals' in source['capabilities']
    delivery=next(row for row in source['evidence_capabilities']['families'] if row['family']=='binder_delivery')
    assert delivery['event_count'] is None
    assert delivery['evidence_status']=='unavailable'
    assert not delivery['complete']


def test_actual_native_probe_keeps_duplicate_trace_names_ambiguous(tmp_path,monkeypatch):
    _forbid_legacy(monkeypatch)
    paths=[]
    for name in ('a','b'):
        folder=tmp_path/name;folder.mkdir();path=folder/'same.ftrace'
        path.write_text(TRACE,encoding='utf-8');paths.append(path)
    result=probe_inputs(paths,metrics=_metrics(tmp_path,'same.ftrace'),work_directory=tmp_path/'probe')
    assert result['metric_probe']['matched']==0
    association=result['metric_associations'][0]
    assert association['status']=='missing_trace_or_ambiguous'
    assert all(row['source_id'] is None for row in association['locations'])


def test_probe_preserves_budget_failure_without_claiming_empty_facts(tmp_path,monkeypatch):
    _forbid_legacy(monkeypatch)
    path=tmp_path/'limited.ftrace';path.write_text(TRACE,encoding='utf-8')
    config=tmp_path/'limits.json';config.write_text(json.dumps({'budgets':{'max_events_per_trace':1}}),encoding='utf-8')
    result=probe_inputs([path],config_path=config,work_directory=tmp_path/'probe')
    assert result['sources'][0]['status']=='budget_exhausted'
    assert result['summary']['supported']==0
    assert result['summary']['budget_exhausted']==1
    assert all(row['event_count'] is None for row in result['sources'][0]['evidence_capabilities']['families'])


def test_empty_probe_retains_unresolved_metric_instead_of_zero_problem_count(tmp_path):
    result=probe_inputs([],metrics=_metrics(tmp_path,'missing.ftrace'),work_directory=tmp_path/'probe')
    assert result['sources']==[]
    assert result['summary']['total']==0
    assert result['metric_probe']['records']==1
    assert result['metric_probe']['matched']==0
    assert result['metric_probe']['unresolved']==1


def test_probe_cancels_between_sources_and_releases_owned_assets(tmp_path,monkeypatch):
    path=tmp_path/'cancel.ftrace';path.write_text(TRACE,encoding='utf-8')
    second=tmp_path/'later.ftrace';second.write_text(TRACE,encoding='utf-8')
    invoke=native_unit.execute;completed=[];home=tmp_path/'probe'
    def observed(request,**kwargs):
        result=invoke(request,**kwargs);completed.append(True);return result
    monkeypatch.setattr(native_unit,'execute',observed)
    with pytest.raises(native_unit.NativeUnitCancelled):
        probe_inputs([path,second],cancelled=lambda:bool(completed),work_directory=home)
    assert len(completed)==1
    assert list(home.iterdir())==[]
    assert path.read_text(encoding='utf-8')==TRACE


def test_probe_acquisition_error_is_a_failed_source_not_an_empty_success(tmp_path,monkeypatch):
    from perfsage.vnext import native_probe
    path=tmp_path/'unavailable.ftrace';path.write_text(TRACE,encoding='utf-8')
    def unavailable(*args,**kwargs):
        raise OSError('synthetic copy unavailable')
    monkeypatch.setattr(native_probe,'_prepare_assets',unavailable)
    result=probe_inputs([path],work_directory=tmp_path/'probe')
    assert result['summary']['failed']==1
    assert result['summary']['supported']==0
    assert result['stage_metrics'][1]['status']=='partial'
    assert 'synthetic copy unavailable' in result['sources'][0]['error']


def test_cli_probe_delegates_to_actual_native_facts(tmp_path,monkeypatch,capsys):
    _forbid_legacy(monkeypatch)
    from perfsage.vnext.cli import main
    path=tmp_path/'cli.ftrace';path.write_text(TRACE,encoding='utf-8')
    output=tmp_path/'probe.json'
    assert main(['probe',str(path),'--output',str(output)])==0
    document=json.loads(output.read_text(encoding='utf-8'))
    assert document['summary']['supported']==1
    assert document['sources'][0]['scheduler_backend']=='cpp_fact_store'
    assert json.loads(capsys.readouterr().out)['schema']==document['schema']
