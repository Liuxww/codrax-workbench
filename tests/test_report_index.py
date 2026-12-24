"""Offline large-report index and saved frame/thread queries, without Trace data."""
import hashlib
import json
import os
import threading
import time

import pytest

from perfsage.workbench.contracts import WorkbenchError
from perfsage.workbench.report_index import NAME, backfill, build, file_identity
from perfsage.workbench.report_query_session import ReportQuerySession
from perfsage.vnext.result_store import write_result, ResultReader
from test_report_followups import reports, publish
from test_workbench_app import service
from test_agent_chat import fake_model, inline_graph_for_unit_tests, MODEL


def test_main_problem_reads_saved_overview_after_large_frame_payload(reports,monkeypatch):
    app,_,_,project,_,_,_=reports
    layout=dict(root_cause='布局高负载',affected_frames=71,evidence_summary='UI Running 23.34 ms')
    frame=dict(items=[dict(detail='x'*11000) for _ in range(394)])
    payload=json.dumps(dict(frame=frame,overview=dict(core_issues=[layout])),ensure_ascii=False,sort_keys=True)
    assert payload.index('"overview"')>4*1024*1024
    body='<article class="metric-card">可展示 UI 目标帧 394</article><script>const REPORT_DATA = '+payload+';</script>'
    job,path=publish(app.state.store,project,'d',body)
    backfill(app.state.store,job)
    question='这个任务的主要性能问题是什么'
    query=ReportQuerySession(app.state.store,lambda *args:None,job)
    try:
        main=query.read(job,question)['excerpts'][0]
        assert '布局高负载' in main['text'] and '71' in main['text'] and '23.34 ms' in main['text']
        assert query.bytes_read==0
    finally:query.close()

    import perfsage.workbench.report_index as index
    sealed=index.query_published
    def legacy(*args,**kwargs):
        result=sealed(*args,**kwargs)
        result['overview_index_legacy']=True
        result['excerpts']=[row for row in result['excerpts'] if ':-' not in row['excerpt_id']]
        return result
    monkeypatch.setattr(index,'query_published',legacy)
    query=ReportQuerySession(app.state.store,lambda *args:None,job)
    try:
        recovered=query.read(job,question)['excerpts'][0]
        assert recovered['text']==main['text']
        assert query.read(job,question,recovered['excerpt_id'])['excerpts']==[recovered]
        assert query.bytes_read==path.stat().st_size
        assert path.read_text(encoding='utf-8')==body
    finally:query.close()


def test_legacy_main_application_projection_reads_only_bounded_saved_overview(reports,monkeypatch):
    import perfsage.workbench.report_index as index
    app,_,_,project,_,_,_=reports
    row=dict(root_cause='布局',main_app_name='photos',affected_frames=4,total_frame_ratio=57.1,
        main_atom_operations=[dict(app_name='photos',affected_frames=3),dict(app_name='amap',affected_frames=1)])
    body='<script>const REPORT_DATA = '+json.dumps(dict(overview=dict(core_issues=[row])))+';</script>'
    job,path=publish(app.state.store,project,'d',body)
    original=path.read_bytes()
    def sealed(*args,frame_cache=None):
        return dict(status='ready',excerpts=[dict(reference=1,excerpt_id='a'*64+':-2',
            text='概览核心问题：根因：布局；应用：photos；影响帧数：4；占比（%）：57.1')])
    monkeypatch.setattr(index,'query_published',sealed)
    query=ReportQuerySession(app.state.store,lambda *args:None)
    try:
        first=query.read(job,'这4帧都是photos吗，分别涉及哪些应用？')
        text=first['excerpts'][0]['text'];assert '主要应用：photos' in text and '非报告原文' in text
        assert '应用=photos，影响帧数=3' in text and '应用=amap，影响帧数=1' in text
        read=query.bytes_read;assert 0<read<=query.MAX_INDEX_BYTES
        assert query.read(job,'继续解释各应用归属')['excerpts']==first['excerpts']
        assert query.bytes_read==read and path.read_bytes()==original
    finally:query.close()


