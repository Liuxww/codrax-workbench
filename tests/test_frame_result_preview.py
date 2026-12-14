import pytest

from perfsage.vnext.result_store import ResultReader, ResultFindings, ResultReadBudgetExceeded, write_result
from perfsage.vnext.result_writer import write_frame_preview, replace_frame_metadata, update_fields


def sample():
    event=dict(source_id='source',trace_path='trace-A',start_ns=10,end_ns=20,name='调度',extra='a'*32768)
    return dict(before=dict(start_ns=1,end_ns=2,local_trace='trace-before'),findings=[
        dict(observation_id=str(i),start_ns=3+i,end_ns=4+i,
             result=dict(label=i,nodes=[event,event])) for i in range(2)],
        overview=dict(events=[dict(source_id='other',start_ns=21,end_ns=22,evidence_refs=['other'])]))


def test_preview_logical_read_parity_and_terminal_export(tmp_path):
    data=sample()
    path=tmp_path/'analysis.json'
    write_result(tmp_path/'ordinary.json',data)
    ordinary=ResultReader(tmp_path/'ordinary.json')
    ref=write_frame_preview(path,data)
    first=ResultReader(path)
    first.verify_frame_payload()
    assert first.read()==data
    assert list(first.read())==list(data)
    assert first.read_metadata()==ordinary.read_metadata()
    assert list(first.iter_scope_descriptors())==list(ordinary.iter_scope_descriptors())
    assert len(list(first.iter_scope_descriptors()))==6
    paths=['findings.item.observation_id','findings.item.result.label','before.start_ns']
    assert first.read_projection(paths,check=lambda:None)==ordinary.read_projection(paths,check=lambda:None)
    assert first.read(['findings'])==dict(findings=data['findings'])
    assert list(first.iter_findings({'1'},result_fields=['label']))==[dict(data['findings'][1],result=dict(label=1))]
    assert ResultFindings(path)[-1]==data['findings'][1]
    with pytest.raises(ResultReadBudgetExceeded):
        ResultReader(path,max_indexed_bytes=path.stat().st_size+100).finding_at(0)
    with pytest.raises(ResultReadBudgetExceeded):
        ResultReader(path,max_indexed_bytes=ref['bytes']-1).read(['findings'])
    payload=first.frame_payload
    identity=payload.stat()
    updated=dict(findings=object(),overview=data['overview'],after=True)
    assert write_frame_preview(path,updated,previous=first)==ref
    update_fields(path,dict(after=2))
    current=ResultReader(path)
    assert current.frame_payload==payload
    assert payload.stat().st_ino==identity.st_ino and payload.stat().st_mtime_ns==identity.st_mtime_ns
    expected=dict(updated,findings=data['findings'],after=2)
    assert current.read()==expected
    exported=tmp_path/'export.json'
    update_fields(path,dict(after=3),destination=exported)
    replace_frame_metadata(current,path,expected,lambda:None)
    payload.unlink()
    assert ResultReader(exported).read()==dict(expected,after=3)
    assert ResultReader(path).read()==expected
    assert ResultReader(path).frame_payload is None


def test_preview_cancel_and_corruption(tmp_path):
    path=tmp_path/'analysis.json'
    data=sample()
    ref=write_frame_preview(path,data)
    first=ResultReader(path)
    def stop():raise InterruptedError()
    with pytest.raises(InterruptedError):
        write_frame_preview(path,{},previous=first,check=stop)
    assert first.read()==data
    with pytest.raises(InterruptedError):
        first.verify_frame_payload(check=stop)
    payload=first.frame_payload
    payload.write_bytes(payload.read_bytes().replace(b'aaaaa',b'bbbbb'))
    with pytest.raises(ValueError,match='checksum'):
        ResultReader(path).verify_frame_payload()
    payload.write_bytes(b'truncated')
    with pytest.raises(ValueError,match='payload'):
        ResultReader(path).finding_at(0)
    path.write_bytes(path.read_bytes().replace(ref['sha256'].encode(),b'../'+b'0'*61))
    damaged=ResultReader(path)
    for _ in range(2):
        with pytest.raises(ValueError,match='reference'):
            damaged.read()


@pytest.mark.parametrize('field',['items','baseline_items'])
def test_render_validates_each_saved_frame_during_its_only_projection(tmp_path,field):
    import json
    from pathlib import Path
    from perfsage.reporting import ReportRenderer,ReportRenderError
    from perfsage.vnext.external_rows import JsonRows
    root=Path(__file__).resolve().parents[1]
    data=json.loads((root/'sample_report_data.json').read_text(encoding='utf8'))
    renderer=ReportRenderer(project_root=root)
    cards=data['frame']['items'][:1]
    assert cards
    data['frame'][field]=cards
    def render():
        return ''.join(renderer.chunks(data,lazy_evidence=True,scratch_dir=tmp_path))
    expected=render()
    class Once(JsonRows):
        def __init__(self):self.reads=0
        def __len__(self):return len(cards)
        def __iter__(self):
            self.reads+=1
            assert self.reads==1
            return iter(cards)
        def close(self):pass
    data['frame'][field]=Once()
    assert render()==expected
    cards.append(dict(cards[0],frame_key=''))
    data['frame'][field]=Once()
    with pytest.raises(ReportRenderError) as caught:render()
    assert str(caught.value)==f'frame.{field}[1].frame_key is required'
