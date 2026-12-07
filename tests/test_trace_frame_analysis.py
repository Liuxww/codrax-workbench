"""Ordinary Trace publishes first, investigates every jank frame, refreshes cards."""
import copy
import json
from pathlib import Path
import pytest
from perfsage import native_unit
from perfsage.vnext import trace_frame_analysis as trace
from perfsage.vnext import run_publication,operation_agent_summary,version_summary,summary_framewise
from test_operation_agent_summary import setup


def ordinary(tmp_path,level='high',deltas=None):
    context,result=setup(tmp_path,[8,7,6,5,4,3,2,1,-1,0] if deltas is None else deltas)
    context.manifest['config'].pop('report_summary_scope')
    context.manifest['config'].update(summary_architecture='langchain-framewise-codrax/1',analysis_intensity=level)
    result['report_layout']=dict(has_baseline=False)
    result['findings'].close=lambda:None
    context.summary_observer=lambda state:None
    return context,result


def test_publish_before_all_frames_without_operation_ranking_or_version_rollup(tmp_path,monkeypatch):
    context,result=ordinary(tmp_path);events=[];seen=[]
    original=copy.deepcopy(result['overview'])
    def forbidden(*a,**k):pytest.fail('ordinary Trace entered operation/version selection')
    select=operation_agent_summary.select
    def statistics_selection(*a,**k):
        assert k.get('statistics_only') is True
        return select(*a,**k)
    monkeypatch.setattr(operation_agent_summary,'select',statistics_selection)
    monkeypatch.setattr(version_summary,'add_investigation',forbidden)
    def persist(context,validated,**kwargs):
        events.append(('report',kwargs.get('terminal',True)))
        return validated.result
    monkeypatch.setattr(run_publication,'persist_analysis',persist)
    def run(plan,deadline,cancelled):
        assert events[0]==('report',False)
        assert deadline is None and plan.ready and plan.investigation_scope=='all'
        assert not plan.matching_review_enabled
        frames=[]
        for identity in plan.targets:
            seen.append(identity);events.append(('codrax',identity))
            frames.append(plan.record(identity,'succeeded',answer_html='<p>Codrax answer</p>',answer_markdown='Codrax answer'))
            plan.frame_observer(list(frames))
        return frames
    monkeypatch.setattr(summary_framewise.FramewisePlan,'run',run)
    output=run_publication.publish_trace(context,result,[])
    stage=output['overview']['trace_frame_analysis']
    assert stage['status']=='succeeded' and stage['total']==stage['finished']==10
    assert len(seen)==len(set(seen))==10
    assert 'agent_version_summary' not in output['overview']
    comparison=output['overview']['operation_comparison']
    assert all('retained_statistics' in row['operation_statistics'] and '测试任务执行覆盖' in row['operation_statistics']['html']
               for row in comparison['rows'])
    assert dict(comparison,rows=[{k:v for k,v in row.items() if k!='operation_statistics'}
        for row in comparison['rows']])==original['operation_comparison']
    assert events[-1]==('report',True)
    assert (tmp_path/'trace-frame-analysis').is_dir()
    assert (tmp_path/'operation-summaries').is_dir()
    assert not list(tmp_path.rglob('version-input.jsonl'))


def test_frame_selection_uses_saved_frames_when_operation_statistics_are_missing(tmp_path):
    _,result=ordinary(tmp_path)
    result['overview'].pop('operation_comparison')
    groups=trace.frame_groups(result)
    assert sum(len(g['target_ids']) for g in groups)==10


