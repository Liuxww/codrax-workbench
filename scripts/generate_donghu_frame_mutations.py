"""Build rich root-cause fixtures by mutating a real donghu.ftrace frame.

Unlike ``generate_donghu_root_cause_corpus.py`` (small unit fixtures), this
script keeps the original frame's surrounding scheduler, binder, render,
frequency, IRQ, file-cache and marker events.  A variant is made by stretching
one real interval and, where necessary, changing only the state evidence that
the scenario is intended to exercise.

The generated corpus is intentionally written below ``outputs``: each fixture
contains thousands of real events and is an integration/effect corpus rather
than a source-controlled unit-test fixture.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable


MAIN_TID = 17267
FRAME_NAME = "Choreographer#doFrame 641508"
FRAME_START_NS = 13_762_937_471_000
FRAME_END_NS = 13_762_973_498_000
WINDOW_START_NS = FRAME_START_NS - 8_000_000
WINDOW_END_NS = FRAME_END_NS + 8_000_000
LONG_DELAY_NS = 120_000_000
TS_RE = re.compile(r"(?P<prefix>\s)(?P<sec>\d+)\.(?P<usec>\d{6})(?P<suffix>:)")


@dataclass
class Event:
    timestamp_ns: int
    order: float
    line: str


@dataclass
class Mutation:
    name: str
    expected: str
    nested: str | None = None
    io_name: str | None = None
    warps: list[tuple[int, int]] = field(default_factory=list)
    inject: list[Event] = field(default_factory=list)
    replace: Callable[[Event], Event | None] | None = None
    query_start_ns: int = FRAME_START_NS
    query_end_ns: int = FRAME_END_NS
    note: str = ""


def _timestamp_ns(line: str) -> int | None:
    match = TS_RE.search(line)
    if not match:
        return None
    return int(match.group("sec")) * 1_000_000_000 + int(match.group("usec")) * 1_000


def _rewrite_timestamp(line: str, timestamp_ns: int) -> str:
    seconds, remainder = divmod(timestamp_ns, 1_000_000_000)
    usec = remainder // 1_000
    return TS_RE.sub(lambda m: f"{m.group('prefix')}{seconds}.{usec:06d}{m.group('suffix')}", line, count=1)


def _line(timestamp_ns: int, comm: str, tid: int, tgid: int, cpu: int, event: str, body: str) -> str:
    seconds, remainder = divmod(timestamp_ns, 1_000_000_000)
    return (
        f"{comm:>20}-{tid:<5d} ({tgid:5d}) [{cpu:03d}] .... "
        f"{seconds}.{remainder // 1_000:06d}: {event}: {body}\n"
    )


def _event(ts: int, order: float, comm: str, tid: int, tgid: int, cpu: int, event: str, body: str) -> Event:
    return Event(ts, order, _line(ts, comm, tid, tgid, cpu, event, body))


def _shift(timestamp_ns: int, warps: list[tuple[int, int]]) -> int:
    return timestamp_ns + sum(delay for pivot, delay in warps if timestamp_ns > pivot)


def _read_window(source: Path) -> list[Event]:
    events: list[Event] = []
    for order, line in enumerate(source.open(encoding="utf-8", errors="replace")):
        timestamp_ns = _timestamp_ns(line)
        if timestamp_ns is not None and WINDOW_START_NS <= timestamp_ns <= WINDOW_END_NS:
            events.append(Event(timestamp_ns, float(order), line))
    if not any(FRAME_NAME in event.line for event in events):
        raise ValueError(f"source window does not contain {FRAME_NAME!r}")
    return events


def _frequency_events(pivot: int, cpu: int = 12) -> list[Event]:
    return [
        _event(pivot - 2_000, -2.0, "tppmgr-sched-in", 4776, 2, cpu, "cpu_frequency", f"state=900000 cpu_id={cpu}"),
        _event(pivot - 1_000, -1.0, "tppmgr-sched-in", 4776, 2, cpu, "cpu_frequency_limits", f"min=400000 max=2750000 cpu_id={cpu}"),
    ]


def _filemap_events(pivot: int, comm: str, tid: int, tgid: int, cpu: int,
                    identities: list[tuple[int, int]], base_offset_ns: int) -> list[Event]:
    """Create several raw dev/ino identities with a deterministic long tail."""
    events=[];sequence=0
    for ino,count in identities:
        for occurrence in range(count):
            events.append(_event(
                pivot + base_offset_ns + sequence * 1_000,
                -6.0 + sequence / 100.0,comm,tid,tgid,cpu,
                "mm_filemap_add_to_page_cache",
                "dev 260:132 ino 0x%x page=0xffffff pfn=%d ofs=%d" %
                (ino,3_565_147 + sequence,1_335_934_976 + sequence * 4096)))
            sequence+=1
    return events


def _main_d_replacement(event: Event) -> Event | None:
    # The selected real interval is woken by udk-irq and therefore classified
    # as IO.  For the D/lock variant only, replace that one waker identity with
    # a non-IRQ lock owner while preserving the original timing and payload.
    if event.timestamp_ns == 13_762_947_538_000 and "sched_switch:" in event.line and "prev_pid=17267" in event.line:
        return Event(event.timestamp_ns, event.order, event.line.replace("prev_state=S", "prev_state=D"))
    if event.timestamp_ns == 13_762_948_186_000 and "sched_wakeup:" in event.line and "pid=17267" in event.line:
        line = re.sub(r"udk-irq-12-\d+", "LockOwner-46001", event.line)
        line = re.sub(r"\(\s*2\)", "(17267)", line, count=1)
        return Event(event.timestamp_ns, event.order, line)
    if event.timestamp_ns == 13_762_948_186_000 and "sched_blocked_reason:" in event.line and "pid=17267" in event.line:
        line = re.sub(r"iowait=\d+", "iowait=0", event.line)
        line = re.sub(r"caller=\S+", "caller=mutex_lock_slowpath+0x20/0x80", line)
        return Event(event.timestamp_ns, event.order, line)
    return event


def _sleep_state_overlay(kind: str, pivot: int, original_wake: int) -> tuple[list[Event], Callable[[Event], Event | None] | None]:
    """Overlay the real direct waker (binder:227_4, tid 10625) state."""
    blocker = 10625
    deep = 46002
    hog = 46003
    events: list[Event] = []
    replace = None
    if kind == "priority":
        events.extend([
            _event(pivot, -5.0, "binder:227_4", blocker, 227, 12, "sched_switch",
                   "prev_comm=binder:227_4 prev_pid=10625 prev_prio=130 prev_state=R ==> next_comm=cpu-hog next_pid=46003 next_prio=40"),
            _event(original_wake - 2_000, -4.0, "cpu-hog", hog, 2, 12, "sched_switch",
                   "prev_comm=cpu-hog prev_pid=46003 prev_prio=40 prev_state=R ==> next_comm=binder:227_4 next_pid=10625 next_prio=130"),
        ])
    elif kind in {"lock", "io"}:
        caller = "rwsem_down_read_slowpath+0x18/0x90" if kind == "lock" else "io_schedule_timeout+0x18/0x90"
        events.extend([
            _event(pivot, -5.0, "binder:227_4", blocker, 227, 12, "sched_switch",
                   "prev_comm=binder:227_4 prev_pid=10625 prev_prio=53 prev_state=D ==> next_comm=tppmgr-idle-12 next_pid=0 next_prio=-2"),
            _event(pivot + 1_000, -4.9, "DependencySource", deep, 2, 11, "sched_blocked_reason",
                   f"pid=10625 iowait={1 if kind == 'io' else 0} caller={caller} delay=120000"),
            _event(original_wake - 4_000, -4.0, "DependencySource", deep, 2, 11, "sched_wakeup",
                   "comm=binder:227_4 pid=10625 prio=53 target_cpu=012 success=1"),
            _event(original_wake - 2_000, -3.0, "tppmgr-idle-12", 0, 2, 12, "sched_switch",
                   "prev_comm=tppmgr-idle-12 prev_pid=0 prev_prio=-2 prev_state=R+ ==> next_comm=binder:227_4 next_pid=10625 next_prio=53"),
        ])
        if kind == "io":
            events.extend(_filemap_events(
                pivot,"binder:227_4",blocker,227,12,
                [(0xABC,5),(0xABD,3),(0xABE,2)],10_000))
    elif kind == "indirect":
        events.extend([
            _event(pivot, -5.0, "binder:227_4", blocker, 227, 12, "print", "B|227|waitForStorage"),
            _event(pivot + 1_000, -4.9, "binder:227_4", blocker, 227, 12, "sched_switch",
                   "prev_comm=binder:227_4 prev_pid=10625 prev_prio=53 prev_state=S ==> next_comm=StorageWorker next_pid=46002 next_prio=53"),
            _event(pivot + 2_000, -4.8, "StorageWorker", deep, 227, 12, "print", "B|227|ReadMetadata"),
            _event(original_wake - 6_000, -4.0, "StorageWorker", deep, 227, 12, "print", "E|227"),
            _event(original_wake - 5_000, -3.9, "StorageWorker", deep, 227, 12, "sched_wakeup",
                   "comm=binder:227_4 pid=10625 prio=53 target_cpu=012 success=1"),
            _event(original_wake - 3_000, -3.0, "StorageWorker", deep, 227, 12, "sched_switch",
                   "prev_comm=StorageWorker prev_pid=46002 prev_prio=53 prev_state=R ==> next_comm=binder:227_4 next_pid=10625 next_prio=53"),
            _event(original_wake - 2_000, -2.0, "binder:227_4", blocker, 227, 12, "print", "E|227"),
        ])
    return events, replace


def _mutations() -> list[Mutation]:
    running_pivot = 13_762_942_000_000
    runnable_pivot = 13_762_940_040_000
    io_pivot = 13_762_947_700_000
    sleep_pivot = 13_762_937_560_000
    sleep_wake = 13_762_937_595_000
    variants = [
        Mutation("running_supply_real", "cpu_supply", warps=[(running_pivot, LONG_DELAY_NS)],
                 inject=_frequency_events(running_pivot), note="stretch a real main-thread Running slice under a low CPU frequency"),
        Mutation("running_high_load_real", "function_load", warps=[(running_pivot, LONG_DELAY_NS)],
                 note="stretch a real main-thread Running slice and preserve its real nested function stack"),
        Mutation("runnable_priority_real", "priority_insufficiency", warps=[(runnable_pivot, LONG_DELAY_NS)],
                 note="stretch a real main-thread Runnable slice at its observed scheduler priority"),
        Mutation("d_lock_real", "lock_contention", warps=[(io_pivot, LONG_DELAY_NS)], replace=_main_d_replacement,
                 inject=[_event(13_762_947_539_000, -6.0, "LockOwner", 46001, MAIN_TID, 11,
                                "sched_blocked_reason",
                                "pid=17267 iowait=0 caller=mutex_lock_slowpath+0x20/0x80 delay=120000")],
                 note="reuse a real blocked slice but replace its IRQ wake evidence with a lock-owner wake"),
        Mutation("io_file_real", "io_blocking", warps=[(io_pivot, LONG_DELAY_NS)],
                 inject=_filemap_events(io_pivot,".ugc.aweme.lite",MAIN_TID,MAIN_TID,12,
                                        [(0x259FF,5),(0x26000,3),(0x26001,2)],1_000),
                 note="stretch a real udk-irq IO wait and retain/inject its file-cache identity"),
    ]
    for name, nested, kind, io_name in [
        ("sleep_direct_high_load_real", "function_load", "running", None),
        ("sleep_supply_real", "cpu_supply", "supply", None),
        ("sleep_priority_real", "priority_insufficiency", "priority", None),
        ("sleep_lock_real", "lock_contention", "lock", None),
        ("sleep_io_real", "io_blocking", "io", None),
        ("sleep_indirect_exclusive_real", "function_load", "indirect", None),
    ]:
        inject: list[Event] = []
        if kind == "supply":
            inject.extend(_frequency_events(sleep_pivot))
        if kind in {"priority", "lock", "io", "indirect"}:
            overlay, _ = _sleep_state_overlay(kind, sleep_pivot, sleep_wake)
            inject.extend(overlay)
        variants.append(Mutation(name, "sleep_dependency", nested=nested, io_name=io_name,
            warps=[(sleep_pivot, LONG_DELAY_NS)], inject=inject,
            note=f"stretch the real binder:227_4 wake dependency and exercise nested {nested}"))
    variants.extend([
        Mutation("sleep_multi_real", "sleep_dependency", nested="cpu_supply",
                 warps=[(13_762_937_560_000, 45_000_000), (13_762_950_690_000, 45_000_000),
                        (13_762_951_400_000, 45_000_000)],
                 inject=(
                     _frequency_events(13_762_937_560_000)
                     + _frequency_events(13_762_950_690_000)
                     + _frequency_events(13_762_951_400_000)
                 ),
                 note="stretch three distinct real main-thread Sleep intervals and preserve low-supply evidence for the dominant blocker"),
        Mutation("sleep_short_ignored_real", "function_load", query_start_ns=13_762_937_470_000,
                 query_end_ns=13_762_937_700_000,
                 note="retain the original 68us Sleep to prove sub-100us waits are ignored"),
    ])
    return variants


def _write_variant(
    base_events: list[Event], mutation: Mutation, output: Path, source_hash: str, vsync_id: int
) -> dict:
    events: list[Event] = []
    for event in base_events:
        candidate = mutation.replace(event) if mutation.replace else event
        if candidate is not None:
            events.append(candidate)
    events.extend(mutation.inject)
    events.sort(key=lambda row: (row.timestamp_ns, row.order))
    rendered = []
    for event in events:
        shifted = _shift(event.timestamp_ns, mutation.warps)
        line = event.line.replace(
            "Choreographer#onVsync 641508", f"Choreographer#onVsync {vsync_id}"
        ).replace(
            "Choreographer#doFrame 641508", f"Choreographer#doFrame {vsync_id}"
        )
        rendered.append(_rewrite_timestamp(line, shifted))
    path = output / f"{mutation.name}.ftrace"
    header = [
        "# PerfSage real-frame mutation corpus\n",
        f"# source=donghu.ftrace source_sha256={source_hash}\n",
        f"# source_frame={FRAME_NAME} source_window_ns={WINDOW_START_NS}:{WINDOW_END_NS}\n",
        f"# mutation={mutation.note}\n",
    ]
    path.write_text("".join(header + rendered), encoding="utf-8")
    return {
        "name": mutation.name,
        "path": path.name,
        "thread_id": MAIN_TID,
        "start_time_us": _shift(mutation.query_start_ns, mutation.warps) // 1_000,
        "end_time_us": _shift(mutation.query_end_ns, mutation.warps) // 1_000,
        "io_name": mutation.io_name,
        "expected_mechanism": mutation.expected,
        "expected_nested_mechanism": mutation.nested,
        "source_frame": FRAME_NAME,
        "generated_vsync_id": vsync_id,
        "mutation": mutation.note,
        "event_count": len(events),
    }


def generate(source: str | Path, output: str | Path) -> Path:
    source = Path(source)
    output = Path(output)
    output.mkdir(parents=True, exist_ok=True)
    source_hash = hashlib.sha256(source.read_bytes()).hexdigest()
    base_events = _read_window(source)
    records = [
        _write_variant(base_events, mutation, output, source_hash, 741_501 + index)
        for index, mutation in enumerate(_mutations())
    ]
    manifest = {
        "schema": "perfsage-real-frame-mutation-corpus/1",
        "source_trace": str(source.resolve()),
        "source_sha256": source_hash,
        "source_frame": FRAME_NAME,
        "source_frame_start_ns": FRAME_START_NS,
        "source_frame_end_ns": FRAME_END_NS,
        "source_event_count": len(base_events),
        "analysis_policy": {
            "supply_threshold_ms": 100,
            "sleep_supply_ratio_threshold": 0.6,
            "low_priority_threshold": 50,
            "low_priority_min_duration_ms": 0,
            "low_priority_min_runnable_ratio": 0,
            "function_load_min_duration_ms": 0,
            "function_load_min_running_ratio": 0,
            "sleep_wakeup_min_duration_us": 100,
        },
        "records": records,
    }
    manifest_path = output / "manifest.json"
    manifest_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
    config = {
        "thresholds": {
            "supply_threshold_ms": 100,
            "sleep_supply_ratio_threshold": 0.6,
            "low_priority_threshold": 50,
            "low_priority_min_duration_ms": 0,
            "low_priority_min_runnable_ratio": 0,
            "function_load_min_duration_ms": 0,
            "function_load_min_running_ratio": 0,
            "sleep_wakeup_min_duration_us": 100,
        },
        "io_conversion": {"enabled": False},
    }
    config_path = output / "analysis_config.json"
    config_path.write_text(json.dumps(config, ensure_ascii=False, indent=2), encoding="utf-8")
    rows = [
        "# donghu.ftrace 真实帧变体用例\n\n",
        f"- 原始帧：`{FRAME_NAME}`（线程 `{MAIN_TID}`）\n",
        f"- 原始窗口事件数：`{len(base_events)}`\n",
        f"- 原始窗口：`{WINDOW_START_NS}` ～ `{WINDOW_END_NS}` ns\n",
        "- 构造原则：保留窗口内全部真实事件，只拉伸目标时间片，并按场景补充最少量证据。\n\n",
        "| 用例 | VSYNC ID | 预期根因 | Sleep 内层根因 | 事件数 | 定向改造 |\n",
        "|---|---:|---|---|---:|---|\n",
    ]
    for record in records:
        rows.append(
            f"| `{record['name']}` | `{record['generated_vsync_id']}` | `{record['expected_mechanism']}` | "
            f"`{record.get('expected_nested_mechanism') or '-'}` | {record['event_count']} | "
            f"{record['mutation']} |\n"
        )
    rows.extend([
        "\n## 重新生成与校验\n\n",
        "```powershell\n",
        "python scripts/generate_donghu_frame_mutations.py\n",
        "python scripts/verify_donghu_root_cause_corpus.py outputs/donghu_frame_mutations/manifest.json --output outputs/donghu_frame_mutations/verification.json\n",
        "REM 正式入口运行时必须带上本目录 analysis_config.json，才能启用同一组阈值和 IO 映射。\n",
        "```\n",
    ])
    (output / "README.md").write_text("".join(rows), encoding="utf-8")
    return manifest_path


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", default=r"F:\codrax\codrax\eval\fixtures\real_traces\donghu.ftrace")
    parser.add_argument("--output", default=r"outputs\donghu_frame_mutations")
    args = parser.parse_args()
    print(generate(args.source, args.output))


if __name__ == "__main__":
    main()
