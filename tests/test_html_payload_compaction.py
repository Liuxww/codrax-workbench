"""HTML-only pruning and exact cross-version evidence sharing."""
from base64 import b64decode
from copy import deepcopy
from gzip import decompress
import json
from pathlib import Path
import re

import pytest

from perfsage.reporting import ReportRenderer
from perfsage.vnext.external_rows import JsonRows


ROOT=Path(__file__).resolve().parents[1]


@pytest.mark.parametrize('external',[False,True])
@pytest.mark.parametrize('count',[2,256])
def test_saved_kernel_inputs_stay_saved_and_windows_share_only_exact_content(tmp_path,external,count):
    data=json.loads((ROOT/'sample_report_data.json').read_text(encoding='utf-8'))
    original=deepcopy(data['frame']['items'][0])
    window=dict(duration_ms=100,source_id='source-A',tracks=[dict(thread_key='100',
        kind='slice',events=[dict(id=str(i),name='work </script> 中文 & '+str(i),
            start_ms=i,end_ms=i+.5) for i in range(100)])])
    card=dict(original,trace_evidence=dict(title='saved evidence',target=window,baseline=deepcopy(window)))
    for side in ('target','baseline'):
        card[side]=dict(card.get(side) or original['target'],
            frame_analysis={'participants':[{'thread_id':100}]},summary_context={'private':'summary input'})
    other=deepcopy(card)
    other['trace_evidence']['target']['source_id']='source-B'
    data['frame']['items']=[card]*(count-1)+[other]
    data['frame']['baseline_items']=[deepcopy(card)]
    before=deepcopy(data)
    with JsonRows(directory=tmp_path) as rows:
        if external:
            for item in data['frame']['items']:rows.append_row(item)
            data['frame']['items']=rows
        html=''.join(ReportRenderer().chunks(data,lazy_evidence=True,scratch_dir=tmp_path))
    payload=json.loads(re.search(r'const REPORT_DATA = (.*?);</script>',html,re.S)[1])
    parts=re.findall(r'<script type="application/(json|gzip)" id="([^"]+)">(.*?)</script>',html,re.S)
    blocks={key:json.loads(decompress(b64decode(value)) if kind=='gzip' else value)
            for kind,key,value in parts}
    assert sum(key.startswith('codrax-trace-window-') for key in blocks)==2
    assert sum(kind=='gzip' for kind,_,_ in parts)==2
    for field in ('items','baseline_items'):
        for index,item in enumerate(payload['frame'][field]):
            expected=deepcopy(before['frame'][field][index])
            if '_codrax_lazy_evidence' in item['trace_evidence']:
                item['trace_evidence']=deepcopy(blocks[item['trace_evidence']['_codrax_lazy_evidence']])
            for side in ('target','baseline'):
                assert 'frame_analysis' not in item[side] and 'summary_context' not in item[side]
                expected[side].pop('frame_analysis');expected[side].pop('summary_context')
                ref=item['trace_evidence'][side]['_codrax_lazy_window']
                item['trace_evidence'][side]=blocks[ref]
            assert item==expected
    assert blocks['codrax-trace-window-0']==window
    assert card==before['frame']['items'][0] and other==before['frame']['items'][-1]
    assert '</script> 中文' not in html
    assert not list(tmp_path.iterdir())


def test_closing_export_early_releases_evidence_scratch_files(tmp_path):
    data=json.loads((ROOT/'sample_report_data.json').read_text(encoding='utf-8'))
    data['frame']['items'][0]['trace_evidence']={'target':{'note':'evidence'*1000}}
    chunks=ReportRenderer().chunks(data,lazy_evidence=True,scratch_dir=tmp_path)
    assert '<!DOCTYPE html>' in next(chunks)
    chunks.close()
    assert not list(tmp_path.iterdir())


