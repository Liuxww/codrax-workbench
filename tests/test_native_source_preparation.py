"""Preparation remains IO; native identity/coverage cannot be silently weakened."""
from perfsage.vnext import native_execution as execution
import os
from pathlib import Path
import sqlite3
import struct
import subprocess
import sys
import pytest


@pytest.mark.parametrize('container',['zip','html','gzip'])
def test_container_preparation_materializes_only_bounded_payload(tmp_path,monkeypatch,container):
    import gzip,hashlib,zipfile
    from perfsage.vnext import case_working_set
    from perfsage.vnext.configuration import load_configuration
    payload=b'main-10 ( 10) [000] .... 1.000000000: print: B|10|work\nmain-10 ( 10) [000] .... 1.010000000: print: E\n'
    source=tmp_path/('input.'+container)
    formats={'zip':'zip_text_ftrace','html':'html_systrace','gzip':'gzip_text_ftrace'}
    if container=='zip':
        with zipfile.ZipFile(str(source),'w') as archive:archive.writestr('../../outside.trace',payload)
    elif container=='html':source.write_bytes(b'<script class="trace-data" type="application/text">'+payload+b'</script>')
    else:source.write_bytes(gzip.compress(payload))
    row=dict(source_id='s',path=str(source),format=formats[container],status='observed',sha256='frozen')
    monkeypatch.setattr(case_working_set,'stage_sources',lambda *args:[row])
    assets,_=execution._prepare_assets(tmp_path/'run','unit',[row],load_configuration(),lambda:False)
    assert assets[0]['format']=='text_ftrace'
    # Existing HTML adapter strips the script body's boundary newlines.
    expected=payload.strip(b'\r\n') if container=='html' else payload
    assert Path(assets[0]['path']).read_bytes()==expected
    assert (tmp_path/'run').resolve() in Path(assets[0]['path']).resolve().parents
    assert assets[0]['conversion']['payload_sha256']==hashlib.sha256(expected).hexdigest()
    assert assets[0]['adapter_caveats']==['evidence_line_numbers_reference_extracted_trace_payload']
    assert not (tmp_path/'outside.trace').exists()


def test_official_tool_identity_participates_in_checkpoint_identity(monkeypatch):
    from perfsage import trace_streamer
    current=[['export/1','tool','digest-a']]
    monkeypatch.setattr(trace_streamer,'identity',lambda config:current[0])
    manifest={'run_id':'r','sources':[{'format':'openharmony_sys'}],'config':{}}
    first=execution._request(manifest,'u','fp',{})
    current[0]=['export/1','tool','digest-b']
    second=execution._request(manifest,'u','fp',{})
    assert execution._request_identity(first)!=execution._request_identity(second)


def test_official_export_passes_raw_supplement_identity_without_python_fact_parsing(tmp_path,monkeypatch):
    from perfsage import trace_streamer
    from perfsage.vnext import case_working_set
    source={'source_id':'s','path':str(tmp_path/'source.sys'),'format':'openharmony_sys',
            'sha256':'frozen-source','status':'observed','side':'target','file_identity':[5,7]}
    monkeypatch.setattr(case_working_set,'stage_sources',lambda *args,**kwargs:[dict(source)])
    monkeypatch.setattr(trace_streamer,'executable',lambda config:tmp_path/'tool')
    monkeypatch.setattr(trace_streamer,'prepare',lambda *args,**kwargs:tmp_path/'export.db')
    monkeypatch.setattr(trace_streamer,'identity',lambda config:['export/1','tool','binary-and-config-digest'])
    assets,_=execution._prepare_assets(tmp_path,'unit',[source],{'budgets':{'max_trace_bytes':1000}},lambda:False)
    assert assets[0]['format']=='openharmony_sys_export'
    assert assets[0]['trace_streamer_identity']==['export/1','tool','binary-and-config-digest']
    assert assets[0]['source_supplement']=={key:source[key] for key in
        ('source_id','path','format','sha256','file_identity')}