def test_saved_overview_prefix_budget_exhaustion_does_not_claim_full_attribution(reports,monkeypatch):
    import perfsage.workbench.report_index as index
    app,_,_,project,_,_,_=reports
    job,path=publish(app.state.store,project,'d','x'*70000)
    monkeypatch.setattr(index,'query_published',lambda *args,frame_cache=None:dict(status='ready',excerpts=[dict(
        reference=1,excerpt_id='a'*64+':-2',text='概览核心问题：根因：布局；应用：photos；影响帧数：4')]))
    query=ReportQuerySession(app.state.store,lambda *args:None);query.MAX_INDEX_BYTES=4096
    try:
        result=query.read(job,'这些都是photos应用吗')
        assert query.bytes_read==4096
        assert '完整应用归属尚未取得' in result['excerpts'][0]['text']
    finally:query.close()


def saved_findings(store, project, job):
    path=store.project_dir(project['id'])/'analysis.json'
    rows=[dict(observation_id='frame-'+str(i),source_id='source-a',thread_id=7,side='target' if i%2==0 else 'baseline',
        metric_kind='jank',start_ns=i*10,end_ns=i*10+10,scope={'application':'synthetic'},
        hypotheses=[dict(status='supported',source='codrax',cause='保存的布局结论')],
        result={'status':'ok','thread_name':'UI','states_ns':{'running':6,'runnable':4},'unknown_ns':0,
                'functions':[{'name':'must not hydrate','states':[[0,1,'running']]}]}) for i in range(60)]
    rows[2]['hypotheses']=[dict(source='window_execution',mechanism='function_load',status='supported',
        function='layout',root_cause_display=dict(schema='native-root-cause-display/1',mechanism='function_load',
                                                  title='保存的布局结论'))]
    rows.append(dict(observation_id='unknown-thread',side='target',start_ns=600,end_ns=610,result={}))
    write_result(path,{'findings':rows})
    with store.db(write=True) as db:
        db.execute('INSERT INTO artifacts(id,job_id,project_id,name,path,media_type,access,sha256) VALUES(?,?,?,?,?,?,?,?)',
            ('analysis-'+job,job,project['id'],'analysis.json',str(path),'application/json','internal',hashlib.sha256(path.read_bytes()).hexdigest()))
    return path


def test_compact_analysis_index_keeps_summaries_without_raw_graph(reports,monkeypatch):
    from perfsage.workbench import agent_queries,report_findings,report_operation_answers
    app,_,_,project,job,_,_=reports
    store=app.state.store
    for module in (agent_queries,report_findings,report_operation_answers):
        monkeypatch.setattr(module,'MAX_REPORT_BYTES',32768)
    path=saved_findings(store,project,job)
    row=dict(app_name='音乐',test_scene_name='列表',atom_scene_operation='滑动',target_count=4,baseline_count=2,
             frame_count_delta=2,operation_evidence=dict(raw='x'*100000,summary_html='<p>布局阶段等待</p>'))
    overview=dict(operation_comparison=dict(rows=[row],status='available',count_comparison_available=True),
                  agent_version_summary=dict(html='<p>版本结论</p>'),
                  core_issues=[dict(root_cause='布局',affected_frames=2,evidence_summary=dict(debug='隐藏对象'))])
    saved=dict(report_layout=dict(has_baseline=True),platform_reports={k:dict(overview=overview)
               for k in ('aosp','guest','harmony')},findings=[])
    write_result(path,saved)
    with store.db(write=True) as db:
        db.execute("UPDATE artifacts SET sha256=? WHERE job_id=? AND name='analysis.json'",
                   (hashlib.sha256(path.read_bytes()).hexdigest(),job))
    backfill(store,job)
    monkeypatch.setattr(ResultReader,'read',lambda *a,**kw:pytest.fail('read full overview'))
    query=ReportQuerySession(store,lambda *args:None)
    try:
        page=query.read(job,'性能问题',analysis=dict(section='overview'))
        text=' '.join(x['text'] for x in page['excerpts'])
        assert all(label+' 版本总结｜版本结论' in text for label in ('鸿蒙','卓易通','安卓'))
        assert '隐藏对象' not in text
        specific=query.read(job,'操作',analysis=dict(section='operation',operation_index=2))
        excerpt=specific['excerpts'][0]
        assert '卓易通' in excerpt['text'] and '布局阶段等待' in excerpt['text']
        assert query.read(job,'核对',excerpt['excerpt_id'])['excerpts']==[excerpt]
        assert '（+2 帧）' in query.read(job,'排序',ranking=True)['excerpts'][0]['text']
    finally:query.close()


