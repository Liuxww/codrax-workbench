from copy import deepcopy
import pytest

from perfsage.trace_thread_names import recover_thread_names
from perfsage.vnext.trace_display_names import resolve_frame_trace_names


@pytest.mark.parametrize('missing',[False,True])
def test_frame_card_resolves_both_sides_with_one_scan(monkeypatch,missing):
    from perfsage.vnext import trace_display_names as names
    from perfsage.vnext.frame_card_records import _finish_names
    from perfsage.trace_thread_names import display_thread_name
    calls=[]
    scan=names.pending_name_refs
    def counted(*args):
        calls.append(1)
        return scan(*args)
    monkeypatch.setattr(names,'pending_name_refs',counted)
    pages=[dict(frame_key='t',trace_evidence={
        side:dict(tracks=[dict(thread_key=tid,thread_name='<...>' if missing else side)])
        for side,tid in [('target',7),('baseline',8)]})]
    by_id={'t':dict(source_id='a',comparison=dict(baseline_observation_id='b')),
           'b':dict(source_id='b')}
    _finish_names(pages,by_id,[dict(source_id=k,path=k) for k in ('a','b')])
    assert calls==[1]
    for side,tid in [('target',7),('baseline',8)]:
        track=pages[0]['trace_evidence'][side]['tracks'][0]
        assert track['thread_name']==(display_thread_name(None,tid) if missing else side)


@pytest.mark.parametrize('block_bytes',[1,7,31,1024])
def test_batch_name_recovery_preserves_latest_valid_side_and_line_boundaries(tmp_path,monkeypatch,block_bytes):
    from perfsage import trace_thread_names as module
    path=tmp_path/'names.ftrace'
    path.write_bytes(('prev_comm=早先应用 prev_pid=7 next_comm=老线程 next_pid=17\n'
                      'prev_pid=7 next_comm=数字相邻 next_pid=177\n'
                      'prev_comm=最新应用 prev_pid=7 next_comm=最新线程 next_pid=17\n'
                      'prev_comm=<...> prev_pid=7 next_comm=<...> next_pid=17\n'
                      'next_comm=末尾没有换行 next_pid=8').encode('utf8'))
    monkeypatch.setattr(module,'_NAME_SCAN_BYTES',block_bytes)
    assert module.recover_thread_names(path,[7,17,8,9],{9:'原有线程'})=={
        7:'最新应用',17:'最新线程',8:'末尾没有换行',9:'原有线程'}


def test_application_label_recovers_main_thread_without_mutating_facts(tmp_path):
    from perfsage.vnext.trace_display_names import recover_application_labels
    path=tmp_path/'names.ftrace'
    path.write_text('sched_switch: prev_comm=com.example.music prev_pid=7 next_comm=Binder next_pid=8\n',encoding='utf8')
    rows=[dict(source_id='s',thread_id=7,scope=dict(application='<...>'),result={}),
          dict(source_id='s',thread_id=9,scope=dict(application='用户应用'),result={}),
          dict(source_id='s',thread_id=10,scope={},result={})]
    before=deepcopy(rows)
    projected=recover_application_labels(rows,[dict(source_id='s',path=str(path))])
    assert projected[0]['scope']['application']=='com.example.music'
    assert projected[1]['scope']['application']=='用户应用'
    assert projected[2]['scope']['application']=='应用未识别（线程 TID 10）'
    assert rows==before and projected[0]['result'] is rows[0]['result']


def test_report_explanation_receives_original_analysis_not_recovered_display_scope(tmp_path):
    from perfsage.vnext.legacy_report_adapter import adapt
    trace=tmp_path/'names.ftrace'
    trace.write_text('sched_switch: prev_comm=com.example.music prev_pid=7 next_comm=Binder next_pid=8\n',encoding='utf8')
    findings=[dict(observation_id='f',source_id='s',thread_id=7,side='target',metric_kind='jank',
        count=1,start_ns=0,end_ns=10000000,scope=dict(application='<...>'),result={},hypotheses=[])]
    before=deepcopy(findings);seen=[]
    def explanations(rows,**kwargs):
        assert rows is findings
        assert rows[0]['scope']['application']=='<...>'
        seen.append(rows);return {}
    adapt(dict(findings=findings,sources=[dict(source_id='s',path=str(trace))]),explanation_source=explanations)
    assert len(seen)==1 and findings==before


