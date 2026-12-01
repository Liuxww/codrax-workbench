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


def test_codrax_answer_is_shared_outside_the_initial_payload(tmp_path):
    data=json.loads((ROOT/'sample_report_data.json').read_text(encoding='utf-8'))
    data['report_layout']={'has_baseline':True}
    answer='<html><body>'+'<p>原始深查证据</p>'*500+'<pre>&lt;script&gt;现有证据&lt;/script&gt;</pre></body></html>'
    attachments='<h2 id="runtime">运行时附件</h2>\n<table><tr><td>附件路径</td></tr></table>'
    original=answer.replace('<body>','<body>'+attachments).replace('</body>','<script>离线图表运行库</script></body>')
    markdown='## 运行时附件\n\n| 附件路径 |\n| --- |\n\n# 回答\n\n主要结论。'
    analysis={'html':'<iframe srcdoc="旧版重复报告"></iframe>',
              'frame_comparisons':[{'answer_html':original,'answer_markdown':markdown},{'answer_html':original},
                                   {'answer_html':'<p>短报告</p>'}]}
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
    assert frames[:2]==[{'answer_html_ref':ref,'answer_markdown':'\n# 回答\n\n主要结论。'},{'answer_html_ref':ref}]
    assert frames[2]=={'answer_html':'<p>短报告</p>'}
    assert overview['trace_frame_analysis']['groups'][0]['agent_analysis']['frame_comparisons']==[{'answer_html_ref':ref}]
    packed=re.findall(r'<script type="application/gzip" id="codrax-answer-[^"]+">(.*?)</script>',exported)
    assert len(packed)==1 and json.loads(decompress(b64decode(packed[0])))==answer
    assert '旧版重复报告' not in exported and '原始深查证据' not in exported
    assert data==before
