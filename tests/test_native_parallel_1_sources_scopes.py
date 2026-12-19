"""Task 1 acceptance tests through the complete native analysis-unit boundary.

The fixtures are synthetic and intentionally exercise facts/identities rather
than importing private customer traces.  They call the production native ABI;
there is no Python fact-parser fallback in this test.
"""
from pathlib import Path
import re
import sqlite3
import pytest
from datetime import datetime, timedelta, timezone

from perfsage import native_unit
from perfsage.vnext.contracts import stable_id
from perfsage.vnext.configuration import load_configuration
from perfsage.vnext.native_execution import _request


FIXTURES = Path(__file__).parent / "fixtures" / "native_parallel" / "1"
FACT_TRACE = FIXTURES / "fact-scope-complete.ftrace"
STARTUP_TRACE = FIXTURES / "startup-aosp.ftrace"
HARMONY_STARTUP_TRACE = FIXTURES / "startup-harmony.ftrace"


def _config(mode="frame_duration", *, startup=None, present_adapter=None):
    config = load_configuration()
    config["jank_detection"]["mode"] = mode
    config["trace_streamer"] = {"enabled": False}
    config["llm"] = {"enabled": False}
    config["codrax"] = {"enabled": False}
    if startup is not None:
        config["_native_startup_execution"] = startup
    if present_adapter is not None:
        config["present_fence_adapter"] = present_adapter
    return config


def _source(source_id, path, *, side="target", format="text_ftrace", platform="aosp",
            execution_id=None, status="observed", clock_alignment=None, **extra):
    row = dict(source_id=source_id, path=str(path), format=format,
               sha256=f"sha256-{source_id}", side=side, status=status,
               platform=platform)
    if execution_id is not None:
        row["test_case_name"] = "QQ 启动"
        row["test_case_execution_id"] = execution_id
    if clock_alignment is not None:
        row["clock_alignment"] = clock_alignment
    row.update(extra)
    return row


def _execute(tmp_path, sources, *, mode="frame_duration", kind="trace", rows=(),
             startup=None, present_adapter=None, input_assets=None, ledger_mode=None):
    config = _config(mode, startup=startup, present_adapter=present_adapter)
    if ledger_mode is not None:
        config.setdefault("analysis_policy", {})
        config["analysis_policy"] = dict(config["analysis_policy"])
        config["analysis_policy"]["presentation_ledger"] = {"mode": ledger_mode}
    manifest = dict(run_id="native-parallel-1", config=config, sources=sources,
                    metrics=[], local_scopes=[], comparison_context={})
    request = _request(manifest, "native-parallel-1", "frozen-test-fingerprint",
                       native_unit.implementation_identity(), kind=kind, rows=rows)
    request["input_assets"] = input_assets if input_assets is not None else [
        dict(source, cache_directory=str(tmp_path / "facts" / source["source_id"]))
        for source in sources
        if source.get("status") in ("observed", "discovered")
    ]
    return native_unit.execute(request)


def _family(source_row, family):
    return source_row["fact_family_coverage"]["families"][family]


def test_ipa_limit_origin_requires_the_matching_limit_write(tmp_path):
    path = tmp_path / 'ipa.ftrace'
    path.write_text(
        'worker-8 [000] .... 1.000000: cpu_frequency: state=2000 cpu_id=4\n'
        'worker-8 [000] .... 1.001000: cpu_frequency: state=1000 cpu_id=4\n'
        'worker-8 [000] .... 1.001001: cpu_frequency_limits: min=500 max=1000 cpu_id=4\n'
        'worker-8 [000] .... 1.001003: clock_set_rate: ipafreq_c1 state=1000 cpu_id=1\n'
        'app-1000 [004] .... 1.002000: sched_switch: prev_comm=idle prev_pid=0 prev_prio=120 prev_state=R ==> next_comm=app next_pid=1000 next_prio=120\n'
        'worker-8 [000] .... 1.012000: cpu_frequency_limits: min=500 max=1000 cpu_id=4\n'
        'other-9 [000] .... 1.012002: clock_set_rate: ipafreq_c1 state=1000 cpu_id=1\n'
        'worker-8 [000] .... 1.022000: cpu_frequency_limits: min=500 max=1000 cpu_id=4\n'
        'worker-8 [000] .... 1.022002: clock_set_rate: ipafreq_c1 state=900 cpu_id=1\n'
        'idle-0 [004] .... 1.032000: sched_switch: prev_comm=app prev_pid=1000 prev_prio=120 prev_state=S ==> next_comm=idle next_pid=0 next_prio=120\n',
        encoding='utf-8')
    source = _source('ipa', path, platform='harmony')
    result = _execute(tmp_path, [source], rows=[dict(
        source_id='ipa', thread_id=1000, start_ns=1002000000, end_ns=1032000000)])

    def supply_intervals(value):
        if isinstance(value, dict):
            if value.get('schema') == 'cpu-frequency-supply/1':
                yield value['active_limit_intervals']
            for child in value.values():
                yield from supply_intervals(child)
        elif isinstance(value, list):
            for child in value:
                yield from supply_intervals(child)

    intervals = next(rows for rows in supply_intervals(result)
                     if [row['limit_source_line'] for row in rows] == [3, 6, 8])
    assert [row.get('limit_origin') for row in intervals] == ['ipa', None, None]
    assert [row.get('limit_origin_source_line') for row in intervals] == [4, None, None]