def test_unverified_report_rank_repair_and_budget_fallback():
    from perfsage.workbench.report_references import ReportReferences
    refs=ReportReferences()
    refs.register(dict(status='ready',job_id='job-a',excerpts=[
        dict(text='目标 16 帧。代表帧 VSync 907',excerpt_id='a'),
        dict(text='在三组可比操作中，启动增量最大。',excerpt_id='b')]),'问题',findings=True)
    unsupported='测量是唯一一致变慢的主因[1]。VSync 907 是最重的代表帧[1]。目标 16 帧[1]。'
    with pytest.raises(WorkbenchError) as error:
        refs.finish(unsupported,repair_scope=True)
    assert error.value.code=='unsupported_report_rank'
    for claim in ['覆盖面最广的一类','影响最集中','仅次于 GC','无法判断最慢帧，但这是唯一原因','目标版本独有']:
        with pytest.raises(WorkbenchError):refs.finish(claim+'[1]。',repair_scope=True)
    final=refs.finish(unsupported)
    assert 'VSync 907' in final['reply']
    measured=refs.finish('建议优先核查影响最大的 GC，VSync 500，188.85 ms[1]。')
    assert '建议优先核查' in measured['reply'] and 'VSync 500，188.85 ms[1]' in measured['reply']
    assert '最大' not in measured['reply']
    assert '唯一' not in final['reply'] and '最重' not in final['reply'] and '目标 16 帧[1]' in final['reply']
    for line in ['在三组可比操作中，启动增量最大[2]。','无法判断最重帧[1]。','建议优先处理测量高负载[1]。',
                 '由于仍有证据不足和未定位点，这里不把它描述为唯一原因[1]。','不代表这是最慢帧[1]。']:
        assert refs.finish(line,repair_scope=True)['reply']==line
    with pytest.raises(WorkbenchError) as error:refs.finish('唯一原因[999]。')
    assert error.value.code=='invalid_report_citation'


def test_call_count_does_not_multiply_measured_impact():
    from perfsage.workbench.report_references import ReportReferences
    refs=ReportReferences()
    refs.register(dict(status='ready',job_id='job-a',excerpts=[
        dict(text='图片解码 23.46 ms，19 次。已记录影响 23.46 ms',excerpt_id='a'),
        dict(text='单次耗时 5 ms，2 次。已记录影响 10 ms',excerpt_id='b')]),'耗时',findings=True)
    text='图片解码一次 23.46 ms、共 19 次[1]。'
    with pytest.raises(WorkbenchError) as error:refs.finish(text,repair_scope=True)
    assert error.value.code=='unsupported_per_call'
    assert refs.finish(text)['reply']=='图片解码已记录影响 23.46 ms、共 19 次[1]。'
    assert refs.finish('单次耗时 5 ms[2]。',repair_scope=True)['reply']=='单次耗时 5 ms[2]。'
    negative='不是每次 23.46 ms[1]。'
    assert refs.finish(negative,repair_scope=True)['reply']==negative
    rounded='图片解码[1]，一次花了 23 毫秒。'
    assert refs.finish(rounded)['reply']=='图片解码[1]，已记录影响 23.46 ms。'
    with pytest.raises(WorkbenchError):
        refs.finish('其中一次光是解码一张图片就花了 23.46 毫秒[1]。',repair_scope=True)
    assert '一次解码' not in refs.finish('一次解码图片花了23.46毫秒[1]。')['reply']
    assert refs.finish('解码[1]。一次花了 23 毫秒。')['reply']=='解码[1]。已记录影响 23.46 ms。'
    assert refs.finish('解码[1]。\n别的事件一次花了 23 毫秒。')['reply'].endswith('一次花了 23 毫秒。')
    assert refs.finish('不表示版本独有[1]。')['reply']=='不表示版本独有[1]。'
    assert '整体没有退化' not in refs.finish('整体没有退化[1]。')['reply']
    assert refs.finish('不能说整体没退化[1]。')['reply']=='不能说整体没退化[1]。'


def test_unknown_operation_does_not_become_startup_in_customer_copy():
    from perfsage.workbench.report_references import ReportReferences
    refs=ReportReferences()
    refs.register(dict(status='ready',job_id='job-a',excerpts=[
        dict(text='操作 1｜app 未提供操作 原始帧数目标 3，基线 0',excerpt_id='a'),
        dict(text='操作 2｜app 启动偏慢',excerpt_id='b')]),'转述',findings=True)
    with pytest.raises(WorkbenchError):
        refs.finish('有些应用启动偏慢，实际影响仍未确认[1]。',repair_scope=True)
    assert '启动' not in refs.finish('有些应用启动偏慢[1]。')['reply']
    unknown='无法确认是否启动偏慢[1]。'
    assert refs.finish(unknown,repair_scope=True)['reply']==unknown
    valid='另一个操作启动偏慢[2]，前一项未记录操作[1]。'
    assert refs.finish(valid,repair_scope=True)['reply']==valid


