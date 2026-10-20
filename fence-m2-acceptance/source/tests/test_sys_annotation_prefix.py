"""Annotation JSON prefixes never replace or shift original binary evidence."""
import hashlib
import json
import struct
import pytest
from perfsage.sys_trace import probe,event_time_bounds_ns,iter_event_records,SysTraceError,FILE_HEADER,SEGMENT_HEADER
from test_sys_trace import write_sys
from test_native_parallel_1_sources_scopes import _execute,_source,_make_binary_sys


@pytest.mark.parametrize('prefix',[
    b'xxxxJSON'+json.dumps({'marks':[{'time':1000,'text':'annotation'}]}).encode()+b'\n',
    b'xxxxJSON\xff\x00'+b'x'*65536,
    b'xxxxJSON'+FILE_HEADER.pack(0x1234,1,1,2)+SEGMENT_HEADER.pack(99,0)+b'broken\n',
],ids=['json','binary-padding','false-header'])
def test_import_bounds_and_both_decoders_delegate_prefix_recognition(tmp_path,prefix):
    normal=write_sys(tmp_path/'normal.sys');marked=tmp_path/'marked.sys'
    marked.write_bytes(prefix+normal.read_bytes())
    before=hashlib.sha256(marked.read_bytes()).hexdigest()
    assert probe(marked)['annotation_prefix_bytes']==len(prefix)
    assert event_time_bounds_ns(marked)==event_time_bounds_ns(normal)
    expected=list(iter_event_records(normal))
    assert list(iter_event_records(marked))==expected
    assert list(iter_event_records(marked,backend='cpp'))==expected
    assert hashlib.sha256(marked.read_bytes()).hexdigest()==before


def test_production_native_unit_analyzes_prefixed_binary_with_same_facts(tmp_path):
    normal=_make_binary_sys(tmp_path/'normal.sys')
    marked=tmp_path/'marked.sys';marked.write_bytes(b'xxxxJSON{"marks":[]}\n'+normal.read_bytes())
    outputs=[]
    for label,path in [('normal',normal),('marked',marked)]:
        result=_execute(tmp_path/label,[_source('same',path,format='openharmony_sys')])
        analysis=result['analysis']
        assert analysis['sources'][0]['status']=='observed'
        outputs.append(analysis)
    assert outputs[0]['metrics']==outputs[1]['metrics']
    a=outputs[0]['findings'][0];b=outputs[1]['findings'][0]
    for field in ('states_ns','unknown_ns','functions','start_ns','end_ns'):
        assert a[field]==b[field]
    for field in ('mechanism','status','impact_duration_ns'):
        assert a['primary_conclusion'][field]==b['primary_conclusion'][field]


@pytest.mark.parametrize('payload',[
    b'xxxxJSON{"marks":[]}\n',
    b'xxxxJSON'+FILE_HEADER.pack(0x1234,1,1,2)+SEGMENT_HEADER.pack(1,0),
],ids=['json-only','incomplete-container'])
def test_incomplete_or_false_embedded_header_is_rejected(tmp_path,payload):
    path=tmp_path/'invalid.sys';path.write_bytes(payload)
    with pytest.raises(SysTraceError):probe(path)


def test_valid_header_corruption_is_not_hidden_by_embedded_capture(tmp_path):
    valid=write_sys(tmp_path/'valid.sys').read_bytes()
    corrupt=FILE_HEADER.pack(0x1234,1,1,2)+SEGMENT_HEADER.pack(1,2**32-1)+valid
    path=tmp_path/'corrupt.sys';path.write_bytes(corrupt)
    with pytest.raises(SysTraceError):probe(path)


def test_unknown_leading_section_is_skipped_without_a_prefix(tmp_path):
    path=write_sys(tmp_path/'extended.sys');original=path.read_bytes()
    path.write_bytes(original[:12]+SEGMENT_HEADER.pack(33,7)+b'\xffJSON\x00\xfe'+original[12:])
    assert 'annotation_prefix_bytes' not in probe(path)
    assert len(list(iter_event_records(path,backend='cpp')))==2


def test_filemap_references_keep_original_source_byte_offsets(tmp_path):
    from test_sys_filemap import capture
    from perfsage.sys_filemap import extract
    normal=capture(tmp_path/'normal.sys');marked=tmp_path/'marked.sys'
    prefix=b'xxxxJSON{"marks":[]}\n'
    marked.write_bytes(prefix+normal.read_bytes())
    baseline,_=extract(normal);rows,_=extract(marked)
    assert [r[1:] for r in rows]==[r[1:] for r in baseline]
    assert [r[0] for r in rows]==[r[0]+len(prefix) for r in baseline]
