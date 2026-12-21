from copy import deepcopy
import json
import pytest
from perfsage.vnext.result_store import ResultReader,read_result,write_result


def fixture():
    record={'name':'函数'*100,'start_ns':10**18,'end_ns':10**18+200,
        'states_ns':{'running':200},'id':[1,2]}
    return dict(status='succeeded',coverage={'sources':2},findings=[
        dict(observation_id=str(i),result={'functions':[deepcopy(record),{'name':'short'}],
            'states':[[0,200,'running']]}) for i in range(5)])


def test_frame_ledger_pool_preserves_independent_cards_and_indexed_reads(tmp_path):
    path = tmp_path/'analysis.json'
    data = fixture()
    for i, row in enumerate(data['findings']):
        ledger = dict(duration_us=200, functions=[dict(name='same-call', calls=1+(i==4))])
        row['frame_card'] = dict(target=dict(frame_attribution=ledger))
    write_result(path, data)
    assert path.read_bytes().count(b'same-call') == 2
    reader = ResultReader(path)
    assert reader.read(('findings',)) == {'findings':data['findings']}
    assert reader.finding_at(4) == data['findings'][4]
    assert list(reader.iter_findings(['1','3'])) == data['findings'][1:4:2]
    expanded = reader.read()
    assert expanded == data
    expanded['findings'][0]['frame_card']['target']['frame_attribution']['functions'].clear()
    assert expanded['findings'][1] == data['findings'][1]


def test_operation_gap_codes_round_trip_all_windows_and_metadata_rewrites(tmp_path):
    from perfsage.vnext.result_writer import update_fields
    def windows(result):
        return result['overview']['operation_comparison']['rows'][0]['operation_evidence']['comparison_ledger']['gaps']['targeted_resources']
    reasons={str(i):dict(scheduler='unknown',file_io='unbound',capture_layer='host_guest_unverified') for i in range(500)}
    reasons['3']={'display':'missing'}
    data=fixture()
    data['overview']=dict(operation_comparison=dict(rows=[
        dict(operation_evidence=dict(comparison_ledger=dict(gaps=dict(targeted_resources=reasons))))]))
    data['platform_reports']={'guest':dict(overview=deepcopy(data['overview']))}
    original=deepcopy(data)
    path=tmp_path/'analysis.json'
    write_result(path,data)
    assert data==original and path.read_bytes().count(b'host_guest_unverified')==2
    assert read_result(path)==original
    reader=ResultReader(path)
    projection=reader.read_metadata()
    assert windows(projection)==reasons and list(windows(projection))==list(reasons)
    windows(projection)['0']['file_io']='changed'
    assert windows(projection)['1']['file_io']=='unbound'
    assert windows(reader.read(('overview',)))==reasons
    update_fields(path,{'status':'completed'})
    assert read_result(path)==dict(original,status='completed')
    update_fields(path,{'overview':original['overview']})
    assert windows(read_result(path))==reasons
    assert path.read_bytes().count(b'host_guest_unverified')==2


def test_plain_result_preserves_uint64_and_float_types(tmp_path):
    # Native source fingerprints can exceed the signed 64-bit range. They may
    # precede even unselected fields in legacy/non-indexed result JSON.
    fingerprint=18036515526495372179
    row=dict(observation_id='startup',result=dict(status='ok',duration_ms=1.25,
        fingerprint=[fingerprint,2**64-1],nested={'ratio':0.1}))
    value=dict(source_identity={'fingerprint':[fingerprint,2**64-1]},
               duration_ms=2.5,findings=[row],tail=True)
    path=tmp_path/'result.json';path.write_text(json.dumps(value),encoding='utf8')
    reader=ResultReader(path)
    assert reader.has_field('tail')
    assert reader.read()==value
    assert reader.read_metadata()=={k:v for k,v in value.items() if k!='findings'}
    rows=list(reader.iter_findings())
    assert rows==[row]
    assert type(rows[0]['result']['fingerprint'][0]) is int
    assert type(rows[0]['result']['duration_ms']) is float
    assert type(rows[0]['result']['nested']['ratio']) is float
    assert type(reader.read_metadata()['duration_ms']) is float
    json.dumps(rows)