def test_comparable_samples_and_raw_operation_counts_keep_their_scope():
    from perfsage.workbench.report_references import ReportReferences
    refs=ReportReferences()
    refs.register(dict(status='ready',job_id='job-a',excerpts=[
        dict(text='版本总结｜已确认可比范围内，两侧各 15 帧，丢帧净差为 0。',excerpt_id='a'),
        dict(text='版本总结｜9 个目标样本在布局到绘制累计多 70.694 ms。',excerpt_id='b'),
        dict(text='版本总结｜各操作 冷启动 17 / 10 帧（原始差值 +7）',excerpt_id='c'),
        dict(text='核心问题｜测量高负载，目标 16 帧。',excerpt_id='d')]),'开会简述',findings=True)
    for claim in ('丢帧总数和上一版持平[1]。','可比净差为零[1]，不是更卡了。',
                  '15 对可比样本中有 16 帧测量高负载[4]。可比净差为 0[1]。',
                  '冷启动累计多花了约 70 毫秒，记录帧数从 10 增至 17 帧[2][3]。'):
        with pytest.raises(WorkbenchError) as error:refs.finish(claim,repair_scope=True)
        assert error.value.code=='unsupported_performance_scope'
        final=refs.finish(claim)
        assert final['sources'] and claim not in final['reply']
    for valid in ('可比范围内丢帧数持平[1]，不能说整体没变慢。',
                  '可比范围内净差为零[1]。全报告记录了 16 帧测量高负载[4]。',
                  '九个样本累计多约 70 毫秒[2]。冷启动原始记录为 17 对 10 帧[3]。',
                  '可比样本丢帧总数持平[1]，无法据此判断是否更卡。'):
        assert refs.finish(valid,repair_scope=True)['reply']==valid


def test_count_only_reference_cannot_support_duration():
    from perfsage.workbench.report_references import ReportReferences
    refs=ReportReferences()
    refs.register(dict(status='ready',job_id='job-a',excerpts=[
        dict(text='原始丢帧数（非可比净差）目标 11，基线 5',excerpt_id='a'),
        dict(text='绑定已记录影响 42.37 ms',excerpt_id='b')]),'原因',findings=True)
    with pytest.raises(WorkbenchError) as error:refs.finish('绑定约42毫秒[1]。',repair_scope=True)
    assert error.value.code=='invalid_report_citation'
    assert '42' not in refs.finish('绑定约42毫秒[1]。')['reply']
    valid='目标11帧[1]，绑定已记录影响42.37 ms[2]。'
    assert refs.finish(valid,repair_scope=True)['reply']==valid


def test_measured_impact_is_not_a_version_delta():
    from perfsage.workbench.report_references import ReportReferences
    refs=ReportReferences()
    refs.register(dict(status='ready',job_id='job-a',excerpts=[
        dict(text='图片解码，基线 21.18 ms。已记录影响 23.46 ms',excerpt_id='a'),
        dict(text='布局累计多花了约 23 毫秒',excerpt_id='b')]),'版本差异',findings=True)
    for claim in ('解码累计多花了约 23 毫秒[1]。','解码多花约23毫秒[1]。','并不是整体启动变慢[1]。'):
        with pytest.raises(WorkbenchError) as error:refs.finish(claim,repair_scope=True)
        assert error.value.code=='unsupported_performance_scope'
    assert refs.finish('解码多花约23毫秒[1]。')['reply']=='解码已记录影响 23.46 ms[1]。'
    for line in ('解码多花了 2.28 ms[1]。','布局累计多花了约 23 毫秒[2]。','不能证明整体启动变慢[1]。'):
        assert refs.finish(line,repair_scope=True)['reply']==line


