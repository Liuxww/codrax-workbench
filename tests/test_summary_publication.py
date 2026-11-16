import json
from pathlib import Path
from types import SimpleNamespace

import pytest
from perfsage import native_unit
from perfsage.vnext.summary_publication import SummaryPublication
from perfsage.vnext.tasks import task_progress


def test_intermediate_refresh_failure_keeps_analysis_and_previous_report(tmp_path,monkeypatch):
    events=[];calls=[];run=tmp_path/'run';run.mkdir()
    context=SimpleNamespace(run=run,manifest=dict(run_id='run'),summary_observer=events.append)
    def persist(context,validated,**kwargs):
        calls.append(kwargs)
        if len(calls)==2:raise OSError('/private/report path failed')
        (run/'report.html').write_text('revision '+str(len(calls)),encoding='utf8')
    monkeypatch.setattr('perfsage.vnext.run_publication.persist_analysis',persist)
    with SummaryPublication(context,{},[],lambda:False) as summary:
        summary.refresh({},finished=0,total=2)
        summary.refresh({},finished=1,total=2)
        assert (run/'report.html').read_text('utf8')=='revision 1'
        assert summary.state['revision']==1 and summary.state['refresh_error']['code']=='report_refresh_failed'
        assert '/private/' not in json.dumps(summary.state)
        summary.refresh({},finished=2,total=2)
    assert all(call['terminal'] is False for call in calls)
    assert summary.state['summary_complete'] and summary.state['revision']==2
    progress=task_progress(tmp_path,'run')
    assert progress['stage']=='summary_finalization' and progress['summary_unbounded']
    assert progress['report_available'] and progress['finished']==2


def test_summary_publication_cancellation_is_not_swallowed(tmp_path):
    context=SimpleNamespace(run=tmp_path,manifest=dict(run_id='run'),summary_observer=None)
    summary=SummaryPublication(context,{},[],lambda:True)
    with pytest.raises(native_unit.NativeUnitCancelled):summary.refresh({},finished=0)


def test_lost_publication_lease_is_not_treated_as_refresh_fault(tmp_path,monkeypatch):
    stopped=[False]
    context=SimpleNamespace(run=tmp_path,manifest=dict(run_id='run'),summary_observer=None)
    def fail(*a,**k):
        stopped[0]=True
        raise RuntimeError('task lease superseded before publication')
    monkeypatch.setattr('perfsage.vnext.run_publication.persist_analysis',fail)
    summary=SummaryPublication(context,{},[],lambda:stopped[0])
    with pytest.raises(native_unit.NativeUnitCancelled):summary.refresh({},finished=0)
    assert 'refresh_error' not in summary.state


def test_superseded_owner_cannot_restore_summary_progress_marker(tmp_path):
    from contextlib import contextmanager
    @contextmanager
    def no_longer_owner():
        raise RuntimeError('task lease superseded before publication')
        yield
    context=SimpleNamespace(run=tmp_path,manifest=dict(run_id='run'),summary_observer=None,
        publication_guard=no_longer_owner)
    with pytest.raises(native_unit.NativeUnitCancelled):
        with SummaryPublication(context,{},[],lambda:True):pass
    assert not (tmp_path/'summary-progress.json').exists()


def test_summary_observer_failure_does_not_erase_progress(tmp_path,monkeypatch):
    def failed(state):raise RuntimeError('registry unavailable')
    context=SimpleNamespace(run=tmp_path,manifest=dict(run_id='run'),summary_observer=failed)
    monkeypatch.setattr('perfsage.vnext.run_publication.persist_analysis',lambda *a,**k:None)
    with SummaryPublication(context,{},[],lambda:False) as summary:
        summary.refresh({},finished=1,total=1)
    assert summary.state['revision']==1 and summary.state['summary_complete']


