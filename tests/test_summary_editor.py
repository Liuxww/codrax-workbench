import pytest

from perfsage.vnext import summary_agent, summary_editor


def test_editor_uses_only_bounded_facts_and_preserves_sleep_chain(monkeypatch):
    protected='<li><strong>主线程长休眠。</strong>目标帧 1689 等 Account-ApiDisp 85.861 ms，阻塞方优先级反转，就绪等待 85.735 ms。</li>'
    window='<li>layout 变慢 54.730 ms，未确认触发丢帧。原始路径 G:/private/trace 执行 ID 1.2.3.4。</li>'
    load='<li><strong>视图树遍历高负载</strong>，目标 4 帧，基线 0 帧。</li>'
    html=summary_editor.section_html('frames',[
        '<li>测试流程有差异。</li>',
        summary_editor.fact_html(window,'milestone-difference',5,54_730_000),
        summary_editor.fact_html(protected,'saved-sleep-root',1),
        '<li>2 帧待核实。</li>'])+summary_editor.section_html('roots',[
            summary_editor.fact_html(load,'root-increase',4)])
    async def response(settings,prompt,payload,check,**kwargs):
        sent=str(payload)
        assert 'layout' in sent and '54730000' in sent
        for excluded in ('Account-ApiDisp','1689','G:/private/trace','1.2.3.4','85.861'):
            assert excluded not in sent
        return {'sections':[dict(section='operation',paragraphs=[
            dict(topic='sleep',title='长休眠已追到阻塞线程',text='{{f2}}'),
            dict(topic='draw',title='绘帧相关工作变重',text='{{f3}}进一步看，{{f1}}')])]}
    monkeypatch.setattr(summary_agent,'request_operation_json',response)

    edited,receipt=summary_editor.edit({'enabled':True},html,lambda:None)
    assert receipt['status']=='langchain_verified'
    window_text,protected_text,load_text=map(summary_editor.fact_content,(window,protected,load))
    assert edited.index(window_text)<edited.index(load_text)<edited.index(protected_text)
    assert edited.count(protected_text)==edited.count(window_text)==edited.count(load_text)==1
    assert '长休眠已追到阻塞线程' not in edited
    draw=edited.split('data-summary-topic="draw"',1)[1].split('</li>',1)[0]
    assert draw.count('data-summary-evidence=')==2 and '进一步看，' in draw
    assert '<li>测试流程有差异。</li>' in edited and '<li>2 帧待核实。</li>' in edited
    assert summary_editor.edit(None,html,lambda:None)[0]==html


@pytest.mark.parametrize('answer',[
    {'sections':[]},
    {'sections':[dict(section='version',paragraphs=[dict(topic='draw',title='绘帧相关工作变重',text='{{f1}}{{f1}}')])]},
    {'sections':[dict(section='version',paragraphs=[dict(topic='draw',title='绘帧相关工作变重',text='{{f1}}{{f3}}')])]},
    {'sections':[dict(section='version',paragraphs=[dict(topic='draw',title='绘帧相关工作变重',text='{{f1}}因此造成 100 帧。{{f2}}')])]},
    {'sections':[dict(section='version',paragraphs=[dict(topic='draw',title='确定是根因',text='{{f1}}{{f2}}')])]},
    {'sections':[dict(section='version',paragraphs=[dict(topic='draw',title='绘帧相关工作变重',text='{{f1}}')])]},
])
def test_editor_uses_complete_local_report_for_invalid_output(monkeypatch,answer):
    import tenacity
    monkeypatch.setattr(tenacity,'wait_exponential',lambda **kwargs:tenacity.wait_none())
    html=summary_editor.section_html('version',[
        summary_editor.fact_html('<li>布局增量触发丢帧待核实。</li>','phase-elapsed',6),
        summary_editor.fact_html('<li>两个样本差 1 ms。</li>','cpu-running',2,1_000_000)])
    calls=[]
    async def response(*args,**kwargs):
        calls.append(kwargs['request_seconds'])
        return answer
    monkeypatch.setattr(summary_agent,'request_operation_json',response)
    edited,receipt=summary_editor.edit({'enabled':True},html,lambda:None)
    assert edited==html and receipt['status']=='deterministic_fallback'
    assert calls==[1200,1200,1200]
