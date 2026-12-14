"""Evidence gates for version-only reuse of a verified function observation."""
import json
from pathlib import Path

import pytest

from perfsage import native_unit
from perfsage.vnext.frame_problem_index import (
    problem_record, project_index, representative_targets, single_version_checks,
)
from test_summary_framewise import plan


def observation(identity, amount, *, threshold=4, side='target', path=True, extra=False):
    detail = dict(name='measure', exclusive_running_ns=amount)
    if path:
        detail['measured_call_path'] = ['app.Home.layout','measure']
    cause = dict(root_cause_id='function_load', status='supported', root_cause_scope='frame_thread',
                 thread_role='main', thread_id=10, impact_duration_ns=amount,
                 impact_threshold_ns=threshold, function_detail=detail)
    causes = [cause, dict(root_cause_id='unknown')] if extra else [cause]
    return problem_record(dict(observation_id=identity, source_id='s', side=side, thread_id=10,
        scope=dict(application='App',application_environment='guest'),
        frame_card=dict(target=dict(vsync_id=identity, analysis_results=causes))))


def index(rows):
    return project_index(rows, dict(sources=[]), lambda:False)


def checks(directory, intensity='medium', baseline=False, scope='version'):
    manifest = dict(config=dict(analysis_intensity=intensity,report_summary_scope=scope),sources=[])
    result = dict(frame_problem_index=directory, frame_card_schema='frame-card-checkpoint/1',
                  report_layout=dict(has_baseline=baseline),
                  overview=dict(operation_comparison=dict(status='available')))
    return single_version_checks(manifest,result)


def test_member_measurements_keep_counterexamples_and_missing_data_separate():
    rows = [observation('seed',12,threshold=6),observation('equal',6),
            observation('lower',5),observation('missing',None),
            observation('legacy',7,path=False),observation('multi',8,extra=True),
            observation('control',72,side='baseline')]
    result = index(rows)
    assert result == index(rows[::-1])
    broad,specific = result['member_checks']
    assert broad['status']==specific['status']=='counterexample'
    assert broad['threshold_ns']==specific['threshold_ns']==6
    assert len(broad['members'])==7 and len(specific['members'])==6
    assert {m['observation_id']:m['status'] for m in specific['members']} == {
        'seed':'met','equal':'met','lower':'below','missing':'insufficient','multi':'met','control':'met'}
    assert set(checks(result))=={'equal'}
    assert not checks(result,baseline=True)
    assert not checks(result,scope='trace')
    assert not checks(result,intensity='low') and not checks(result,intensity='high')
    unknown = index([observation('seed',12,threshold=None),observation('second',7)])
    assert all(c['status']=='seed_unverified' for c in unknown['member_checks'])
    assert not checks(unknown)


def configure(tmp_path, monkeypatch, *, failure=None):
    _,_,owner = plan(tmp_path)
    owner.use_native_matching()
    owner.sources['s']['sha256']='verified-version'
    result = index([observation('f0',10,threshold=6),observation('f1',7),observation('f2',5)])
    owner.group_checks = checks(result)
    owner.representative_targets = representative_targets(dict(frame_problem_index=result))
    return owner,stub_dispatch(monkeypatch,failure=failure)


def stub_dispatch(monkeypatch, *, failure=None):
    from perfsage.vnext.summary_framewise import FramewisePlan

    batches = []
    def admit(owner, pool, groups, deadline, cancelled):
        batches.append([group['target_ids'][0] for group in groups])
        return {},{}
    def investigate(owner, group, deadline, cancelled):
        identity, = group['target_ids']
        if identity!='f0':
            return dict(owner._interval_record(group,'succeeded'),answer_markdown='independent')
        if failure=='cancel':raise native_unit.NativeUnitCancelled('stopped')
        if failure=='error':raise ValueError('failed investigation')
        frame = owner.frame(identity)
        target = dict(source_id='s',source_version='old' if failure=='source' else 'verified-version',
                      verified=True)
        selection = dict(receipt_id='receipt',target=target)
        binding = dict(receipt_id='receipt',observation_id=identity,investigation_id=group['id'])
        root = dict(rank=1,mechanism='phase_high_load',phase_name='draw' if failure=='phase' else 'measure',
                    side='target',source_id='s',causal_qualifier='proven',
                    window_scope=dict(role='requested_scope_principal',query_window_start_ts=frame['start_ns']/1e9,
                                      query_window_end_ts=(frame['end_ns']+(failure=='window'))/1e9),
                    query_subject_scope=dict(request_binding='requested_thread_id',query_target=dict(tid=10)))
        evidence = dict(roots=[root],workbench_frame=dict(selection=selection),
                        contract_evaluation={} if failure=='unbound' else binding)
        return dict(owner._interval_record(group,'succeeded'),investigation_json=evidence,answer_markdown='seed only')
    monkeypatch.setattr(FramewisePlan,'_submit_clip_batches',admit)
    monkeypatch.setattr(FramewisePlan,'investigate_group',investigate)
    return batches


