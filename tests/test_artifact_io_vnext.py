from copy import deepcopy
import json
import pytest
from perfsage.vnext.artifact_io import write_json
from perfsage.vnext import engine


def test_streamed_report_is_byte_identical_to_original_jinja_render():
    from pathlib import Path
    from perfsage.reporting import ReportRenderer
    from perfsage.output_branding import watermark_html
    root=Path(__file__).resolve().parents[1]
    data=json.loads((root/'sample_report_data.json').read_text(encoding='utf-8'))
    data['untrusted']="</script> & ' 中文\u2028\u2029"
    renderer=ReportRenderer(project_root=root)
    _,template,context=renderer._template(data,'codrax分析报告')
    expected=watermark_html(template.render(**context))
    assert '<title>codrax workbench 分析报告</title>' in expected
    assert ''.join(renderer.chunks(data))==expected


def test_main_report_omits_only_codrax_reading_appendices_before_serializing():
    from html import escape
    import re
    from perfsage.reporting import ReportRenderer

    pointer='<p class="aux">（树读法与各列口径见文末「阅读参考」）</p>'
    appendix='<section class="aux">\n<h2>阅读参考</h2><ul><li>APPENDIX_BYTES</li></ul></section>'
    head='<html><head><style>body{color:#123}</style></head><body><h1>回答</h1>'
    core='<section class="trace-projection-evidence"><h2>证据索引</h2><p>正文证据</p></section>'
    unrelated='<section class="aux"><h2>其他正文</h2><p>保留本段</p></section>'
    tail='<script>window.keep=true</script></body></html>'
    original=head+pointer+core+appendix+unrelated+tail
    expected=head+core+unrelated+tail
    wrapper=lambda document: '<iframe sandbox="" srcdoc="'+escape(document,quote=True)+'"></iframe>'
    analysis=dict(html=wrapper(original),frame_comparisons=[
        dict(answer_html=original),dict(answer_html=head+pointer+core+unrelated+tail),dict(answer_markdown='# 回答\n\n原始文字')])
    report=dict(overview=dict(
        operation_comparison=dict(rows=[dict(agent_analysis=analysis)]),
        trace_frame_analysis=dict(groups=[dict(agent_analysis=analysis)])),
        frame=dict(items=[],overview=dict(target_frame_count=0)),
        report_layout=dict(pages=['frame'],has_baseline=False))
    saved=deepcopy(report)
    html=ReportRenderer().render(report)
    payload=json.loads(re.search(r'const REPORT_DATA = (.*?);</script>',html,re.S).group(1))
    for section,rows in (('operation_comparison','rows'),('trace_frame_analysis','groups')):
        embedded=payload['overview'][section][rows][0]['agent_analysis']
        assert embedded['html']==wrapper(expected)
        assert embedded['frame_comparisons']==[
            dict(answer_html=expected),dict(answer_html=expected),dict(answer_markdown='# 回答\n\n原始文字')]
    assert 'APPENDIX_BYTES' not in html and '阅读参考' not in html
    assert report==saved


def test_large_offline_report_sidecars_materialize_identical_complete_evidence():
    from pathlib import Path
    import re
    from perfsage.reporting import ReportRenderer
    root=Path(__file__).resolve().parents[1]
    data=json.loads((root/'sample_report_data.json').read_text(encoding='utf-8'))
    example=data['frame']['items'][0]
    data['frame']['items']=[dict(example,frame_key='frame-'+str(i),
        trace_evidence={'target':{'duration_ms':i,'tracks':[]},'note':"</script> & 中文"}) for i in range(300)]
    original=deepcopy(data)
    html=''.join(ReportRenderer(project_root=root).chunks(data,lazy_evidence=True))
    restored=json.loads(re.search(r'const REPORT_DATA = (.*?);</script>',html,re.S).group(1))
    blobs={key:json.loads(value) for key,value in re.findall(
        r'<script type="application/json" id="([^"]+)">(.*?)</script>',html,re.S)}
    assert len(blobs)==300
    for item in restored['frame']['items']:
        item['trace_evidence']=blobs[item['trace_evidence']['_codrax_lazy_evidence']]
    assert restored==original and data==original
    assert html.index('id="codrax-frame-evidence-0"')<html.index('/* Frame-key-bound evidence')