def test_inconsistent_priority_is_repaired_without_promoting_an_issue():
    from perfsage.workbench.report_references import ReportReferences
    refs=ReportReferences()
    refs.register(dict(status='ready',job_id='job-a',excerpts=[
        dict(text='测量 16 帧，遍历 11 帧',excerpt_id='a')]),'排查建议',findings=True)
    for answer in ['第二优先关注测量，其次关注遍历，再次关注 IO。测量 16 帧[1]。',
                   '第一优先处理测量，第三优先处理遍历。测量 16 帧[1]。',
                   '第1优先级：测量，第1优先级：遍历。测量 16 帧[1]。']:
        with pytest.raises(WorkbenchError) as error:
            refs.finish(answer,repair_scope=True)
        assert error.value.code=='unsupported_report_rank'
        result=refs.finish(answer)
        assert '不分先后' in result['reply'] and '测量 16 帧[1]' in result['reply']
        assert '其次关注' not in result['reply'] and '优先关注' not in result['reply']
        assert len(result['sources'])==1
    valid='第一优先关注测量，第二优先关注遍历。测量 16 帧[1]。'
    assert refs.finish(valid,repair_scope=True)['reply']==valid


def test_projected_report_reads_current_operation_summary_and_goal_gap(tmp_path):
    from perfsage.workbench.report_findings import compact_overview,project
    path=tmp_path/'analysis.json'
    revision=dict(overview=dict(text='提早复用后丢帧减少，因果未知。'),items=[dict(text='后段运行时间增加。')])
    row=dict(app_name='app',atom_scene_operation='首页滑动',test_scene_name='case',target_count=1,baseline_count=2,
             operation_evidence=dict(operation_summary=revision,summary_html='<p>旧统计</p>'))
    saved=dict(overview=dict(analysis_focus=dict(gap='未找到对应操作。'),operation_comparison=dict(rows=[row])))
    write_result(path,dict(saved,findings=[]))
    reader=ResultReader(path)
    compact=compact_overview(reader,lambda:None)
    records=project(reader,compact)
    assert records==project(reader,saved)
    assert any('未找到对应操作' in line for *_,line in records)
    assert [line for kind,_,_,line in records if kind=='operation']==[
        '操作 1｜app 首页滑动 小结｜提早复用后丢帧减少，因果未知。','操作 1｜app 首页滑动 小结｜后段运行时间增加。']


def test_operation_resources_retain_operation_scope_in_compact_projection(tmp_path):
    from perfsage.workbench.report_findings import compact_overview,project
    path=tmp_path/'analysis.json'
    resource=dict(text='仅核实客体主线程。',details=['执行 2 · 等待 CPU 2 ms。','宿主资源未知。'])
    row=dict(app_name='app',test_scene_name='转场',atom_scene_operation='打开',target_count=1,
             operation_evidence=dict(resource_review=resource,summary_html='<p>测量负载</p>'))
    saved=dict(overview=dict(operation_comparison=dict(rows=[row])))
    write_result(path,dict(saved,findings=[]))
    reader=ResultReader(path)
    records=project(reader,compact_overview(reader,lambda:None))
    assert records==project(reader,saved)
    assert [line for *_,line in records if '系统资源与运行背景' in line]==[
        '操作 1｜app 打开 · 转场 系统资源与运行背景｜'+s for s in (resource['text'],*resource['details'])]


def test_same_vsync_different_sources_are_distinct(tmp_path):
    from perfsage.workbench.report_findings import project
    path=tmp_path/'analysis.json'
    issues=[dict(root_cause=name,affected_frames=1,representative_frame_keys=[key])
            for name,key in [('构建','a'),('重绘','b')]]
    rows=[dict(side='target',observation_id=key,source_id='source-'+key,
               frame_card=dict(target=dict(vsync_id=2653,frame_duration_ms=47.976))) for key in 'ab']
    write_result(path,dict(findings=rows))
    first,second=project(ResultReader(path),dict(overview=dict(core_issues=issues)))
    assert '来源1 VSync 2653' in first[3] and '来源2 VSync 2653' in second[3]


