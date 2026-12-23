from copy import deepcopy
import json
import pytest
from perfsage.vnext.result_store import ResultReader,read_result,write_result
from perfsage.vnext.result_writer import update_fields
from perfsage.vnext.external_rows import JsonRows,encode_rows
from perfsage.vnext.external_report import project_report as _project_report
from perfsage.vnext.frame_explanation_assets import prepare
from test_result_store import fixture
from test_report_adapter_contracts import input_cases
from perfsage.vnext.legacy_report_adapter import adapt


def project_report(path):
    prepare(path)
    return _project_report(path)


def test_report_spool_replays_rows_before_and_after_rollover(tmp_path,monkeypatch):
    import tempfile
    opened=[]
    original=tempfile.TemporaryFile
    def capture(*args,**kwargs):
        stream=original(*args,**kwargs)
        opened.append(stream)
        return stream
    monkeypatch.setattr(tempfile,'TemporaryFile',capture)
    data=[{'text':'中文'}, {'text':'界'*1024}, {'n':3}]
    with JsonRows(directory=tmp_path,spool_bytes=128) as rows:
        rows.append_row(data[0])
        assert rows[0]==data[0] and not opened
        rows.append_row(data[1])
        assert len(opened)==1 and rows[0]==data[0]
        rows.append_row(data[2])
        assert list(rows)==data
        assert [json.loads(raw) for raw in rows.iter_encoded()]==data
    assert opened[0].closed and not list(tmp_path.iterdir())


@pytest.mark.parametrize('paired',[False,True])
def test_final_report_replays_first_encoded_field_without_decoding(tmp_path,monkeypatch,paired):
    import re
    from pathlib import Path
    from perfsage.reporting import ReportRenderer
    data=json.loads((Path(__file__).resolve().parents[1]/'sample_report_data.json').read_bytes())
    card=deepcopy(data['frame']['items'][0])
    card['frame_key']="first<&>'"
    card.pop('trace_evidence',None)
    data['frame']['items']=[card]
    data['frame'].pop('baseline_items',None)
    if paired:
        data['frame']['baseline_items']=[dict(card,frame_key='baseline')]
    original=deepcopy(data)
    reads=[]
    read=JsonRows.__getitem__
    def capture(self,index):
        row=read(self,index)
        if isinstance(row,dict) and 'frame_key' in row:reads.append(row['frame_key'])
        return row
    monkeypatch.setattr(JsonRows,'__getitem__',capture)
    html=''.join(ReportRenderer().chunks(data,lazy_evidence=True,scratch_dir=tmp_path))
    payload=json.loads(re.search(r'const REPORT_DATA = (.*?);</script>',html,re.S)[1])
    assert reads==([card['frame_key']] if paired else [])
    assert payload['frame']['items'][0]['frame_key']==card['frame_key']
    assert card['frame_key'] not in html
    if paired:assert payload['frame']['baseline_items'][0]['frame_key']=='baseline'
    assert data==original and not list(tmp_path.iterdir())


def test_stream_writer_consumes_findings_once_and_keeps_pool_external(tmp_path):
    value=fixture();expected=deepcopy(value);seen=[]
    def rows():
        for row in value['findings']:seen.append(row['observation_id']);yield row
    streamed=dict(value,findings=rows());path=tmp_path/'analysis.json'
    write_result(path,streamed)
    assert seen==[str(i) for i in range(5)] and read_result(path)==expected
    assert not list(tmp_path.glob('codrax-result-*'))


def test_atomic_json_writer_preserves_small_and_nested_external_rows(tmp_path):
    from perfsage.vnext.artifact_io import write_json
    for count in (0,1,3,300):
        with JsonRows(directory=tmp_path) as rows:
            expected=[{'id':i,'text':'中文'} for i in range(count)]
            for row in expected:rows.append_row(row)
            path=tmp_path/('rows-'+str(count)+'.json')
            write_json(path,{'nested':{'rows':rows}})
            assert json.loads(path.read_text(encoding='utf8'))=={'nested':{'rows':expected}}


def test_atomic_json_writer_replays_encoded_rows_without_hydration(tmp_path,monkeypatch):
    from perfsage.vnext.artifact_io import write_json
    with JsonRows(directory=tmp_path) as rows:
        rows.append_row({'text':'中文\n','number':2.5});rows.append_row({'empty':None})
        def forbidden(*args):raise AssertionError('encoded rows were decoded')
        monkeypatch.setattr(JsonRows,'__iter__',forbidden)
        monkeypatch.setattr(JsonRows,'__getitem__',forbidden)
        path=tmp_path/'encoded.json';write_json(path,{'rows':rows})
        assert json.loads(path.read_text(encoding='utf8'))=={'rows':[{'text':'中文\n','number':2.5},{'empty':None}]}