def test_only_qualified_members_avoid_export_and_dispatch(tmp_path,monkeypatch):
    owner,batches = configure(tmp_path,monkeypatch)
    frames = owner.run(None,lambda:False)
    assert batches==[['f0','f2']]
    assert [r['target_observation_id'] for r in frames]==['f0','f1','f2']
    checked = frames[1]
    assert checked['method']=='native_group_check' and checked['group_check']['measured_ns']==7
    assert checked['group_check']['measurement_field']=='exclusive_running_ns'
    assert '实际排他 Running' in checked['answer_markdown']
    assert checked['group_check']['seed']=='f0' and checked['group_check']['receipt_id']=='receipt'
    assert 'investigation_json' not in checked and 'seed only' not in checked['answer_markdown']
    assert frames[2]['answer_markdown']=='independent'
    progress = json.loads((tmp_path/'frame-progress.json').read_bytes())
    assert progress['investigation_count']==2 and progress['native_group_checks']==1
    owner.completed_frames={'f0':frames[0],'f2':frames[2]}
    batches.clear()
    assert owner.run(None,lambda:False)==frames
    assert batches==[]


def test_group_measurement_keeps_normalization_through_handoff_and_story(tmp_path, monkeypatch):
    from perfsage.vnext.operation_story import single_frame_evidence
    owner,batches = configure(tmp_path,monkeypatch)
    rows=[]
    for identity,raw,equivalent in [('f0',16,10),('f1',12,7),('f2',9,5)]:
        row = observation(identity,equivalent*1_000_000,threshold=6_000_000 if identity=='f0' else 4_000_000)
        row['causes'][0]['function_detail'].update(exclusive_running_ns=raw*1_000_000,
            equivalent_exclusive_running_ns=equivalent*1_000_000,uncovered_exclusive_running_ns=1_000_000)
        rows.append(row)
    result = index(rows)
    assert result==index(rows[::-1])
    owner.group_checks=checks(result)
    assert set(owner.group_checks)=={'f1'}
    frames=owner.run(None,lambda:False)
    assert batches==[['f0','f2']]
    checked=frames[1]
    proof=checked['group_check']
    assert proof['measurement_field']=='equivalent_exclusive_running_ns'
    assert proof['measured_ns']==7_000_000 and proof['threshold_ns']==6_000_000
    assert '等效大核排他 Running 7.000 ms' in checked['answer_markdown']
    assert '独占运行时间' not in checked['answer_markdown']
    (fact,)=single_frame_evidence(dict(frame_comparisons=frames),[],[],None,{})
    assert fact['measurement_field']==proof['measurement_field']
    assert fact['measurement']=='等效大核排他 Running 7.000 ms（其中 1.000 ms 缺频点未折算）'
    assert fact['measurement'] in checked['answer_markdown']
    del proof['measurement_field']
    del proof['uncovered_exclusive_running_ns']
    (legacy,)=single_frame_evidence(dict(frame_comparisons=frames),[],[],None,{})
    assert legacy['measurement']=='函数负载（未记录折算口径） 7.000 ms'


