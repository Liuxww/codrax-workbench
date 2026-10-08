from copy import deepcopy

from perfsage.trace_thread_names import recover_thread_names
from perfsage.vnext.trace_display_names import resolve_frame_trace_names


def test_scheduler_names_replace_abbreviated_headers_and_fallback_is_explicit(tmp_path):
    trace = tmp_path / 'trace.ftrace'
    trace.write_text('sched_switch: prev_comm=HeapTaskDaemon prev_pid=28583 '
                     'next_comm=RenderThread next_pid=7\n', encoding='utf8')
    names = recover_thread_names(trace, {28583, 7, 8}, {28583: '<...>', 8: '<...>'})
    assert names == {28583: 'HeapTaskDaemon', 7: 'RenderThread', 8: '线程 8'}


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
