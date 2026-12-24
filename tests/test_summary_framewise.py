import asyncio
import json
from pathlib import Path
from time import monotonic

import pytest
from perfsage.vnext import summary_framewise as module


def test_operation_plans_share_catalog_and_hash_exact_facts_in_one_pass(tmp_path,monkeypatch):
    from hashlib import sha256
    scopes=[dict(test_case_name=case,test_case_execution_id='1',side='baseline',operation_name='scroll')
            for case in ['a','b','a']]
    manifest=dict(sources=[dict(source_id='t',test_case_name='a',test_case_execution_id='1',side='target')],
                  local_scopes=scopes)
    catalog=module.FramewiseCatalog(manifest)
    assert catalog.by_case['a']==[scopes[0],scopes[2]]
    path=tmp_path/'frames.jsonl'
    row=dict(observation_id='obs',source_id='t',side='target',thread_id=1,start_ns=100,end_ns=200)
    raw=(json.dumps(row)+'\r\n'+json.dumps(row)+'\n').encode()
    path.write_bytes(raw)
    opened=[]
    original=Path.open
    def observe(self,*args,**kwargs):
        if self==path:opened.append(self)
        return original(self,*args,**kwargs)
    monkeypatch.setattr(Path,'open',observe)
    first,second=[module.FramewisePlan(tmp_path,manifest,dict(operation_id=key,has_baseline=False),path,[],catalog)
                  for key in ('x','y')]
    assert len(opened)==2
    assert first.sources is second.sources and first.scope_operations is second.scope_operations
    assert first.input_sha256==second.input_sha256==sha256(raw).hexdigest()
    assert first.targets==second.targets==['obs'] and first.rows is not second.rows


def plan(tmp_path,*,baseline=False):
    from test_summary_investigation import facts
    rows,packet=facts(tmp_path)
    packet['operation'].update(operation_id='op',has_baseline=baseline)
    trace=tmp_path/'input.ftrace';trace.write_text('saved trace',encoding='utf8')
    exe=tmp_path/'codrax.exe';exe.write_bytes(b'offline')
    for row in rows:
        row['comparison']=dict(codrax_context=dict(schema='aligned-trace-context/1',basis='same_execution_operation',
            target=dict(source_id='s',thread_id=row['thread_id'],start_ns=row['start_ns'],end_ns=row['end_ns'],
                trace_start_ns=0,trace_end_ns=10_000_000_000),baseline=None))
    facts_path=Path(packet['evidence_path'])
    facts_path.write_text(''.join(json.dumps(row,ensure_ascii=False)+'\n' for row in [dict(record_kind='header'),*rows]),'utf8')
    packet.update(input_bytes=facts_path.stat().st_size,input_record_count=len(rows)+1,input_sha256=module.digest(facts_path))
    manifest=dict(config={},sources=[dict(source_id='s',side='target',test_case_execution_id='exec',path=str(trace),format='text_ftrace',
        trace_start_ns=0,trace_end_ns=10_000_000_000)])
    owner=module.FramewisePlan(tmp_path,manifest,packet['operation'],packet['evidence_path'],[dict(id='local',path=str(exe),runtime_args=[])])
    return rows,packet,owner


def fake_export(source,path,start_ns,end_ns,**kwargs):
    Path(path).parent.mkdir(parents=True,exist_ok=True)
    Path(path).write_text('bounded clip',encoding='utf8')
    return dict(start_ns=start_ns,end_ns=end_ns,complete=True)


def mock_exports(monkeypatch,export=fake_export):
    monkeypatch.setattr(module,'export_window',export)
    monkeypatch.setattr(module,'export_windows',lambda source,windows,**options:
        [export(source,path,start,end,**options) for path,start,end in windows])


def test_structured_interval_requests_json_and_saves_it_alongside_the_report(tmp_path,monkeypatch):
    _,_,owner=plan(tmp_path)
    mock_exports(monkeypatch)
    owner.use_native_matching()

    def invoke(endpoint,directory,packet,*args,argument_builder,**kwargs):
        html=directory/'report.html';md=directory/'report.md'
        argv=argument_builder(endpoint,packet,html,md,directory/'request.json')
        artifact=Path(argv[argv.index('--root-causes-out')+1])
        root=dict(rank=1,category='phase_high_load',phase_name='layout',artifact_label='target.ftrace',
                  impact_seconds=.003,impact_caliber='effective_attribution',causal_qualifier='frame_unproven',
                  summary='布局耗时',evidence=['布局区间内工作'])
        artifact.write_text(json.dumps(dict(artifact_schema_version=1,status='available',
                            trace_root_causes=dict(schema_version=2,root_causes=[
                                root,dict(root,rank=2,impact_seconds=-1)]))),encoding='utf8')
        html.write_text('<p>final</p>',encoding='utf8');md.write_bytes('# 回答\n\n文字展示'.encode('utf8'))
        return dict(markdown_path=str(md),html_path=str(html),
                    markdown_sha256=module.digest(md),html_sha256=module.digest(html))

    monkeypatch.setattr('perfsage.vnext.agent_report.invoke_report',invoke)
    frames=owner.run(None,lambda:False)
    assert all(frame['investigation_json']['roots'][0]['impact_ms']==3 for frame in frames)
    assert all(frame['status']=='partial' for frame in frames)
    assert all(frame['investigation_json']['rejected_roots'][0]['rank']==2 for frame in frames)
    assert all(frame['answer_markdown']=='# 回答\n\n文字展示' for frame in frames)


def test_available_comparisons_survive_unavailable_roots_and_shared_frames_count_once(tmp_path):
    from perfsage.vnext.summary_investigation_json import read_investigation, rank_investigations

    clips = [dict(side=side,source_id=side,path=str(tmp_path/f'{side}.ftrace'),export_start_ns=0,export_end_ns=100)
             for side in ('baseline','target')]
    baseline,current = [dict(measurement_id=clip['side'],source_ref=clip['path'],source_generation='generation',
                             query_ref='query',metric='layout',caliber='closed_sync_span',coverage='complete',thread_id=1,
                             status='available',start_ns=10,end_ns=10+value,value=value)
                        for clip,value in zip(clips,(10,30),strict=True)]
    fact=dict(comparison_id='comparison',metric='layout',quantity_kind='measured_duration',
              operation='current_minus_baseline',unit='ns',delta=20,status='available',
              baseline=baseline,current=current,causal_status='unresolved')
    payload=dict(artifact_schema_version=1,status='unavailable',reason_code='valid_model_root_cause_selection_unavailable',
                 comparison_report=dict(schema_version=1,status='partial',
                   comparisons=[fact,dict(fact,delta=999),dict(fact,current=baseline)]))
    path=tmp_path/'root-causes.json';path.write_text(json.dumps(payload),encoding='utf8')
    receipt=read_investigation(path,clips)
    assert receipt['status']=='unavailable' and len(receipt['comparisons'])==1
    ranked=rank_investigations([dict(status='succeeded',investigation_id='shared',investigation_json=receipt)]*2,
                               compare=True)
    assert ranked[0]['example']['delta']==20 and ranked[0]['sample_count']==1
    payload.update(status='available',trace_root_causes=dict(schema_version=2,root_causes=[
        dict(rank=1,category=[],summary='invalid root category')]))
    path.write_text(json.dumps(payload),encoding='utf8')
    receipt=read_investigation(path,clips)
    assert receipt['status']=='invalid' and len(receipt['comparisons'])==1


def test_structured_comparisons_bind_to_this_targets_frame_and_selected_baseline(tmp_path):
    from perfsage.vnext.summary_investigation_json import read_investigation

    clips=[dict(side=side,source_id=side,path=str(tmp_path/f'{side}.ftrace'),
        start_ns=0,end_ns=100,export_start_ns=0,export_end_ns=100,
        export_receipt=dict(start_ns=0,end_ns=100)) for side in ('baseline','target')]
    pair=dict(current=dict(frame_id=12,tid=7,start_ns=20,end_ns=40),
        baseline=dict(frame_id=28,tid=8,start_ns=60,end_ns=80))
    baseline,current=[dict(measurement_id=clip['side'],source_ref=clip['path'],
        source_generation='generation',query_ref='query',metric='layout',caliber='closed_sync_span',
        coverage='complete',status='available',thread_id=anchor['tid'],start_ns=anchor['start_ns'],
        end_ns=anchor['end_ns'],value=value) for clip,anchor,value in zip(
            clips,(pair['baseline'],pair['current']),(10,15),strict=True)]
    fact=dict(comparison_id='comparison',metric='layout',quantity_kind='measured_duration',
        operation='current_minus_baseline',unit='ns',delta=5,status='available',baseline=baseline,current=current)
    comparison=dict(schema_version=1,status='available',verified_evidence=dict(frame_pair=pair),
        comparisons=[fact,dict(fact,current=dict(current,start_ns=45,end_ns=55)),
            dict(fact,baseline=dict(baseline,thread_id=9))])
    path=tmp_path/'root-causes.json'

    def read(scope):
        path.write_text(json.dumps(dict(artifact_schema_version=1,status='unavailable',
            comparison_report=comparison)),encoding='utf8')
        return read_investigation(path,clips,frame_scope=scope)['comparisons']

    assert len(read(dict(current=dict(pair['current'],start_ns=18,end_ns=41))))==1
    assert len(read(pair))==1
    assert not read(dict(pair,current=dict(pair['current'],frame_id=13)))
    assert not read(dict(pair,baseline=dict(pair['baseline'],frame_id=29)))
    comparison.pop('verified_evidence')
    assert not read(dict(current=pair['current']))