@pytest.mark.parametrize('version_scope',[False,True])
def test_published_preanalysis_continues_directly_into_missing_frame_investigation(tmp_path,monkeypatch,version_scope):
    context,result=ordinary(tmp_path,'medium',deltas=[3,2])
    context.config=context.manifest['config']
    if version_scope:
        context.config['report_summary_scope']='version'
    html=tmp_path/'codrax-frame.html'
    original=('<!doctype html><html><head><title>原始调查</title><style>p{color:blue}</style></head>'
              '<body><h1>问题</h1><p>原始上下文</p><h1>回答</h1><p>existing Codrax answer</p>'
              '<h2>引用</h2><p>证据附录</p></body></html>')
    html.write_text(original,encoding='utf8')
    report=dict(html_path=str(html),html_sha256=summary_framewise.digest(html))
    saved=dict(target_observation_id='target-0',status='succeeded',report=report,answer_markdown='saved Markdown')
    result['overview']['trace_frame_analysis']=dict(groups=[dict(agent_analysis=dict(frame_comparisons=[saved]))])
    result['overview']['agent_version_summary']=dict(html='<p>published summary</p>')
    def forbidden(*args,**kwargs):pytest.fail('resume reran operation statistics or version synthesis')
    monkeypatch.setattr(operation_agent_summary,'add_summaries',forbidden)
    monkeypatch.setattr(version_summary,'add_investigation',forbidden)
    monkeypatch.setattr(run_publication,'persist_analysis',lambda context,validated,**kwargs:validated.result)
    calls=[]
    def plan_groups(inputs,targets):
        return [dict(id=identity,target_ids=[identity]) for identity in targets],{}
    def investigate(plan,group,*args):
        calls.extend(group['target_ids'])
        return dict(status='succeeded')
    monkeypatch.setattr('perfsage.vnext.summary_trace_intervals.plan_interval_groups',plan_groups)
    monkeypatch.setattr(summary_framewise.FramewisePlan,'_submit_clip_batches',lambda *args: ({},{}))
    monkeypatch.setattr(summary_framewise.FramewisePlan,'investigate_group',investigate)
    output=run_publication.resume_frame_investigation(context,result,result['findings'],cancelled=lambda:False)
    assert calls==['target-1']
    assert output['overview']['trace_frame_analysis']['finished']==2
    assert output['overview']['agent_version_summary']==result['overview']['agent_version_summary']
    frames=[f for g in output['overview']['trace_frame_analysis']['groups'] for f in g['agent_analysis']['frame_comparisons']]
    restored=next(frame for frame in frames if frame['target_observation_id']=='target-0')
    assert restored['report']==report and restored['answer_markdown']=='saved Markdown'
    assert restored['answer_html']==original


def test_missing_operation_statistics_still_requires_frame_completion_receipt(tmp_path):
    from perfsage.vnext.summary_publication import summary_publication_pending
    context,result=ordinary(tmp_path)
    result['overview'].pop('operation_comparison')
    assert summary_publication_pending(context.manifest,result,None)
    assert not summary_publication_pending(context.manifest,result,
        dict(run_id=context.manifest['run_id'],terminal_published=True))


@pytest.mark.parametrize('resume',[False,True])
def test_single_version_medium_investigates_only_top_five_operations(tmp_path,monkeypatch,resume):
    from perfsage.vnext.single_version_summary import SCHEMA

    context,result=ordinary(tmp_path,'medium',deltas=[1,6,3,5,4,2])
    context.config=context.manifest['config']
    context.config['report_summary_scope']='version'
    result['overview']['agent_version_summary']=dict(schema=SCHEMA)
    seen=[]

    def investigate(context,result,groups,**kwargs):
        seen.extend(group['atom_scene_operation'] for group in groups)
        return result

    monkeypatch.setattr(trace,'analyze',investigate)
    monkeypatch.setattr(run_publication,'persist_analysis',lambda context,validated,**kwargs:validated.result)
    if resume:
        run_publication.resume_frame_investigation(context,result,result['findings'],cancelled=lambda:False)
    else:
        run_publication.publish_trace(context,result,[])
    assert set(seen)=={'Op1','Op2','Op3','Op4','Op5'} and len(seen)==5