def test_export_supplement_real_native_sources_and_recovery(tmp_path):
    library=os.environ.get('PERFSAGE_NATIVE_LIBRARY')
    executable=(Path(library).parent/('native_main_source_adaptation.exe' if sys.platform=='win32' else
                                    'native_main_source_adaptation')) if library else None
    if executable is None or not executable.is_file():
        pytest.skip('requires build_native.py --incremental --smoke-tests production objects')
    raw=bytearray(12);raw[0:2]=b'\x34\x12';raw[8]=2
    def segment(kind,content):raw.extend(struct.pack('<II',kind,len(content))+content)
    formats=('name: print\nID: 1\nformat:\n'
        ' field:unsigned short common_type; offset:0; size:2; signed:0;\n'
        ' field:int common_pid; offset:4; size:4; signed:1;\n'
        ' field:char buf[128]; offset:8; size:128; signed:1;\nprint fmt: ignored\n')
    formats+=('name: mm_filemap_add_to_page_cache\nID: 9\nformat:\n'
        ' field:unsigned short common_type; offset:0; size:2; signed:0;\n'
        ' field:int common_pid; offset:4; size:4; signed:1;\n'
        ' field:unsigned long i_ino; offset:8; size:8; signed:0;\n'
        ' field:dev_t s_dev; offset:16; size:8; signed:0;\n'
        ' field:unsigned int order; offset:24; size:4; signed:0;\nprint fmt: ignored\n')
    segment(1,formats.encode());segment(2,b'100 demo\n');segment(3,b'100 100\n')
    page=bytearray(4096);struct.pack_into('<Q',page,0,1000000000);page[16]=0
    cursor=17
    markers=[(101,'B|100|Choreographer#doFrame 7'),
             (1000101,'trace_event_clock_sync: realtime_ts = 1792108800000'),
             (2000101,'S|100|async-work|7'),(3000101,'F|100|async-work|7'),(50000101,'E')]
    for delta,marker in markers:
        payload=bytearray(136);struct.pack_into('<H',payload,0,1);struct.pack_into('<i',payload,4,100)
        text=marker.encode();payload[8:8+len(text)]=text
        struct.pack_into('<IH',page,cursor,delta,len(payload));page[cursor+6:cursor+6+len(payload)]=payload
        cursor+=6+((len(payload)+3)//4*4)
    payload=struct.pack('<HHiQQI',9,0,100,0xfedcba9876543210,(260<<20)|132,2)
    struct.pack_into('<IH',page,cursor,51000101,len(payload));page[cursor+6:cursor+6+len(payload)]=payload
    segment(4,page);source=tmp_path/'record_20261016080000@1.sys';source.write_bytes(raw)
    database=tmp_path/'export.db'
    with sqlite3.connect(str(database)) as db:
        db.executescript('''CREATE TABLE thread(itid,tid,name,ipid);
CREATE TABLE process(ipid,pid,name);
CREATE TABLE trace_range(start_ts,end_ts);
CREATE TABLE callstack(id,parent_id,name,ts,dur,callid,cookie,cat,argsetid);
CREATE TABLE thread_state(id,ts,dur,tid,cpu,state,arg_setid);
CREATE TABLE stat(stat_type,count);
CREATE TABLE sched_slice(id,ts,dur,itid,cpu,priority);
INSERT INTO thread VALUES(1,100,'demo',2);
INSERT INTO process VALUES(2,100,'demo');
INSERT INTO trace_range VALUES(900000000,1052000101);
INSERT INTO stat VALUES('received',5);
INSERT INTO sched_slice VALUES(0,1000000101,50000000,1,0,120);
INSERT INTO callstack VALUES(0,NULL,'Choreographer#doFrame 7',1000000101,50000000,1,NULL,NULL,NULL);
INSERT INTO thread_state VALUES(0,1000000101,50000000,100,0,'Running',NULL);
INSERT INTO thread_state VALUES(2,1050000101,2000000,100,0,'D-IO',NULL);
''')
    subprocess.run([str(executable.resolve()),str(database),str(source)],check=True)


def test_uint64_inode_native_builder_and_persistence(tmp_path):
    from test_sys_filemap import capture
    from perfsage.native_facts import NativeFacts
    path=capture(tmp_path/'uint64.sys')
    with NativeFacts.build(path) as facts:
        raw=facts.project()
        rows=raw['filemap_events']
        assert len(rows)==2 and [row['timestamp_ns'] for row in rows]==[150,160]
        assert all(row['ino'] is None and row['ino_text']=='0xfedcba9876543210' for row in rows)
        assert all(row['dev']=='260:132' and row['page_count']==4 for row in rows)
        assert all(row['source_reference']=='sys_byte_offset' and row['source_offset']>0 for row in rows)
        saved=tmp_path/'facts.psfacts';facts.save(saved)
    with NativeFacts.open(saved) as facts:
        assert facts.project()['filemap_events']==rows


def test_default_sys_preparation_never_invokes_trace_streamer(tmp_path,monkeypatch):
    from perfsage import trace_streamer
    from perfsage.vnext import case_working_set
    from perfsage.vnext.configuration import load_configuration
    from perfsage.analysis_execution_policy import deterministic_configuration
    import json
    bundled=json.loads((Path(execution.__file__).parent/'default_config.json').read_text(encoding='utf8'))
    assert bundled['trace_streamer']['enabled'] is False
    # Even an executable installed or supplied by the environment cannot
    # silently change the default parser selected by either entry point.
    tool=tmp_path/'trace_streamer';tool.write_text('unused')
    monkeypatch.setenv('PERFSAGE_TRACE_STREAMER',str(tool))
    def forbidden(*a,**k):raise AssertionError('default preparation invoked Trace Streamer')
    monkeypatch.setattr(trace_streamer,'prepare',forbidden)
    source=dict(source_id='s',path=str(tmp_path/'source.sys'),format='openharmony_sys',
                sha256='frozen',status='observed',side='target')
    monkeypatch.setattr(case_working_set,'stage_sources',lambda *a,**k:[dict(source)])
    for config in (bundled,deterministic_configuration(dict(bundled,trace_streamer=dict(enabled=True)))):
        assets,_=execution._prepare_assets(tmp_path/'run','unit',[source],config,lambda:False)
        assert assets[0]['format']=='openharmony_sys'
        assert 'source_supplement' not in assets[0]
    assert trace_streamer.executable({}) is None
    assert trace_streamer.executable(dict(enabled=True))==tool.resolve()


def test_native_console_admission_keeps_original_snapshot_untouched():
    from perfsage.analysis_execution_policy import deterministic_configuration
    original=dict(trace_streamer=dict(enabled=True,timeout_seconds=99),workers=32)
    frozen=deterministic_configuration(original)
    assert original['trace_streamer']['enabled'] is True
    assert frozen['trace_streamer']==dict(enabled=False,timeout_seconds=99)
    assert frozen['workers']==32