def test_published_frame_resume_dispatches_only_frames_without_valid_html(tmp_path,monkeypatch):
    from perfsage.vnext.summary_trace_intervals import plan_interval_groups

    _,_,owner=plan(tmp_path)
    first,second,third=owner.targets
    html=tmp_path/'investigation.html';html.write_text('<p>saved answer</p>',encoding='utf8')
    report=dict(html_path=str(html),html_sha256=module.digest(html))
    saved=owner.record(first,'partial',report=report)
    receipt_dir=tmp_path/'intervals'/'saved';receipt_dir.mkdir(parents=True)
    shared=dict(investigation_target_ids=[second],status='succeeded',report=report)
    (receipt_dir/'completed.json').write_text(json.dumps(shared),encoding='utf8')
    owner.restore_frame_reports({first:saved,third:owner.record(third,'succeeded',report=dict(report,html_sha256='changed'))},
                                cancelled=lambda:False)
    calls=[]
    def plan_groups(inputs,targets):
        assert targets==[third]
        return plan_interval_groups(inputs,targets)
    def investigate(group,*args):
        calls.extend(group['target_ids'])
        return dict(status='succeeded')
    monkeypatch.setattr('perfsage.vnext.summary_trace_intervals.plan_interval_groups',plan_groups)
    monkeypatch.setattr(owner,'investigate_group',investigate)
    frames=owner.run(float('inf'),lambda:False)
    assert calls==[third]
    assert [row['target_observation_id'] for row in frames]==owner.targets
    assert frames[0]==saved and frames[1]['report']==report


def test_native_matching_keeps_all_selected_pairs_and_unmatched(tmp_path,monkeypatch):
    _,packet,owner=plan(tmp_path,baseline=True)
    for target,base,strict in [('f0','b0',True),('f1','b1',False)]:
        owner.candidates[target]=base
        owner.rows[base]=dict(owner.rows[target],observation_id=base,side='baseline')
        owner.rows[target]['comparison'].update(matched=strict,reference_only=not strict)
    owner.matching_review_enabled=False
    def forbidden(*a,**k):pytest.fail('matching review model must be skipped')
    monkeypatch.setattr('perfsage.vnext.summary_agent.invoke_summary',forbidden)
    def run(deadline,cancelled):
        assert owner.ready
        assert [owner.reviews[i]['decision'] for i in owner.targets]==['retain','retain','insufficient']
        assert [owner.reviews[i]['candidate_observation_id'] for i in owner.targets]==['b0','b1','']
        return [owner.record(i,'succeeded',answer_markdown='saved Codrax result') for i in owner.targets]
    monkeypatch.setattr(owner,'run',run)
    result=module.invoke_framewise_summary({},tmp_path,packet,None,lambda:False,task_name='native bypass',scans=None,plan=owner)
    assert result['matching_review_status']=='skipped_native' and result['synthesis_status']=='complete'
    assert result['final_review_scope']=='native_matching_only'
    assert json.loads((tmp_path/'frame-matching-review.json').read_text('utf8'))['review_status']=='skipped_native'


@pytest.mark.parametrize('refine', ['disabled', 'changed', 'failed'])
def test_verified_candidate_revision_after_deterministic_publication(tmp_path, monkeypatch, refine):
    _, packet, owner = plan(tmp_path, baseline=True)
    owner.matching_review_enabled = False
    owner.candidate_review_enabled = True
    previous = dict(frame_id=10, start_ns=10, end_ns=11, state=0)
    revised = dict(frame_id=20, start_ns=20, end_ns=21, state=0)
    previous_rows = [dict(observation_id='f0', decision='retain', admitted=[previous],
        rejected=[], execution_id='exec', side='target', frame_id=1, previous_frame_id=10)]
    owner.deterministic_frame_review = dict(rows=previous_rows, control_rows={}, reviews={})
    settings = None if refine == 'disabled' else {'enabled': True}
    calls = []

    def model_review(plan, config, check):
        calls.append(config)
        assert plan.candidate_review_rows == previous_rows
        plan.rows['revised'] = dict(revised, observation_id='revised', vsync_id=20)
        plan.reviews['f0'] = dict(decision='retain', candidate_observation_id='revised')
        if refine == 'failed':
            raise TimeoutError('model deadline exceeded')
        return [dict(previous_rows[0], admitted=[revised])]

    monkeypatch.setattr('perfsage.vnext.operation_frame_review.review_operation_frames', model_review)
    def investigate(*args):
        calls.append('codrax')
        assert owner.candidate_review_rows == previous_rows and 'revised' not in owner.rows
        return [owner.record('f0','succeeded',answer_markdown='saved Codrax outcome')]
    monkeypatch.setattr(owner, 'run', investigate)
    result = module.invoke_framewise_summary(settings, tmp_path, packet, None, lambda: False,
        task_name='verified candidate revision', scans=None, plan=owner)
    assert calls == (['codrax'] if settings is None else ['codrax', settings])
    assert result['frame_comparisons'][0]['status'] == 'succeeded'
    assert 'revised' not in owner.rows and owner.candidate_review_rows == previous_rows
    if refine == 'changed':
        snapshot = result['refined_frame_review']
        assert snapshot['rows'][0]['admitted'] == [revised]
        assert snapshot['reviews']['f0']['candidate_observation_id'] == 'revised'
        assert snapshot['control_rows']['revised']['vsync_id'] == 20
    else:
        assert 'refined_frame_review' not in result
    if refine == 'failed':
        assert result['candidate_refinement_error']['error_type'] == 'TimeoutError'


def test_matching_review_cannot_invent_candidates_or_drop_frames(tmp_path):
    rows,packet,owner=plan(tmp_path,baseline=True)
    owner.inventory()
    with pytest.raises(ValueError,match='borrow'):
        owner.review([dict(target_observation_id='f0',decision='retain',candidate_observation_id='invented',reason='guess')])
    with pytest.raises(ValueError,match='finish'):
        owner.run(monotonic()+10,lambda:False)
    owner.review([dict(target_observation_id=r['observation_id'],decision='insufficient',candidate_observation_id='',reason='no saved baseline') for r in rows])
    assert owner.ready and len(owner.reviews)==3


@pytest.mark.parametrize('decision',['insufficient','no_correspondence'])
def test_review_cannot_remove_an_existing_baseline(tmp_path,decision):
    _,_,owner=plan(tmp_path,baseline=True)
    owner.rows['b0']=dict(owner.rows['f0'],observation_id='b0',side='baseline')
    owner.candidates['f0']='b0';owner.inventory()
    owner.review([dict(target_observation_id='f0',decision=decision,candidate_observation_id='',reason='not confirmed')])
    review=owner.reviews['f0']
    assert review['decision']=='retain' and review['candidate_observation_id']=='b0'
    assert review['original_decision']==decision
    assert owner.record('f0','pending')['baseline_frames'][0]['observation_id']=='b0'
    owner.reviews.clear();owner.finish_unconfirmed('model failed')
    assert owner.reviews['f0']['decision']=='retain'
    assert owner.reviews['f0']['candidate_observation_id']=='b0'
    assert owner.reviews['f1']['decision']=='insufficient' and not owner.reviews['f1']['candidate_observation_id']


def test_missing_codrax_answer_retries_once_and_preserves_other_frames(tmp_path,monkeypatch):
    _,_,owner=plan(tmp_path);calls={};commands=[]
    mock_exports(monkeypatch)
    def invoke(endpoint,directory,packet,timeout,cancelled,*,argument_builder,**kwargs):
        identity=packet['frame'];calls[identity]=calls.get(identity,0)+1
        commands.append(argument_builder(endpoint,packet,directory/'report.html',directory/'report.md',directory/'request.json'))
        if identity=='f1' or identity=='f0' and calls[identity]==1:raise RuntimeError('no report')
        md=directory/'report.md';html=directory/'report.html'
        md.write_bytes(('# 回答\n\nOriginal '+identity).encode('utf8'));html.write_text('<p>Original '+identity+'</p>',encoding='utf8')
        return dict(markdown_path=str(md),html_path=str(html),markdown_sha256=module.digest(md),html_sha256=module.digest(html))
    monkeypatch.setattr('perfsage.vnext.agent_report.invoke_report',invoke)
    results=owner.run(monotonic()+30,lambda:False)
    assert [r['status'] for r in results]==['succeeded','failed','succeeded']
    assert calls=={'f0':2,'f1':2,'f2':1}
    assert results[0]['answer_markdown']=='# 回答\n\nOriginal f0'
    assert all('--request' in args and '--htrace' in args and not any('frame-comparison' in arg for arg in args) for args in commands)
    assert results[1]['error'].startswith('分析失败')


def test_deadline_never_starts_a_process(tmp_path,monkeypatch):
    _,_,owner=plan(tmp_path)
    monkeypatch.setattr('perfsage.vnext.agent_report.invoke_report',lambda *a,**k:pytest.fail('expired job started'))
    results=owner.run(monotonic()-1,lambda:False)
    assert all(r['status']=='timed_out' for r in results)


@pytest.mark.parametrize('alternate',[False,True])
def test_call_timeout_only_retries_on_a_different_program(tmp_path,monkeypatch,alternate):
    from perfsage.vnext.agent_report import CodraxStalledError
    _,_,owner=plan(tmp_path);calls=[]
    monkeypatch.setenv('PERFSAGE_CODRAX_CAPACITY_DIR',str(tmp_path/'slots'))
    if alternate:
        owner.endpoints=[*owner.endpoints,dict(id='alternate',path=str(tmp_path/'alternate.exe'),runtime_args=[])]
    else:
        owner.endpoints=[*owner.endpoints,dict(owner.endpoints[0],id='same-program-alias')]
    mock_exports(monkeypatch)
    def invoke(endpoint,directory,packet,*args,**kwargs):
        identity=packet['frame']
        first=not any(frame==identity for frame,_ in calls)
        calls.append((identity,endpoint['id']))
        if identity=='f0' and first:raise CodraxStalledError('Codrax made no progress')
        md=directory/'report.md';html=directory/'report.html'
        md.write_text('# 回答\n\nOriginal '+identity,encoding='utf8');html.write_text('<p>ok</p>',encoding='utf8')
        return dict(markdown_path=str(md),html_path=str(html),markdown_sha256=module.digest(md),html_sha256=module.digest(html))
    monkeypatch.setattr('perfsage.vnext.agent_report.invoke_report',invoke)
    results=owner.run(None,lambda:False)
    assert [r['status'] for r in results]==['succeeded' if alternate else 'timed_out','succeeded','succeeded']
    endpoints=[endpoint for identity,endpoint in calls if identity=='f0']
    assert len(endpoints)==len(set(endpoints))==(2 if alternate else 1)
    assert sorted(identity for identity,_ in calls if identity!='f0')==['f1','f2']


