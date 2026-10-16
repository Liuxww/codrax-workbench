"""Focused parse/fact-contract checks for the C++ SYS fact builder."""
import ctypes
import hashlib
import struct

import pytest

from perfsage.native_facts import NativeFacts, snapshot as native_snapshot
from perfsage.sys_trace import FILE_HEADER, SEGMENT_HEADER, PAGE_HEADER, EVENT_HEADER, PAGE_SIZE
from perfsage.trace_pipeline_vnext import snapshot as reference_snapshot


def _trace(path, events, *, base=1_000_000_000, bad_offsets=None, format_suffix=b"",
           names=None, processes=None, event_ids=None, raw_event_ids=None):
    schemas = {}
    for _, kind, _, fields in events:
        schema = schemas.setdefault(kind, {})
        for name, value in fields.items():
            kind_name = "char" if isinstance(value, (str, bytes)) else "int"
            if name in schema:
                assert schema[name] == kind_name
            schema[name] = kind_name

    formats, layouts = [], {}
    for default_id, (name, fields) in enumerate(schemas.items(), 100):
        event_id = (event_ids or {}).get(name, default_id)
        offset, declarations, layout = 8, [
            " field:unsigned short common_type; offset:0; size:2; signed:0;",
            " field:int common_pid; offset:4; size:4; signed:1;",
        ], []
        for field_name, value_type in fields.items():
            size = 128 if value_type == "char" else 8
            declaration_offset = (bad_offsets or {}).get((name, field_name), offset)
            declarations.append(
                " field:%s %s; offset:%d; size:%d; signed:1;" %
                ("char" if value_type == "char" else "long", field_name,
                 declaration_offset, size))
            layout.append((field_name, value_type, offset, size))
            offset += size
        formats.append((
            "name: %s\nID: %d\nformat:\n%s\nprint fmt: ignored\n" %
            (name, event_id, "\n".join(declarations))).encode("utf-8"))
        layouts[name] = (event_id, layout, offset, default_id)
    if formats:
        formats[-1] += format_suffix

    pages, page = [], bytearray(PAGE_SIZE)
    position = PAGE_HEADER.size

    def flush():
        PAGE_HEADER.pack_into(page, 0, base, position - PAGE_HEADER.size, 0)
        pages.append(bytes(page))

    for delta, name, tid, fields in events:
        event_id, layout, payload_size, default_id = layouts[name]
        payload = bytearray(payload_size)
        struct.pack_into("<H2xi", payload, 0, (raw_event_ids or {}).get(name, default_id), tid)
        for field_name, value_type, offset, width in layout:
            value = fields.get(field_name, b"" if value_type == "char" else 0)
            if value_type == "char":
                raw = value.encode("utf-8") if isinstance(value, str) else value
                assert len(raw) < width
                payload[offset:offset + len(raw)] = raw
            else:
                struct.pack_into("<q", payload, offset, value)
        record_size = EVENT_HEADER.size + ((payload_size + 3) & ~3)
        if position + record_size > PAGE_SIZE:
            flush()
            page = bytearray(PAGE_SIZE)
            position = PAGE_HEADER.size
        EVENT_HEADER.pack_into(page, position, delta, len(payload))
        position += EVENT_HEADER.size
        page[position:position + len(payload)] = payload
        position += (len(payload) + 3) & ~3
    flush()
    names = names if names is not None else [(1, "main"), (2, "RenderThread"), (99, "irq")]
    processes = processes if processes is not None else [(1, 1), (2, 1), (99, 99)]
    def identity_table(rows):
        return b"".join(str(key).encode() + b" " +
                        (value if isinstance(value, bytes) else str(value).encode()) + b"\n"
                        for key, value in rows)
    segments = [
        (1, b"".join(formats)),
        (2, identity_table(names)),
        (3, identity_table(processes)),
        (4, b"".join(pages)),
    ]
    path.write_bytes(FILE_HEADER.pack(0x1234, 1, 1, 2) + b"".join(
        SEGMENT_HEADER.pack(kind, len(data)) + data for kind, data in segments))
    return path


def _clean(raw):
    return {key: value for key, value in raw.items()
            if not key.startswith("_") and key not in
            ("extractor_backend", "scheduler_backend", "marker_backend")}


def test_equal_timestamp_order_identity_and_utf8_match_reference(tmp_path):
    path = _trace(tmp_path / "equal.sys", [
        (0, "sched_switch", 1, {"prev_pid": 0, "next_pid": 1, "prev_state": "R"}),
        (1, "print", 1, {"buf": b"B|1|worker-\xff"}),
        (1, "print", 1, {"buf": b"E"}),
        (2, "sched_switch", 1, {"prev_pid": 1, "next_pid": 0, "prev_state": "S"}),
    ])
    digest = hashlib.sha256(path.read_bytes()).hexdigest()
    expected = reference_snapshot(path, digest, {"lexer_backend": "python"})
    actual = native_snapshot(path, digest, tmp_path / "facts", {"max_events": 100})
    assert _clean(actual) == _clean(expected)
    assert actual["thread_process_ids"]["1"] == 1
    assert actual["functions"]["1"][0]["name"] == "worker-�"


