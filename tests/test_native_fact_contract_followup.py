"""Focused parse/fact-contract checks for the C++ SYS fact builder."""
import ctypes
import hashlib
import struct

import pytest

from perfsage.sys_trace import FILE_HEADER, SEGMENT_HEADER, PAGE_HEADER, EVENT_HEADER, PAGE_SIZE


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