def test_trace_preparation_precedes_admission_and_records_only_command_time(tmp_path,monkeypatch):
    from contextlib import contextmanager
    from threading import local
    _,_,owner=plan(tmp_path)
    worker=local()
    @contextmanager
    def slot(endpoints,capacity,check,*,deep):
        assert deep
        worker.admitted=True
        try:yield endpoints[0]
        finally:worker.admitted=False
    def export(*args,**kwargs):
        assert not getattr(worker,'admitted',False)
        return fake_export(*args,**kwargs)
    def invoke(endpoint,directory,packet,*args,command_timing,**kwargs):
        assert worker.admitted
        command_timing['elapsed_seconds']=0.125
        raise PermissionError('access denied')
    monkeypatch.setattr(module,'endpoint_pool_slot',slot)
    mock_exports(monkeypatch,export)
    monkeypatch.setattr('perfsage.vnext.agent_report.invoke_report',invoke)
    results=owner.run(None,lambda:False)
    receipts=[json.loads(p.read_text('utf8')) for p in tmp_path.rglob('completed.json')]
    assert len(receipts)==len(results)==3
    assert all(r['error_type']=='PermissionError' and len(r['attempts'])==1
               and r['elapsed_seconds']==0.125 for r in receipts)


def test_paired_scope_excludes_unpaired_targets(tmp_path,monkeypatch):
    _,_,owner=plan(tmp_path,baseline=True)
    owner.reviews={i:dict(target_observation_id=i,decision='no_correspondence',candidate_observation_id='',reason='none') for i in owner.targets}
    owner.reviews['f0'].update(decision='reference_only',candidate_observation_id='b0')
    owner.sources['bs']=dict(owner.sources['s'],source_id='bs',side='baseline')
    owner.rows['b0']=dict(owner.rows['f0'],observation_id='b0',source_id='bs',side='baseline')
    saved=owner.rows['f0']['comparison']['codrax_context']
    saved['baseline']=dict(saved['target'],source_id='bs')
    owner.investigation_scope='paired'
    calls=[]
    def invoke(group,*args,**kwargs):
        identity=group['target_ids'][0];calls.append(identity);return owner.record(identity,'failed',error='分析失败')
    monkeypatch.setattr(owner,'investigate_group',invoke)
    result=owner.run(monotonic()+10,lambda:False)
    assert calls==['f0'] and len(result)==1


@pytest.mark.parametrize('review_matching',[False,True])
def test_actual_langchain_review_then_standard_per_frame_requests(tmp_path,monkeypatch,review_matching):
    import langchain_openai
    from langchain_core.language_models.fake_chat_models import FakeMessagesListChatModel
    from langchain_core.messages import AIMessage,SystemMessage
    from test_summary_investigation import answer
    from perfsage.vnext.summary_agent import invoke_summary
    rows,packet,owner=plan(tmp_path,baseline=True)
    owner.matching_review_enabled=review_matching
    packet['analysis_task']='operation_degradation_comparison'
    packet['summary_architecture']=module.ARCHITECTURE
    observed=[]
    system_prompts=[]
    class Model(FakeMessagesListChatModel):
        def bind_tools(self,tools,**kwargs):
            observed.extend(t.name for t in tools);return self
        def _generate(self,messages,*args,**kwargs):
            system_prompts.extend(m.content for m in messages if isinstance(m,SystemMessage))
            return super()._generate(messages,*args,**kwargs)
    responses=[AIMessage(content='',tool_calls=[dict(name='read_evidence',args=dict(observation_id='f'+str(i%3)),id=str(i))]) for i in range(4)]
    if review_matching:
        responses.append(AIMessage(content=json.dumps(dict(frame_reviews=[dict(target_observation_id=r['observation_id'],
            decision='insufficient',candidate_observation_id='',reason='no baseline') for r in rows]))))
    responses.extend([AIMessage(content=json.dumps(answer(rows),ensure_ascii=False)),AIMessage(content='{"amendments":[]}')])
    monkeypatch.setattr(langchain_openai,'ChatOpenAI',lambda **kwargs:Model(responses=responses))
    mock_exports(monkeypatch)
    def invoke(endpoint,directory,packet,timeout,cancelled,**kwargs):
        assert owner.ready
        md=directory/'report.md';html=directory/'report.html'
        md.write_text('# 回答\n\n逐帧原文 '+packet['frame'],encoding='utf8');html.write_text('<p>原文</p>',encoding='utf8')
        return dict(markdown_path=str(md),html_path=str(html),markdown_sha256=module.digest(md),html_sha256=module.digest(html))
    monkeypatch.setattr('perfsage.vnext.agent_report.invoke_report',invoke)
    settings=dict(endpoints=[dict(id='fake',url='https://example.invalid/v1/chat/completions',api_key='test',model='fake')])
    result=invoke_summary(settings,tmp_path,packet,60,lambda:False,task_name='framewise test',investigations=owner)
    assert len(result['frame_comparisons'])==3 and result['frame_matching_review_complete']
    assert result['synthesis_status']=='complete'
    assert not {'investigate_operation','screen_operation'}.intersection(observed)
    assert ('review_frame_matches' in observed) is review_matching
    if review_matching:
        assert any('当前读取阶段已结束，只提交review_frame_matches' in prompt
                   and '第三步 · 帧匹配复核' in prompt and '共有点位对照' in prompt
                   for prompt in system_prompts)
    else:
        assert not system_prompts and not observed
    assert '逐帧原文 f0' in Path(result['markdown_path']).read_text('utf8')
    assert Path(result['markdown_path']).read_text('utf8').startswith('# 辅助统计与快速分析')
    assert Path(result['markdown_path']).read_text('utf8').index('逐帧原文 f0')<Path(result['markdown_path']).read_text('utf8').index('逐帧原文 f1')


def test_quick_analysis_failure_still_runs_unconfirmed_targets_and_assembles(tmp_path,monkeypatch):
    _,packet,owner=plan(tmp_path,baseline=True)
    clock=[100.0]
    monkeypatch.setattr(module,'monotonic',lambda:clock[0])
    def timeout(*args,**kwargs):
        clock[0]=110.0
        raise TimeoutError('provider unavailable')
    monkeypatch.setattr('perfsage.vnext.summary_agent.invoke_summary',timeout)
    def run(deadline,cancelled):
        assert deadline==120.0
        assert owner.ready and all(r['decision']=='insufficient' for r in owner.reviews.values())
        result=owner.record('f0','failed',error='分析失败')
        return [result]
    monkeypatch.setattr(owner,'run',run)
    result=module.invoke_framewise_summary({},tmp_path,packet,10,lambda:False,task_name='failed quick',scans=None,plan=owner)
    assert not result['frame_matching_review_complete'] and result['synthesis_status']=='partial'
    assert '分析失败' in Path(result['html_path']).read_text('utf8')


def test_operation_receipt_reuses_checked_html_and_frozen_frames(tmp_path,monkeypatch):
    from contextlib import nullcontext
    from types import SimpleNamespace
    from perfsage.vnext import codrax_runner,operation_agent_summary as operations
    _,packet,owner=plan(tmp_path)
    manifest=dict(sources=list(owner.sources.values()),run_id='saved',config=dict(summary_architecture=module.ARCHITECTURE))
    context=SimpleNamespace(run=tmp_path,manifest=manifest,publication_guard=nullcontext)
    monkeypatch.setattr(codrax_runner,'validate_config',lambda conf:dict(executables=[]))
    calls=[]
    def invoke(settings,directory,request,*args,investigations,**kwargs):
        calls.append(request['operation_resources'])
        investigations.finish_unconfirmed('saved scope')
        frame=investigations.record('f0','succeeded')
        frame['answer_markdown']='saved cause'
        return module.assemble_framewise(directory,{}, {},[frame],investigations,True,None,'','')
    monkeypatch.setattr(operations,'invoke_summary',invoke)
    original=Path(packet['evidence_path']).read_bytes()
    operation=dict(packet['operation'],operation_resource_facts={'coverage':'saved'})
    def run():
        path=tmp_path/'frozen-input.jsonl'
        path.write_bytes(original)
        return operations._run(context,operation,path,packet['input_record_count'],None,lambda:False)
    first=run()
    [marker]=tmp_path.glob('*/completed.json')
    saved=json.loads(marker.read_bytes())
    assert 'html' not in saved['analysis'] and 'frame_comparisons' not in saved['report']
    assert first['html'] and saved['analysis']['frame_comparisons']==first['frame_comparisons']
    assert run()==first and calls==[operation['operation_resource_facts']]
    Path(saved['report']['html_path']).write_text('changed',encoding='utf8')
    with pytest.raises(ValueError,match='saved report changed'):run()


def test_preview_preserves_newlines_in_embedded_reports(tmp_path,monkeypatch):
    _,_,owner=plan(tmp_path)
    owner.finish_unconfirmed('saved scope')
    monkeypatch.setattr(module,'_render_framewise',
        lambda *args,**kwargs:('<p>first\r\nsecond\nthird\rlast</p>','',[],{},[],False))
    preview=module.assemble_framewise(tmp_path,{}, {},[],owner,True,None,'','',preview=True)
    report=module.assemble_framewise(tmp_path,{}, {},[],owner,True,None,'','')
    assert preview['progress_html']==Path(report['html_path']).read_text('utf-8-sig')