@pytest.mark.parametrize('fail_final',[False,True])
def test_terminal_summary_receipt_requires_final_report_publication(tmp_path,monkeypatch,fail_final):
    from perfsage.vnext import run_publication,version_summary,operation_agent_summary
    from perfsage.vnext.frame_card_records import SCHEMA
    class Rows(list):
        closed=False
        def close(self):self.closed=True
    rows=Rows()
    context=SimpleNamespace(run=tmp_path,manifest=dict(run_id='run',config=dict(analysis_intensity='medium')),
        summary_observer=None)
    result=dict(status='succeeded',frame_card_schema=SCHEMA,findings=rows)
    calls=[]
    def persist(context,validated,**kwargs):
        calls.append(kwargs.get('terminal',True))
        if kwargs.get('terminal',True) and fail_final:raise OSError('final disk failure')
        return validated.result
    monkeypatch.setattr(run_publication,'persist_analysis',persist)
    monkeypatch.setattr(version_summary,'_eligible',lambda *a:True)
    monkeypatch.setattr(operation_agent_summary,'add_summaries',lambda context,result,**k:dict(result,summary='complete'))
    if fail_final:
        with pytest.raises(OSError,match='final disk failure'):run_publication.publish_trace(context,result,[])
    else:assert run_publication.publish_trace(context,result,[])['summary']=='complete'
    saved=json.loads((tmp_path/'summary-progress.json').read_text('utf8'))
    assert bool(saved.get('terminal_published')) is (not fail_final)
    assert saved['summary_complete'] is (not fail_final)
    assert rows.closed and calls==[False,True]


@pytest.mark.parametrize('sealed',[False,True])
def test_resume_only_reuses_summary_after_final_publication(tmp_path,monkeypatch,sealed):
    from perfsage.vnext import engine,native_checkpoints,native_execution
    run=tmp_path/'run';run.mkdir()
    manifest=dict(run_id='run',sources=[],config={})
    saved=dict(run_id='run',status='succeeded',analysis_fingerprint='frozen')
    (run/'import.json').write_text(json.dumps(manifest),encoding='utf8')
    (run/'analysis.json').write_text(json.dumps(saved),encoding='utf8')
    (run/'report.html').write_text('previous successful native snapshot',encoding='utf8')
    (run/'summary-progress.json').write_text(json.dumps(dict(run_id='run',stage='summary_finalization',
        summary_complete=True,terminal_published=sealed)),encoding='utf8')
    monkeypatch.setattr(engine,'_analysis_fingerprint',lambda *a:'frozen')
    monkeypatch.setattr(native_checkpoints,'completed_kernel_matches',lambda *a:True)
    calls=[]
    def resume(*a,**k):calls.append('resume');return dict(saved,resumed=True)
    monkeypatch.setattr(native_execution,'run_trace',resume)
    result=engine._analyze_run(run,resume=True)
    assert calls==([] if sealed else ['resume'])
    assert result.get('resumed',False) is (not sealed)
    assert not (run/'summary-progress.json').exists()


@pytest.mark.parametrize('has_baseline,intensity,count,expected',[
    (True,'medium',2,2),(True,'medium',7,5),(True,'high',7,7),(False,'medium',2,2),
])
def test_initial_summary_progress_has_total_before_first_agent_result(tmp_path,monkeypatch,has_baseline,intensity,count,expected):
    from perfsage.vnext import run_publication,version_summary,operation_agent_summary
    from perfsage.vnext.frame_card_records import SCHEMA
    class Rows(list):
        def close(self):pass
    run=tmp_path/'run';run.mkdir();events=[]
    context=SimpleNamespace(run=run,manifest=dict(run_id='run',config=dict(analysis_intensity=intensity)),
        summary_observer=events.append)
    rows=[dict(app_name='app',test_scene_name='case',atom_scene_operation='op-'+str(i),
        target_count=2,baseline_count=1,frame_count_delta=1) for i in range(count)]
    result=dict(status='succeeded',frame_card_schema=SCHEMA,findings=Rows(),report_layout=dict(has_baseline=has_baseline),
        overview=dict(operation_comparison=dict(status='available',rows=rows)))
    monkeypatch.setattr(run_publication,'persist_analysis',lambda context,validated,**k:validated.result)
    monkeypatch.setattr(version_summary,'_eligible',lambda *a:True)
    def investigate(context,result,**kwargs):
        # No agent result has been emitted yet; both the initial transition and
        # downloadable native snapshot already expose the actual selection.
        assert [state['total'] for state in events]==[expected,expected]
        assert all(state['finished']==0 for state in events)
        progress=task_progress(tmp_path,'run')
        assert progress['total']==expected and progress['report_available']
        return result
    monkeypatch.setattr(operation_agent_summary,'add_summaries',investigate)
    run_publication.publish_trace(context,result,[])