def test_scheduler_names_replace_abbreviated_headers_and_fallback_is_explicit(tmp_path):
    trace = tmp_path / 'trace.ftrace'
    trace.write_text('sched_switch: prev_comm=HeapTaskDaemon prev_pid=28583 '
                     'next_comm=RenderThread next_pid=7\n', encoding='utf8')
    names = recover_thread_names(trace, {28583, 7, 8}, {28583: '<...>', 8: '<...>'})
    assert names == {28583: 'HeapTaskDaemon', 7: 'RenderThread', 8: '线程 8'}


def test_report_explanation_does_not_receive_prepended_model_root():
    from perfsage.vnext.legacy_report_adapter import adapt
    rows=[dict(observation_id='f',side='target',metric_kind='jank',count=1,
        start_ns=0,end_ns=10000000,scope=dict(application='com.example.music'),result={},
        hypotheses=[dict(source='llm',mechanism='llm_candidate',cause='模型候选',status='supported'),
                    dict(mechanism='unknown',cause='待确认',status='insufficient')])]
    before=deepcopy(rows)
    def explanations(findings,**kwargs):
        assert findings[0]['hypotheses'][0]['mechanism']=='unknown'
        assert findings[0]['llm_candidates'][0]['status']=='candidate'
        assert findings[0]['result'] is rows[0]['result']
        return {}
    adapt(dict(findings=rows),explanation_source=explanations)
    assert rows==before


def test_report_names_are_resolved_once_per_source_without_mutating_findings(tmp_path, monkeypatch):
    from perfsage.vnext import trace_display_names as module
    trace = tmp_path / 'trace.ftrace'
    trace.write_text('prev_comm=HeapTaskDaemon prev_pid=28583\n', encoding='utf8')
    frames = [dict(frame_key='f', trace_evidence=dict(target=dict(tracks=[
        dict(thread_key='28583', thread_name='<...>')]))) for _ in range(2)]
    findings = {'f': dict(source_id='source', hypotheses=[dict(cause='原始统计名称')])}
    before = deepcopy(findings)
    calls = []
    recover = module.recover_thread_names
    def measured(*args):
        calls.append(args[0])
        return recover(*args)
    monkeypatch.setattr(module, 'recover_thread_names', measured)
    resolve_frame_trace_names(frames, findings, [dict(source_id='source', path=str(trace))])
    assert calls == [str(trace)]
    assert all(f['trace_evidence']['target']['tracks'][0]['thread_name'] == 'HeapTaskDaemon'
               for f in frames)
    assert findings == before


def test_missing_source_does_not_leave_placeholder():
    frames = [dict(trace_evidence=dict(target=dict(tracks=[
        dict(thread_key='9', thread_name='<...>')])))]
    resolve_frame_trace_names(frames, {}, [])
    assert frames[0]['trace_evidence']['target']['tracks'][0]['thread_name'] == '线程 9'


def test_chart_translated_tid_placeholder_recovers_recorded_name(tmp_path):
    trace = tmp_path / 'names.ftrace'
    trace.write_text('sched_switch: prev_comm=RenderThread prev_pid=4948 next_comm=Binder next_pid=7\n', encoding='utf8')
    frames = [dict(frame_key='f', trace_evidence=dict(target=dict(tracks=[
        dict(thread_key='4948', thread_name='线程 4948')])))]
    resolve_frame_trace_names(frames, {'f': dict(source_id='s')}, [dict(source_id='s', path=str(trace))])
    assert frames[0]['trace_evidence']['target']['tracks'][0]['thread_name'] == 'RenderThread'