def test_original_answers_use_vsync_labels_and_exact_navigation(tmp_path):
    _,_,owner=plan(tmp_path)
    owner.finish_unconfirmed('saved scope')
    frame=owner.record('f0','succeeded')
    frame['answer_markdown']='unchanged original'
    frame['target_frame']['vsync_id']=907
    frame['baseline_frames']=[dict(vsync_id=906)]
    args=(tmp_path,dict(answer={},display_answer={}),{},[frame],owner,True,None,'<body>auxiliary</body>','auxiliary')
    preview=module.assemble_framewise(*args,preview=True)
    assert not any((tmp_path/name).exists() for name in ('response.json','report.html','report.md'))
    result=module.assemble_framewise(*args)
    html=Path(result['html_path']).read_text('utf8')
    assert preview['progress_html']==html
    assert result['frame_comparisons'] and 'frame_comparisons' not in json.loads((tmp_path/'response.json').read_bytes())
    assert '目标 VSync 907 · 基线 VSync 906' in html and '帧 1' not in html
    assert 'data-codrax-frame="'+frame['comparison_id']+'"' in html and '查看帧分析' in html
    assert 'codrax-focus-frame' in html and 'unchanged original' in html
    for body in (html,Path(result['markdown_path']).read_text('utf8')):
        assert '本轮调查' not in body and '各行帧数不可相加' not in body
    assert '<details class="codrax-frame-result"><summary>' in html
    assert '<details open>' not in html


@pytest.mark.parametrize('status,ongoing,original,expected',[
    ('pending',False,'','结论生成中'),('not_started',False,'','结论生成中'),
    ('partial',True,'unchanged partial answer','部分结论已生成，其他结论生成中'),
    ('partial',False,'unchanged partial answer','分析部分完成'),
    ('failed',False,'','分析失败'),('succeeded',False,'unchanged complete answer','分析完成'),
])
def test_frame_delivery_status_is_active_only_until_terminal(tmp_path,status,ongoing,original,expected):
    _,_,owner=plan(tmp_path);owner.finish_unconfirmed('saved scope')
    frame=owner.record('f0',status,error='saved investigation failure')
    frame.update(answer_markdown=original,in_progress=ongoing)
    result=module.assemble_framewise(tmp_path,dict(answer={},display_answer={}),{},[frame],owner,True,None,'','')
    html=Path(result['html_path']).read_text('utf8')
    assert expected in html
    assert result['generation_in_progress']==(status in ('pending','not_started') or ongoing)
    from perfsage.vnext.operation_agent_summary import _analysis
    assert _analysis(result,tmp_path)['generation_in_progress']==result['generation_in_progress']
    if original:assert original in html
    if status in ('failed','partial') and not ongoing:assert 'saved investigation failure' in html
    if not result['generation_in_progress']:assert '结论生成中' not in html


def test_saved_codrax_html_is_embedded_as_a_complete_document(tmp_path):
    from html import escape
    from perfsage.vnext.operation_agent_summary import _analysis

    _,_,owner=plan(tmp_path)
    owner.finish_unconfirmed('saved scope')
    source=tmp_path/'codrax.html'
    original=('<!doctype html><html lang="zh-CN"><head><title>区间报告</title><style>table{border-collapse:collapse}</style>'
              '</head><body><h1>问题</h1><p>原始问题</p><h1>回答</h1><table><tr><td>原生表格</td></tr></table>'
              '<h2>引用</h2><p>证据附录</p><script>unsafe()</script></body></html>')
    source.write_text(original,encoding='utf8')
    frame=owner.record('f0','succeeded',report=dict(html_path=str(source),html_sha256=module.digest(source)))
    frame['answer_markdown']='## Markdown should not become literal display'
    owner.sources[frame['target_frame']['source_id']]['sha256']='a'*64
    frame['baseline_frames']=[dict(frame['target_frame'])]
    result=module.assemble_framewise(tmp_path,dict(answer={},display_answer={}),{},[frame],owner,True,None,'auxiliary','auxiliary')
    assert result['frame_comparisons'][0]['answer_html']==original
    html=Path(result['html_path']).read_text('utf8')
    assert 'sandbox="" srcdoc=' in html and 'Content-Security-Policy' in html
    assert escape(original.partition('<head>')[2],quote=True) in html
    assert _analysis(result,tmp_path)['html']==html
    assert 'Markdown should not become literal display' not in html
    assert frame.get('answer_html') is None
    assert '不构成独立版本样本' in result['frame_comparisons'][0]['source_identity_note']

    markdown=tmp_path/'codrax.md'
    original_markdown='# 问题\n\n上下文\n\n# 回答\n\n结论\n\n## 引用\n\n证据附录\n'
    markdown.write_bytes(original_markdown.encode('utf8'))
    frame['report']=dict(markdown_path=str(markdown),markdown_sha256=module.digest(markdown))
    fallback=module.assemble_framewise(tmp_path,dict(answer={},display_answer={}),{},[frame],owner,True,None,'','')
    assert fallback['frame_comparisons'][0]['answer_markdown']==original_markdown
    assert original_markdown in Path(fallback['html_path']).read_text('utf8')


def test_missing_execution_is_test_coverage_not_regression(tmp_path):
    _,_,owner=plan(tmp_path,baseline=True)
    summary,html,markdown=module.comparison_coverage(owner)
    assert summary['target_executions']==1 and summary['missing_baseline_target_frames']==3
    assert '基线缺少 1 次对应执行，涉及目标 3 帧' in html
    assert '测试执行覆盖差异：基线无对应执行' in markdown
    assert summary['missing_baseline_executions'][0]['execution_id']=='exec'
    owner.sources['baseline']=dict(side='baseline',test_case_execution_id='exec')
    summary,html,markdown=module.comparison_coverage(owner)
    assert not summary['missing_baseline_executions']
    assert len(summary['saved_execution_without_candidates'])==1
    assert '1 次共有执行缺少本操作的帧对照证据' in markdown


def test_investigation_receipt_binds_only_its_targets_saved_root_groups(tmp_path):
    _,_,owner=plan(tmp_path)
    first,second=owner.targets[:2]
    for identity,function in ((first,'layout'),(second,'draw')):
        owner.rows[identity]['conclusions']=[dict(root_cause_id='function_load',root_cause=function,function=function)]
    statistics=module.render_operation_statistics(owner)['retained_statistics']
    refs={row['title']:row['root_group_ref'] for row in statistics}
    assert owner.record(first,'succeeded')['preanalysis_root_groups']==[refs['layout']]
    assert owner.record(second,'succeeded')['preanalysis_root_groups']==[refs['draw']]


def test_execution_coverage_uses_saved_id_without_a_display_label(tmp_path):
    _,_,owner=plan(tmp_path,baseline=True)
    owner.sources['s']['test_case_execution_id']='546e1995afc9'
    assert owner.frame('f0')['execution_id']=='546e1995afc9'
    assert owner.frame('f0')['execution_label']=='未提供'
    before,html,markdown=module.comparison_coverage(owner)
    assert before['missing_baseline_executions'][0]['execution_id']=='546e1995afc9'
    assert before['executions'][0]['execution_label']=='546e1995afc9'
    assert '<th>原始执行标识</th>' in html and '<td>546e1995afc9</td>' in html
    assert '| 546e1995afc9 |' in markdown
    owner.sources['s']['display_execution_id']='原始执行-002'
    after,html,markdown=module.comparison_coverage(owner)
    assert owner.frame('f0')['execution_label']=='原始执行-002'
    assert '原始执行-002' not in html and '原始执行-002' not in markdown
    def accounting(value):
        return {key:value[key] for key in ('target_executions','missing_baseline_target_frames','common_executions')}
    assert accounting(before)==accounting(after)
    assert [r['execution_id'] for r in before['executions']]==[r['execution_id'] for r in after['executions']]


@pytest.mark.parametrize('field',['display_execution_id','execution_label','execution_display_name'])
def test_saved_explicit_execution_labels_remain_in_frame_evidence(tmp_path,field):
    _,_,owner=plan(tmp_path,baseline=True)
    owner.sources['s'][field]='capture-A／execute-17'
    assert owner.frame('f0')['execution_label']=='capture-A／execute-17'
    _,html,markdown=module.comparison_coverage(owner)
    assert '<td>exec</td>' in html and '| exec |' in markdown
    assert 'capture-A／execute-17' not in html and 'capture-A／execute-17' not in markdown


def test_execution_coverage_does_not_show_the_source_id_for_an_unknown_execution(tmp_path):
    _,_,owner=plan(tmp_path)
    owner.sources['s']['test_case_name']='Case'
    owner.sources['s'].pop('test_case_execution_id')
    owner.operation.update(target_count=3,has_baseline=False)
    _,html,markdown=module.comparison_coverage(owner)
    assert '<td>未提供</td><td>3</td>' in html
    assert '| 未提供 | 3 |' in markdown


