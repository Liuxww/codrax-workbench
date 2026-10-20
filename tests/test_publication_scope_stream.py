"""Read-only scope projection is equivalent to expanded logical result DFS."""
from copy import deepcopy
import hashlib
import json
from pathlib import Path
import time

import pytest

from perfsage.vnext.result_store import ResultReader,read_result,write_result,SCHEMA,STORAGE,POOL,INDEX,FOOTER
from perfsage.workbench.artifacts import _scope_index


PATHS={'/saved/目标 capture.sys','/saved/base.sys'}


def scope(start=10,**extra):
    return dict(evidence_refs=['/saved/目标 capture.sys'],start_ns=start,end_ns=start+5,
                source_id='source',thread_id=2**63+9,**extra)


def fixture():
    parent={'children':[scope(31)],'start_ns':30,'end_ns':40,'local_trace':'/saved/目标 capture.sys'}
    common=scope(70)
    return dict(status='succeeded',findings=[dict(result={'functions':[common,deepcopy(common)],
        'nested':parent})],no_frame=[dict(raw_observations=[scope(50)])],
        windows=[dict(preview=dict(events=[scope(60)]))],startup=dict(receipt=dict(states=[common])),
        metadata={'unrelated':[{'payload':'x'*1000} for _ in range(5)]},
        millisecond={'trace_path':'/saved/base.sys','start_ns':None,'start_ms':1.2345678,'end_ms':2.3456789},
        refs_string={'evidence_refs':'prefix /saved/base.sys suffix','start_ns':4,'end_ns':8},
        mixed={'evidence_refs':{'/saved/base.sys':None},'start_ns':1.5,'end_ns':3.5})


@pytest.mark.parametrize('indexed',[False,True])
def test_all_result_families_parent_order_numbers_and_dedup_equal_oracle(tmp_path,indexed,monkeypatch):
    value=fixture();original=deepcopy(value);path=tmp_path/'analysis.json'
    if indexed:write_result(path,value)
    else:path.write_text(json.dumps(value,ensure_ascii=False),encoding='utf8')
    before=path.read_bytes();expected=_scope_index(read_result(path),PATHS)
    # New capability must not invoke whole-result read or full pool hydration.
    monkeypatch.setattr(ResultReader,'read',lambda *a,**k:pytest.fail('whole-result load'))
    monkeypatch.setattr(ResultReader,'_hydrate',lambda *a,**k:pytest.fail('whole-record hydration'))
    actual=_scope_index(ResultReader(path).iter_scope_descriptors(),PATHS,descriptors=True)
    assert actual==expected and value==original and path.read_bytes()==before
    assert [row['start_ns'] for row in actual['/saved/目标 capture.sys']]==[70,30,31,50,60]
    assert actual['/saved/目标 capture.sys'][0]['thread_id']==2**63+9


def test_unreferenced_pool_is_not_registered_and_aliases_preserve_occurrences(tmp_path):
    from perfsage.vnext.result_writer import update_fields
    path=tmp_path/'analysis.json';value=dict(a={'functions':[scope(10),scope(10)]},b={'functions':[scope(99)]})
    write_result(path,value);update_fields(path,{'b':{'plain':'replaced'}})
    reader=ResultReader(path);assert len(reader._record_index()['records'])==2
    descriptors=list(reader.iter_scope_descriptors())
    assert [row['start_ns'] for row in descriptors]==[10,10]
    assert _scope_index(descriptors,PATHS,descriptors=True)==_scope_index(read_result(path),PATHS)