def test_standalone_roundtrip_and_mutability(tmp_path):
    value=fixture();before=deepcopy(value);path=tmp_path/'analysis.json'
    write_result(path,value)
    assert value==before and read_result(path)==value
    stored=json.loads(path.read_text(encoding='utf8'))
    assert len(stored['_codrax_pool'])==2
    restored=read_result(path)
    restored['findings'][0]['result']['functions'][0]['states_ns']['running']=1
    assert restored['findings'][1]['result']['functions'][0]['states_ns']['running']==200
    assert read_result(path)==value


def test_evidence_discovery_keeps_nested_order_without_visiting_scalar_leaves():
    from perfsage.vnext.checkpoint_evidence import _lists
    functions=[{'name':'f','values':[1,2,3]}]
    events=[{'name':'e'}]
    value={'metadata':[None,False,1,'text',{'nested':{'functions':functions}}],
           'events':events,'records':None,'tail':{'states':[[0,1,'running']]}}
    assert list(_lists(value))==[
        (('metadata',4,'nested','functions'),functions),
        (('events',),events),(('tail','states'),[[0,1,'running']])]


def test_metadata_projection_does_not_open_evidence_index(tmp_path,monkeypatch):
    path=tmp_path/'analysis.json';write_result(path,fixture())
    def forbidden(*args):raise AssertionError('summary must not load the evidence population')
    monkeypatch.setattr(ResultReader,'_hydrate',forbidden)
    assert read_result(path,('status','coverage'))=={'status':'succeeded','coverage':{'sources':2}}


@pytest.mark.parametrize('indexed',[True,False])
def test_result_field_projection_preserves_rows_duplicates_and_unselected_evidence(tmp_path,indexed,monkeypatch):
    value=fixture();value['findings'].append(deepcopy(value['findings'][0]))
    for row in value['findings']:
        row['result']['status']='ok';row['outside']={'events':[{'name':'keep me'}]}
    path=tmp_path/'analysis.json'
    if indexed:write_result(path,value)
    else:path.write_text(json.dumps(value),encoding='utf8')
    expected=[dict(row,result={'status':'ok'}) for row in value['findings']]
    original=ResultReader._hydrate;seen=[]
    def record(self,data,paths):
        seen.extend(paths);return original(self,data,paths)
    monkeypatch.setattr(ResultReader,'_hydrate',record)
    reader=ResultReader(path)
    assert list(reader.iter_findings(result_fields=['status']))==expected
    assert not any(path[1]=='result' for path in seen)
    if indexed:
        assert reader.finding_at(5,result_fields=['status'])==expected[5]
        assert reader.finding_at(0)==value['findings'][0]
    assert list(ResultReader(path).iter_findings())==value['findings']


def test_empty_result_projection_does_not_load_pool(tmp_path,monkeypatch):
    path=tmp_path/'analysis.json';write_result(path,fixture())
    def forbidden(*args):raise AssertionError('unrequested evidence was hydrated')
    monkeypatch.setattr(ResultReader,'_hydrate',forbidden)
    rows=list(ResultReader(path).iter_findings(result_fields=[]))
    assert [row['observation_id'] for row in rows]==[str(i) for i in range(5)]
    assert all(row['result']=={} for row in rows)
    with pytest.raises(ValueError):list(ResultReader(path).iter_findings(result_fields='status'))
    with pytest.raises(ValueError):ResultReader(path).finding_at(0,result_fields=[1])


def test_selected_finding_reads_only_its_evidence_and_preserves_order(tmp_path,monkeypatch):
    path=tmp_path/'analysis.json';value=fixture();write_result(path,value)
    original=ResultReader._hydrate;paths=[]
    def record(self,result,selected):
        paths.extend(selected);return original(self,result,selected)
    monkeypatch.setattr(ResultReader,'_hydrate',record)
    assert list(ResultReader(path).iter_findings(('3','1')))==[value['findings'][1],value['findings'][3]]
    assert len(paths)==2


def test_old_plain_json_and_atomic_failure(tmp_path):
    path=tmp_path/'analysis.json';value=fixture();path.write_text(json.dumps(value),encoding='utf8')
    assert read_result(path)==value
    assert read_result(path,('coverage',))=={'coverage':value['coverage']}
    assert list(ResultReader(path).iter_findings(('2',)))==[value['findings'][2]]
    before=path.read_bytes();value['bad']=object()
    with pytest.raises(TypeError):write_result(path,value)
    assert path.read_bytes()==before and not path.with_suffix('.json.tmp').exists()