def test_saved_operation_host_reprojection_preserves_original_frames_and_never_investigates(tmp_path,monkeypatch):
    import copy
    _,_,owner=plan(tmp_path)
    facts=owner.facts_path
    records=[json.loads(line) for line in facts.read_text('utf8').splitlines()]
    records[0]['operation']=owner.operation
    facts.write_text('\n'.join(json.dumps(row,ensure_ascii=False) for row in records)+'\n','utf8')
    manifest=dict(config={},sources=list(owner.sources.values()))
    owner=module.FramewisePlan(tmp_path,manifest,owner.operation,facts,[])
    owner.inventory();owner.review(list(owner.reviews.values()))
    frames=[];original_files={}
    for identity in owner.targets:
        html=tmp_path/(identity+'.html');markdown=tmp_path/(identity+'.md')
        html.write_text('<body><h1>回答</h1><p>saved original '+identity+'</p></body>','utf8')
        markdown.write_text('# 回答\n\nsaved original '+identity,'utf8')
        report=dict(html_path=str(html),html_sha256=module.digest(html),markdown_path=str(markdown),markdown_sha256=module.digest(markdown))
        frame=owner.record(identity,'succeeded',report=report);frame['answer_markdown']='saved original '+identity
        frames.append(frame)
        for path in (html,markdown):original_files[path]=path.read_bytes()
    analysis=dict(summary_architecture=module.ARCHITECTURE,saved_input_path=str(facts),saved_input_sha256=module.digest(facts),
        frame_comparisons=frames,codrax_investigations=[dict(original='unchanged')],html='<p>old host</p>')
    before=copy.deepcopy(analysis);facts_before=facts.read_bytes();review_path=tmp_path/'frame-matching-review.json';review_before=review_path.read_bytes()
    def forbidden(*a,**k):raise AssertionError('host reprojection must not analyze or review frames')
    monkeypatch.setattr(module.FramewisePlan,'run',forbidden)
    monkeypatch.setattr(module.FramewisePlan,'review',forbidden)
    mock_exports(monkeypatch,forbidden)
    monkeypatch.setattr('perfsage.vnext.agent_report.invoke_report',forbidden)
    monkeypatch.setattr('perfsage.vnext.summary_agent.invoke_summary',forbidden)
    output=module.reproject_saved_operation(tmp_path/'reprojected',manifest,analysis)
    assert analysis==before
    expected=[dict(frame,answer_html=original_files[Path(frame['report']['html_path'])].decode('utf8'),
                   answer_markdown=original_files[Path(frame['report']['markdown_path'])].decode('utf8')) for frame in frames]
    assert output['frame_comparisons']==expected
    assert output['codrax_investigations']==before['codrax_investigations']
    assert output['host_projection']['original_frame_reports_verified']
    assert output['html']!=analysis['html']
    assert '<th>原始执行标识</th>' in output['html'] and '<td>exec</td>' in output['html']
    assert all(frame['answer_markdown'] in output['html'] for frame in frames)
    assert facts.read_bytes()==facts_before and review_path.read_bytes()==review_before
    assert all(path.read_bytes()==raw for path,raw in original_files.items())
    review_path.unlink()
    fallback=module.reproject_saved_operation(tmp_path/'without-review-receipt',manifest,analysis)
    assert fallback['frame_comparisons']==expected
    assert fallback['host_projection']['matching_review_source']=='saved_frame_results'
    with pytest.raises(ValueError,match='overwrite'):
        module.reproject_saved_operation(tmp_path,manifest,analysis)
    Path(frames[0]['report']['markdown_path']).write_text('changed original','utf8')
    with pytest.raises(ValueError,match='markdown changed'):
        module.reproject_saved_operation(tmp_path/'rejected',manifest,analysis)
    assert not (tmp_path/'rejected').exists()


def test_execution_delta_requires_a_shared_execution_and_displays_execution_ids(tmp_path):
    _,_,owner=plan(tmp_path,baseline=True)
    owner.sources['s'].update(test_case_name='Case',execution_display_name='100版本／3、LOG_ftrace_20261019_11.29.58')
    owner.operation.update(target_count=3,baseline_count=2,frame_count_delta=1)
    owner.sources['bs']=dict(source_id='bs',side='baseline',test_case_name='Case',test_case_execution_id='baseline-only')
    for index in range(2):
        owner.rows['b'+str(index)]=dict(owner.rows['f'+str(index)],observation_id='b'+str(index),side='baseline',source_id='bs')
    value,html,markdown=module.comparison_coverage(owner)
    assert value['raw_frame_count_delta']==1 and value['common_executions']==0
    assert 'comparable_frame_count_delta' not in value and 'excluded_test_execution_frames' not in value
    assert value['target_only_frames']==3 and value['baseline_only_frames']==2
    summary='原始差值 +1 帧，没有同执行对照'
    assert f'<strong style="color:#b91c1c">{summary}</strong>' in html and f'**{summary}**' in markdown
    assert '执行标识使用' not in html and '当前操作：' not in html
    assert '原始数量差保留用于统计' not in html and '原始数量差保留用于统计' not in markdown
    assert '<td>baseline-only</td>' in html and '100版本／3、LOG_ftrace_20261019_11.29.58' not in html
    assert ('<td>exec</td><td>3</td><td colspan="5">'
        '<strong style="color:#b91c1c">测试执行覆盖差异：基线无对应执行</strong></td>') in html
    assert html.count('colspan="5"')==1
    assert '**测试执行覆盖差异：基线无对应执行**' in markdown
    owner.finish_unconfirmed('scope')
    result=module.assemble_framewise(tmp_path,dict(answer={},display_answer={}),{},[],owner,True,None,'<body>原始内容末尾</body>','original')
    text=Path(result['html_path']).read_text('utf8')
    assert text.index('operation-statistics-totals">')<text.index('测试任务执行与对照覆盖')<text.index('根因统计</h3>')
    assert '<details class="execution-coverage"><summary>' in text
    assert '同执行差值不可用' in text and '排除测试用例执行差异' not in text
    assert '<details class="root-statistics-section"><summary>' in text
    assert '原始内容末尾' not in text and 'original' not in Path(result['markdown_path']).read_text('utf8')
    assert '<h2>辅助统计与快速分析</h2>' in text
    assert text.index('<h2>辅助统计与快速分析</h2>')<text.index('<h2>Codrax 逐帧对比结论</h2>')
    assert '预分析根因统计</h3>' in text
    assert result['answer']=={} and result['display_answer']=={}
    assert result['retained_statistics']
    assert '目标 3 帧' in text and '基线 2 帧' in text
    assert '<strong style="color:#b91c1c">同执行差值不可用</strong>' in text
    assert '<strong style="color:#b91c1c">原始差值 +1</strong>' in text
    assert '<th scope="col">一级分类</th><th scope="col">二级分类</th>' in text
    assert '.root-cause-table tbody th{background:transparent}' in text
    assert text.count('<th scope="rowgroup" rowspan="2" class="root-cause-category">函数负载</th>')==1
    assert '<details class="root-cause-frames"><summary>查看帧</summary>' in text
    markdown=Path(result['markdown_path']).read_text('utf8')
    assert '| 二级分类 | 目标影响 |' in markdown
    assert text.count('<td class="root-cause-impact">2 帧<br>（60 ms）</td>')==2
    assert '| 布局高负载 | 2 帧<br>（60 ms） | 2 帧<br>（60 ms） | 0 |' in markdown
    assert '| GC执行 | 1 帧<br>（30 ms） | 0 帧<br>（未量化） | 1 |' in markdown
    assert text.index('<strong>GC执行</strong>')<text.index('<strong>布局高负载</strong>')
    owner.sources['shared']=dict(source_id='shared',side='baseline',test_case_name='Case',test_case_execution_id='exec')
    owner.rows['b0']['source_id']='shared'
    owner.candidates['f0']='b0'
    shared,_,_=module.comparison_coverage(owner)
    assert shared['common_executions']==1 and shared['comparable_frame_count_delta']==2
    assert shared['excluded_test_execution_frames']==1


@pytest.mark.parametrize('platform',['OpenHarmony','Android','卓易通-guest'])
def test_root_statistics_show_all_saved_vsync_ids_by_side_and_trace(tmp_path,platform):
    import copy
    _,_,owner=plan(tmp_path,baseline=True)
    first=owner.rows['f0'];second=owner.rows['f1']
    saved_platform={'OpenHarmony':'harmony','Android':'aosp','卓易通-guest':'guest'}[platform]
    for row in owner.rows.values():row.setdefault('scope',{})['platform']=saved_platform
    prefix='vsyncId:' if saved_platform=='harmony' else 'doFrame '
    first['frame_metrics']['vsync_id']='9007199254740993'
    first['trace_name']=platform+'<target>|.ftrace'
    second['frame_metrics']['vsync_id']=0
    second['trace_name']=platform+'-other.ftrace'
    first['conclusions'].append(dict(first['conclusions'][0],impact_caliber='另一口径'))
    owner.rows['duplicate']=copy.deepcopy(dict(first,observation_id='duplicate'))
    owner.rows['b-ref']=copy.deepcopy(dict(first,observation_id='b-ref',side='baseline',source_id='bs',
        metric_kind='jank_reference'))
    owner.rows['b0']=copy.deepcopy(dict(first,observation_id='b0',side='baseline',source_id='bs'))
    owner.rows['b0']['trace_name']=platform+'-baseline.ftrace'
    owner.rows['f2']['frame_metrics'].pop('vsync_id',None)
    # Distinct function groups may share their display name.
    owner.rows['f2']['conclusions'][0]['root_cause']='布局高负载'
    owner.finish_unconfirmed('scope')
    owner.investigation_scope='statistics_only'
    before=set(tmp_path.iterdir())
    inline=module.render_operation_statistics(owner)
    assert set(tmp_path.iterdir())==before
    result=module.assemble_framewise(tmp_path,dict(answer={},display_answer={}),{},[],owner,True,None,'','')
    html=Path(result['html_path']).read_text('utf8')
    assert inline==dict(html=html,comparison_coverage=result['comparison_coverage'],
                        retained_statistics=result['retained_statistics'])
    assert (tmp_path/'response.json').is_file()
    markdown=Path(result['markdown_path']).read_text('utf8')
    assert '| 布局高负载 | 2 帧' in markdown
    assert f'| {prefix}9007199254740993<br>{prefix}0 | {prefix}9007199254740993 |' in markdown
    assert '| 未提供 | 无 |' in markdown
    assert platform+'&lt;target&gt;|.ftrace' not in html
    assert platform+'<target>\\|.ftrace' not in markdown
    assert html.count('data-codrax-observation="f0"')==1
    assert 'data-codrax-observation="f0">'+prefix+'9007199254740993</button>' in html
    assert 'data-codrax-observation="f1">'+prefix+'0</button>' in html
    assert 'data-codrax-side="baseline" data-codrax-observation="b0">'+prefix+'9007199254740993</button>' in html
    assert 'data-codrax-observation="b-ref"' not in html and 'data-codrax-observation="f2"' not in html
    assert '<h5>目标 VSync ID</h5>' in html and '<h5>基线 VSync ID</h5>' in html