def test_large_report_tail_uses_published_index_without_foreground_source_reads(reports,monkeypatch):
    import psutil
    app,_,_,_,job,_,path=reports
    # 96MiB script before searchable text: neither the old 64MiB scan nor its
    # 4MiB text budget could retrieve this last paragraph.
    with path.open('wb') as stream:
        stream.write(b'<html><head><meta charset="utf-8"></head><body><script>')
        for _ in range(96):stream.write(b'x'*(1024*1024))
        stream.write(b'</script>')
        for _ in range(10000):stream.write(b'<p>'+b'bulk '*240+b'</p>')
        stream.write('<h2 id="tail">尾部证据</h2><p>LateFrameMarker 耗时23ms</p></body></html>'.encode())
    with app.state.store.db(write=True) as db:
        from perfsage.workbench.artifacts import _digest
        db.execute('UPDATE artifacts SET sha256=? WHERE job_id=?',(_digest(path),job))
    baseline=psutil.Process().memory_info().rss;peak=[baseline];stop=threading.Event()
    def sample():
        while not stop.wait(.01):peak[0]=max(peak[0],psutil.Process().memory_info().rss)
    monitor=threading.Thread(target=sample);monitor.start()
    try:backfill(app.state.store,job)
    finally:stop.set();monitor.join()
    assert peak[0]-baseline<48*1024*1024, 'streaming index retained a huge script/DOM'
    import perfsage.workbench.report_query_session as queries
    monkeypatch.setattr(queries,'report_context',lambda *a,**k:pytest.fail('foreground scanned source HTML'))
    original=type(path).open
    def bounded_open(self,*args,**kwargs):
        if self==path:pytest.fail('foreground opened huge report')
        return original(self,*args,**kwargs)
    monkeypatch.setattr(type(path),'open',bounded_open)
    query=ReportQuerySession(app.state.store,lambda *args:None)
    try:
        result=query.read(job,'LateFrameMarker')
        assert '23ms' in result['excerpts'][0]['text'] and result['excerpts'][0]['anchor']=='tail'
        assert query.bytes_read==0
        assert query.read(job,'再解释',result['excerpts'][0]['excerpt_id'])['excerpts']==result['excerpts']
    finally:query.close()


def test_saved_frame_thread_windows_pagination_and_missing_facts(reports,monkeypatch):
    app,_,_,project,job,_,_=reports
    source=saved_findings(app.state.store,project,job)
    original=ResultReader._hydrate
    def narrow(self,value,paths):
        assert not any('functions' in path for path in paths)
        return original(self,value,paths)
    monkeypatch.setattr(ResultReader,'_hydrate',narrow)
    backfill(app.state.store,job)
    monkeypatch.setattr(ResultReader,'iter_findings',lambda *args,**kwargs:pytest.fail('foreground traversed findings'))
    query=ReportQuerySession(app.state.store,lambda *args:None)
    try:
        first=query.read(job,'线程7的帧',filters={'thread_id':7,'side':'target'})
        assert len(first['excerpts'])==24 and first['truncated'] and first['next_after']==46
        rest=query.read(job,'继续',filters={'thread_id':7,'side':'target','after':first['next_after']})
        assert len(rest['excerpts'])==6 and not rest['truncated']
        exact=query.read(job,'这个帧',filters={'observation_id':'frame-2'})
        assert len(exact['excerpts'])==1 and '保存的布局结论' in exact['excerpts'][0]['text']
        assert '"running":6' in exact['excerpts'][0]['text'] and '"thread_name":"UI"' in exact['excerpts'][0]['text']
        model_only=query.read(job,'模型候选',filters={'observation_id':'frame-4'})
        assert json.loads(model_only['excerpts'][0]['text'])['primary_cause']=='原因待确认'
        assert query.read(job,'其他来源',filters={'source_id':'source-b','thread_id':7})['excerpts']==[]
        assert query.read(job,'原引用',exact['excerpts'][0]['excerpt_id'])['excerpts']==exact['excerpts']
        window=query.read(job,'时间窗',filters={'thread_id':7,'side':'target','start_ns':20,'end_ns':40})
        assert window['excerpts']==exact['excerpts']
        assert query.read(job,'边界不相交',filters={'side':'target','start_ns':30,'end_ns':40})['excerpts']==[]
        assert query.read(job,'未知线程',filters={'thread_id':999})['excerpts']==[]
        unknown=query.read(job,'缺线程',filters={'observation_id':'unknown-thread'})
        assert '"thread_id":null' in unknown['excerpts'][0]['text']
        with pytest.raises(WorkbenchError):query.read(job,'倒置',filters={'start_ns':40,'end_ns':20})
        with pytest.raises(WorkbenchError):query.read(job,'类型',filters={'thread_id':True})
        with pytest.raises(WorkbenchError):query.read(job,'未知字段',filters={'sql':'drop table entries'})
        source.write_text('changed',encoding='utf8')
        with pytest.raises(WorkbenchError,match='artifact_changed'):query.read(job,'变化',filters={'thread_id':7})
    finally:query.close()