def test_inline_export_prunes_unused_inputs_without_evidence():
    data=json.loads((ROOT/'sample_report_data.json').read_text(encoding='utf-8'))
    item=data['frame']['items'][0]
    item.pop('trace_evidence',None)
    item['target']['frame_analysis']={'participants':[{'thread_id':100}]}
    before=deepcopy(data)
    html=ReportRenderer().render(data)
    payload=json.loads(re.search(r'const REPORT_DATA = (.*?);</script>',html,re.S)[1])
    assert 'frame_analysis' not in payload['frame']['items'][0]['target']
    assert data==before


@pytest.mark.parametrize('with_overview', [False, True])
@pytest.mark.parametrize('saved_warning', [
    '',
    '<ul><li data-conclusion-kind="application-mismatch">基线疑似跑错应用。</li></ul>',
    '<ol><li><div data-summary-evidence="f1" data-conclusion-kind="application-mismatch">'
    '基线疑似跑错应用。</div></li></ol>',
], ids=['omitted', 'legacy-list', 'legacy-edited'])
def test_report_exports_saved_application_mismatch_in_visible_summary(tmp_path, with_overview, saved_warning):
    data = json.loads((ROOT/'sample_report_data.json').read_text(encoding='utf-8'))
    data['report_layout'] = {'has_baseline': True}
    mismatch = dict(execution_id='run-wrong', position='whole', side='baseline',
                    application='com.whatsapp', cue='WhatsApp', actual='com.xingin.xhs')
    evidence = dict(
        summary_html=f'<section><h2>操作总结</h2><p>原有统计。</p>{saved_warning}</section>',
        execution_flow={'executions': [
            dict(execution_id='run-wrong', reason='application_mismatch', application_mismatch=mismatch),
            dict(execution_id='run-ok', status='comparable'),
        ]},
    )
    if with_overview:
        evidence['operation_summary'] = dict(overview={'text': '其他执行的丢帧增加。'}, items=[])
    data['overview']['operation_comparison'] = {'rows': [
        {'operation_statistics': {'html': '<p>统计</p>'}, 'operation_evidence': evidence}
    ]}
    before = deepcopy(data)
    for _ in range(2):
        exported = ''.join(ReportRenderer().chunks(data, scratch_dir=tmp_path))
        payload = json.loads(re.search(r'const REPORT_DATA = (.*?);</script>', exported, re.S)[1])
        published = payload['overview']['operation_comparison']['rows'][0]['operation_evidence']
        assert 'execution_flow' not in published
        if with_overview:
            summary = published['operation_summary']
            assert summary['overview']['text'] == '其他执行的丢帧增加。'
            warning = summary['application_review_html']
        else:
            warning = published['summary_html']
            assert '原有统计。' in warning
        assert warning.count('基线疑似跑错应用') == 1
        assert 'run-wrong' in warning and 'run-ok' not in warning
        assert 'com.whatsapp' in warning and 'com.xingin.xhs' in warning
        assert '本次操作不参与 codrax agent 双帧对比调查' in warning
        assert data == before


def test_operation_html_keeps_findings_and_sections_without_raw_resource_copies():
    from copy import deepcopy
    from perfsage.reporting import _project_codrax_reports

    gaps=dict(targeted_resources={'w':{'layer':'guest_unknown'}},missing_sources=['source'])
    ledger=dict(findings=[{'name':'Runnable'}],gaps=gaps)
    evidence=dict(resources={'stages':[1]},comparison_ledger=ledger,
                  summary_html='<p>摘要</p>',details_html='<p>缺口和实测明细</p>')
    original=deepcopy(evidence)
    overview=dict(operation_comparison=dict(rows=[dict(operation_evidence=evidence)]))
    projected=_project_codrax_reports(overview,True,None)
    published=projected['operation_comparison']['rows'][0]['operation_evidence']
    assert published==dict(summary_html=evidence['summary_html'],details_html=evidence['details_html'],
        comparison_ledger=dict(findings=ledger['findings'],gaps=dict(missing_sources=['source'])))
    assert evidence==original