@pytest.mark.parametrize('platform',['harmony','aosp','host','guest'])
def test_cpu_supply_details_share_scheduler_section(tmp_path,platform):
    _,_,owner=plan(tmp_path)
    first=owner.rows['f0']
    first.setdefault('scope',{})['platform']=platform
    causes={'resource_frequency_cap':'限频','frequency_ramp_delay':'提频慢',
            'resource_thermal':'温控频率上限限制','resource_power_cap':'功耗频率上限限制',
            'resource_cpu_quota':'CPU配额限制等待','cpu_affinity_wait':'亲和性限制等待',
            'cpu_affinity_capacity_limit':'绑核限制','cpu_higher_capacity_occupied':'高算力核被占用',
            'cpu_not_migrated_to_higher_capacity':'未迁至可用高算力核'}
    first['conclusions']=[dict(root_cause_id=k,root_cause=name,impact_duration_ns=1000000)
                          for k,name in causes.items()]
    for key,row in owner.rows.items():
        if key!='f0':
            row['conclusions']=[]
    owner.finish_unconfirmed('scope')
    result=module.render_operation_statistics(owner)
    assert '调度与 CPU 供给' in result['html'] and '其他已记录结论' not in result['html']
    assert {g['root_cause_id'] for g in result['retained_statistics']}==set(causes)
    assert all(g['statistics']['target_frames']==1 for g in result['retained_statistics'])


def test_root_statistics_show_more_vsync_ids(tmp_path):
    _,_,owner=plan(tmp_path)
    first=owner.rows['f0']
    first['frame_metrics']=dict(vsync_id=100)
    # Keep one root containing seven distinct physical frames.
    owner.rows={f'f{index}':dict(first,observation_id=f'f{index}',
        start_ns=first['start_ns']+index*100_000_000,end_ns=first['end_ns']+index*100_000_000,
        frame_metrics=dict(vsync_id=100+index)) for index in range(7)}
    owner.targets=list(owner.rows)
    owner.investigation_scope='statistics_only'
    result=module.assemble_framewise(tmp_path,dict(answer={},display_answer={}),{},[],owner,True,None,'','')
    html=Path(result['html_path']).read_text('utf8')
    evidence=html.split('<details class="root-cause-frames">',1)[1]
    visible,expanded=evidence.split('<details class="root-frame-overflow">')
    assert visible.count('data-codrax-observation=')==5
    assert expanded.count('data-codrax-observation=')==2
    assert '查看更多（还有 2 帧）' in expanded
    assert expanded.index('data-codrax-observation="f6"')<expanded.index('data-codrax-collapse-frames>收起</button>')
    assert '100<br>101<br>102<br>103<br>104<br>105<br>106' in Path(result['markdown_path']).read_text('utf8')


def test_root_statistics_groups_mechanisms_and_retains_saved_variants(tmp_path):
    _,_,owner=plan(tmp_path)
    for index in range(2):
        owner.rows[f'f{index}']['conclusions'][0].update(root_cause_id='art_runtime_lock',root_cause=f'ART 锁竞争 {index}')
    owner.rows['f2']['conclusions'][0].update(root_cause_id='content_submission_observed',root_cause='独立视频层已呈现')
    result=module.assemble_framewise(tmp_path,{}, {},[],owner,True,None,'','')
    html=Path(result['html_path']).read_text('utf8')
    markdown=Path(result['markdown_path']).read_text('utf8')
    assert '<th scope="rowgroup" rowspan="1" class="root-cause-category">锁与同步</th>' in html and '#### 锁与同步' in markdown
    assert '<th scope="rowgroup" rowspan="1" class="root-cause-category">渲染与呈现</th>' in html and '#### 渲染与呈现' in markdown
    assert '<summary>ART 运行时锁竞争（2 条）</summary><ul><li>ART 锁竞争 0</li><li>ART 锁竞争 1</li></ul>' in html
    assert result['retained_statistics'][0]['title']=='ART 锁竞争 0；ART 锁竞争 1'
    assert result['retained_statistics'][0]['statistics']['target_frames']==2




def test_coverage_includes_common_execution_and_saved_operation_ms(tmp_path):
    _,_,owner=plan(tmp_path,baseline=True)
    owner.operation.update(atom_scene_operation='滚动',target_count=3,baseline_count=2)
    owner.sources['s'].update(test_case_name='Case',execution_display_name='原始采集一')
    owner.sources['bs']=dict(source_id='bs',side='baseline',test_case_name='Case',test_case_execution_id='exec',execution_display_name='原始采集一')
    for index in range(2):
        owner.rows['b'+str(index)]=dict(owner.rows['f'+str(index)],observation_id='b'+str(index),side='baseline',source_id='bs')
        owner.candidates['f'+str(index)]='b'+str(index)
    owner.operation_scopes=[dict(side=side,test_case_name='Case',test_case_execution_id='exec',operation_name='滚动',start_us=1000,end_us=end) for side,end in [('target',126000),('baseline',151000)]]
    owner.operation_scopes.append(dict(owner.operation_scopes[0],start_us=200000,end_us=325000))
    value,html,_=module.comparison_coverage(owner)
    assert value['common_executions']==1 and not value['missing_baseline_executions']
    row=value['executions'][0]
    assert (row['target_frames'],row['baseline_frames'],row['comparable_frame_delta'])==(3,2,1)
    assert row['target_operation_ms']==125 and row['baseline_operation_ms']==150
    assert '<td>exec</td><td>3</td><td>2</td><td>1</td><td>125.000</td><td>150.000</td>' in html
    owner.operation_scopes.append(dict(owner.operation_scopes[0],start_us=200000,end_us=300000))
    assert module._saved_operation_duration_ms(owner,'exec','target') is None


def test_common_execution_counts_and_flow_duration_without_frame_pair(tmp_path):
    _,_,owner=plan(tmp_path,baseline=True)
    owner.sources['s']['test_case_name']='Case'
    owner.sources['bs']=dict(source_id='bs',side='baseline',test_case_name='Case',test_case_execution_id='exec')
    owner.rows['b']=dict(owner.rows['f0'],source_id='bs',side='baseline',observation_id='b')
    owner.operation.update(target_count=3,baseline_count=1)
    owner.report_execution_flow=dict(executions=[dict(execution_id='exec',
        duration_comparison=dict(target_ns=125000000,baseline_ns=150000000))])
    owner.candidates.clear()
    value,html,markdown=module.comparison_coverage(owner)
    assert value['executions'][0]['comparable_frame_delta'] is None
    assert '| exec | 3 | 1 | 2 | 125.000 | 150.000 | 同执行基线存在' in markdown
    assert '<td>2</td><td>125.000</td><td>150.000</td>' in html


@pytest.mark.parametrize('platform',['harmony','aosp','guest'])
def test_coverage_uses_saved_native_operation_bounds_without_catalogue(tmp_path,platform):
    _,_,owner=plan(tmp_path,baseline=True)
    owner.sources['s'].update(test_case_name='Case',platform=platform)
    owner.sources['s-fragment']=dict(owner.sources['s'],source_id='s-fragment')
    owner.sources['bs']=dict(source_id='bs',side='baseline',test_case_name='Case',test_case_execution_id='exec')
    for row in owner.rows.values():
        if row.get('source_id')=='s':
            row['scope']=dict(test_case_execution_id='exec',operation_start_us=1000,operation_end_us=126000)
    owner.rows['baseline-bounds']=dict(observation_id='baseline-bounds',source_id='bs',side='baseline',
        scope=dict(test_case_execution_id='exec',operation_start_us=5000,operation_end_us=155000))
    owner.rows['f1']['source_id']='s-fragment'
    owner.rows['f1']['scope'].update(operation_start_us=2000,operation_end_us=127001)
    assert module._saved_operation_duration_ms(owner,'exec','target')==125
    assert module._saved_operation_duration_ms(owner,'exec','baseline')==150
    owner.rows['f1']['scope']['operation_end_us']=127002
    assert module._saved_operation_duration_ms(owner,'exec','target') is None
    owner.rows['f1']['scope']['test_case_execution_id']='another-execution'
    assert module._saved_operation_duration_ms(owner,'exec','target')==125


def test_execution_coverage_lists_runs_without_current_operation_or_frames(tmp_path):
    _,_,owner=plan(tmp_path,baseline=True)
    owner.operation.update(target_count=3,baseline_count=0)
    ids=['exec',*[f'run-{n}' for n in range(1,10)]]
    missed=ids[6:]
    owner.case_operation_coverage=dict(
        target=dict(execution_ids=ids,not_reached_ids=missed),
        baseline=dict(execution_ids=ids,not_reached_ids=[]))

    value,html,markdown=module.comparison_coverage(owner)

    assert '该用例共执行 10 次，目标 4 次' in html and '基线 10 次均覆盖该操作' in markdown
    assert [row['execution_id'] for row in value['executions'] if row['execution_id'] in missed]==missed
    for identity in missed:
        assert (f'<td>{identity}</td><td>不适用</td><td>未提供</td><td>不适用</td>'
                '<td>不适用</td><td>未提供</td><td>目标未执行到当前操作</td>') in html
        assert f'| {identity} | 不适用 | 未提供 | 不适用 | 不适用 | 未提供 | 目标未执行到当前操作 |' in markdown


