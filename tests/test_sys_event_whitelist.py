"""Real native parser witnesses: skip unused payloads, preserve complete facts."""
import hashlib
import re
from pathlib import Path

import pytest
from test_sys_native_facts import capture,events,clean
from perfsage.sys_trace import FILE_HEADER,SEGMENT_HEADER


def replace_format(path,before,after):
    raw=path.read_bytes();out=bytearray(raw[:FILE_HEADER.size]);position=FILE_HEADER.size;changed=False
    while position<len(raw):
        kind,size=SEGMENT_HEADER.unpack_from(raw,position);position+=SEGMENT_HEADER.size
        payload=raw[position:position+size];position+=size
        if kind==1 and before in payload:payload=payload.replace(before,after);changed=True
        out.extend(SEGMENT_HEADER.pack(kind,len(payload)));out.extend(payload)
    assert changed
    path.write_bytes(out)










def test_fact_payload_consumers_must_be_registered():
    root=Path(__file__).resolve().parents[1]/'native'
    source=(root/'fact_store.cpp').read_text(encoding='utf-8')
    body=source.split('void Builder::event(',1)[1].split('void Builder::finish(',1)[0]
    consumers=set(re.findall(r'\bk=="([^"]+)"',body))
    assert consumers, 'no event consumers found in Builder::event'
    registry=(root/'event_decode_registry.h').read_text(encoding='utf-8')
    registered=set(re.findall(r'\{"([^"]+)"\s*,',registry))
    assert consumers<=registered,sorted(consumers-registered)
    decoder=(root/'sys_decoder.cpp').read_text(encoding='utf-8')
    # The later supplemental gate must consume the compiled registry plan too;
    # a second literal list would silently discard newly registered events.
    gate=decoder.split('const bool metadata_event=',1)[1].split(';',1)[0]
    assert 'decode_plan.supplement' in gate
    assert 'e.kind==' not in gate
