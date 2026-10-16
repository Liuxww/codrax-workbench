"""Real native parser witnesses: skip unused payloads, preserve complete facts."""
import hashlib
import re
from pathlib import Path

import pytest
from perfsage.native_facts import NativeFacts
from perfsage.trace_pipeline_vnext import snapshot as oracle_snapshot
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


def test_unused_events_keep_identity_clock_scheduler_and_all_facts(tmp_path):
    rows=[(0,'vendor_unused',99,dict(blob='unneeded payload',value=42)),*events(),
          (37_000_000,'vendor_unused',1,dict(blob='another payload',value=-42)),
          (38_000_000,'vendor_unused',99,dict(blob='tail',value=0))]
    path=capture(tmp_path/'extra.sys',rows)
    reference=oracle_snapshot(path,hashlib.sha256(path.read_bytes()).hexdigest(),dict(lexer_backend='python'))
    with NativeFacts.build(path) as parsed:
        assert clean(parsed.project())==clean(reference)
        audit=parsed.decode_statistics()
        assert audit['schema']=='analysis-event-payloads/1'
        assert audit['records_scanned']==len(rows)
        assert audit['header_only_attempts']==3
        assert audit['header_only_by_event']=={'vendor_unused':3}
        assert audit['payload_attempts']==len(rows)-3
        parsed.save(tmp_path/'facts.psfacts')
    with NativeFacts.open(tmp_path/'facts.psfacts') as restored:
        assert clean(restored.project())==clean(reference)
        assert restored.decode_statistics()=={'status':'not_recorded'}


def test_unused_payload_still_enforces_record_budget(tmp_path):
    path=capture(tmp_path/'large.sys',[(0,'unused',99,dict(blob='x'*100))])
    with pytest.raises(ValueError,match='decoded event exceeds record budget'):
        NativeFacts.build(path,max_line_bytes=10)


def test_unregistered_malformed_fields_do_not_create_lifecycle_or_complete_facts(tmp_path):
    path=capture(tmp_path/'bad.sys',[(0,'unused',99,dict(blob='bad')),
        (1_000_000,'print',1,dict(buf='B|1|work')),(2_000_000,'print',1,dict(buf='E'))])
    replace_format(path,b'field:char blob; offset:8;',b'field:char blob; offset:999;')
    with NativeFacts.build(path) as parsed:
        raw=parsed.project()
        assert raw['quality_issue_count']==1
        assert raw['quality'][0]['reason']=='malformed_hitrace_event_payload_skipped'
        assert raw['event_count']==2
        assert '99' not in raw['thread_lifecycles']
        assert raw['first_ns']==1_001_000_000
        assert parsed.decode_statistics()['header_only_attempts']==1


def test_runtime_present_adapter_promotes_its_payload(tmp_path):
    path=capture(tmp_path/'present.sys',[(0,'custom_present',99,dict(display_id='main',active_sequence='1'))])
    with NativeFacts.build(path,present_fence_adapter=dict(event_names=['custom_present'])) as parsed:
        assert parsed.decode_statistics()['header_only_attempts']==0
        assert len(parsed.project()['present_signals'])==1


def test_fact_payload_consumers_must_be_registered():
    root=Path(__file__).resolve().parents[1]/'native'
    source=(root/'fact_store.cpp').read_text(encoding='utf-8')
    body=source.split('void Builder::event(Event& e){',1)[1].split('void Builder::finish(',1)[0]
    consumers=set(re.findall(r'\bk=="([^"]+)"',body))
    registry=(root/'event_decode_registry.h').read_text(encoding='utf-8')
    registered=set(re.findall(r'\{"([^"]+)"\s*,',registry))
    assert consumers<=registered,sorted(consumers-registered)
    decoder=(root/'sys_decoder.cpp').read_text(encoding='utf-8')
    # The later supplemental gate must consume the compiled registry plan too;
    # a second literal list would silently discard newly registered events.
    gate=decoder.split('const bool metadata_event=',1)[1].split(';',1)[0]
    assert 'decode_plan.supplement' in gate
    assert 'e.kind==' not in gate