def test_malformed_payload_is_skipped_without_resetting_valid_facts(tmp_path):
    path = _trace(tmp_path / "bad-payload.sys", [
        (0, "sched_wakeup", 99, {"pid": 1, "success": 1}),
        (1, "trace_event_clock_sync", 1, {"realtime_ts": 1_790_000_000_000}),
    ], bad_offsets={("sched_wakeup", "pid"): 500})
    digest = hashlib.sha256(path.read_bytes()).hexdigest()
    expected = reference_snapshot(path, digest, {"lexer_backend": "python"})
    actual = native_snapshot(path, digest, tmp_path / "facts", {"max_events": 100})
    assert _clean(actual) == _clean(expected)
    assert actual["event_count"] == 1
    assert actual["wakes"] == {}


def test_identity_table_reuse_and_unreachable_format_ids_match_reference(tmp_path):
    path = _trace(tmp_path / "identity-reuse.sys", [
        (0, "print", 1, {"buf": "B|11|worker"}),
        (1, "print", 1, {"buf": "E"}),
    ], names=[(1, b"main"), (1, b"renamed-\xff")],
       processes=[(1, 10), (1, 11)])
    digest = hashlib.sha256(path.read_bytes()).hexdigest()
    expected = reference_snapshot(path, digest, {"lexer_backend": "python"})
    actual = native_snapshot(path, digest, tmp_path / "facts", {"max_events": 100})
    assert _clean(actual) == _clean(expected)
    assert actual["thread_names"]["1"] == "renamed-�"
    assert actual["thread_process_ids"]["1"] == 11

    # A 32-bit narrowing of format ID 65536 would alias raw ID 0. Python's
    # format map keeps the former unreachable; native parsing must do so too.
    alias = _trace(tmp_path / "unreachable-id.sys", [
        (0, "print", 1, {"buf": "B|1|wrong"}),
    ], event_ids={"print": 65536}, raw_event_ids={"print": 0})
    with pytest.raises(ValueError, match="no supported"):
        NativeFacts.build(alias)


def test_invalid_format_utf8_and_unrepresentable_time_fail_closed(tmp_path):
    malformed_format = _trace(tmp_path / "invalid-format.sys", [
        (0, "print", 1, {"buf": "B|1|x"}),
    ], format_suffix=b"\xff")
    with pytest.raises(ValueError, match="UTF-8"):
        NativeFacts.build(malformed_format)

    overflow_time = _trace(tmp_path / "overflow-time.sys", [
        (0, "print", 1, {"buf": "B|1|x"}),
    ], base=(1 << 63))
    with pytest.raises(ValueError, match="signed 64-bit"):
        NativeFacts.build(overflow_time)


def test_persisted_fact_checksum_and_owned_thread_context(tmp_path):
    path = _trace(tmp_path / "persist.sys", [
        (0, "sched_switch", 1, {"prev_pid": 0, "next_pid": 1, "prev_state": "R"}),
        (2, "sched_switch", 1, {"prev_pid": 1, "next_pid": 0, "prev_state": "S"}),
    ])
    with NativeFacts.build(path) as facts:
        facts_path = tmp_path / "facts.psfacts"
        facts.save(facts_path)
        thread = facts.thread(1)
    with NativeFacts.open(facts_path) as reopened:
        assert reopened.project()["event_count"] == 2
    assert thread.query([(1_000_000_000, 1_000_000_003)]).totals[0, 0] > 0

    # Existing v2 artifacts remain readable, but are explicitly legacy and
    # cannot prove byte integrity because they have no checksum footer.
    saved = facts_path.read_bytes()
    legacy = tmp_path / "legacy-v2.psfacts"
    payload=saved[8:-8]
    if struct.unpack("=Q",saved[:8])[0]==0x34544341465350:
        # V4 adds three typed resource sections. This fixture has none; an
        # actual V2 payload must omit their empty count words as well.
        assert payload[-24:]==b'\0'*24
        payload=payload[:-24]
    legacy.write_bytes(struct.pack("=Q", 0x32544341465350) + payload)
    with NativeFacts.open(legacy) as reopened:
        assert reopened.project()["event_count"] == 2

    damaged = bytearray(facts_path.read_bytes())
    damaged[-9] ^= 0x01  # Change payload, leave the stored checksum untouched.
    facts_path.write_bytes(damaged)
    with pytest.raises(ValueError, match="integrity"):
        NativeFacts.open(facts_path)


def test_cancelled_fact_build_releases_output_and_rejects_partial_store(tmp_path):
    path = _trace(tmp_path / "cancel.sys", [
        (0, "print", 1, {"buf": "B|1|x"}),
    ])
    flag = ctypes.c_uint32(1)
    with pytest.raises(ValueError, match="cancelled"):
        NativeFacts.build(path, cancelled=flag)
