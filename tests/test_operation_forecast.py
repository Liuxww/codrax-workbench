"""Case retirement, admission and formal reuse are separate events."""
from concurrent.futures import Future
from dataclasses import replace
from pathlib import Path
from threading import Event, Lock
from time import perf_counter

import pytest

from perfsage.vnext import operation_forecast as forecast, operation_summary
from perfsage.vnext.run_pipeline import AnalysisContext
from perfsage.vnext.importer import digest


def context_for(run, **config):
    settings = dict(analysis_intensity='medium', summary_architecture='langchain-framewise-codrax/1',
                    workbench_agent_policy='version-goal/14', report_summary_scope='version')
    settings.update(config)
    manifest = dict(run_id=run.name, config=settings, sources=[dict(side='target'), dict(side='baseline')])
    model = dict(enabled=True, endpoints=[dict(id='local', model='fake', url='http://127.0.0.1:1')])
    return AnalysisContext(run, manifest, settings, 2, 'native', 'fingerprint', None, perf_counter(), summary_model=model)


@pytest.mark.parametrize('change,resume,capture', [
    (dict(analysis_intensity='low'), False, False), (dict(analysis_intent_id='intent'), False, False),
    (dict(analysis_parent='job'), False, False), ({}, True, False), ({}, False, True)])
def test_ineligible_tasks_do_not_create_pool(tmp_path, monkeypatch, change, resume, capture):
    monkeypatch.setattr(forecast, 'ThreadPoolExecutor', lambda **kw: pytest.fail('forecast started'))
    with forecast.forecast_session(context_for(tmp_path, **change), None, resume=resume, capture=capture) as session:
        assert session is None


@pytest.mark.parametrize('operations,limit', [(0,0),(3,3),(5,5),(6,6),(10,6),(11,7),(33,8),(100,10),(1000,13),(4000,15)])
def test_draft_limit_grows_with_distinct_operations(operations,limit):
    assert forecast.draft_limit(operations)==limit


def test_android_lane_is_ranked_in_its_target_report_partition():
    lane = dict(test_scene_name='case', atom_scene_operation='open', app_name='com.app',
                platform='aosp', report_platform='harmony')
    rows = forecast.OperationForecast.project(dict(operation_alignment=[lane], findings=[]))
    assert rows == [('case', 'harmony', 'com.app', 'open')]
    assert lane['platform'] == 'aosp'


def test_forecast_keeps_only_own_layer_names_from_zero_jank_batches(tmp_path):
    session=forecast.OperationForecast(context_for(tmp_path),None,None)
    batches=[dict(cases=[case],sources=[dict(side=side)]) for case,side in
             [('case','target'),('case','baseline'),('x','target'),('y','target'),('z','target')]]
    assert session.start(batches,{})
    scope=dict(report_platform='guest',application='example.package',test_case_name='case',operation_name='open')
    row=dict(side='target',count=3,metric_kind='jank',observation_id='id',source_id='s',scope=scope)
    session.completed(0,dict(reusable=True),session.project(dict(findings=[row])))
    lanes=[dict(test_scene_name='case',atom_scene_operation='open',platform=p,app_name=app)
           for p,app in [('guest','org.example.package'),('harmony','net.example.package')]]
    session.completed(1,dict(reusable=True),session.project(dict(findings=[],operation_alignment=lanes)))
    leader,=session.leaders['guest']
    assert (leader['app_name'],leader['target_count'],leader['baseline_count'])==('org.example.package',3,0)
    assert 'harmony' not in session.leaders


def test_large_population_allows_late_entrants_without_admitting_everyone(tmp_path):
    # Keep the executor deterministic. Every submitted draft has actually run.
    class CompletedPool:
        def submit(self, *_):
            done=Future()
            done.set_result(None)
            return done

    session=forecast.OperationForecast(context_for(tmp_path),None,CompletedPool())
    batches=[dict(cases=[str(i)],sources=[dict(side='target'),dict(side='baseline')]) for i in range(100)]
    session.start(batches,{})
    for i in range(100):
        records=[dict(side='target',count=i+1,metric_kind='jank',observation_id=f'{i}-{j}',source_id=str(i),
                      scope=dict(test_case_name=str(i),operation_name=f'open-{j}')) for j in range(40)]
        session.completed(i,dict(reusable=True),session.project(dict(findings=records)))
        if i==69:
            assert len(session.tasks)==3
        if i==79:
            assert len(session.tasks)==8
    # The final batch belongs to the formal selection.
    assert session.operations[None]==3960
    assert len(session.tasks)==15