def test_atomic_streamed_report_writes_once_without_legacy_copy(tmp_path):
    from perfsage import output_branding
    from perfsage.vnext.artifact_io import write_text_chunks
    calls=[]
    def chunks():
        calls.append(1)
        yield '中文'
        yield '<html>offline</html>'
    path=output_branding.write_report(tmp_path/'report.html',chunks,write_text_chunks)
    assert path.name=='codrax-report.html' and path.read_text(encoding='utf8')=='中文<html>offline</html>'
    assert not (tmp_path/'report.html').exists()
    assert calls==[1]
    before=path.read_bytes()
    def broken():
        yield 'partial'
        raise ValueError('encoding failed')
    with pytest.raises(ValueError):write_text_chunks(path,broken)
    assert path.read_bytes()==before and not path.with_suffix('.html.tmp').exists()


def test_compact_json_preserves_values_with_unicode_and_many_chunks(tmp_path):
    value={'中文':[{'name':'函数名字','interval':(i,i+10),'valid':None} for i in range(2000)],
           'float':[.1,1e-20],'keys':{1:'value'},'escaped':'\n\\\"'}
    expected=tmp_path/'expected.json';expected.write_text(json.dumps(value,ensure_ascii=False,indent=2),encoding='utf8')
    actual=tmp_path/'actual.json';write_json(actual,value)
    assert json.loads(actual.read_text(encoding='utf8'))==json.loads(expected.read_text(encoding='utf8'))
    assert actual.stat().st_size<expected.stat().st_size
    assert not actual.with_suffix('.json.tmp').exists()


@pytest.mark.parametrize('key',[1,-2,True,False,None,1.5,float('inf')])
def test_native_blocks_and_streamed_keys_match_json_contract(tmp_path,key):
    value={key:[{'name':'函数','values':[i,i+.5]} for i in range(600)]}
    path=tmp_path/'artifact.json';write_json(path,value)
    assert json.loads(path.read_text(encoding='utf8'))==json.loads(json.dumps(value,ensure_ascii=False))


def test_cycle_failure_does_not_replace_previous_artifact(tmp_path):
    path=tmp_path/'artifact.json';write_json(path,{'before':1});before=path.read_bytes()
    value={'rows':list(range(1000))};value['cycle']=value
    with pytest.raises(ValueError,match='Circular'):write_json(path,value)
    assert path.read_bytes()==before
    assert not path.with_suffix('.json.tmp').exists()


def test_large_block_never_uses_monolithic_encoder(tmp_path,monkeypatch):
    from perfsage.vnext import artifact_io
    value={'rows':[{'name':'函数'*100,'value':i} for i in range(2000)]}
    original=artifact_io._ENCODER.encode
    def bounded(item):
        assert item is not value and item is not value['rows']
        return original(item)
    monkeypatch.setattr(artifact_io._ENCODER,'encode',bounded)
    path=tmp_path/'artifact.json';write_json(path,value)
    assert json.loads(path.read_text(encoding='utf8'))==value


def test_stream_failure_keeps_previous_publication_and_removes_owned_temporary(tmp_path):
    path=tmp_path/'result.json';write_json(path,{'previous':1});before=path.read_bytes()
    with pytest.raises(TypeError):write_json(path,{'bad':object()})
    assert path.read_bytes()==before
    assert not path.with_suffix('.json.tmp').exists()


def test_render_uses_published_index_without_full_analysis_read(tmp_path,monkeypatch):
    run=tmp_path/'run';run.mkdir()
    result={'run_id':'test','status':'succeeded','coverage':{},'task_graph':{'nodes':[{'kind':'render','status':'pending'}]},
            'facts':{'value':list(range(1000))}}
    before=deepcopy(result);seen=[]
    from perfsage.vnext import report
    from perfsage.vnext.result_store import ResultReader
    def projection(path,**options):
        seen.append(ResultReader(path).read())
        return iter(['<html>report</html>'])
    monkeypatch.setattr(report,'render_saved_chunks',projection)
    engine.write_json(run/'analysis.json',result)
    read=engine.read_json
    def no_analysis_read(path):
        assert path.name!='analysis.json'
        return read(path)
    monkeypatch.setattr(engine,'read_json',no_analysis_read)
    engine.render_run(run)
    assert result==before
    monkeypatch.setattr(engine,'read_json',read)
    engine.render_run(run)
    assert seen[0]==seen[1]
    assert not (run/'report.html').exists()
    assert (run/'codrax-report.html').read_text(encoding='utf8')=='<html>report</html>'