def test_narrow_scope_projection_is_not_a_full_unused_pool_json_validator(tmp_path):
    from perfsage.vnext.result_writer import update_fields
    path=tmp_path/'ignored-corruption.json'
    write_result(path,{'a':{'functions':[scope(10)]},'b':{'functions':[scope(99)]}})
    update_fields(path,{'b':{'removed':'unreferenced pool remains'}})
    expected=_scope_index(read_result(path),PATHS)
    reader=ResultReader(path);start,length=reader._record_index()['records'][1]
    data=path.read_bytes();position=data.index(b'source',start,start+length)
    path.write_bytes(data[:position]+b'\0'+data[position+1:])
    # This is explicitly not full physical-file validation. The existing narrow
    # selected reader has the same boundary; complete read_result rejects it.
    with pytest.raises(ValueError):read_result(path)
    assert _scope_index(ResultReader(path).read(('a',)),PATHS)==expected
    assert _scope_index(ResultReader(path).iter_scope_descriptors(),PATHS,descriptors=True)==expected


def test_legacy_composite_scope_field_expands_only_its_declared_references(tmp_path):
    path=tmp_path/'composite.json';parent=scope(10)
    parent['source_id']={'functions':[scope(20)]}
    write_result(path,{'findings':[parent]})
    assert _scope_index(ResultReader(path).iter_scope_descriptors(),PATHS,descriptors=True)==_scope_index(read_result(path),PATHS)


def write_legacy_index(path):
    paths=[['window','functions']]
    value={STORAGE:dict(schema=SCHEMA,paths=paths),'window':{'functions':[[1,0],[0,scope(20)],[1,0]]}}
    compact=lambda value:json.dumps(value,ensure_ascii=False,separators=(',',':')).encode('utf8')
    prefix=compact(value)[:-1]+b',"_codrax_pool":[';start=len(prefix);blob=compact(scope(10))
    body=prefix+blob+b'],"_codrax_index":';index_start=len(body)
    index=dict(schema=SCHEMA,pool_start=start,records=[[start,len(blob)]])
    path.write_bytes(body+compact(index)+(',"_codrax_index_start":"%020d"}\n'%index_start).encode('ascii'))


def test_legacy_metadata_paths_and_inline_records(tmp_path):
    path=tmp_path/'legacy.json';write_legacy_index(path)
    assert [row['start_ns'] for row in ResultReader(path).iter_scope_descriptors()]==[10,20,10]
    assert _scope_index(ResultReader(path).iter_scope_descriptors(),PATHS,descriptors=True)==_scope_index(read_result(path),PATHS)


def test_plain_duplicate_keys_keep_last_value_and_original_key_order(tmp_path):
    path=tmp_path/'duplicate.json';compact=lambda value:json.dumps(value,ensure_ascii=False)
    path.write_text('{"a":'+compact(scope(10))+',"b":'+compact(scope(20))+',"a":'+compact(scope(30))+'}',encoding='utf8')
    assert [row['start_ns'] for row in ResultReader(path).iter_scope_descriptors()]==[30,20]
    assert _scope_index(ResultReader(path).iter_scope_descriptors(),PATHS,descriptors=True)==_scope_index(read_result(path),PATHS)


@pytest.mark.parametrize('failure',['record_bounds','missing_path','path_type','duplicate_path','pool_start','tag','schema','truncated'])
def test_bad_index_and_truncation_fail_before_exposing_scopes(tmp_path,failure):
    path=tmp_path/'bad.json';write_result(path,{'preview':{'events':[scope(10)]}});reader=ResultReader(path)
    if failure=='truncated':path.write_bytes(path.read_bytes()[:-5]);reader=ResultReader(path)
    elif failure=='tag':
        data=path.read_bytes().replace(b'[[1,0]]',b'[[2,0]]',1);path.write_bytes(data);reader=ResultReader(path)
    else:
        index=reader._record_index()
        if failure=='record_bounds':index['records'][0]=[0,3]
        elif failure=='missing_path':index['paths']=[['absent']]
        elif failure=='path_type':index['paths']=[['preview','events',True]]
        elif failure=='duplicate_path':index['paths']*=2
        elif failure=='pool_start':index['pool_start']+=1
        elif failure=='schema':index['schema']='unsupported'
        data=path.read_bytes()[:reader.index_start]+json.dumps(index,separators=(',',':')).encode('utf8')
        path.write_bytes(data+(',"_codrax_index_start":"%020d"}\n'%reader.index_start).encode('ascii'))
        reader=ResultReader(path)
    with pytest.raises((ValueError,KeyError)):list(reader.iter_scope_descriptors())