@pytest.mark.parametrize('platform', ['harmony', 'guest', 'aosp'])
def test_rank_after_last_execution_and_refresh(tmp_path, platform, monkeypatch):
    ctx = context_for(tmp_path, analysis_intensity='high')
    submitted = []
    def draft(self, partition, key, indices, refs, stop):
        submitted.append(tuple(indices))
    monkeypatch.setattr(forecast.OperationForecast, '_draft', draft)
    with forecast.forecast_session(ctx, None, resume=False, capture=False) as session:
        names = ['late', 'a', 'b', 'c', 'd', 'e', 'f', 'late', 'g', 'last']
        assert session.start([dict(cases=[name],sources=[dict(side='target'),dict(side='baseline')]) for name in names], {})
        for i, name in enumerate(names):
            row = dict(side='target', count=100 if name=='late' else i+1,
                       metric_kind='jank', observation_id=str(i), source_id=str(i),
                       scope=dict(report_platform=platform, test_case_name=name, application='app', operation_name='scroll'))
            session.completed(i, dict(reusable=True), session.project(dict(findings=[row])))
            if i < 6:
                assert not session.tasks
            if i == 6:
                assert len(session.tasks)==3
                assert all(key[0]==(None if platform=='aosp' else platform) for key in session.tasks)
                assert all(r['test_scene_name']!='late' for r in session.leaders[next(iter(session.leaders))])
        for draft in session.tasks.values():
            draft.task.result()
        assert (0,7) in submitted and (8,) in submitted and (9,) not in submitted
        assert len(submitted)==len(set(submitted))
        assert session.operations[None if platform=='aosp' else platform]==8


def test_reuse_only_exact_successful_input(tmp_path, monkeypatch):
    ctx = context_for(tmp_path)
    tracker = forecast.OperationForecast(ctx, None, None)
    path = tmp_path/'facts'
    path.write_bytes(b'original')
    draft = forecast.OperationDraft()
    draft.task=Future()
    summary = dict(phase='first', input_id='id', last_attempt=dict(status='succeeded'))
    draft.first.set_result((summary, digest(path)))
    tracker.tasks['guest','op'] = draft
    tracker.end_preanalysis()
    assert tracker.ready_at_end=={('guest','op')}
    monkeypatch.setattr(operation_summary, '_prepare_operation_summary', lambda *a,**kw: dict(input_id='id'))
    row = dict(operation_evidence=dict(fresh=True))
    result = operation_summary.compose_operation_summary(row, {}, lambda:None, has_baseline=True,
        predicted=lambda identity:tracker.match('guest','op',identity,path))
    assert result['operation_evidence']==dict(fresh=True,operation_summary=summary)
    path.write_bytes(b'changed')
    assert tracker.match('guest','op','id',path) is None
    tracker.selected('guest',set(),set(),{'op':(path,1)})
    assert draft.stop.is_set()
    assert not tracker.extras
    failed = Future()
    failed.set_exception(RuntimeError('provider unavailable'))
    item=forecast.OperationDraft()
    item.finished(failed)
    tracker.tasks[None,'failed'] = item
    assert tracker.match(None,'failed','id',path) is None


def test_first_draft_available_while_deep_work_runs_and_dropped_files_removed(tmp_path):
    ctx=context_for(tmp_path)
    path=tmp_path/'facts'
    path.write_bytes(b'original')
    started=Event()
    with forecast.forecast_session(ctx,None,resume=False,capture=False) as session:
        item=forecast.OperationDraft()
        session.tasks[None,'op']=item
        def slow():
            item.first.set_result((dict(input_id='first'),digest(path)))
            item.begin(ctx,'deep')
            (item.directory/'input.jsonl').write_bytes(b'original')
            started.set()
            assert item.stop.wait(10)
        item.task=session.pool.submit(slow)
        item.task.add_done_callback(item.finished)
        assert started.wait(10)
        assert session.match(None,'op','first',path)==dict(input_id='first')
        assert not item.task.done()
        session.selected(None,set(),set(),{})
        item.task.result()
    assert not item.directory.exists()


def test_investigation_survives_unavailable_revision_and_changed_input(tmp_path,monkeypatch):
    ctx=context_for(tmp_path)
    session=forecast.OperationForecast(ctx,None,None)
    item=forecast.OperationDraft(investigation_id='frame',analysis=dict(status='succeeded'))
    session.tasks[None,'op']=item
    item.task=Future()
    item.task.set_exception(RuntimeError('revision unavailable'))
    assert session.match_investigation(None,'op','frame')==item.analysis
    assert session.match_revision(None,'op','revision') is None
    item.revision=dict(phase='revised',input_id='revision')
    assert session.match_revision(None,'op','changed') is None
    monkeypatch.setattr(operation_summary,'_prepare_operation_summary',lambda *a,**kw:dict(input_id='revision'))
    result=operation_summary.compose_operation_summary(dict(operation_evidence={}),{},lambda:None,
        has_baseline=True,investigation=item.analysis,predicted=lambda i:session.match_revision(None,'op',i))
    assert result['operation_evidence']['operation_summary']==item.revision


