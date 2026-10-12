from pathlib import Path
import pytest

from perfsage.vnext import engine
from perfsage.vnext.case_working_set import staged_trace
from perfsage.vnext.run_pipeline import AnalysisContext,ParsedSources
from perfsage.trace_pipeline_vnext import file_digest


def test_parser_copies_only_worker_sized_chunks_and_releases_before_next(tmp_path,monkeypatch):
    rows=[]
    for index in range(5):
        path=tmp_path/('source%d.ftrace'%index);path.write_text('source%d'%index)
        rows.append(dict(source_id=str(index),path=str(path),status='observed',side='target',
                         format='text_ftrace',sha256=file_digest(path)))
    run=tmp_path/'run';run.mkdir()
    context=AnalysisContext(run,dict(run_id='test',sources=rows,cache_scope='run'),{},2,'python','fp',None,0)
    sizes=[]
    def parse(ctx,**kwargs):
        local=ctx.manifest['sources'];sizes.append(len(local))
        assert len(list((run/'case-inputs').rglob('*.ftrace')))==len(local)<=2
        assert all(Path(row['path']).read_text().startswith('source') for row in local)
        return ParsedSources({},32,[(row,{}, {}) for row in local])
    monkeypatch.setattr(engine,'_parse_staged_source_batch',parse)
    monkeypatch.setattr(engine,'append_event',lambda *a,**k:None)
    result=engine._parse_source_batch(context)
    assert sizes==[2,2,1]
    assert [row[0]['path'] for row in result.parsed]==[row['path'] for row in rows]
    assert not list((run/'case-inputs').rglob('*.ftrace'))
    assert all(Path(row['path']).is_file() for row in rows)


def test_parse_failure_releases_owned_raw_only(tmp_path,monkeypatch):
    path=tmp_path/'external.ftrace';path.write_text('original')
    source=dict(source_id='1',path=str(path),status='observed',format='text_ftrace',sha256=file_digest(path))
    run=tmp_path/'run';run.mkdir()
    context=AnalysisContext(run,dict(run_id='test',sources=[source]),{},1,'python','fp',None,0)
    def fail(*args,**kwargs):raise RuntimeError('synthetic failure')
    monkeypatch.setattr(engine,'_parse_staged_source_batch',fail)
    with pytest.raises(RuntimeError):engine._parse_source_batch(context)
    assert path.read_text()=='original'
    assert not list((run/'case-inputs').rglob('*.ftrace'))


def test_window_copy_context_cleans_on_consumer_error(tmp_path):
    path=tmp_path/'external.ftrace'
    path.write_text(' app-10 ( 10) [000] .... 1.000001: print: B|10|doFrame 1\n'
                    ' app-10 ( 10) [000] .... 1.010001: print: E|10\n')
    run=tmp_path/'run';run.mkdir()
    config=dict(budgets=dict(max_trace_bytes=1024))
    with pytest.raises(RuntimeError):
        with staged_trace(run,str(path),config,lambda:False) as source:
            assert Path(source['path']).read_bytes()==path.read_bytes()
            raise RuntimeError('consumer stopped')
    assert path.is_file() and not list((run/'case-inputs').rglob('*.ftrace'))