@pytest.mark.parametrize('platform',['harmony','guest','aosp'])
def test_operation_report_keeps_jank_outside_verified_stages(tmp_path,platform):
    from perfsage.reporting import _project_codrax_reports
    from perfsage.vnext.operation_execution_flow import limit_to_comparable_flow

    _,_,owner=plan(tmp_path,baseline=True)
    owner.operation.update(test_scene_name='Case',atom_scene_operation='当前操作',
                           target_count=5,baseline_count=2,frame_count_delta=3)
    owner.sources['s'].update(test_case_name='Case',test_case_execution_id='7.2.1.72')
    owner.sources['other']=dict(owner.sources['s'],source_id='other',test_case_execution_id='7.2.1.73')
    owner.sources['bs']=dict(owner.sources['s'],source_id='bs',side='baseline')
    owner.rows['f0'].update(count=2,vsync_id=500,scope=dict(platform=platform))
    owner.rows['f1'].update(count=2)
    owner.rows['f2'].update(source_id='other')
    for index in range(2):
        row=owner.rows[f'f{index}']
        owner.rows[f'b{index}']=dict(row,observation_id=f'b{index}',source_id='bs',side='baseline',count=1)
    b0=owner.rows['b0']
    flow=dict(windows={'s':(0,1),'bs':(b0['start_ns'],b0['end_ns'])},executions=[
        dict(execution_id='7.2.1.72',counts=dict(target=4,baseline=2),comparable_counts=dict(target=0,baseline=1)),
        dict(execution_id='7.2.1.73',counts=dict(target=1,baseline=0))])

    scoped=limit_to_comparable_flow(owner,flow)
    report=module.assemble_framewise(tmp_path,{}, {},[],scoped,True,None,'','')
    html=Path(report['html_path']).read_text('utf8')
    markdown=Path(report['markdown_path']).read_text('utf8')

    assert scoped.targets==[] and list(scoped.rows)==['b0']
    assert '目标 5 帧</strong> · <strong>基线 2 帧' in html
    assert '原始差值 +3' in html
    assert 'data-codrax-observation="f0"' in html
    assert '本次核对的阶段内，目标 0 帧，基线 1 帧。' in markdown
    outside_notice = '有目标丢帧落在已核实可比阶段之外的执行 ID：7.2.1.72。'
    assert outside_notice not in html and outside_notice not in markdown
    assert '缺少已核实可比阶段' not in html
    saved_summary = f'<section><h2>操作总结</h2><p>{outside_notice}</p></section>'
    row = dict(operation_evidence=dict(summary_html=saved_summary, execution_flow=flow,
                                      operation_summary=dict(overview=dict(text='总述'), items=[])),
               operation_statistics=dict(html=html + outside_notice))
    projected = _project_codrax_reports(dict(operation_comparison=dict(rows=[row])), True, None)
    projected_row, = projected['operation_comparison']['rows']
    evidence = projected_row['operation_evidence']
    distribution = evidence['operation_summary']['jank_distribution_html']
    assert '1 组同次操作' in distribution
    assert '阶段内目标 0 帧、基线 1 帧' in distribution
    assert '其余已录区间内目标 4 帧、基线 1 帧' in distribution
    assert outside_notice not in evidence['summary_html']
    assert outside_notice not in projected_row['operation_statistics']['html']


def test_single_version_retains_execution_coverage_and_duration(tmp_path):
    _,_,owner=plan(tmp_path)
    owner.operation.update(atom_scene_operation='滚动',target_count=3,has_baseline=False)
    owner.sources['s'].update(test_case_name='Case',execution_display_name='真实执行')
    for row in owner.rows.values():
        row['scope']=dict(operation_start_us=2000,operation_end_us=127000)
    value,html,markdown=module.comparison_coverage(owner)
    assert value['target_executions']==1 and value['missing_baseline_executions']==[]
    assert 'comparable_frame_count_delta' not in value
    row=value['executions'][0]
    assert row['target_frames']==3 and row['target_operation_ms']==125
    assert '<td>exec</td><td>3</td><td>不适用</td><td>不适用</td><td>125.000</td><td>不适用</td>' in html
    assert '单版本；基线不适用' in html and '测试执行覆盖差异' not in html
    assert '测试任务执行与对照覆盖' in markdown
    _,html,markdown=module.comparison_coverage(owner,single_version_view=True)
    assert '<td>exec</td><td>3</td><td>125.000</td>' in html
    assert '测试任务执行覆盖' in markdown and '基线' not in html
    owner.operation.update(test_scene_name='Case',count_comparison_available=True)
    owner.sources['zero-source']=dict(owner.sources['s'],source_id='zero-source',test_case_execution_id='zero-exec')
    owner.operation_scopes.append(dict(source_id='zero-source',side='target',test_case_name='Case',
        test_case_execution_id='zero-exec',operation_name='滚动',start_us=1000,end_us=201000))
    value,html,_=module.comparison_coverage(owner,single_version_view=True)
    assert [row['target_frames'] for row in value['executions']]==[3,0]
    assert '<td>zero-exec</td><td>0</td><td>200.000</td>' in html
    owner.operation['count_comparison_available']=False
    _,html,_=module.comparison_coverage(owner,single_version_view=True)
    assert 'zero-exec' not in html

    owner.investigation_scope='statistics_only'
    result=module.assemble_framewise(tmp_path,dict(answer={},display_answer={}),{},[],owner,True,None,'','')
    html=Path(result['html_path']).read_text('utf8')
    markdown=Path(result['markdown_path']).read_text('utf8')
    root_groups=html.split('<table class="root-cause-table">',1)[1].split('</table>',1)[0]
    assert '<th scope="col">目标影响</th>' in root_groups and '<h5>目标 VSync ID</h5>' in root_groups
    assert '<th scope="col">差值</th>' not in root_groups and '<h5>基线 VSync ID</h5>' not in root_groups
    assert 'data-codrax-observation="f0"' in root_groups and 'observation_id:button.dataset.codraxObservation' in html
    assert '| 布局高负载 | 2 帧<br>（60 ms） |' in markdown
    assert '原始涉及帧数量差' not in markdown and '基线 VSync ID' not in markdown


def test_readable_preanalysis_preserves_measurements_without_control_metadata():
    target=dict(observation_id='private-observation',source_id='s',thread_id=42,start_ns=10,end_ns=110,count=1,
        scope=dict(operation_start_us=1,operation_end_us=9,internal_path='private-scope-path'),
        frame_metrics=dict(vsync_id=899,frame_duration_ms=0.0001,scheduler_accounting='main_thread_time',
            scheduler_threads=[dict(role='main',thread_id=42,metrics=[dict(name='Unknown',value=0.00001,unit=' ms')])]),
        conclusions=[dict(root_cause='锁等待',evidence='实测阻塞并集，唤醒者未知。',impact_duration_ns=17,
            measurement_basis='observed_blocking_union',impact_is_additive=False,root_cause_ref='private-root')],
        matching_review=dict(decision='reference_only'))
    baseline=dict(source_id='b',thread_id=43,start_ns=20,end_ns=80,count=0,vsync_id=898,frame_duration_ms=0.00006,
        scheduler_states=[dict(name='running',duration_ms=0.00004)])
    text=module._native_preanalysis_markdown([target,baseline],{})
    assert '帧号：doFrame 899' in text and '帧号：doFrame 898' in text
    assert '[10, 110) ns' in text and '操作范围：' not in text
    assert 'Unknown 1e-05 ms' in text and 'running 4e-05 ms' in text
    assert 'impact_duration_ns=17 ns' in text and 'observed_blocking_union；不可直接累加' in text
    assert '实测阻塞并集，唤醒者未知。' in text and '预分析根因\n未提供。' in text
    assert not any(value in text for value in ('private-observation','private-root','private-scope-path','reference_only'))


def test_single_frame_request_only_selects_without_a_covered_verified_pair(tmp_path):
    from types import SimpleNamespace

    def source_frame(oid, side, ns, vsync, *, platform='aosp'):
        return dict(observation_id=oid,source_id=side,thread_id=42,start_ns=ns,end_ns=ns+10,
            frame_metrics=dict(vsync_id=vsync),scope=dict(platform=platform))

    target,base='target','baseline'
    rows=[source_frame('a',target,150,11),source_frame('b',target,155,12),
        source_frame('c',target,160,13),source_frame('d',target,165,14,platform='harmony'),
        source_frame('e',target,200,15),source_frame('verified',base,380,91),
        source_frame('outside',base,440,92)]
    owner=SimpleNamespace(operation={'has_baseline':True},reviews={
        'a':dict(decision='retain',candidate_observation_id='verified',reason='内部复核说明'),
        'b':dict(decision='insufficient'),
        'c':dict(decision='retain',candidate_observation_id='outside'),
        'd':dict(decision='insufficient'),
        'e':dict(decision='insufficient'),
    })
    clips=[dict(side=side,source_id=side,path=str(tmp_path/f'{side}.ftrace'),trace_name=side,
        start_ns=lo,end_ns=hi,export_start_ns=lo-100,export_end_ns=hi+100,
        export_receipt=dict(start_ns=receipt_lo,end_ns=receipt_hi))
        for side,lo,hi,receipt_lo,receipt_hi in ((target,100,200,120,230),(base,300,450,250,430))]
    by_id={row['observation_id']:row for row in rows}
    def question(identity,clips):
        group=dict(target_ids=[identity],confirmed_pair=identity in ('a','c') and len(clips)==2)
        reference=owner.reviews[identity].get('candidate_observation_id')
        selected=[by_id[identity]]+([by_id[reference]] if reference else [])
        return module._interval_question(owner,group,clips,'对比帧',selected)

    verified=question('a',clips)
    assert '沿用已核验且完整覆盖的基线帧' in verified
    assert 'comparison.target_frame_vsync=11' not in verified
    selected=question('b',clips)
    assert 'comparison.target_frame_vsync=12，目标 current.pid=42（TID）' in selected
    assert 'time_start=0.000000120，time_end=0.000000200' in selected
    assert 'time_start=0.000000300，time_end=0.000000430' in selected
    assert '双侧 window_stats' in selected
    outside=question('c',clips)
    assert 'comparison.target_frame_vsync=13，' in outside
    assert '该参考帧未被本次基线裁片完整覆盖' in outside
    assert 'comparison.target_frame_vsync' not in question('d',clips)
    assert 'comparison.target_frame_vsync' not in question('e',clips)
    assert '内部复核说明' not in verified
    single=question('a',clips[:1])
    assert '本次缺少已对齐的双侧调查区间' in single
    assert 'comparison.target_frame_vsync' not in single