def test_thermal_limits_require_matching_cap_and_keep_temperature_as_context(tmp_path):
    path = tmp_path / 'thermal.ftrace'
    path.write_text(
        'worker-8 [000] .... 1.000000: cpu_frequency: state=2000 cpu_id=4\n'
        'worker-8 [000] .... 1.001000: cpu_frequency: state=1000 cpu_id=4\n'
        'worker-8 [000] .... 1.001001: thermal_power_cpu_limit: cpus=10 freq=1000 cdev_state=1 power=500\n'
        'worker-8 [000] .... 1.001003: cpu_frequency_limits: min=500 max=1000 cpu_id=4\n'
        'app-1000 [004] .... 1.002000: sched_switch: prev_comm=idle prev_pid=0 prev_prio=120 prev_state=R ==> next_comm=app next_pid=1000 next_prio=120\n'
        'worker-8 [000] .... 1.003000: clock_set_rate: shell_frame_temp state=38693 cpu_id=1\n'
        'worker-8 [000] .... 1.004000: tracing_mark_write: B|8|H:[abc,0,0]#LimitRequest,clientId[1],msg[x],tags[1006],configs[90]|I3062\n'
        'worker-8 [000] .... 1.005000: tracing_mark_write: E|8\n'
        'worker-8 [000] .... 1.012000: IPA_actor_cpu_limit: 10,800,2,400\n'
        'worker-8 [000] .... 1.012002: cpu_frequency_limits: min=500 max=800 cpu_id=4\n'
        'worker-8 [000] .... 1.022000: thermal_power_cpu_limit: cpus=02 freq=750 cdev_state=3 power=300\n'
        'worker-8 [000] .... 1.022002: cpu_frequency_limits: min=500 max=750 cpu_id=4\n'
        'worker-8 [000] .... 1.023000: tracing_mark_write: B|8|H:[abc,0,0]#PowerLimitBoost,onOff[1],msg[x]|I3062\n'
        'worker-8 [000] .... 1.024000: tracing_mark_write: E|8\n'
        'worker-8 [000] .... 1.025000: tracing_mark_write: B|8|H:[abc,0,0]#ThermalLimitBoost,onOff[0],msg[x]|I3062\n'
        'worker-8 [000] .... 1.026000: tracing_mark_write: E|8\n'
        'idle-0 [004] .... 1.032000: sched_switch: prev_comm=app prev_pid=1000 prev_prio=120 prev_state=S ==> next_comm=idle next_pid=0 next_prio=120\n',
        encoding='utf-8')
    source = _source('thermal', path, platform='harmony')
    result = _execute(tmp_path, [source], rows=[dict(
        source_id='thermal', thread_id=1000, start_ns=1002000000, end_ns=1032000000)])
    supplies = []

    def collect(value):
        if isinstance(value, dict):
            if value.get('schema') == 'cpu-frequency-supply/1':
                supplies.append(value)
            for child in value.values():
                collect(child)
        elif isinstance(value, list):
            for child in value:
                collect(child)

    collect(result)
    supply = next(row for row in supplies if len(row['active_limit_intervals']) == 3)
    limits = supply['active_limit_intervals']
    assert [row.get('limit_origin') for row in limits] == ['thermal', 'ipa', None]
    assert [row.get('limit_origin_source_line') for row in limits] == [3, 9, None]
    for stamp, origin, cap in [(1000000000, None, None), (1005000000, 'thermal', 1000),
            (1012002000, 'ipa', 800), (1023000000, None, 750)]:
        query = dict(schema='native-summary-frame-scan-request/1', source=source,
            configuration=_config(), thread_id=0, start_ns=stamp, end_ns=1032000000,
            workbench_clip_start_ns=stamp)
        snapshot = native_unit.execute(query, cancelled=lambda:False)['clip_frequency_caps']
        assert snapshot['at_ns'] == stamp
        assert [(p['policy_cpu'], p['frequency_cap'], p.get('limit_origin')) for p in snapshot['policies']] == (
            [] if cap is None else [(4, cap, origin)])

    assert supply['limit_context'] == {
        'temperatures': [dict(name='shell_frame_temp', raw_value=38693, timestamp_ns=1003000000, source_line=6)],
        'requests': [
            dict(name='LimitRequest', raw_value=1, timestamp_ns=1004000000, source_line=7),
            dict(name='PowerLimitBoost', raw_value=1, timestamp_ns=1023000000, source_line=13),
            dict(name='ThermalLimitBoost', raw_value=0, timestamp_ns=1025000000, source_line=15),
        ],
    }


