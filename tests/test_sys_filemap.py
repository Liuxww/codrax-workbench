"""Native selective decoding and the actual official adapter transport."""
import sqlite3
import struct

import pytest

from perfsage.sys_trace import FILE_HEADER,SEGMENT_HEADER,PAGE_HEADER,EVENT_HEADER,PAGE_SIZE,SysTraceError
from perfsage.sys_filemap import extract,write_database
from perfsage.trace_streamer import TraceStreamerIndex,discovery
from perfsage.trace_pipeline_vnext import _read_compact_query_facts
from test_trace_streamer import database


def capture(path,*,malformed=False,missing=False):
    fields=[('unsigned short','common_type',0,2,0),('int','common_pid',4,4,1),
            ('unsigned long','i_ino',8,8,0),('dev_t','s_dev',16,8,0),('unsigned int','order',24,4,0)]
    if missing:fields=[f for f in fields if f[1]!='s_dev']
    fmt='name: mm_filemap_add_to_page_cache\nID: 9\nformat:\n'
    fmt+=''.join(' field:%s %s; offset:%d; size:%d; signed:%d;\n'%f for f in fields)+'print fmt: ignored\n'
    pages=[]
    for cpu,base,delta in ((1,100,60),(0,100,50)):
        page=bytearray(PAGE_SIZE);PAGE_HEADER.pack_into(page,0,base,0,cpu)
        data=struct.pack('<HHiQQI',9,0,500,0xfedcba9876543210,(260<<20)|132,2)
        if malformed and cpu==1:data=data[:18]
        cursor=PAGE_HEADER.size
        EVENT_HEADER.pack_into(page,cursor,delta,len(data));cursor+=EVENT_HEADER.size
        page[cursor:cursor+len(data)]=data;pages.append(page)
    segments=[(1,fmt.encode()),(4,b''.join(pages))]
    path.write_bytes(FILE_HEADER.pack(0x1234,1,1,4)+b''.join(SEGMENT_HEADER.pack(k,len(v))+v for k,v in segments))
    return path


def test_numeric_identity_order_and_original_byte_references(tmp_path):
    rows,meta=extract(capture(tmp_path/'x.sys'))
    assert [r[1] for r in rows]==[150,160]
    assert [r[3] for r in rows]==[0,1]
    assert all(r[2]==500 and r[4:] == ('260:132','0xfedcba9876543210',2) for r in rows)
    assert all(r[0]>FILE_HEADER.size and r[0]<8192 for r in rows)
    assert meta['scanned_events']==2 and meta['malformed_events']==0


def test_malformed_payload_is_diagnosed_without_losing_valid_rows(tmp_path):
    rows,meta=extract(capture(tmp_path/'x.sys',malformed=True))
    assert len(rows)==1 and meta['malformed_events']==1


@pytest.mark.parametrize('kwargs,message',[({'max_rows':1},'row budget'),({'max_events':1},'event budget')])
def test_budgets_fail_explicitly_without_partial_facts(tmp_path,kwargs,message):
    with pytest.raises(SysTraceError,match=message):extract(capture(tmp_path/'x.sys'),**kwargs)


def test_missing_identity_schema_is_not_guessed(tmp_path):
    with pytest.raises(SysTraceError,match='lacks pid/dev/ino'):
        extract(capture(tmp_path/'x.sys',missing=True))


def test_optional_failure_rolls_back_partial_supplement_not_official_facts(tmp_path,monkeypatch,caplog):
    from perfsage import sys_filemap
    with sqlite3.connect(':memory:') as db:
        db.execute('CREATE TABLE official(value)');db.execute('INSERT INTO official VALUES(1)')
        def failed(source,database):
            database.execute('CREATE TABLE perfsage_filemap(partial)')
            raise SysTraceError('filemap row budget exceeded')
        monkeypatch.setattr(sys_filemap,'write_database',failed)
        diagnostics=sys_filemap.supplement_database(tmp_path/'x.sys',db)
        assert diagnostics['status']=='unavailable'
        assert db.execute('SELECT * FROM official').fetchall()==[(1,)]
        assert not db.execute("SELECT 1 FROM sqlite_master WHERE name='perfsage_filemap'").fetchone()
        assert db.execute('SELECT value FROM perfsage_filemap_meta').fetchone()[0]=='filemap row budget exceeded'
    assert 'filemap row budget exceeded' in caplog.text


def test_official_query_hydrates_native_filemap_and_half_open_end(database,tmp_path):
    path=capture(tmp_path/'x.sys')
    with sqlite3.connect(str(database)) as db:write_database(path,db)
    raw=discovery(database)
    assert raw['fact_capabilities']['filemap']=='available_when_recorded'
    with TraceStreamerIndex(database,[(150,160)]) as index:
        events=[r for r in index.iter_fact_events() if r['event']=='__filemap']
        assert len(events)==1 and events[0]['timestamp_ns']==150
        assert not any(r['event']=='__filemap' for r in index.iter_resource_events())
    facts=_read_compact_query_facts(raw,[(100,200)])
    assert len(facts['filemap_events'])==2
    assert facts['filemap_events'][0]['ino_text']=='0xfedcba9876543210'
    assert facts['filemap_events'][0]['page_count']==4
    assert facts['filemap_events'][0]['source_reference']=='sys_byte_offset'