def test_legacy_name_review_does_not_claim_a_saved_pair_was_excluded():
    from perfsage.reporting import _project_codrax_reports

    original = ('<li>执行 <code>run</code>，从名称推断的待测应用为 expected（线索「微信」）。'
                '操作窗口，基线实际运行 other，<strong>基线疑似跑错应用</strong>。</li>')
    evidence = dict(summary_html='<ul>' + original + '</ul>', application_name_inference=dict(
        application='expected', cue='微信', executions=[dict(execution_id='run', position='whole',
                                                         side='baseline', actual='other')]))
    rows = [dict(operation_evidence=evidence),
            dict(operation_evidence=dict(evidence, operation_summary=dict(overview=dict(text='旧总结'), items=[])))]
    projected = _project_codrax_reports(dict(operation_comparison=dict(rows=rows)), True, None)
    plain, revised = projected['operation_comparison']['rows']
    for html in (plain['operation_evidence']['summary_html'],
                 revised['operation_evidence']['operation_summary']['application_review_html']):
        assert html.count('基线疑似跑错应用') == 1
        assert 'other' in html and '不参与' not in html
        assert '未注明是否因此跳过双帧对比调查' in html


def test_codrax_answer_is_shared_outside_the_initial_payload(tmp_path):
    data=json.loads((ROOT/'sample_report_data.json').read_text(encoding='utf-8'))
    data['report_layout']={'has_baseline':True}
    answer='<html><body>'+'<p>原始深查证据</p>'*500+'<pre>&lt;script&gt;现有证据&lt;/script&gt;</pre></body></html>'
    attachments='<h2 id="runtime">运行时附件</h2>\n<table><tr><td>附件路径</td></tr></table>'
    original=answer.replace('<body>','<body>'+attachments).replace('</body>','<script>离线图表运行库</script></body>')
    markdown='## 运行时附件\n\n| 附件路径 |\n| --- |\n\n# 回答\n\n主要结论。'
    analysis={'html':'<iframe srcdoc="旧版重复报告"></iframe>',
              'frame_comparisons':[{'answer_html':original,'answer_markdown':markdown},{'answer_html':original},
                                   {'answer_html':'<p>短报告</p>','answer_markdown':'重复短报告'},
                                   {'answer_markdown':markdown,'status':'partial','error':'部分失败',
                                    'attempts':[{'failure':'内部诊断'}],'investigation_json_path':'local.json',
                                    'report':'local.html','investigation_json':{'result':'保留'},
                                    'clips':[{'path':'local.trace','trace_name':'original','start_ns':42}]}]}
    evidence={'summary_html':'<p>结论</p>','operation_summary':{'last_attempt':{'status':'succeeded'}}}
    data['overview']['operation_comparison']={'rows':[
        {'operation_statistics':{'html':'<p>统计</p>'},'operation_evidence':evidence,'agent_analysis':analysis}
    ]}
    data['overview']['trace_frame_analysis']={'groups':[{'agent_analysis':{'frame_comparisons':[{'answer_html':original}]}}]}
    before=deepcopy(data)
    exported=''.join(ReportRenderer().chunks(data,scratch_dir=tmp_path))
    payload=json.loads(re.search(r'const REPORT_DATA = (.*?);</script>',exported,re.S)[1])
    overview=payload['overview']
    staged=overview['operation_comparison']['rows'][0]['agent_analysis']
    assert 'html' not in staged
    frames=staged['frame_comparisons']
    ref=frames[0]['answer_html_ref']
    assert frames[:2]==[{'answer_html_ref':ref},{'answer_html_ref':ref}]
    assert frames[2]=={'answer_html':'<p>短报告</p>'}
    assert frames[3]=={'answer_markdown':'\n# 回答\n\n主要结论。','status':'partial','error':'部分失败',
                       'investigation_json':{'result':'保留'},'clips':[{'trace_name':'original','start_ns':42}]}
    assert overview['trace_frame_analysis']['groups'][0]['agent_analysis']['frame_comparisons']==[{'answer_html_ref':ref}]
    packed=re.findall(r'<script type="application/gzip" id="codrax-answer-[^"]+">(.*?)</script>',exported)
    assert len(packed)==1 and json.loads(decompress(b64decode(packed[0])))==answer
    assert '旧版重复报告' not in exported and '原始深查证据' not in exported
    assert data==before