def _make_official_export(path):
    """Create a minimal supported Trace Streamer export with X and unknown rows."""
    with sqlite3.connect(path) as db:
        db.executescript("""
            CREATE TABLE thread(itid,tid,name,ipid);
            CREATE TABLE process(ipid,pid,name);
            CREATE TABLE trace_range(start_ts,end_ts);
            CREATE TABLE stat(stat_type,count);
            CREATE TABLE callstack(id,parent_id,name,ts,dur,callid,cookie,cat,argsetid);
            CREATE TABLE thread_state(id,ts,dur,tid,cpu,state,arg_setid);
            CREATE TABLE instant(ts,name,ref,wakeup_from,ref_type);
            INSERT INTO process VALUES(1,1000,'com.example.app');
            INSERT INTO thread VALUES(1,1000,'com.example.app',1);
            INSERT INTO trace_range VALUES(1000000000,1100000000);
            INSERT INTO stat VALUES('received',3),('data_lost',0);
            INSERT INTO callstack VALUES
                (11,4294967295,'Choreographer#doFrame 42',1000000000,100000000,1,NULL,NULL,NULL),
                (12,11,'measure',1010000000,1000000,1,NULL,NULL,NULL);
            INSERT INTO thread_state VALUES
                (1,1000000000,50000000,1000,0,'Running',NULL),
                (2,1050000000,10000000,1000,NULL,'X',NULL),
                (3,1060000000,10000000,1000,NULL,'UnmappedState',NULL);
        """)


def _make_binary_sys(path):
    """Create a tiny HiTrace binary page including a malformed known event."""
    def segment(kind, content):
        return kind.to_bytes(4, "little") + len(content).to_bytes(4, "little") + content

    header = bytearray(12)
    header[0:2] = b"\x34\x12"
    header[2] = 1
    header[4] = 1
    header[8] = 2  # one CPU in the HiTrace header encoding
    formats = b"""name: print
ID: 1
format:
 field:unsigned short common_type; offset:0; size:2; signed:0;
 field:int common_pid; offset:4; size:4; signed:1;
 field:char buf[128]; offset:8; size:128; signed:1;
print fmt: ignored
"""
    page = bytearray(4096)
    page[0:8] = (1_000_000_000).to_bytes(8, "little")
    page[16] = 0
    cursor = 17

    def add_event(delta, payload):
        nonlocal cursor
        page[cursor:cursor + 4] = delta.to_bytes(4, "little")
        page[cursor + 4:cursor + 6] = len(payload).to_bytes(2, "little")
        page[cursor + 6:cursor + 6 + len(payload)] = payload
        cursor += 6 + ((len(payload) + 3) & ~3)

    def print_payload(text):
        payload = bytearray(136)
        payload[0:2] = (1).to_bytes(2, "little")
        payload[4:8] = (100).to_bytes(4, "little", signed=True)
        encoded = text.encode("utf-8")
        payload[8:8 + len(encoded)] = encoded
        return payload

    add_event(100, print_payload("B|100|Choreographer#doFrame 42"))
    add_event(50_000_100, print_payload("E"))
    malformed = bytearray(20)
    malformed[0:2] = (1).to_bytes(2, "little")
    malformed[4:8] = (100).to_bytes(4, "little", signed=True)
    add_event(60_000_100, malformed)  # recognized `print`, but `buf[128]` is truncated

    content = bytes(header)
    content += segment(1, formats)
    content += segment(2, b"100 com.example.app\n")
    content += segment(3, b"100 100\n")
    content += segment(4, bytes(page))
    path.write_bytes(content)
    return path