@pytest.mark.parametrize('platform',['harmony','guest',None])
def test_supplemental_first_answer_stays_in_its_partition_and_yields_to_formal_review(tmp_path,platform):
    from perfsage.vnext.finding_evidence import operation_key,with_supplemental_operations
    row=dict(app_name='app',test_scene_name='same case',atom_scene_operation='open',
             target_count=8,baseline_count=2,frame_count_delta=6)
    key=operation_key(row)
    path=tmp_path/'facts'
    path.write_bytes(b'paired')
    summary=dict(input_id='first',phase='first',overview=dict(text='extra'),items=[])
    draft=forecast.OperationDraft(report=dict(operation_evidence=dict(operation_summary=summary)))
    draft.first.set_result((summary,digest(path)))
    draft.task=Future()
    draft.task.set_result(None)
    session=forecast.OperationForecast(context_for(tmp_path),None,None)
    session.tasks[platform,key]=draft
    session.selected(platform,set(),set(),{key:(path,1)})
    version=dict(html='<p>official</p>',operation_count=5)
    result=dict(overview=dict(agent_version_summary=version,operation_comparison=dict(rows=[row])))
    other='harmony' if platform!='harmony' else 'guest'
    assert session.attach_supplements(other,result) is result
    completed=session.attach_supplements(platform,result)
    visible=with_supplemental_operations(completed['overview'])
    shown,=visible['operation_comparison']['rows']
    assert shown['supplemental_analysis'] and shown['operation_evidence']['operation_summary']==summary
    assert 'agent_analysis' not in shown and 'operation_evidence' not in row
    assert visible['agent_version_summary'] is version
    official=dict(row,operation_evidence=dict(operation_summary=dict(input_id='official')))
    updated=dict(completed['overview'],operation_comparison=dict(rows=[official]))
    assert with_supplemental_operations(updated)['operation_comparison']['rows']==[official]


def test_download_view_shares_limits_but_not_prefetch_progress_or_paths():
    from perfsage.workbench.version_source_lifecycle import VersionSourceLifecycle
    owner=VersionSourceLifecycle.__new__(VersionSourceLifecycle)
    owner.objects={'a':dict(unit_directory='committed'), 'b':{}}
    owner.lock=Lock()
    owner.job=dict(id='job')
    owner.pool,owner.budget,owner.prefetcher=object(),object(),object()
    owner.download_bytes=owner.released_bytes=20
    owner.cancelled=lambda:False
    stop=Event()
    owner.progress=lambda *args,**kwargs:pytest.fail('speculative read changed task progress')
    with pytest.raises(RuntimeError,match='cancel'):
        with owner.summary_view([dict(acquisition_ref='a')],stop) as view:
            assert view.prefetcher is None and view.pool is owner.pool and view.budget is owner.budget
            assert list(view.objects)==['a']
            view.objects['a']['unit_directory']='temporary'
            view.progress('download',downloaded_files=1)
            view.download_bytes=12
            view.released_bytes=10
            stop.set()
            assert view.cancelled() and not owner.cancelled()
            raise RuntimeError('cancel')
    assert owner.prefetcher and owner.objects['a']['unit_directory']=='committed'
    assert (owner.download_bytes,owner.released_bytes)==(32,30)


def test_bounded_predictions_ignore_partial_batches_and_cancel_displaced(tmp_path,monkeypatch):
    ctx=context_for(tmp_path)
    started=Event()
    def draft(self,platform,key,indices,refs,item):
        started.set()
        assert item.stop.wait(10)
    monkeypatch.setattr(forecast.OperationForecast,'_draft',draft)
    with forecast.forecast_session(ctx,None,resume=False,capture=False) as session:
        batches=[dict(cases=[str(i)],sources=[dict(side='target'),dict(side='baseline')]) for i in range(20)]
        batches[2]['cases']=[]
        batches[3]['sources'].pop()
        assert session.start(batches,{})
        for i in range(20):
            row=dict(side='target',count=999 if i in (1,2,3) else i+1,metric_kind='jank',
                     observation_id=str(i),source_id=str(i),scope=dict(test_case_name=str(i),operation_name='open'))
            session.completed(i,dict(reusable=i!=1),session.project(dict(findings=[row])))
        assert started.wait(5)
        assert 5<=len(session.tasks)<=forecast.draft_limit(session.operations[None])
        assert all(row['target_count']<999 for row in session.leaders[None])
        session.selected(None,set(),set(),{})
    for item in session.tasks.values():
        assert item.stop.is_set() and (item.task.cancelled() or item.task.result() is None)


