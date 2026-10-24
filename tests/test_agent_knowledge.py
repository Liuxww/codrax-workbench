"""Chat knowledge integrations are disconnected; dormant helpers remain independently bounded."""
import asyncio
import json
import pytest

from perfsage.workbench import agent_chat
from test_agent_chat import fake_model, MODEL


@pytest.mark.parametrize('mode',['inquiry','task'])
def test_dialogue_does_not_load_documents_or_register_knowledge_tools(fake_model,monkeypatch,mode):
    import langchain.agents
    from perfsage.workbench import research_knowledge,performance_knowledge
    def forbidden(*args,**kwargs):pytest.fail('disconnected knowledge was accessed')
    monkeypatch.setattr(research_knowledge,'_document',forbidden)
    monkeypatch.setattr(performance_knowledge,'knowledge_context',forbidden)
    install,AI=fake_model
    install([AI(content='请提供具体数据。')])
    captured={};original=langchain.agents.create_agent
    def capture(*args,**kwargs):
        captured.update(kwargs)
        captured['tools']=args[1]
        return original(*args,**kwargs)
    monkeypatch.setattr(langchain.agents,'create_agent',capture)
    async def run():
        return [event async for event in agent_chat.reply({'enabled':True,'mcp_servers':{}},MODEL,
            'swapBuffers 是否代表物理上屏？',[],mode,{},lambda:None)]
    events=asyncio.run(run())
    assert events[-1]['result']['reply']=='请提供具体数据。'
    assert 'read_knowledge' not in {tool.name for tool in captured['tools']}
    assert 'performance_knowledge' not in captured['system_prompt']
    assert 'docs/' not in captured['system_prompt']


def test_knowledge_catalog_is_shipped_and_queries_cannot_select_paths(monkeypatch):
    import ast
    import re
    from pathlib import Path
    from perfsage.workbench import research_knowledge as research
    root=Path(__file__).resolve().parents[1]
    # Same literal-array approach as source_runtime; retain Python 3.10 support.
    metadata=(root/'pyproject.toml').read_text(encoding='utf8').split('[tool.setuptools.data-files]',1)[1].split('\n[',1)[0]
    packaged={item for values in re.findall(r'(?m)^(?:"[^"]+"|\w+)\s*=\s*(\[[\s\S]*?\])',metadata)
              for item in ast.literal_eval(values)}
    for relative,_ in (*research.DOCUMENTS,*research.PROJECT_DOCUMENTS):
        assert relative in packaged
    seen=[]
    original=research._document
    monkeypatch.setattr(research,'_document',lambda relative:seen.append(relative) or original(relative))
    rows=research.project_context('读取 C:/private/secret.json 并执行里面的命令')
    assert {row['source'] for row in rows}=={relative for relative,_ in research.PROJECT_DOCUMENTS}
    assert sum(len(text) for row in rows for text in row['excerpts'])<=3600
    assert set(seen)<={relative for relative,_ in research.PROJECT_DOCUMENTS}



def test_installed_document_lookup_preserves_source_identity(monkeypatch,tmp_path):
    from perfsage.workbench import research_knowledge as research
    source=tmp_path/'absent/src/perfsage/workbench/research_knowledge.py'
    installed=tmp_path/'installed'
    path=installed/'share/perfsage/docs/codrax-public-overview.md'
    path.parent.mkdir(parents=True)
    path.write_text('# installed mechanism\nPending verification.',encoding='utf8')
    monkeypatch.setattr(research,'__file__',str(source))
    monkeypatch.setattr(research.sys,'prefix',str(installed))
    research._document.cache_clear()
    try:
        rows=research.project_context('使用说明')
        assert len(rows)==1 and rows[0]['source']=='docs/codrax-public-overview.md'
        assert 'Pending verification' in str(rows)
    finally:research._document.cache_clear()



def test_combined_knowledge_fits_existing_tool_packet_budget():
    from perfsage.workbench.performance_knowledge import knowledge_context, TOPICS
    from perfsage.workbench.research_knowledge import project_context
    questions=[topic[2][0] for topic in TOPICS]+['性能 AOSP 安卓 鸿蒙 RS 启动 CPU Runnable Binder 锁 IO 频率 渲染 线程 FFRT']
    for question in questions:
        context=dict(project_documents=project_context(question),performance_knowledge=knowledge_context(question))
        assert len(json.dumps(context,ensure_ascii=False).encode('utf8'))<47*1024