def test_direct_source_fact_families_marker_identity_and_x_are_preserved(tmp_path):
    adapter = dict(event_names=["fence_signal"], display_field="display_id",
                   layer_field="layer_id", sequence_field="active_sequence",
                   slot_field="slot_index", refresh_hz_field="refresh_hz",
                   virtual_field="virtual_display", assume_continuous=False)
    source = _source("direct", FACT_TRACE, platform="all", execution_id="exec-001",
                     present_fence_adapter=adapter)
    result = _execute(tmp_path, [source], mode="jank_event_sync",
                      present_adapter=adapter)
    analysis = result["analysis"]
    inventory = analysis["fragment_inventory"]["sources"][0]
    assert inventory["identity"]["test_case_name"] == "QQ 启动"
    assert inventory["identity"]["test_case_execution_id"] == "exec-001"

    coverage = inventory["fact_family_coverage"]["families"]
    for family in ("scheduler", "functions", "async_markers", "thread_lifecycle",
                   "clock_sync", "priorities", "cpu_frequency", "cpu_frequency_limits",
                   "wakeup", "blocked_reasons", "binder", "io_intervals", "filemap",
                   "interrupts", "cpu_idle", "present_signals", "nonquantitative_states"):
        assert coverage[family]["status"] in ("available", "available_empty", "partial")
    assert coverage["file_io"]["status"] == "unavailable"
    assert coverage["bio_latency"]["status"] == "unavailable"
    assert coverage["present_signals"]["status"] == "available"
    assert coverage["nonquantitative_states"]["row_count"] == 1
    assert coverage["nonquantitative_states"]["complete"] is True
    for family in ("async_markers", "thread_lifecycle", "clock_sync", "priorities",
                   "cpu_frequency", "cpu_frequency_limits", "wakeup", "blocked_reasons",
                   "binder", "io_intervals", "filemap", "interrupts", "cpu_idle",
                   "present_signals"):
        assert coverage[family]["row_count"] > 0

    aosp = next(metric for metric in analysis["metrics"]
                if metric["scope"].get("platform") == "aosp")
    assert aosp["scope"]["declared_jank_frames"] == 8  # last duplicate field wins
    assert aosp["record_id"] and aosp["metric_id"] and aosp["definition_revision"]
    harmony = next(metric for metric in analysis["metrics"]
                   if metric["scope"].get("platform") == "openharmony")
    assert harmony["scope"]["page_name"] == "Photos Home Page"
    assert len(harmony["scope"]["radar_events"]) == 2
    assert harmony["scope"]["vsync_id"] == 3762
    assert harmony["record_id"] and harmony["metric_id"] and harmony["definition_revision"]


def test_radar_window_uses_microsecond_delay_and_vsync(tmp_path):
    path=tmp_path/'radar.ftrace'
    path.write_text(FACT_TRACE.read_text('utf8').replace('150(ms)','150.123456(ms)'),encoding='utf8')
    result=_execute(tmp_path,[_source('radar',path,platform='all')],mode='jank_event_sync')
    metric=next(r for r in result['analysis']['metrics'] if r['scope'].get('platform')=='openharmony')
    event=metric['scope']['radar_events'][0]
    assert event['skipped_frame_time_ms']==150.123
    assert event['skipped_frame_time_ns']==150123000
    assert event['vsyncTime_ns']==157573536000
    assert metric['locations'][0]['start']==1279877000


def test_detector_threshold_duplicate_and_excluded_thread_semantics_are_stable(tmp_path):
    source = _source("detector", FACT_TRACE, platform="all")
    result = _execute(tmp_path, [source], mode="jank_event_sync")
    metrics = result["analysis"]["metrics"]
    aosp = [row for row in metrics
            if row["scope"].get("platform") == "aosp" and
            row["scope"].get("detector") == "jank_event_sync"]
    harmony = [row for row in metrics
               if row["scope"].get("platform") == "openharmony" and
               row["scope"].get("detector") == "jank_event_sync"]
    # Duplicate jank_frames fields retain the legacy last-value-wins rule;
    # the separate value equal to the threshold and android.anim are excluded.
    assert len(aosp) == 1
    assert aosp[0]["scope"]["declared_jank_frames"] == 8
    assert len(harmony) == 1
    assert [row["skipped_frame_time_ms"] for row in
            harmony[0]["scope"]["radar_events"]] == [150.0, 125.0]
    assert aosp[0]["record_id"] != harmony[0]["record_id"]
    assert aosp[0]["definition_revision"] != "1"
    assert harmony[0]["definition_revision"] == \
        "harmony-radar/filter-zero-skipped-gt100/2-delay-window"
    expected_revision = stable_id("event-sync-rule", dict(
        jank_frames_gt=6, jank_frame_period_ms=16.6,
        detector_version="jank-detection/12-jank-marker-render-window"))
    expected_event = stable_id("jank-event-sync", ["detector",
        [100, 0, 1_000_000_000, 1_100_000_000, 42], 8, expected_revision])
    expected_radar = stable_id("harmony-radar", ["detector",
        [200, 0, 1_400_000_000, 1_430_000_000]])
    assert aosp[0]["record_id"] == expected_event
    assert harmony[0]["record_id"] == expected_radar


def test_frame_duration_record_identity_keeps_legacy_threshold_inputs(tmp_path):
    source = _source("duration-identity", FACT_TRACE, platform="all")
    result = _execute(tmp_path, [source], mode="frame_duration")
    records = [row for row in result["analysis"]["metrics"]
               if row["scope"].get("detector") == "frame_duration" and
               row["scope"].get("platform") == "aosp"]
    assert records
    row = records[0]
    location = row["locations"][0]
    scope = row["scope"]
    # The frozen Python detector iterates raw.functions' string TID keys.
    expected = stable_id("frame-duration", ["duration-identity", str(location["thread_id"]),
        location["start"], location["end"], scope["do_frame_vsync_id"],
        scope["threshold_ms"], scope["refresh_hz"]])
    assert row["record_id"] == expected
    assert row["definition_revision"] == "1"
    assert row["metric_id"] == stable_id("metric", ["duration-identity",
        "trace-derived", expected, None])