@pytest.mark.parametrize('entry',['first_publication','summary_resume','investigation_resume'])
def test_single_version_automatically_investigates_and_refreshes_published_summary(tmp_path,monkeypatch,entry):
    from perfsage.output_branding import report_path
    from perfsage.vnext import single_version_summary, summary_agent

    context,result=ordinary(tmp_path,'medium',deltas=[1])
    context.config=context.manifest['config']
    context.config['report_summary_scope']='version'
    result['findings'].rows[0].update(start_ns=300_000_000,end_ns=350_000_000)
    # Deferred imports record identity and acquisition details. Native
    # preanalysis discovers the clock bounds, even without a frame match.
    source=tmp_path/'input.ftrace'
    source.write_text('# tracer: nop\n'
        'worker-1 [000] .... 0.300000: tracing_mark_write: B|1|draw\n'
        'worker-1 [000] .... 0.349999: tracing_mark_write: E\n',encoding='utf8')
    context.manifest['sources']=[dict(source_id='source-target',side='target',path=str(source),
        format='text_ftrace',status='observed')]
    result['sources']=[dict(source_id='source-target',side='target',trace_start_ns=0,trace_end_ns=1_000_000_000)]
    events=[]

    def first_summary(context,result,**kwargs):
        events.append('first_summary')
        overview=result['overview']
        overview['agent_version_summary']=dict(schema=single_version_summary.SCHEMA,html='<p>版本首版</p>')
        overview['operation_comparison']['rows'][0]['operation_evidence']=dict(summary_html='<p>操作首版</p>')
        return result

    if entry!='first_publication':
        first_summary(context,result)
        report_path(context.run).write_text('首版',encoding='utf8')
        events.clear()

    def persist(context,validated,*,terminal=True,**kwargs):
        overview=validated.result['overview']
        if not terminal and 'trace_frame_analysis' not in overview:
            events.append('first_report')
            assert overview['agent_version_summary']['html']=='<p>版本首版</p>'
        if terminal:
            events.append('final_report')
        return validated.result

    def investigate(endpoint,directory,packet,*args,**kwargs):
        events.append('investigation')
        assert packet['analysis_task']=='single_trace_interval_analysis'
        clip,=packet['clips']
        assert (clip['source_id'],clip['start_ns'],clip['end_ns'])==('source-target',300_000_000,350_000_000)
        assert (clip['export_start_ns'],clip['export_end_ns'])==(100_000_000,550_000_000)
        assert 'B|1|draw' in Path(clip['path']).read_text(encoding='utf8')
        root=dict(rank=1,category='phase_high_load',phase_name='layout',artifact_label=Path(clip['path']).name,
                  thread_name='UI',impact_seconds=.002,impact_caliber='effective_attribution',
                  causal_qualifier='frame_unproven',summary='结构化额外等待',evidence=['独占等待'])
        (directory/'root-causes.json').write_text(json.dumps(dict(artifact_schema_version=1,status='available',
            trace_root_causes=dict(schema_version=2,root_causes=[root]))),encoding='utf8')
        report=directory/'report.md'
        report.write_text('# 回答\n\n原始回答只供展示。',encoding='utf8')
        return dict(markdown_path=str(report))

    async def compose(settings,prompt,evidence,check,**kwargs):
        if evidence.get('phase') == 'revised':
            events.append('operation_revision')
            ref, = [ref for ref,fact in evidence['facts'].items() if fact['kind']=='root']
            assert evidence['facts'][ref]['observation']=='结构化额外等待'
            assert '原始回答' not in evidence['facts'][ref]['observation']
            return dict(overview='结构化额外等待',overview_refs=[ref],
                        items=[dict(text='等待额外增加，具体因果待核实。',claim='mechanism',refs=[ref])])
        unit,=evidence['sections']
        events.append(unit['section'])
        fact=unit['facts'][0]
        assert '结构化额外等待' in fact['observation']
        assert '原始回答' not in fact['observation']
        return dict(sections=[dict(section=unit['section'],paragraphs=[dict(
            topic=topic['topic'],title='',text=topic['draft']) for topic in unit['topics']])])

    monkeypatch.setattr(operation_agent_summary,'add_summaries',first_summary)
    monkeypatch.setattr(run_publication,'persist_analysis',persist)
    monkeypatch.setattr('perfsage.vnext.agent_report.invoke_report',investigate)
    monkeypatch.setattr(summary_agent,'request_operation_json',compose)
    if entry=='investigation_resume':
        published=run_publication.resume_frame_investigation(context,result,result['findings'],cancelled=lambda:False)
    else:
        published=run_publication.publish_trace(context,result,[])
    output=published['overview']
    frame,=output['trace_frame_analysis']['groups'][0]['agent_analysis']['frame_comparisons']
    assert frame['status']=='succeeded',frame.get('error')
    assert events==(['first_summary','first_report'] if entry=='first_publication' else [])+[
        'investigation','operation_revision','version','final_report']
    version=output['agent_version_summary']
    operation=output['operation_comparison']['rows'][0]['operation_evidence']
    assert '<p>版本首版</p>' in version['html'] and '结构化额外等待' in version['html']
    assert operation['summary_html']=='<p>操作首版</p>'
    assert operation['operation_summary']['phase']=='revised'
    assert operation['operation_summary']['overview']['text']=='结构化额外等待'
    assert 'investigation_html' not in operation
    assert version['investigation_editor_receipt']['status']=='langchain_verified'


