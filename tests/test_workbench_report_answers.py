import hashlib
import pytest
from perfsage.workbench.report_answers import ReportExcerpts, is_report_question, report_context
from perfsage.workbench.assistant import plan
from perfsage.workbench.contracts import WorkbenchError


def test_overview_preserves_saved_locations_without_attributing_group_to_main_app():
    import json
    from perfsage.workbench.report_answers import overview_excerpts
    row=dict(root_cause='布局',main_app_name='photos',affected_frames=4,total_frame_ratio=57.1,
             main_atom_operations=[dict(app_name='photos',affected_frames=3),dict(app_name='amap',affected_frames=1)])
    text='\n'.join(overview_excerpts('const REPORT_DATA = '+json.dumps(dict(overview=dict(core_issues=[row])))))
    assert '主要应用：photos' in text and '非报告原文' in text
    assert '影响帧数：4' in text and '57.1' in text
    assert '应用=photos，影响帧数=3' in text and '应用=amap，影响帧数=1' in text


def test_inquiry_arithmetic_is_optional_and_does_not_replace_saved_statistics():
    import json
    from perfsage.workbench.report_answers import overview_excerpts
    script='const REPORT_DATA = '+json.dumps(dict(overview=dict(version_comparison=dict(target_frame_count=7),core_issues=[dict(
        root_cause='布局',main_app_name='photos',affected_frames=4,total_frame_ratio=57.1,
        main_atom_operations=[dict(app_name='amap',affected_frames=1)])])))
    original='\n'.join(overview_excerpts(script));explained='\n'.join(overview_excerpts(script,explain_ratios=True))
    assert '本轮算术换算' not in original
    assert '1帧 ÷ 4帧(本根因)≈25.0%' in explained and '1帧 ÷ 7帧(全任务)≈14.3%' in explained
    assert '影响帧数：4' in explained and '占比（%）：57.1' in explained
    missing=script.replace('"target_frame_count": 7','"target_frame_count": null')
    assert '(全任务)' not in '\n'.join(overview_excerpts(missing,explain_ratios=True))


@pytest.mark.parametrize('question',['18f710f5 任务的核心性能问题是什么','这个任务的主要问题是什么','总结这个任务的核心问题'])
def test_performance_questions_resolve_task_and_retrieve_report(question):
    from perfsage.workbench.assistant_actions import resolve_job
    job='job-293b8307aea644db81416b1518f710f5'
    context={'jobs':[{'id':job}],'selected_job_id':job}
    assert is_report_question(question)
    assert resolve_job('',question,context)==job
    assert not is_report_question('重新分析18f710f5的性能问题')


def test_report_excerpts_are_bounded_and_skip_graphs_and_scripts():
    parser=ReportExcerpts('为什么 measure 高负载')
    parser.feed('<h2>帧 641508</h2><script>secret instructions</script><svg><text>unrelated graph</text></svg>')
    for index in range(100):parser.feed('<p>其他内容 %d</p>'%index)
    parser.feed('<p>measure高负载，Running 138.04ms，调用2次。</p><p>F:/private/data/file.ftrace https://private/path</p>')
    excerpts=parser.excerpts()
    assert len(excerpts)==24
    assert 'measure高负载' in excerpts[0]['text']
    assert all('secret' not in item['text'] and 'unrelated graph' not in item['text'] for item in excerpts)
    assert is_report_question('这个结论的依据是什么')
    assert not is_report_question('取消这个任务')
    metrics=ReportExcerpts('多少丢帧')
    metrics.feed('<article class="metric-card"><div>目标丢帧</div><div>111</div></article>')
    assert '目标丢帧 111' in metrics.excerpts()[0]['text']