def test_frame_directory_retains_normal_anomalous_and_unmeasured_rows(tmp_path):
    source = _source("directory", FACT_TRACE, platform="all", execution_id="exec-directory")
    unmeasured = _execute(tmp_path, [source], mode="external")["analysis"]
    inventory = unmeasured["frame_inventory"]
    assert inventory["frame_count"] > 0
    assert inventory["unmeasured_frame_count"] == inventory["frame_count"]

    measured = _execute(tmp_path, [source], mode="frame_duration")["analysis"]
    inventory = measured["frame_inventory"]
    assert inventory["frame_count"] > 0
    assert inventory["observed_anomaly_frame_count"] > 0
    assert inventory["measured_normal_frame_count"] > 0
    assert inventory["unmeasured_frame_count"] == 0
    assert (inventory["observed_anomaly_frame_count"] +
            inventory["measured_normal_frame_count"] == inventory["frame_count"])


def test_official_export_reports_missing_families_and_unquantified_states(tmp_path):
    database = tmp_path / "official-export.db"
    _make_official_export(database)
    source = _source("official", database, format="openharmony_sys_export",
                     platform="aosp", execution_id="exec-002")
    result = _execute(tmp_path, [source])
    inventory = result["analysis"]["fragment_inventory"]["sources"][0]
    coverage = inventory["fact_family_coverage"]["families"]
    assert inventory["identity"]["test_case_execution_id"] == "exec-002"
    assert coverage["scheduler"]["status"] == "partial"
    assert coverage["scheduler"]["reason"] == "unknown_scheduler_state_rows_retained_without_durations"
    assert coverage["nonquantitative_states"]["status"] == "available"
    assert coverage["nonquantitative_states"]["row_count"] == 2
    assert coverage["thread_lifecycle"]["status"] == "unavailable"
    assert coverage["io_intervals"]["status"] == "unavailable"
    assert coverage["present_signals"]["status"] == "unavailable"
    assert coverage["cpu_idle"]["status"] == "unavailable"
    assert coverage["file_io"]["status"] == "unavailable"
    assert coverage["bio_latency"]["status"] == "unavailable"


def test_x_state_is_counted_but_never_added_to_quantified_scheduler_time(tmp_path):
    database = tmp_path / "state-boundary.db"
    _make_official_export(database)
    source = _source("state", database, format="openharmony_sys_export", platform="aosp")
    result = _execute(tmp_path, [source], mode="frame_duration")
    finding = next(item for item in result["analysis"]["findings"]
                   if item["thread_id"] == 1000)
    assert finding["states_ns"]["running"] == 50_000_000
    assert sum(finding["states_ns"].values()) == 50_000_000
    counts = result["analysis"]["fragment_inventory"]["sources"][0][
        "fact_family_coverage"]["families"]["nonquantitative_states"]
    assert counts["row_count"] == 2


def test_malformed_binary_sys_payload_is_skipped_and_marks_coverage_partial(tmp_path):
    trace = _make_binary_sys(tmp_path / "malformed.sys")
    source = _source("sys", trace, format="openharmony_sys", platform="aosp")
    result = _execute(tmp_path, [source])
    descriptor = result["analysis"]["sources"][0]
    assert descriptor["status"] == "observed"
    assert result["diagnostics"]["source_diagnostics"][0]["diagnostics"]["quality_count"] >= 1
    coverage = result["analysis"]["fragment_inventory"]["sources"][0][
        "fact_family_coverage"]["families"]
    assert coverage["functions"]["status"] == "partial"
    assert "quality" in coverage["functions"]["reason"]


def test_long_trace_frame_crosses_segment_and_replays_without_splitting(tmp_path):
    path=tmp_path/'long.ftrace'
    boundary_us=2*(1<<32)
    def shift(match):
        us=boundary_us-1_050_000+int(match[1])*1_000_000+int(match[2])
        return f'{us//1_000_000}.{us%1_000_000:06d}'
    text=re.sub(r'(?<=\.\.\.\. )(\d+)\.(\d{6})(?=\d{3}:)',shift,FACT_TRACE.read_text('utf8'))
    path.write_text('worker-77 ( 77) [000] .... 0.010000000: print: I|77|begin\n'+text,encoding='utf8')
    source=_source('long',path)
    first=_execute(tmp_path,[source])
    replay=_execute(tmp_path,[source],input_assets=first['continuation']['assets'])
    assert replay['diagnostics']['source_diagnostics'][0]['diagnostics']['recovery_status']=='reused'
    for result in (first,replay):
        location,=[row['locations'][0] for row in result['analysis']['metrics']
                   if row['scope'].get('do_frame_vsync_id')==42]
        assert (location['start'],location['end'])==((boundary_us-50_000)*1000,(boundary_us+50_000)*1000)