def test_copy_and_invalid_record_bounds(tmp_path):
    first=tmp_path/'analysis.json';second=tmp_path/'copied.json';value=fixture()
    write_result(first,value);second.write_bytes(first.read_bytes())
    assert read_result(second)==value
    reader=ResultReader(second);index=reader._record_index();index['records'][0]=[0,10]
    with pytest.raises(ValueError,match='bounds'):reader.read(('findings',))


def test_republish_frame_metadata_is_cancellable_and_bound_to_published_generation(tmp_path):
    from perfsage import native_unit
    from perfsage.vnext.result_writer import replace_frame_metadata
    path=tmp_path/'analysis.json'
    destination=tmp_path/'new.json'
    frames=[dict(observation_id='a',frame_card=dict(events=[dict(name='old')]))]
    write_result(path,dict(status='first',findings=frames,extra=dict(events=[dict(name='delete')])))
    reader=ResultReader(path)
    destination.write_bytes(b'previous revision')
    current=dict(status='last',overview=dict(events=[dict(name='updated')]),findings=None)
    def stop():
        raise native_unit.NativeUnitCancelled('cancel during copy')
    with pytest.raises(native_unit.NativeUnitCancelled):
        replace_frame_metadata(reader,destination,current,stop)
    assert destination.read_bytes()==b'previous revision'
    assert not destination.with_suffix('.json.tmp').exists()
    replace_frame_metadata(reader,destination,current,lambda:None)
    expected=dict(current,findings=frames)
    assert ResultReader(destination).read()==expected
    write_result(path,dict(status='new-owner',findings=[dict(observation_id='b')]))
    with pytest.raises(ValueError,match='changed'):
        replace_frame_metadata(reader,destination,current,lambda:None)
    assert ResultReader(destination).read()==expected


def test_reader_rejects_replaced_generation(tmp_path):
    path=tmp_path/'analysis.json';write_result(path,fixture());reader=ResultReader(path)
    replacement=fixture();replacement['status']='changed';write_result(path,replacement)
    with pytest.raises(ValueError,match='changed'):reader.read()


def test_engine_large_result_storage_is_transparent(tmp_path):
    from perfsage.vnext.engine import write_json,read_json
    value=fixture();value['findings']*=52;path=tmp_path/'analysis.json'
    write_json(path,value)
    assert '_codrax_storage' in json.loads(path.read_text(encoding='utf8'))
    assert read_json(path)==value


def test_engine_small_results_use_the_same_indexed_storage(tmp_path):
    from perfsage.vnext.engine import write_json,read_json
    value=fixture();path=tmp_path/'analysis.json';write_json(path,value)
    assert ResultReader(path).index_start is not None
    assert read_json(path)==value


def test_published_sequence_does_not_expand_until_selected(tmp_path,monkeypatch):
    from perfsage.vnext.result_store import ResultFindings
    value=fixture();path=tmp_path/'analysis.json';write_result(path,value)
    original=ResultReader._hydrate;calls=[]
    def record(self,result,selected):
        calls.append(1)
        return original(self,result,selected)
    monkeypatch.setattr(ResultReader,'_hydrate',record)
    rows=ResultFindings(path)
    assert len(rows)==5 and not calls
    assert rows[2]==value['findings'][2] and len(calls)==1
    assert rows[-1]==value['findings'][-1]
    assert rows[1:3]==value['findings'][1:3]
    assert list(rows)==value['findings'] and rows==value['findings']
    rows[0]['result']['functions'][0]['name']='changed'
    assert rows[0]==value['findings'][0]
    with pytest.raises(IndexError):_ = rows[100]


def test_published_sequence_rejects_replaced_generation(tmp_path):
    from perfsage.vnext.result_store import ResultFindings
    path=tmp_path/'analysis.json';write_result(path,fixture());rows=ResultFindings(path)
    assert len(rows)==5
    write_result(path,dict(fixture(),status='new'))
    with pytest.raises(ValueError,match='changed'):len(rows)


def test_core_readers_do_not_require_workbench_optional_dependency(tmp_path,monkeypatch):
    import sys
    value=fixture();plain=tmp_path/'plain.json';indexed=tmp_path/'indexed.json'
    plain.write_text(json.dumps(value),encoding='utf8');write_result(indexed,value)
    monkeypatch.setitem(sys.modules,'ijson',None)
    for path in (plain,indexed):
        assert read_result(path,('coverage',))=={'coverage':value['coverage']}
        assert ResultReader(path).has_field('findings')
        assert list(ResultReader(path).iter_findings(('2',)))==[value['findings'][2]]