@pytest.mark.parametrize('platform',['android','harmony','guest'])
def test_equivalent_load_and_actual_thread_budget_have_separate_operands(monkeypatch,tmp_path,platform):
    from contextlib import nullcontext
    from types import SimpleNamespace
    from perfsage.vnext import single_version_summary as single, operation_resources
    cause = dict(root_cause='布局负载',root_cause_id='function_load',scheduler_state='running',
        status='supported',impact_duration_ns=7_000_000,function_detail=dict(name='layout',
        exclusive_running_ns=12_000_000,equivalent_exclusive_running_ns=7_000_000,uncovered_exclusive_running_ns=1_000_000))
    row = dict(source_id='s',trace_name='app',thread_id=10,start_ns=0,end_ns=20_000_000,
               scope=dict(operation_start_us=0,operation_end_us=20_000,platform=platform))
    ((_,sample),)=single._cause_facts(row,dict(vsync_id=1,analysis_results=[cause]))
    assert sample['caliber']=='等效大核排他 Running' and sample['impact_ns']==7_000_000
    assert '缺频点未折算' in single._sample_text(sample)
    packet=dict(findings=[dict(id='work',estimated=False,sample=sample)])
    inputs=SimpleNamespace(configuration={},borrow=lambda *_: nullcontext({'s':{}}))
    monkeypatch.setattr(single,'SummarySourceInputs',lambda *a,**kw:inputs)
    monkeypatch.setattr(single,'investigate_capture',lambda *a,**kw:dict(status='unavailable'))
    windows={}
    def measure(_,app,queries,check):
        windows.update(queries)
        return {},{}
    monkeypatch.setattr(operation_resources,'_measure_windows',measure)
    context=SimpleNamespace(run=tmp_path,manifest=dict(config=dict(workbench_agent_policy='version-goal/10')))
    single._trace_samples(context,{('app','scene','op'):packet},{},lambda:None,selected_only=True)
    (work,)=windows['s'][0]['frames'][0]['bottleneck_workloads']
    assert work['impact_ns']==12_000_000 and work['function']=='layout'


@pytest.mark.parametrize('failure',['phase','source','window','unbound','error'])
def test_unproven_seed_releases_every_held_request(tmp_path,monkeypatch,failure):
    owner,batches = configure(tmp_path,monkeypatch,failure=failure)
    frames = owner.run(None,lambda:False)
    assert batches==[['f0','f2'],['f1']]
    assert frames[1]['method']=='standard_request'
    assert frames[1]['answer_markdown']=='independent'


def test_absent_or_cancelled_seed(tmp_path,monkeypatch):
    owner,batches = configure(tmp_path,monkeypatch,failure='cancel')
    assert owner.run(None,lambda:False,targets=['f1'])[0]['method']=='standard_request'
    with pytest.raises(native_unit.NativeUnitCancelled):
        owner.run(None,lambda:False)
    assert batches==[['f1'],['f0','f2']]


@pytest.mark.parametrize('scenario,expected',[
    ('unplanned',True), ('default',True), ('priority',True), ('restored',True),
    ('user',False), ('derived',False), ('followup',False), ('restored_followup',False),
    ('legacy',False), ('legacy_goal',False), ('unknown',False),
])
def test_version_publication_preserves_special_investigations(tmp_path,monkeypatch,scenario,expected):
    from test_trace_frame_analysis import ordinary
    from perfsage.vnext import analysis_focus, run_publication, single_version_summary, trace_frame_analysis

    context,result = ordinary(tmp_path,'medium',deltas=[2])
    context.summary_model=None
    context.manifest['sources'][0].update(sha256='verified-version',trace_start_ns=0,trace_end_ns=100_000_000)
    context.config = context.manifest['config']
    context.config['report_summary_scope'] = 'version'
    overview = result['overview']
    overview['agent_version_summary'] = dict(schema=single_version_summary.SCHEMA)
    row=overview['operation_comparison']['rows'][0]
    key=analysis_focus.operation_id(row)
    receipt=dict(policy='version-goal/7',custom=False,goal='single',selected=[key])
    if scenario=='priority':
        receipt['directions']={key:'bottleneck'}
    elif scenario in ('user','derived'):
        receipt.update(custom=True,questions=[dict(operations=[key],explicit=scenario=='user',id='Q1',metric='running_ns',
                                                 markers=[],topic='核实主线程运行时间',origin='single_default')])
    elif scenario in ('followup','restored_followup'):
        receipt['followups']={key:'timing'}
    elif scenario=='legacy_goal':
        receipt['policy']='version-goal/6'
    questions=analysis_focus.questions_for(receipt,key)
    if scenario=='legacy':questions=['核实等待']
    if scenario=='unknown':questions=[dict(id='goal',metric='goal',origin='unrecognized')]
    if scenario in ('user','derived'):assert questions[0]['origin']==scenario
    if scenario!='unplanned':
        row['operation_evidence']=dict(focus_questions=questions)
    first = result['findings'].rows[0]
    first.update(source_id='s',observation_id='f0',count=1,thread_id=10)
    result['findings'].rows.extend(dict(first,observation_id=f'f{i}',start_ns=i*1000,end_ns=i*1000+500)
                                   for i in (1,2))
    result['frame_problem_index'] = index([observation('f0',10,threshold=6),observation('f1',7),observation('f2',5)])
    batches=stub_dispatch(monkeypatch)
    monkeypatch.setattr(run_publication,'persist_analysis',lambda context,validated,**kwargs:validated.result)
    if scenario in ('unplanned','default'):
        published=run_publication.publish_trace(context,result,[])
    else:
        published=trace_frame_analysis.analyze(context,result,trace_frame_analysis.frame_groups(result),resume_investigation=True)
    stage = published['overview']['trace_frame_analysis']
    frames=stage['groups'][0]['agent_analysis']['frame_comparisons']
    assert stage['status']=='succeeded' and stage['finished']==stage['total']==3, [f.get('error') for f in frames]
    assert batches==([['f0','f2']] if expected else [['f0','f1','f2']])
    assert [f['target_observation_id'] for f in frames if f['method']=='native_group_check']==(['f1'] if expected else [])
    if scenario!='unplanned':
        assert row['operation_evidence']['focus_questions']==questions
    assert stage.get('native_group_checks',0)==int(expected)
    if scenario.startswith('restored'):
        batches.clear()
        restored=dict(result,overview=json.loads(json.dumps(published['overview'])))
        resumed=trace_frame_analysis.analyze(context,restored,trace_frame_analysis.frame_groups(restored),resume_investigation=True)
        stage=resumed['overview']['trace_frame_analysis']
        assert stage['status']=='succeeded' and stage.get('native_group_checks',0)==int(expected)
        assert batches==([['f2']] if expected else [['f1','f2']])