def test_fact_recovery_keeps_microseconds_and_rejects_previous_precision(tmp_path):
    path=tmp_path/'precision.ftrace'
    path.write_text(FACT_TRACE.read_text('utf8').replace('1.000000000:', '1.000000999:')
                    .replace('1.100000000:', '1.100000001:'),encoding='utf8')
    source=_source('precision',path)
    first=_execute(tmp_path,[source])
    asset=first['continuation']['assets'][0]
    replay=_execute(tmp_path,[source],input_assets=[asset])
    assert replay['diagnostics']['source_diagnostics'][0]['diagnostics']['recovery_status']=='reused'
    for result in (first,replay):
        location=next(row['locations'][0] for row in result['analysis']['metrics']
                      if row['scope'].get('do_frame_vsync_id')==42)
        assert (location['start'],location['end'])==(1_000_000_000,1_100_000_000)
    asset['identity']['parser']['parser_generation']=10
    rejected=_execute(tmp_path,[source],input_assets=[asset])
    assert 'identity does not match' in rejected['analysis']['sources'][0]['error']


def test_recovery_asset_generation_and_source_identity_are_enforced(tmp_path):
    source = _source("recoverable", FACT_TRACE, execution_id="exec-original")
    first = _execute(tmp_path, [source])
    asset = first["continuation"]["assets"][0]
    assert asset["schema"] == "native-fact-asset/1"
    assert asset["fact_generation"] == 4

    reused = _execute(tmp_path, [source], input_assets=[asset])
    reused_status = reused["diagnostics"]["source_diagnostics"][0]["diagnostics"]
    assert reused_status["recovery_status"] == "reused"
    assert reused_status["fact_family_coverage"] == \
        first["diagnostics"]["source_diagnostics"][0]["diagnostics"]["fact_family_coverage"]

    changed_identity = _source("recoverable", FACT_TRACE, execution_id="exec-changed")
    rejected = _execute(tmp_path, [changed_identity], input_assets=[asset])
    rejected_source = rejected["analysis"]["sources"][0]
    assert rejected_source["status"] == "failed"
    assert "identity does not match" in rejected_source["error"]


def test_all_execution_ids_and_partial_source_failure_remain_in_order(tmp_path):
    unsupported_path = tmp_path / "unsupported.bin"
    unsupported_path.write_bytes(b"synthetic unsupported input")
    sources = [
        _source("target-a", FACT_TRACE, execution_id="exec-A"),
        _source("target-b", FACT_TRACE, side="baseline", execution_id="exec-B"),
        _source("unsupported", unsupported_path, side="baseline", format="opaque",
                execution_id="exec-C"),
        _source("filtered", unsupported_path, side="baseline", format="opaque",
                execution_id="exec-D", status="filtered"),
    ]
    result = _execute(tmp_path, sources)
    analysis = result["analysis"]
    assert [row["source_id"] for row in analysis["sources"]] == [
        "target-a", "target-b", "unsupported", "filtered"]
    assert [row["status"] for row in analysis["sources"]] == [
        "observed", "observed", "unsupported", "filtered"]
    inventory = analysis["fragment_inventory"]["sources"]
    assert [row["identity"].get("test_case_execution_id") for row in inventory] == [
        "exec-A", "exec-B", "exec-C", "exec-D"]
    assert inventory[2]["fact_family_coverage"]["families"]["scheduler"]["status"] == "unavailable"
    assert inventory[3]["fact_family_coverage"]["families"]["scheduler"]["status"] == "not_attempted"


def test_source_clock_alignment_uses_capture_name_before_at_suffix(tmp_path):
    capture = datetime(2026, 10, 16, 9, 30, tzinfo=timezone(timedelta(hours=8)))
    expected_unix_us = int(capture.timestamp()) * 1_000_000
    trace = tmp_path / "record_trace_20261016093000@141-174197374.ftrace"
    trace.write_bytes(b''.join(line for line in FACT_TRACE.read_bytes().splitlines(True)
                              if b'trace_event_clock_sync:' not in line))
    source = _source("clock", trace, execution_id="exec-clock")
    result = _execute(tmp_path, [source])
    identity = result["analysis"]["fragment_inventory"]["sources"][0]["identity"]
    alignment = identity["clock_alignment"]
    assert alignment["status"] == "aligned"
    assert alignment["origin"] == "filename_and_first_observed_event"
    assert alignment["capture"]["capture_start_unix_us"] == expected_unix_us
    assert alignment["first_observed_ns"] == 800_000_000
    assert alignment["offset_ns"] == expected_unix_us * 1000 - 800_000_000
    assert alignment["capture"]["precision_us"] == 1_000_000
    assert identity["test_case_execution_id"] == "exec-clock"
    assert identity["source_id"] == "clock"