@pytest.mark.parametrize('indexed',[False,True])
def test_generation_change_before_and_during_projection_is_rejected(tmp_path,indexed,monkeypatch):
    import perfsage.vnext.result_store as result_store
    path=tmp_path/'changed.json'
    if indexed:write_result(path,fixture())
    else:path.write_text(json.dumps(fixture()),encoding='utf8')
    reader=ResultReader(path);data=path.read_bytes();path.write_bytes(data+b' ')
    with pytest.raises(ValueError,match='changed'):list(reader.iter_scope_descriptors())
    path.write_bytes(data);reader=ResultReader(path);real=result_store._scope_projection;called=[]
    def changed(*args,**kwargs):
        value=real(*args,**kwargs)
        if not called:called.append(True);path.write_bytes(path.read_bytes()+b' ')
        return value
    monkeypatch.setattr(result_store,'_scope_projection',changed)
    with pytest.raises(ValueError,match='changed'):list(reader.iter_scope_descriptors())


def test_scope_projection_dependency_absence_is_explicit_not_full_load(tmp_path,monkeypatch):
    import sys
    path=tmp_path/'plain.json';path.write_text(json.dumps(fixture()),encoding='utf8')
    monkeypatch.setitem(sys.modules,'ijson',None)
    monkeypatch.setattr(ResultReader,'read',lambda *a,**k:pytest.fail('whole-result fallback'))
    with pytest.raises(ImportError):list(ResultReader(path).iter_scope_descriptors())


@pytest.mark.parametrize('mutual',[False,True])
def test_pool_tag_shaped_record_values_are_literal_not_recursive_references(tmp_path,mutual):
    path=tmp_path/'literal.json';first=scope(10);first['events']=[[1,1 if mutual else 0]]
    second=scope(20);second['events']=[[1,0]]
    write_result(path,{'saved':{'functions':[first,second] if mutual else [first]}})
    expected=_scope_index(read_result(path),PATHS)
    started=time.monotonic()
    assert _scope_index(ResultReader(path).iter_scope_descriptors(),PATHS,descriptors=True)==expected
    assert time.monotonic()-started<2


def test_many_declared_paths_and_pool_records_use_bounded_read_handles(tmp_path,monkeypatch):
    from contextlib import contextmanager
    path=tmp_path/'many.json'
    value={'findings':[{'raw':scope(i),'result':{'functions':[scope(1000+i)]}} for i in range(200)]}
    write_result(path,value);reader=ResultReader(path);opened=[];original=reader._open
    @contextmanager
    def counted():
        opened.append(True)
        with original() as stream:yield stream
    monkeypatch.setattr(reader,'_open',counted)
    assert _scope_index(reader.iter_scope_descriptors(),PATHS,descriptors=True)==_scope_index(read_result(path),PATHS)
    assert len(opened)<=6,'pool records must not each open another result file'


@pytest.mark.parametrize('malformed',['pool_path','deep_path'])
def test_malformed_declared_paths_do_not_expand_an_evidence_cycle(tmp_path,malformed):
    path=tmp_path/'bad-path.json';write_result(path,{'saved':{'functions':[scope(10)]}})
    reader=ResultReader(path);index=reader._record_index()
    index['paths']=[[POOL,0,'events']] if malformed=='pool_path' else [['not-present']*4096]
    data=path.read_bytes()[:reader.index_start]+json.dumps(index,separators=(',',':')).encode()
    path.write_bytes(data+(',"_codrax_index_start":"%020d"}\n'%reader.index_start).encode())
    started=time.monotonic()
    with pytest.raises(ValueError):list(ResultReader(path).iter_scope_descriptors())
    assert time.monotonic()-started<2