@pytest.mark.parametrize('section',['report','harmony','guest'])
def test_historical_card_recovers_unchanged_files_without_reindex(reports,monkeypatch,section):
    from contextlib import closing
    from perfsage.workbench import artifacts, report_index
    from perfsage.workbench.report_frame_table import card_reference
    from perfsage.workbench.storage import Store
    from test_report_frame_table import card,html
    app,_,_,project,*_=reports
    store=app.state.store
    job,path=publish(store,project,'d',html([dict(card(10,3),frame_key='frame-2')],section))
    source=saved_findings(store,project,job)
    index=backfill(store,job)
    key=card_reference(artifacts._digest(path),section,'target',0)
    with closing(ReportQuerySession(store,lambda *_:None)) as session:
        initial=session.read(job,'这帧',key)
        filters=dict(after=-1,**initial['frame_filters'])
        expected=session.read(job,'证据',filters=filters)
        assert expected['excerpts']
    before=index.read_bytes()
    # A move can preserve both the timestamp and the content of the SQLite file.
    with store.db(write=True) as db:
        if section=='guest':
            db.execute('DELETE FROM report_indexes')
        else:
            saved=json.loads(db.execute('SELECT identities FROM report_indexes').fetchone()[0])
            saved[NAME][1]+=1
            db.execute('UPDATE report_indexes SET identities=?',(json.dumps(saved),))
    for item in (path,source):
        stat=item.stat()
        os.utime(item,ns=(stat.st_atime_ns,stat.st_mtime_ns+2_000_000_000))
    monkeypatch.setattr(report_index,'build',lambda *a,**kw:pytest.fail('rebuilt index'))
    for _ in range(2):
        with closing(ReportQuerySession(store,lambda *_:None)) as session:
            assert session.read(job,'这帧',key)==initial
            assert session.read(job,'证据',filters=filters)==expected
        with store.db() as db:
            assert json.loads(db.execute('SELECT identities FROM report_indexes').fetchone()[0])==report_index.seal(
                {'report.html':path,'analysis.json':source,NAME:index})
        store=Store(store.root)
        monkeypatch.setattr(artifacts,'_digest',lambda *a,**kw:pytest.fail('hashed again'))
    assert index.read_bytes()==before


def test_cancelled_reverification_does_not_update_index_receipt(reports):
    from perfsage.workbench.report_index import query_published
    app,_,_,_,job,_,_=reports
    store=app.state.store
    index=backfill(store,job)
    with store.db() as db:
        report=db.execute("SELECT * FROM artifacts WHERE name='report.html' AND job_id=?",(job,)).fetchone()
        before=db.execute('SELECT identities FROM report_indexes').fetchone()[0]
    stat=index.stat()
    os.utime(index,ns=(stat.st_atime_ns,stat.st_mtime_ns+2_000_000_000))
    with pytest.raises(WorkbenchError,match='cancelled'):
        query_published(store,dict(id=job,project_id=report['project_id']),report,'布局',cancelled=lambda:True)
    with store.db() as db:
        assert db.execute('SELECT identities FROM report_indexes').fetchone()[0]==before


def test_index_rejects_same_size_tampering_without_updating_receipt(reports):
    app,_,_,_,job,_,_=reports
    store=app.state.store
    index=backfill(store,job)
    with store.db() as db:
        before=db.execute('SELECT identities FROM report_indexes').fetchone()[0]
    stat=index.stat()
    with index.open('r+b') as stream:stream.write(b'X')
    os.utime(index,ns=(stat.st_atime_ns,stat.st_mtime_ns+2_000_000_000))
    query=ReportQuerySession(store,lambda *_:None)
    try:
        with pytest.raises(WorkbenchError,match='artifact_changed'):query.read(job,'布局')
    finally:query.close()
    with store.db() as db:
        assert db.execute('SELECT identities FROM report_indexes').fetchone()[0]==before