@pytest.mark.parametrize("end_ns,expected_status,candidate_count", [
    (1_050_000_000, "fence_fixed_lookback_fallback", 1),
    (1_100_000_000, "fence_fixed_lookback_fallback", 1),
    (1_110_000_000, "fence_fixed_lookback_fallback", 1),
])
def test_fence_gap_fallback_keeps_half_open_window_and_unresolved_proof(
        tmp_path, end_ns, expected_status, candidate_count):
    source = _source("fence", FACT_TRACE, execution_id="exec-fence")
    row = dict(source_id="fence", kind="fence-gap", start_ns=1_040_000_000,
               end_ns=end_ns, platform="aosp", threshold_ms=33.3)
    result = _execute(tmp_path, [source], kind="fence-gap", rows=[row])
    analysis = result["analysis"]
    quality = analysis["present_fence_quality"][0]
    assert quality["application_match_proof"]["status"] == "association_unresolved"
    assert quality["application_match_proof"]["method"] == "fixed_lookback_fallback"
    assert quality["application_match_proof"]["half_open_window"]["start_ns"] == row["start_ns"]
    assert quality["application_match_proof"]["half_open_window"]["end_ns"] == row["end_ns"]
    # The fixture's closed UI frame ends at 1.100 s. Its original identity
    # remains intact when it overlaps a window ending before that endpoint.
    assert quality["application_match_proof"]["candidate_frame_count"] == candidate_count
    assert quality["application_frame_count"] == candidate_count
    assert all(frame["start_ns"] < end_ns and frame["end_ns"] == 1_100_000_000
               for frame in quality["application_match_proof"]["candidate_frames"])
    assert any(item["status"] == expected_status
               for item in analysis["external_frame_resolution"])


@pytest.mark.parametrize("bounds", [
    dict(start_ns=1_040_000_999,end_ns=1_100_000_001),
    dict(start_us=1_040_000,end_us=1_100_000),
    dict(start_ms=1040,end_ms=1100),
])
def test_fence_input_precision_is_independent_of_unit(tmp_path,bounds):
    source=_source("fence",FACT_TRACE,execution_id="exec-fence")
    row=dict(source_id="fence",kind="fence-gap",platform="aosp",threshold_ms=33.3,**bounds)
    analysis=_execute(tmp_path,[source],kind="fence-gap",rows=[row])["analysis"]
    quality=analysis["present_fence_quality"][0]
    window=quality["application_match_proof"]["half_open_window"]
    assert (window["start_ns"],window["end_ns"])==(1_040_000_000,1_100_000_000)
    assert quality["threshold_ns"]==2*16_666_000  # Two complete 60 Hz periods.


@pytest.mark.parametrize("container_pid", [False, True])
def test_aosp_startup_emits_ordered_milestones_and_honest_first_frame_endpoint(tmp_path, container_pid):
    path = STARTUP_TRACE
    if container_pid:
        path = tmp_path / "startup.ftrace"
        path.write_text(STARTUP_TRACE.read_text(encoding="utf-8").replace(
            "com.example.app-100 ( 100) [000] .... 2.035000000: print: C|100|QueuedBuffer",
            "RenderThread-101 ( 100) [000] .... 2.035000000: print: C|8|QueuedBuffer",
        ), encoding="utf-8")
    source = _source("startup", path, execution_id="exec-startup")
    result = _execute(tmp_path, [source], kind="startup",
                      startup=dict(application="com.example.app", synthetic=False,
                                   stop_at_first_frame=True))
    calculation = result["analysis"]["startup_calculations"]
    assert len(calculation["startups"]) == 1
    startup = calculation["startups"][0]
    assert startup["application_name"] == "com.example.app"
    assert startup["first_frame_endpoint"]["status"] == "observed"
    assert startup["first_frame_endpoint"]["draw"]["frame_identity"] == 91
    names = [row["name"] for row in startup["milestones"]]
    assert "startActivityInner" in names
    assert "process_start" in names
    assert "QueuedBuffer" in names
    assert names.index("launcher_UP") < names.index("bindApplication")
    assert startup["observation"]["stop_at_first_frame_requested"] is True
    assert startup["observation"]["presentation_endpoint_status"] == \
        "requires_correlated_presentation_evidence"


def test_harmony_startup_uses_native_lifecycle_and_desktop_input_evidence(tmp_path):
    source = _source("harmony-startup", HARMONY_STARTUP_TRACE,
                     platform="openharmony", execution_id="exec-harmony-startup")
    result = _execute(tmp_path, [source], kind="startup",
                      startup=dict(application="com.example.harmony", synthetic=False,
                                   stop_at_first_frame=True))
    starts = result["analysis"]["startup_calculations"]["startups"]
    assert len(starts) == 1
    startup = starts[0]
    assert startup["application_name"] == "com.example.harmony"
    assert startup["desktop_association"]["status"] == "matched"
    assert startup["start_evidence"] == "launcher_DispatchTouchEvent_UP_bundle_link"
    assert startup["first_frame_endpoint"]["kind"] == \
        "application_RS_transaction_not_present_fence"
    assert startup["stop_at_first_frame_requested"] is True
    assert startup["presentation_endpoint_status"] == \
        "requires_correlated_presentation_evidence"