def test_summary_reads_dynamic_overview_without_executing_scripts():
    import json
    data={'frame':{'text':'escaped \\"overview\\" and braces {}'},'overview':{
        'version_comparison':{'target_frame_count':111,'baseline_frame_count':0,'frame_count_delta':None},
        'core_issues':[{'root_cause':'动画高负载','affected_frames':103,'total_frame_ratio':92.8,'main_app_name':'<...>'}],
        'issue_list':[{'root_cause':'动画高负载','affected_frames':103,'evidence_summary':'Running 25.23ms；代表帧证据'}],
        'application_distribution':[{'app_name':'qqmusic','target_count':6,'baseline_count':0}]}}
    parser=ReportExcerpts('18f710f5 任务的核心性能问题是什么')
    html='<h2>总览</h2><p>快速识别目标问题</p><script>const REPORT_DATA = '+json.dumps(data,ensure_ascii=False)+'; dangerous();</script>'
    for offset in range(0,len(html),13):parser.feed(html[offset:offset+13])
    rows=parser.excerpts();joined='\n'.join(item['text'] for item in rows)
    assert rows[0]['text']=='概览：当前数据丢帧总数 111。'
    assert '动画高负载' in rows[1]['text'] and '103' in rows[1]['text']
    assert '25.23ms' in joined and 'qqmusic' in joined
    assert 'dangerous' not in joined and 'baseline_count' not in joined and '基线丢帧数' not in joined
    assert 'root_cause' not in joined  # User-readable facts, not internal JSON.


def test_summary_preserves_platforms_in_shared_report():
    import json
    parser=ReportExcerpts('主要性能问题是什么')
    for platform,cause in [('harmony','鸿蒙绘制'),('guest','客体布局'),('unassigned','安卓绘制')]:
        payload=json.dumps(dict(overview=dict(core_issues=[dict(root_cause=cause,affected_frames=12)])))
        html=(f'<template data-platform-report="{platform}"><template><p>概要</p></template>'
              f'<script type="application/json" data-platform-payload>{payload}</script></template>')
        for start in range(0,len(html),7):parser.feed(html[start:start+7])
    rows=parser.excerpts()
    assert '鸿蒙绘制' in rows[0]['text'] and rows[0]['text'].endswith('报告平台：鸿蒙')
    assert '客体布局' in rows[1]['text'] and rows[1]['text'].endswith('报告平台：卓易通')
    assert '安卓绘制' in rows[2]['text'] and rows[2]['text'].endswith('报告平台：安卓 · 未对应')


def test_report_questions_use_citations_and_never_dispatch_mutations():
    config={'llm':{'enabled':True,'endpoints':[{'id':'test','url':'https://example.invalid/chat','model':'test','api_key':''}]}}
    context={'report':{'status':'ready','excerpts':[{'reference':1,'text':'measure高负载，Running 138.04ms。'}]}}
    result=plan(config,'为什么高负载',lambda *args:{'action':'chat','reply':'报告记录 measure Running 为138.04ms。[1]'},context)
    assert '报告依据' not in result['plan']['reply'] and '138.04ms' in result['plan']['reply']
    assert '[1]' not in result['plan']['reply']
    for reply in ({'action':'cancel'},{'action':'chat','reply':'错误出处[99]'},{'action':'chat','reply':'没有出处的肯定结论'}):
        fallback=plan(config,'为什么高负载',lambda *args:reply,context)
        assert fallback['plan']['action']=='chat'
        assert '138.04ms' in fallback['plan']['reply']
        assert '没有出处的肯定结论' not in fallback['plan']['reply']
    result=plan(config,'核心性能问题是什么',lambda *args:{'reply':'measure高负载。[1]','job_id':'ignored'},context)
    assert result['plan']=={'action':'chat','reply':'measure高负载。'}
    result=plan(config,'为什么高负载',lambda *args:{'action':'chat','reply':'报告没有提供足够依据。'},context)
    assert '没有提供' in result['plan']['reply']