def test_index_identity_authorization_cancel_and_explicit_legacy_upgrade(reports):
    app,_,_,_,job,_,path=reports
    allowed=[True]
    def authorize(*args):
        if not allowed[0]:raise WorkbenchError('forbidden',403)
    query=ReportQuerySession(app.state.store,authorize)
    try:
        assert query.read(job,'帧',filters={'thread_id':7})['status']=='index_required'
        legacy=query.read(job,'布局')['excerpts'][0]
        index=backfill(app.state.store,job)
        assert query.read(job,'原引用',legacy['excerpt_id'])['excerpts'][0]==legacy
        result=query.read(job,'布局')
        assert result['excerpts']
        allowed[0]=False
        with pytest.raises(WorkbenchError,match='forbidden'):query.read(job,'布局')
        allowed[0]=True
        with index.open('ab') as stream:stream.write(b'changed')
        with pytest.raises(WorkbenchError,match='artifact_changed'):query.read(job,'布局')
    finally:query.close()
    with pytest.raises(WorkbenchError,match='cancelled'):query.read(job,'布局')
    calls=[0]
    def cancel():
        calls[0]+=1
        if calls[0]>1:raise WorkbenchError('cancelled',409)
    before=file_identity(index)
    with pytest.raises(WorkbenchError,match='cancelled'):
        build({'report.html':path},{'report.html':hashlib.sha256(path.read_bytes()).hexdigest()},check=cancel)
    assert file_identity(index)==before and not list(path.parent.glob('report-query-*.tmp*'))
    with app.state.store.db(write=True) as db:
        db.execute('DELETE FROM artifacts WHERE job_id=? AND name=?',(job,NAME))
        assert db.execute('SELECT count(*) FROM report_indexes').fetchone()[0]==0


def test_completed_run_retention_cannot_enter_during_backfill(reports,monkeypatch):
    from perfsage.vnext.task_publication import PublicationGate
    from perfsage.workbench.worker import execution_workspace
    import perfsage.workbench.report_index as index
    app,_,_,_,job,_,_=reports;store=app.state.store
    with store.db(write=True) as db:
        db.execute('UPDATE jobs SET engine_run_id=? WHERE id=?',('run-index-retention',job))
        row=db.execute('SELECT * FROM jobs WHERE id=?',(job,)).fetchone()
    original=index.build;checked=[]
    def build(*args,**kwargs):
        with pytest.raises(TimeoutError):
            with PublicationGate(execution_workspace(store,row),row['engine_run_id']).hold(timeout_seconds=.01):
                pytest.fail('retention entered while an unregistered index was being built')
        checked.append(True)
        return original(*args,**kwargs)
    monkeypatch.setattr(index,'build',build)
    path=index.backfill(store,job)
    assert checked and path.is_file()


def test_http_multiple_turn_frame_then_thread_then_exact_reference(reports,fake_model):
    from fastapi.testclient import TestClient
    from perfsage.workbench.app import create_app
    app,_,_,project,job,_,_=reports
    saved_findings(app.state.store,project,job);backfill(app.state.store,job)
    app=create_app(app.state.store.root,hosts=('testserver',),origins=('http://testserver',),assistant_model=MODEL,agent_chat={'enabled':True})
    install,AI=fake_model
    with TestClient(app) as client:
        login=client.post('/api/workbench/v1/login',json={'username':'analyst','password':'synthetic-password-1234'},headers={'Origin':'http://testserver'}).json()
        headers={'Origin':'http://testserver','X-CSRF-Token':login['csrf']};context=None;locator=''
        for message,filters in [('frame-2有什么结论',{'observation_id':'frame-2'}),('线程7在20到40ns呢',{'thread_id':7,'side':'target','start_ns':20,'end_ns':40}),('再解释[1]',None)]:
            arguments=dict(job_id=job,question=message)
            if filters is not None:arguments['filters']=filters
            else:arguments['excerpt_id']=locator
            install([AI(content='',tool_calls=[dict(name='read_report',args=arguments,id='query')]),AI(content='已保存帧的布局结论[1]')])
            body=dict(message=message,mode='inquiry',selected_job_id=job)
            if context:body['inquiry_context']=context
            response=client.post('/api/workbench/v1/agent/chat?stream=false',json=body,headers=headers)
            assert response.status_code==200,response.text
            result=response.json();context=result['inquiry_context'];locator=result['sources'][0]['excerpt_id']
            assert 'frame-2' in result['sources'][0]['text']


@pytest.mark.parametrize('end',['</script>','</SCriPt >','</script\n>','</script data-x="value">'])
def test_streamed_raw_text_end_tag_at_every_chunk_boundary(end):
    from perfsage.workbench.report_answers import ReportExcerpts
    for split in range(len(end)+1):
        rows=[];parser=ReportExcerpts('needle',lambda *row:rows.append(row))
        parser.feed('<script>const notMarkup="<p>ignore</p>";'+end[:split])
        assert len(parser.rawdata)<4096
        parser.feed(end[split:]+'<h2 id="ok">标题</h2><p>needle 内容</p>')
        parser.excerpts()
        assert rows==[(2,'标题 · needle 内容','ok')]