def test_explicit_sync_keeps_legacy_priority_over_filename_anchor(tmp_path):
    source = _source('explicit-sync', FACT_TRACE,
                     capture_name='record_trace_20261016093000@99999999999999.ftrace')
    result = _execute(tmp_path, [source])
    alignment = result['analysis']['sources'][0]['clock_alignment']
    assert alignment['origin'] == 'trace_event_clock_sync'
    assert alignment['offset_ns'] == 1791596975000 * 1000000 - 897000000
    assert alignment['uncertainty_ns'] == 999000


def test_partial_scheduler_keeps_positive_root_without_unrequested_normal_controls(tmp_path):
    result = _execute(tmp_path, [_source('partial-positive', FACT_TRACE)])['analysis']
    assert len(result['findings']) == 1
    finding = result['findings'][0]
    assert finding['states_ns']['running'] == 50000000
    assert finding['unknown_ns'] == 50000000
    assert finding['hypotheses'][0]['mechanism'] == 'function_load'
    assert finding['hypotheses'][0]['status'] == 'supported'
    # Same-source old-engine oracle: no business catalogue or external metric
    # authority admits a normal-control query for this request.
    assert not result['validation_findings']
    assert all('action' in row and 'outcome' in row for row in result['decisions'])



def _window_startup_trace(path, *, second_application=False, submission=True):
    events=[]
    def marker(tid,pid,comm,stamp,payload):
        events.append((stamp,f"{comm}-{tid} ( {pid}) [000] .... {stamp:.6f}: print: {payload}\n"))
    for tid in ([100,200] if second_application else [100]):
        marker(tid,tid,'com.example.app',1.1,f'B|{tid}|bindApplication')
        marker(tid,tid,'com.example.app',1.2,'E')
        marker(tid,tid,'com.example.app',1.3,f'B|{tid}|activityResume')
        marker(tid,tid,'com.example.app',1.31,'E')
        if submission:
            marker(tid+1,tid,'RenderThread',1.38,f'B|{tid}|eglSwapBuffers')
            marker(tid+1,tid,'RenderThread',1.4,'E')
    path.write_text(''.join(line for _,line in sorted(events)),encoding='utf8')
    return path


def test_window_startup_accepts_owned_work_with_display_label_without_relaxing_auto(tmp_path):
    path=_window_startup_trace(tmp_path/'window.ftrace')
    source=_source('window',path)
    row=dict(source_id='window',row=2,kind='startup',application_name='用户可读应用名',start_ms=1000,end_ms=1500)
    result=_execute(tmp_path,[source],kind='startup',rows=[row])['analysis']['startup_calculations']
    assert result['windows'][0]['status']=='matched'
    assert len(result['startups'])==1
    startup=result['startups'][0]
    assert startup['application_name']==row['application_name']
    # Explicit windows retain their input boundary, including work before the
    # first application-owned marker (the pre-migration window contract).
    assert startup['start_us']==1000000 and startup['complete_us']==1500000
    assert startup['durations_ms']['complete']==500
    assert startup['observation']['startup_discovery_basis']=='window_owned_work'
    assert startup['first_frame_endpoint']['status']=='observed'
    assert startup['first_frame_endpoint']['presentation_claim'] is False
    assert _execute(tmp_path,[source],kind='startup')['analysis']['startup_calculations']['startups']==[]


def test_window_startup_preserves_ambiguity_and_missing_submission(tmp_path):
    path=_window_startup_trace(tmp_path/'ambiguous.ftrace',second_application=True)
    row=dict(source_id='ambiguous',row=2,kind='startup',application_name='显示名称',start_ms=1000,end_ms=1500)
    result=_execute(tmp_path,[_source('ambiguous',path)],kind='startup',rows=[row])['analysis']
    assert result['startup_calculations']['startups']==[]
    resolution=result['external_frame_resolution'][0]
    assert resolution['candidate_count']==2 and resolution['reason']=='ambiguous_startups_in_window'
    path=_window_startup_trace(tmp_path/'missing.ftrace',submission=False)
    row['source_id']='missing'
    result=_execute(tmp_path,[_source('missing',path)],kind='startup',rows=[row])['analysis']['startup_calculations']
    assert result['status']=='PARTIAL' and len(result['startups'])==1
    endpoint=result['startups'][0]['first_frame_endpoint']
    assert endpoint['status']=='not_observed' and endpoint['presentation_claim'] is False
