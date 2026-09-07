import json
from perfsage.local_trace import build_trace_window, extract_chrome_trace


def test_clipping_and_unknown_end():
    result = build_trace_window([dict(ts_us=0, dur_us=3000, name="wait", thread_id=1, open_end=True)], start_us=1000, end_us=2000)
    event = result["tracks"][0]["events"][0]
    assert event["start_ms"] == 0 and event["end_ms"] == 1
    assert event["clipped"] and event["duration_ms"] is None
    assert result["missing_tracks"] == ["state"]


def test_raw_events_nesting_and_filter(tmp_path):
    path = tmp_path / "trace.json"
    path.write_text(json.dumps({"traceEvents": [
        dict(ph="X", tid=1, ts=0, dur=10000, name="parent"),
        dict(ph="B", tid=1, ts=1000, name="child"),
        dict(ph="E", tid=1, ts=3000),
        dict(ph="X", tid=2, ts=1000, dur=1000, name="excluded"),
        dict(ph="X", tid=1, ts=4000, dur=1000, name="R", cat="perfsage.thread_state"),
    ]}))
    result = extract_chrome_trace(path, thread_ids=[1], start_us=0, end_us=10000)
    events = [e for t in result["tracks"] for e in t["events"]]
    assert len(events) == 3
    assert next(e for e in events if e["name"] == "child")["depth"] == 1
    assert not result["missing_tracks"]


def test_limit_and_demo_real_extractor(tmp_path):
    from examples.local_trace_fixture import demo_trace_windows
    windows = demo_trace_windows(tmp_path)["resource-wait-demo"]
    def runnable(w):
        return sum(e["duration_ms"] for t in w["tracks"] for e in t["events"] if e["name"] == "R")
    assert runnable(windows["target"]) == 19
    assert runnable(windows["baseline"]) == 4
    assert (tmp_path / "target.json").exists()
    result = extract_chrome_trace(tmp_path / "target.json", thread_ids=[101,102,103,104], start_us=1000000, end_us=1032000, max_events=2)
    assert result["event_count"] == 2 and result["truncated"]


def test_explicit_flow_and_wakeup_only():
    from examples.local_trace_fixture import blocking_frame_raw
    from perfsage.local_trace import extract_chrome_events
    raw = blocking_frame_raw(19)
    window = extract_chrome_events(raw, thread_ids=[101,103], start_us=1001000, end_us=1030000)
    assert [r['kind'] for r in window['relations']].count('flow') == 2
    assert [r['kind'] for r in window['relations']].count('wakeup') == 1
    wake = next(r for r in window['relations'] if r['kind']=='wakeup')
    assert wake['source_thread']=='1:103' and wake['target_thread']=='1:101'
    assert wake['source_ms']==23
    stripped = {'traceEvents':[e for e in raw['traceEvents'] if e['ph'] in ('M','X')]}
    assert not extract_chrome_events(stripped,thread_ids=[101,103],start_us=1001000,end_us=1030000)['relations']
    assert not extract_chrome_events(raw,thread_ids=[101],start_us=1001000,end_us=1030000)['relations']


def test_fixture_metrics_come_from_same_raw_events():
    from examples.service_generate_e2e_fixture import build_service_generate_inputs
    from perfsage.local_trace import extract_chrome_events
    rows = build_service_generate_inputs()['frame_df']
    row = next(r for r in rows if 'demo_raw_traces' in r)
    c = row['perfsage_context']
    for side, expected in [('target',21),('baseline',6)]:
        w=extract_chrome_events(row['demo_raw_traces'][side],thread_ids=[101,103],start_us=1001000,end_us=1030000)
        sleeps=[e['duration_ms'] for t in w['tracks'] if t['thread_name']=='main' for e in t['events'] if e['name']=='S']
        assert sum(sleeps)==expected
        metrics=c['frame_metrics'] if side=='target' else c['comparison']['baseline_metrics']
        assert metrics['sleep_ms']==sum(sleeps)


def test_native_processor_queries_close_and_keep_relations(monkeypatch,tmp_path):
    import sys
    from types import ModuleType, SimpleNamespace
    from perfsage.local_trace import extract_perfetto_trace
    trace=tmp_path/'sample.trace'; trace.touch()
    binary=tmp_path/'processor'; binary.touch()
    calls=[]
    class Processor:
        def __init__(self,trace,config):
            assert config.bin_path==str(binary.resolve())
        def query(self,sql):
            calls.append(sql)
            if 'FROM flow f' in sql:
                return [SimpleNamespace(id=1,source_ts=2000000,target_ts=3000000,source_utid=1,target_utid=2)]
            if 's.waker_utid AS' in sql:
                raise RuntimeError('unsupported processor column')
            return [SimpleNamespace(id=i,ts=1000000,dur=4000000,name='Running',depth=0,utid=i,tid=i,thread_name=str(i)) for i in (1,2)]
        def close(self):calls.append('closed')
    module=ModuleType('perfetto.trace_processor');module.TraceProcessor=Processor;module.TraceProcessorConfig=SimpleNamespace
    monkeypatch.setitem(sys.modules,'perfetto',ModuleType('perfetto'))
    monkeypatch.setitem(sys.modules,'perfetto.trace_processor',module)
    result=extract_perfetto_trace(trace,binary_path=binary,thread_ids=[1,2],start_us=1000,end_us=6000)
    assert calls[-1]=='closed'
    assert result['relation_extraction']['wakeup']=='unavailable'
    assert len(result['relations'])==1 and result['relations'][0]['kind']=='flow'


def test_gallery_has_three_consistent_raw_cases():
    from examples.service_generate_e2e_fixture import build_service_generate_inputs
    from perfsage.frame_data import FrameDataAdapter
    from perfsage.local_trace import extract_chrome_events
    rows=build_service_generate_inputs(trace_gallery=True)['frame_df']
    FrameDataAdapter().build(rows)  # Includes availability and schema checks.
    cases=[r for r in rows if isinstance(r.get('demo_raw_traces'),dict)]
    assert len(cases)==3
    seen=set()
    for row in cases:
        c=row['perfsage_context'];seen.add(c['root_causes'][0]['perfsage_category'])
        for side in ('target','baseline'):
            w=extract_chrome_events(row['demo_raw_traces'][side],thread_ids=[101,103],start_us=1001000,end_us=1030000)
            assert len(w['relations'])==3
            assert len({t['thread_key'] for t in w['tracks']})==2
            frame=next(e for t in w['tracks'] for e in t['events'] if e['name']=='Choreographer#doFrame')
            assert frame['duration_ms']==(27 if side=='target' else 12)
    assert seen=={'sleep_blocking','synchronous_binder','shader_compilation'}