def test_metadata_byte_copy_preserves_evidence_and_is_atomic(tmp_path,monkeypatch):
    value=fixture();value['task_graph']={'nodes':[{'kind':'render','status':'pending'}]}
    path=tmp_path/'analysis.json';write_result(path,value)
    def forbidden(*args):raise AssertionError('metadata update must not decode evidence')
    monkeypatch.setattr(ResultReader,'read',forbidden)
    update_fields(path,{'task_graph':{'nodes':[{'kind':'render','status':'succeeded'}]},'new':'中文'})
    monkeypatch.undo()
    expected=dict(value,task_graph={'nodes':[{'kind':'render','status':'succeeded'}]},new='中文')
    assert read_result(path)==expected
    assert list(ResultReader(path).iter_findings())==value['findings']
    original=path.read_bytes()
    with pytest.raises(TypeError):update_fields(path,{'bad':object()})
    assert path.read_bytes()==original and not path.with_suffix('.json.tmp').exists()


def test_external_rows_stream_encoder_is_complete_and_read_only():
    with JsonRows() as rows:
        rows.append_row({'name':'中文'});rows.append_row({'id':2})
        assert len(rows)==2 and rows[-1]=={'id':2}
        assert json.loads(''.join(json.JSONEncoder().iterencode({'rows':rows})))=={'rows':[{'name':'中文'},{'id':2}]}
        with pytest.raises(TypeError):rows.append({})


@pytest.mark.parametrize('options',[{},dict(sort_keys=True),dict(ensure_ascii=False,separators=(',',':'))])
def test_row_encoder_matches_standard_json_bytes(options):
    encoder=json.JSONEncoder(**options)
    plain={'z':{'records':[{'escaped':'<中文>','n':2.5},{}]},'a':None}
    with JsonRows() as rows:
        for row in plain['z']['records']:rows.append_row(row)
        external=dict(plain,z={'records':rows})
        assert ''.join(encode_rows(external,encoder))==encoder.encode(plain)


def test_legacy_metadata_and_report_keep_reading_bounded_rows(tmp_path,monkeypatch):
    value=input_cases()['comparison'];path=tmp_path/'plain.json'
    path.write_text(json.dumps(value),encoding='utf8')
    def forbidden(*args):raise AssertionError('legacy report must not materialize complete result')
    monkeypatch.setattr(ResultReader,'read',forbidden)
    assert 'findings' not in ResultReader(path).read_metadata()
    # New converted result projections may read metadata fields explicitly.
    monkeypatch.undo()
    with project_report(path) as (actual,_):
        actual['frame']['items']=list(actual['frame']['items'])
        assert actual==adapt(value)
    assert not list(tmp_path.glob('codrax-report-*'))


@pytest.mark.parametrize('name',list(input_cases()))
def test_disk_report_projection_matches_shared_complete_projection(tmp_path,name):
    value=input_cases()[name];path=tmp_path/'analysis.json';write_result(path,value)
    expected=adapt(value)
    with project_report(path) as (actual,_):
        actual['frame']['items']=list(actual['frame']['items'])
        assert actual==expected


def test_duplicate_identity_preserves_last_explanation_but_each_primary(tmp_path):
    value=deepcopy(input_cases()['chart/aosp'])
    original=value['findings'][0]
    repeated=deepcopy(original)
    repeated['top_function']='different primary'
    repeated['result']['functions']=[]
    value['findings'].append(repeated)
    path=tmp_path/'analysis.json';write_result(path,value)
    with project_report(path) as (actual,_):
        actual['frame']['items']=list(actual['frame']['items'])
        assert actual==adapt(value)




def test_large_external_report_matches_complete_offline_html(tmp_path):
    from report_oracle import render_chunks
    from perfsage.vnext.report import render_saved_chunks
    value=deepcopy(input_cases()['chart/aosp'])
    value['findings']=value['findings']*300
    path=tmp_path/'analysis.json';write_result(path,value)
    prepare(path)
    assert ''.join(render_saved_chunks(path))==''.join(render_chunks(value))
    assert not list(tmp_path.glob('codrax-result-*'))