@pytest.mark.parametrize('intensity,change',[('low',None),('medium',None),('high',None),
                                            ('medium','followup'),('high','partial'),('medium','direction'),
                                            ('medium','extra')])
def test_native_batches_reuse_first_investigation_and_revision(tmp_path, monkeypatch, intensity, change):
    import sys
    from test_native_comparison_measurements_m03 import request_for
    from perfsage.vnext import native_execution, operation_agent_summary, analysis_focus
    from perfsage.vnext.operation_summary import _prepare_operation_summary
    from perfsage.vnext.frame_card_report import PlatformFindings

    monkeypatch.setenv('PERFSAGE_FRAME_MARKER_STATS',str(tmp_path/'markers.sqlite'))
    run=tmp_path/'run'
    run.mkdir()
    ctx=context_for(run,analysis_intensity=intensity)
    ctx.config['codrax']=dict(enabled=False,semantic_version='fixture',executables=[dict(path=sys.executable)])
    sources,scopes=[],[]
    for i in range(6):
        case='case'+str(i)
        directory=tmp_path/case
        directory.mkdir()
        _,manifest=request_for(directory,[(41,1_000_000_000,80_000_000,[('work',40_000_000)])],
            [(42,1_000_000_000,10_000_000,[('work',2_000_000)])])
        for source in manifest['sources']:
            source.update(source_id=case+source['side'],test_case_name=case,test_case_execution_id='01')
            sources.append(source)
            scopes.append(dict(source_id=source['source_id'],side=source['side'],application_name='com.example.app',
                test_case_name=case,test_case_execution_id='01',operation_index=1,operation_name='open',
                start_us=900_000,end_us=1_300_000,time_domain='trace'))
    manifest.update(sources=sources,local_scopes=scopes,run_id=run.name,cache_scope='run')
    manifest['config'].update(ctx.config)
    ctx=replace(ctx,manifest=manifest,config=manifest['config'])
    calls=[]
    investigations=[]
    async def respond(settings,prompt,packet,check,**kwargs):
        return dict(decisions=[dict(id=c['id'],action='investigate',verification='mechanism',reason='test')
                               for c in packet['candidates']])
    monkeypatch.setattr('perfsage.vnext.summary_agent.request_operation_json',respond)
    def investigate(plan,group,deadline,cancelled,**kwargs):
        investigations.append((plan.operation['test_scene_name'],plan.directory))
        assert group['windows'] and group['frame_decision']
        status='partial' if change=='partial' and plan.directory.name.startswith('forecast-') else 'succeeded'
        return dict(plan._interval_record(group,status),answer_markdown='trace evidence')
    monkeypatch.setattr('perfsage.vnext.summary_framewise.FramewisePlan.investigate_group',investigate)
    def compose(row,settings,check,**kw):
        predicted=kw.pop('predicted',None)
        kw.setdefault('investigation',None)
        phase='revised' if kw['investigation'] else 'first'
        prepared=_prepare_operation_summary(row,settings,check,**kw)
        summary=predicted(prepared['input_id']) if predicted else None
        calls.append((row['test_scene_name'],phase,bool(predicted),bool(summary)))
        if not summary:
            summary=dict(input_id=prepared['input_id'],phase=phase,last_attempt=dict(status='succeeded'),
                         overview=dict(text=row['test_scene_name']+' '+phase),items=[])
        return dict(row,operation_evidence=dict(row['operation_evidence'],operation_summary=summary))
    monkeypatch.setattr(operation_summary,'compose_operation_summary',compose)
    def plan(context,settings,operations,defaults,check,*args,**kw):
        return dict(policy='version-goal/14',goal='comparison',custom=False,questions=[],status='fallback',review_after_investigation=True,
                    directions={op['operation_id']:'risk' if change=='direction' else 'regression' for op in defaults}),defaults
    monkeypatch.setattr(analysis_focus,'plan',plan)
    monkeypatch.setattr(analysis_focus,'publish',lambda *a,**kw:None)
    def refine(focus,rows,config,check,*,eligible):
        if change=='followup':
            return dict(focus,followups={key:'timing' for key in eligible})
        return focus
    monkeypatch.setattr(analysis_focus,'refine',refine)
    monkeypatch.setattr(operation_agent_summary.version_summary,'add_investigation',lambda context,result,*a,**kw:result)
    def verify(result,history):
        records=result['findings']
        try:
            if intensity=='low':
                assert session is None
                operation_agent_summary.add_summaries(ctx,result)
                assert not calls
                return
            assert session.tasks
            for item in session.tasks.values():
                item.task.result()
                assert item.first.result()
                if change=='partial':
                    assert item.directory and not item.analysis and not item.revision
                else:
                    assert item.analysis and item.revision, calls
            assert not list(run.glob('draft-*'))
            platform=next(iter(session.tasks))[0]
            if platform:
                result.update(result['platform_reports'][platform],findings=PlatformFindings(records,platform))
            local=replace(ctx,operation_forecast=session,report_platform=platform)
            if change=='extra':
                # Keep all six native operation inputs. Force a different formal
                # top five independently of concurrent batch completion order.
                _,excluded=next(iter(session.tasks))
                select=operation_agent_summary.select
                def final_selection(*args,**kw):
                    chosen=select(*args,**kw)
                    if kw.get('statistics_only'):return chosen
                    return [op for op in chosen if op['operation_id']!=excluded]
                monkeypatch.setattr(operation_agent_summary,'select',final_selection)
            final=operation_agent_summary.add_summaries(local,result)
            assert bool(session.reused)==(change!='direction'), calls
            assert investigations
            if change=='extra':
                import json
                from perfsage.vnext.finding_evidence import operation_key,with_supplemental_operations
                from perfsage.vnext.result_store import ResultReader,write_result
                from perfsage.vnext.frame_card_report import render_chunks
                from perfsage.workbench.report_findings import compact_overview,project
                overview=final['overview']
                extra,=overview['supplemental_operations']
                assert extra['operation_id']==excluded
                assert extra['agent_analysis']['frame_comparisons'][0]['answer_markdown']=='trace evidence'
                assert extra['operation_evidence']['operation_summary']['phase']=='revised'
                original=overview['operation_comparison']['rows']
                assert len(original)==6 and sum('agent_analysis' in r for r in original)==5
                visible=with_supplemental_operations(overview)['operation_comparison']['rows']
                assert [operation_key(r) for r in original]==[operation_key(r) for r in visible]
                added,=[r for r in visible if r.get('supplemental_analysis')]
                assert operation_key(added)==excluded
                assert len({name for name,_ in investigations})==len(investigations)
                path=run/'analysis.json'
                saved=dict(final)
                saved.pop('platform_reports',None)
                write_result(path,saved)
                reader=ResultReader(path)
                compact=compact_overview(reader,lambda:None)
                assert any('补充分析' in line and added['test_scene_name']+' revised' in line
                           for _,_,_,line in project(reader,compact))
                html=''.join(render_chunks(path))
                assert '只看补充分析' in html
                data,_=json.JSONDecoder().raw_decode(html.split('const REPORT_DATA = ',1)[1])
                assert 'supplemental_operations' not in data['overview']
                shown,=[r for r in data['overview']['operation_comparison']['rows'] if r.get('supplemental_analysis')]
                assert operation_key(shown)==excluded
                assert shown['operation_evidence']['operation_summary']['phase']=='revised'
                assert shown['agent_analysis']['frame_comparisons'][0]['answer_markdown']=='trace evidence'
                assert 'saved_input_path' not in shown['agent_analysis']
            elif change:
                assert not session.revised, calls
                assert any(directory.name.startswith('operation-summary-') for _,directory in investigations)
            else:
                assert all(hit for _,_,predicted,hit in calls if predicted),calls
                assert session.revised==session.reused, calls
                assert len({name for name,_ in investigations})==len(investigations)
            assert any(row.get('agent_analysis') for row in final['overview']['operation_comparison']['rows'])
            assert all(row['operation_evidence']['operation_summary']['phase']=='revised'
                       for row in final['overview']['operation_comparison']['rows'] if row.get('agent_analysis'))
        finally:
            records.close()
    with forecast.forecast_session(ctx,None,resume=False,capture=False) as session:
        native_execution.run_trace(ctx.execution_input(),load_history=lambda:[],publish=verify,forecast=session)
    if session:
        for item in session.tasks.values():
            assert item.retained==(not change or (change=='extra' and not item.supplemental))
            if item.retained or item.supplemental:
                assert digest(Path(item.analysis['saved_input_path']))==item.analysis['saved_input_sha256']
            else:
                assert not item.directory.exists()