def test_workbench_handoff_drives_member_check_and_resume(tmp_path,monkeypatch):
    from test_summary_trace_intervals import owner, stub_codrax
    from perfsage.vnext import agent_report
    from perfsage.vnext.operation_summary import _investigation_facts
    from perfsage.vnext.summary_investigation_json import rank_investigations

    plan = owner(tmp_path,paired=False,count=2)
    plan.sources['s'].update(platform='guest',sha256='fixture-version')
    for row in plan.rows.values():
        row['scope'].update(platform='aosp',application_environment='guest',
                            do_frame_start_ns=row['start_ns'],do_frame_end_ns=row['end_ns'],
                            analysis_start_ns=row['start_ns'],analysis_end_ns=row['end_ns'],
                            analysis_window_basis='fixture_common')
    result = index([observation('f0',10_000_000,threshold=6_000_000),
                    observation('f1',7_000_000,threshold=5_000_000)])
    plan.group_checks = checks(result)
    plan.representative_targets = representative_targets(dict(frame_problem_index=result))
    exports,calls,commands = stub_codrax(monkeypatch)
    send = agent_report.invoke_report
    original = native_unit.execute
    def execute(query,**kwargs):
        if 'workbench_clip_start_ns' in query:
            return dict(clip_frequency_caps=dict(at_ns=query['workbench_clip_start_ns'],policies=[]))
        return original(query,**kwargs)
    monkeypatch.setattr(native_unit,'execute',execute)
    def invoke(endpoint,directory,packet,*args,**kwargs):
        report = send(endpoint,directory,packet,*args,**kwargs)
        argv = commands[-1]
        request = json.loads(Path(argv[argv.index('--workbench-frame')+1]).read_bytes())
        target = request['target']
        selected = {k:target[k] for k in ('source_id','source_version','search','frame')}
        selection = dict(schema=request['schema'],investigation_id=request['investigation_id'],
                         receipt_id='bound',reason='fixture',selection_grade='unverified',
                         target=dict(selected,verified=True))
        frame = plan.rows['f0']
        root = dict(rank=1,category='phase_high_load',phase_name='measure',impact_seconds=.010,
                    causal_qualifier='proven',impact_caliber='effective_attribution',
                    artifact_label=Path(target['path']).name,summary='measure',evidence=['measured'],
                    window_scope=dict(role='requested_scope_principal',query_window_start_ts=frame['start_ns']/1e9,
                                      query_window_end_ts=frame['end_ns']/1e9),
                    query_subject_scope=dict(request_binding='requested_thread_id',query_target=dict(tid=10)))
        payload = dict(artifact_schema_version=1,status='available',
                       workbench_frame=dict(target=target,selection=selection),
                       trace_root_causes=dict(schema_version=2,root_causes=[root]))
        (directory/'root-causes.json').write_text(json.dumps(payload),encoding='utf8')
        return report
    monkeypatch.setattr(agent_report,'invoke_report',invoke)
    frames = plan.run(None,lambda:False)
    assert frames[0]['status']=='succeeded', frames[0]
    assert len(exports)==len(calls)==1
    assert frames[1]['group_check']['receipt_id']=='bound'
    assert '7.000 ms' in frames[1]['answer_markdown']
    assert rank_investigations(frames,compare=False)==rank_investigations(frames[:1],compare=False)
    facts,coverage = _investigation_facts(dict(frame_comparisons=frames),lambda:None,include_report_text=True)
    assert coverage['target_frames']==2 and coverage['native_group_checks']==1
    assert coverage['intervals']==coverage['succeeded']==coverage['target_frames_with_structured_evidence']==1
    assert facts==_investigation_facts(dict(frame_comparisons=frames[:1]),lambda:None,include_report_text=True)[0]
    plan.restore_frame_reports({f['target_observation_id']:f for f in frames},cancelled=lambda:False)
    assert list(plan.completed_frames)==['f0']
    plan.endpoints=[]
    assert plan.run(None,lambda:False)[1]==frames[1]
    assert len(exports)==len(calls)==1