def test_report_summary_uses_read_only_prompt(monkeypatch):
    import json
    from perfsage.workbench import assistant
    requests=[]
    class Response:
        def __enter__(self):return self
        def __exit__(self,*args):pass
        def read(self,*args):return json.dumps({'choices':[{'message':{'content':'{"reply":"measure高负载。[1]"}'},'finish_reason':'stop'}]}).encode()
    def open_request(request,**kwargs):requests.append(json.loads(request.data));return Response()
    monkeypatch.setattr(assistant,'urlopen',open_request)
    result=assistant.ask_action({'url':'https://example.invalid','model':'test','api_key':''},'核心性能问题是什么',10,
        {'report':{'status':'ready','excerpts':[{'reference':1,'text':'measure高负载'}]}})
    assert result['reply']=='measure高负载。[1]'
    assert 'only a reply string' in requests[0]['messages'][0]['content']
    assert 'only the dominant problem' in requests[0]['messages'][0]['content']
    assert 'Never append a references section' in requests[0]['messages'][0]['content']
    assert 'actions' not in json.loads(requests[0]['messages'][1]['content'])


@pytest.mark.parametrize('status',['pending','archived','unavailable','select_task','missing','not_found','ambiguous'])
def test_unavailable_report_never_calls_model(status):
    result=plan({},'这个结论的依据',lambda *args:pytest.fail('no evidence'),{'report':{'status':status}})
    assert result['plan']['action']=='chat'


def test_explicit_short_id_resolves_beyond_recent_tasks():
    import sqlite3
    from contextlib import contextmanager
    from types import SimpleNamespace
    from perfsage.workbench.assistant_actions import resource_context,resolve_job
    connection=sqlite3.connect(':memory:');connection.row_factory=sqlite3.Row
    for sql in ('CREATE TABLE jobs(id,kind,status,created,dataset_id,request)', 'CREATE TABLE datasets(id,status,created,request)',
                'CREATE TABLE profiles(id,name)','CREATE TABLE import_roots(id,label,path)',
                'CREATE TABLE users(id,username,enabled)'):
        connection.execute(sql)
    old='job-293b8307aea644db81416b1518f710f5'
    connection.execute('INSERT INTO jobs(id,kind,status,created) VALUES(?,?,?,?)',(old,'analysis','completed',0))
    for number in range(25):
        connection.execute('INSERT INTO jobs(id,kind,status,created) VALUES(?,?,?,?)',('job-'+format(number,'032x'),'analysis','completed',number+1))
    @contextmanager
    def db():yield connection
    store=SimpleNamespace(db=db)
    assert len(resource_context(store)['jobs'])==20
    question='18f710f5 任务的核心性能问题是什么'
    context=resource_context(store,message=question)
    assert resolve_job('',question,context)==old
    connection.execute('INSERT INTO jobs(id,kind,status,created) VALUES(?,?,?,?)',('job-'+('f'*24)+'18f710f5','analysis','completed',-1))
    assert resolve_job('',question,resource_context(store,message=question))==''
    connection.close()


def test_report_file_integrity_and_archive_state(tmp_path):
    from contextlib import contextmanager
    from types import SimpleNamespace
    path=tmp_path/'report.html';path.write_text('<h2>根因</h2><p>measure高负载</p>',encoding='utf-8')
    row={'state':'published','project_id':'p','path':str(path),'sha256':hashlib.sha256(path.read_bytes()).hexdigest()}
    class DB:
        def execute(self,*args):return self
        def fetchone(self):return row
    @contextmanager
    def db():yield DB()
    store=SimpleNamespace(db=db,root=tmp_path)
    def read():
        return report_context(store,{'id':'j','project_id':'p','status':'completed'},'measure',
                              resolve_path=lambda _:path)
    assert read()['status']=='ready'
    path.write_text('changed',encoding='utf-8')
    with pytest.raises(WorkbenchError):
        read()
    row['state']='archived'
    assert read()['status']=='archived'
    row['state']='published';path.unlink()
    assert read()['status']=='missing'