def test_missing_executable_marks_each_frame_failed_and_keeps_native_statistics(tmp_path):
    context,result=ordinary(tmp_path)
    context.manifest['config']['codrax']['executables']=[]
    output=trace.analyze(context,result,trace.frame_groups(result))
    stage=output['overview']['trace_frame_analysis']
    assert stage['status']=='partial' and stage['finished']==stage['total']==10
    frames=[f for g in stage['groups'] for f in g['agent_analysis']['frame_comparisons']]
    assert all(f['status']=='failed' and f['target_frame']['observation_id']==f['target_observation_id'] for f in frames)
    assert output['overview']['version_comparison']==result['overview']['version_comparison']
    assert 'agent_version_summary' not in output['overview']


def test_refresh_failure_does_not_stop_codrax_or_final_publication(tmp_path,monkeypatch):
    context,result=ordinary(tmp_path);calls=[]
    def persist(context,validated,**kwargs):
        calls.append(kwargs.get('terminal',True))
        if len(calls)==2:raise OSError('injected report refresh failure')
        return validated.result
    monkeypatch.setattr(run_publication,'persist_analysis',persist)
    monkeypatch.setattr(summary_framewise.FramewisePlan,'run',lambda plan,*a:[plan.record(i,'succeeded') for i in plan.targets])
    output=run_publication.publish_trace(context,result,[])
    assert output['overview']['trace_frame_analysis']['finished']==10 and calls[-1] is True


@pytest.mark.parametrize('level',['low','medium'])
def test_low_and_medium_keep_preanalysis_without_codrax_or_pending_summary(tmp_path,monkeypatch,level):
    from perfsage.vnext.summary_publication import summary_publication_pending,summary_run_pending
    context,result=ordinary(tmp_path,level)
    monkeypatch.setattr(run_publication,'persist_analysis',lambda context,validated,**k:validated.result)
    monkeypatch.setattr(trace,'analyze',lambda *a,**k:pytest.fail('preanalysis called Codrax'))
    output=run_publication.publish_trace(context,result,[])
    assert 'trace_frame_analysis' not in output['overview']
    for row in output['overview']['operation_comparison']['rows']:
        assert 'retained_statistics' in row['operation_statistics']
        assert '测试任务执行覆盖' in row['operation_statistics']['html']
    assert not summary_publication_pending(context.manifest,result,None)
    (tmp_path/'import.json').write_text(json.dumps(context.manifest),encoding='utf8')
    assert not summary_run_pending(tmp_path)


def test_cancellation_propagates_and_closes_saved_rows(tmp_path,monkeypatch):
    context,result=ordinary(tmp_path);closed=[]
    result['findings'].close=lambda:closed.append(True)
    monkeypatch.setattr(run_publication,'persist_analysis',lambda context,validated,**k:validated.result)
    def cancel(*a):raise native_unit.NativeUnitCancelled('cancel ordinary Trace')
    monkeypatch.setattr(summary_framewise.FramewisePlan,'run',cancel)
    with pytest.raises(native_unit.NativeUnitCancelled):run_publication.publish_trace(context,result,[])
    assert closed==[True]