@pytest.mark.parametrize('platform,environment',[
    ('aosp','aosp'), ('aosp','guest'), ('harmony','harmony'), ('harmony','host'),
])
def test_single_thread_function_is_a_remeasurement_lead_only(platform,environment):
    from perfsage.vnext.version_summary import _frame
    from perfsage.vnext.workbench_frame_handoff import prepare_handoff

    cause=observation('f0',49_600_000,threshold=2_575_000)['causes'][0]
    cause['function_detail'].update(calls=1,inclusive_wall_ns=49_600_000,source_call_refs=[dict(source_call_id=5)])
    target=dict(vsync_id=201,analysis_results=[cause])
    bounds=dict(start_ns=0,end_ns=51_500_000)
    scope=dict(platform=platform,application_environment=environment,
               analysis_window_basis='measured_window',analysis_start_ns=0,analysis_end_ns=51_500_000)
    anchor='receive_vsync' if platform=='harmony' else 'do_frame'
    scope[anchor+'_start_ns']=1_500_000
    scope[anchor+'_end_ns']=51_500_000
    row=dict(observation_id='f0',source_id='s',thread_id=10,scope=scope,frame_card=dict(target=target),**bounds)
    clip=dict(side='target',source_id='s',path='trace',export_start_ns=0,export_end_ns=51_500_000,
              export_receipt=dict(complete=True,**bounds),**bounds)
    def request():
        return prepare_handoff('case',[clip],{'s':dict(sha256='version',platform=platform)},[_frame(row)])
    handoff=request()
    side=handoff['target']
    assert side['platform']==('guest' if environment=='guest' else platform)
    assert 'function.measure' in handoff['required_metrics']
    assert 'function.measure' not in side['metrics'] and 'candidates' not in side
    assert side['facts']['function_candidates']==[dict(function='measure',thread_id=10,
        exclusive_running_ns=49_600_000,call_wall_ns=49_600_000,call_count=1,
        evidence_ref='f0#conclusions/0/function_detail')]
    saved=side['facts']['conclusions'][0]
    assert saved['impact_threshold_ns']==2_575_000
    assert saved['function_detail']['measured_call_path']==['app.Home.layout','measure']
    assert 'source_call_refs' not in saved['function_detail'] and 'impact_admission' not in saved
    target['frame_analysis']=dict(candidate_audit=[cause])
    assert [c['evidence_ref'] for c in request()['target']['facts']['function_candidates']]==['f0#frame_analysis/candidate_audit/0']
    target.pop('frame_analysis')
    cause['thread_id']=11
    assert 'function.measure' not in request()['required_metrics']
    cause.update(thread_id=10,status='insufficient')
    assert 'function.measure' not in request()['required_metrics']
    cause['status']='supported'
    scope['analysis_start_ns']=100
    assert 'function.measure' not in request()['required_metrics']
