from copy import deepcopy
import json
import pytest
from perfsage.vnext.artifact_io import write_json
from perfsage.vnext import engine


def test_streamed_json_matches_existing_bytes_with_unicode_and_many_chunks(tmp_path):
    value={'中文':[{'name':'函数名字','interval':(i,i+10),'valid':None} for i in range(2000)],
           'float':[.1,1e-20],'keys':{1:'value'},'escaped':'\n\\\"'}
    expected=tmp_path/'expected.json';expected.write_text(json.dumps(value,ensure_ascii=False,indent=2),encoding='utf8')
    actual=tmp_path/'actual.json';write_json(actual,value)
    assert actual.read_bytes()==expected.read_bytes()
    assert not actual.with_suffix('.json.tmp').exists()


def test_stream_failure_keeps_previous_publication_and_removes_owned_temporary(tmp_path):
    path=tmp_path/'result.json';write_json(path,{'previous':1});before=path.read_bytes()
    with pytest.raises(TypeError):write_json(path,{'bad':object()})
    assert path.read_bytes()==before
    assert not path.with_suffix('.json.tmp').exists()


def test_render_memory_handoff_matches_saved_render_without_mutating_input(tmp_path,monkeypatch):
    run=tmp_path/'run';run.mkdir()
    result={'run_id':'test','status':'succeeded','coverage':{},'task_graph':{'nodes':[{'kind':'render','status':'pending'}]},
            'facts':{'value':list(range(1000))}}
    before=deepcopy(result);seen=[]
    monkeypatch.setattr(engine,'render',lambda data:seen.append(deepcopy(data)) or '<html>report</html>')
    engine.write_json(run/'analysis.json',result)
    read=engine.read_json
    def no_analysis_read(path):
        assert path.name!='analysis.json'
        return read(path)
    monkeypatch.setattr(engine,'read_json',no_analysis_read)
    engine.render_run(run,result)
    assert result==before
    monkeypatch.setattr(engine,'read_json',read)
    engine.render_run(run)
    assert seen[0]==seen[1]