@pytest.mark.parametrize('platform,prefix',[('guest','doFrame '),('aosp','doFrame '),('harmony','vsyncId:')])
def test_eligible_frames_route_distinct_prompts_and_cache_versions(tmp_path,monkeypatch,platform,prefix):
    _,_,owner=plan(tmp_path,baseline=True)
    owner.sources['s']['test_case_name']='Case'
    owner.sources['bs']=dict(owner.sources['s'],source_id='bs',side='baseline')
    owner.sources['missing']=dict(owner.sources['s'],source_id='missing',test_case_execution_id='uncovered')
    owner.rows['f2']['source_id']='missing'
    owner.execution_sides={(s.get('test_case_name'),s.get('test_case_execution_id'),s.get('side')) for s in owner.sources.values()}
    owner.rows['b0']=dict(owner.rows['f0'],observation_id='b0',source_id='bs',side='baseline')
    owner.rows['b0']['conclusions']=[dict(root_cause='基线布局等待',evidence='基线测量明细'*6000)]
    buffer_limits=('按生产者等待区间并集计量，不叠加下游线程工作；'
                   '队列容量／释放端点证据仍不完整，不能仅凭调用名确定 Buffer 不足或 GPU 慢')
    for identity in ('f0','f1'):
        owner.rows[identity]['conclusions'][0]['evidence']=(
            f'未准入根因的调查证据：Buffer 提交／请求调用内实测等待 3.123000 ms；{buffer_limits}；'
            f'补充证据：Buffer 提交／请求调用内实测等待 1.456000 ms；{buffer_limits}；等待依赖涉及 TID 27')
    owner.rows['f0'].update(trace_name='target-original.ftrace',frame_metrics=dict(vsync_id=899))
    owner.rows['b0'].update(trace_name='baseline-original.ftrace',frame_metrics=dict(vsync_id=898))
    owner.rows['f1'].update(trace_name='single-original.ftrace',frame_metrics=dict(vsync_id=802))
    for identity in ('f0','f1'):owner.rows[identity]['scope']=dict(owner.rows[identity].get('scope') or {},platform=platform)
    owner.rows['b0']['scope']=dict(owner.rows['b0'].get('scope') or {},platform='harmony')
    owner.candidates['f0']='b0'
    owner.rows['f0']['difference_results']=[dict(root_cause='saved native difference',status='supported')]
    owner.rows['f1'].update(baseline=dict(observation_id='old-baseline'),
        comparison=dict(matched=True,codrax_context=owner.rows['f1']['comparison']['codrax_context']),
        difference_results=[dict(root_cause='cancelled pair')],agent_investigation=dict(answer_markdown='historical model prose'))
    owner.finish_unconfirmed('no pair')
    owner.reviews['f0'].update(decision='reference_only',candidate_observation_id='b0')
    calls=[]
    saved=owner.rows['f0']['comparison']['codrax_context']
    saved['basis']='paired_key_events'
    saved['baseline']=dict(saved['target'],source_id='bs')
    mock_exports(monkeypatch)
    rendered={}
    original=module._native_preanalysis_markdown
    def render(rows,sources):
        rendered[rows[0]['observation_id']]=rows
        return original(rows,sources)
    monkeypatch.setattr(module,'_native_preanalysis_markdown',render)
    def invoke(endpoint,directory,packet,timeout,cancelled,*,argument_builder,**kwargs):
        calls.append(packet)
        material=Path(packet['preanalysis']['path']);text=material.read_text('utf8')
        assert not (material.parent/'selected-facts.jsonl').exists()
        assert packet['preanalysis']['sha256']==module.digest(packet['preanalysis']['path'])
        facts=rendered[packet['frame']]
        assert all('agent_investigation' not in row for row in facts)
        assert facts[0]['conclusions']==owner.rows[packet['frame']]['conclusions']
        assert material.name=='preanalysis.md' and '布局高负载' in text
        assert 'historical model prose' not in text and 'cancelled pair' not in text
        assert 'reference_only' not in packet['question']
        assert 'selected-facts.jsonl' not in packet['question']
        row=owner.rows[packet['frame']]
        label=f"{prefix}{row['frame_metrics']['vsync_id']}"
        assert packet['question'].startswith('你是 Trace 性能分析专家。')
        assert '目标帧 '+label+'：线程号 '+str(row['thread_id']) in packet['question']
        assert '帧号：'+label in text
        assert '调查区间依据' not in packet['question']
        assert '已保存的操作窗口' not in packet['question'] and '同执行、同操作窗口' not in packet['question']
        assert '## 裁切边界缺证' not in packet['question']
        if packet['request_mode']=='trace_difference':
            assert '基线 Trace 裁片：' in packet['question']
            assert '基线参考帧（仅供定位） vsyncId:898：线程号' in packet['question']
            assert '帧号：vsyncId:898' in text
            assert len(facts)==2 and 'difference_results' not in facts[0]
            assert [row['side'] for row in facts]==['target','baseline']
            assert '## 目标帧' in text and '## 基线帧' in text
            assert 'saved native difference' not in text
            assert packet['question'].count('基线布局等待')==1
            assert '基线测量明细' in text and '基线测量明细' in packet['question']
        else:
            assert len(facts)==1 and not any(key in facts[0] for key in ('baseline','comparison','difference_results'))
        arguments=argument_builder(endpoint,packet,directory/'report.html',directory/'report.md',directory/'request.json')
        assert '--request' in arguments and not any('frame-comparison' in arg for arg in arguments)
        assert ('--htrace' in arguments)==(packet['request_mode']=='single_trace_interval')
        assert '--log' not in arguments
        question=arguments[arguments.index('--request')+1]
        assert not any(arg.split('=',1)[0]=='--pipeline-max-steps' for arg in arguments)
        assert '--frame-investigation-budget' not in arguments
        assert all(clip['path'] in question for clip in packet['clips'])
        assert all(clip['trace_name'] not in question for clip in packet['clips']
                   if clip['trace_name'] not in clip['path'])
        if packet['request_mode']=='trace_difference':
            detail=directory/'frame-request.md'
            assert str(detail.resolve()) in question and detail.read_text('utf8')==packet['question']
            if platform=='harmony':
                assert 'comparison.target_frame_vsync' not in question
            else:
                assert 'comparison.target_frame_vsync=899' in question
                assert 'time_start=' in question and 'time_end=' in question and '双侧 window_stats' in question
            question=packet['question']
        assert question.count('布局高负载')==1
        assert text.count(buffer_limits)==2 and question.count(buffer_limits)==1
        assert '未准入根因的调查证据：Buffer 提交／请求调用内实测等待 3.123000 ms' in question
        assert '补充证据：Buffer 提交／请求调用内实测等待 1.456000 ms' in question
        assert '等待依赖涉及 TID 27' in question
        assert not any(old in question for old in (str(material.resolve()),'分页读取','定点查询','read_file'))
        assert not any(arg.endswith('.jsonl') for arg in arguments)
        md=directory/'report.md';html=directory/'report.html'
        md.write_text('# 回答\n\nSaved '+packet['frame'],encoding='utf8');html.write_text('<p>Saved answer</p>',encoding='utf8')
        return dict(markdown_path=str(md),html_path=str(html),markdown_sha256=module.digest(md),html_sha256=module.digest(html))
    monkeypatch.setattr('perfsage.vnext.agent_report.invoke_report',invoke)
    results=owner.run(monotonic()+30,lambda:False)
    assert [r['target_observation_id'] for r in results]==['f0','f1']
    by_frame={packet['frame']:packet for packet in calls}
    assert by_frame['f0']['analysis_task']=='trace_difference_analysis'
    assert '目标侧与基线侧的耗时差异' in by_frame['f0']['question']
    assert by_frame['f1']['analysis_task']=='single_trace_interval_analysis'
    assert '目标帧丢帧的深层原因' in by_frame['f1']['question']
    assert all(r.get('report') for r in results), results
    original_paths=[r['report']['html_path'] for r in results]
    owner.run(monotonic()+30,lambda:False)
    assert len(calls)==2
    monkeypatch.setattr(module,'FRAME_PROMPT_VERSION','next-test-version')
    next_results=owner.run(monotonic()+30,lambda:False)
    assert len(calls)==4 and [r['report']['html_path'] for r in next_results]!=original_paths
    assert all(Path(path).read_text('utf8')=='<p>Saved answer</p>' for path in original_paths)
    owner.operation.update(atom_scene_operation='滚动')
    owner.operation_scopes=[dict(side='baseline',test_case_name='Case',test_case_execution_id='exec',operation_name='其他操作')]
    owner.scope_operations={('Case','exec','baseline'):{'其他操作'}}
    assert owner.execution_difference('f1')=='missing_baseline_operation'
    assert owner.execution_difference('f0') is None
    owner.operation['has_baseline']=False
    assert owner.dispatch_targets==['f0','f1','f2']
