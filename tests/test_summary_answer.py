from perfsage.vnext.summary_answer import answer_html, answer_markdown


def test_delivery_catalog_paragraph_is_omitted_without_rewriting_performance_answer():
    body='<p>测量高负载两侧影响相同，未发现该项劣化。</p>'
    inventory='<p>登记与覆盖：briefing.json 记录来源，execution-pairs.jsonl 记录归属，facts-index.jsonl 索引文件。</p>'
    assert answer_html('<main><h1>回答</h1>'+body+inventory+'<p>证据缺口仍保留。</p></main>') == body+'<p>证据缺口仍保留。</p>'


def test_display_identifiers_changes_text_only_and_preserves_raw_links():
    from perfsage.vnext.summary_answer import display_identifiers
    raw='<p>操作 <code>operation-abc</code>；逐执行看：0f0b14a38cd0</p><a href="/operation-abc">原始证据</a><p>100版本_0f0b14a38cd0_ftrace</p>'
    assert display_identifiers(raw, {'operation-abc':'容器重启', '0f0b14a38cd0':'执行 1'}) == '<p>操作 <code>容器重启</code>；逐执行看：执行 1</p><a href="/operation-abc">原始证据</a><p>100版本_0f0b14a38cd0_ftrace</p>'


def test_answer_body_preserves_markup_lists_and_problem_subheading():
    body='\r\n<h3>主要差异/问题</h3><p>A &amp; B <code>x</code>\r\n逐字保留</p><ol><li>数量差 0</li><li>原因未知</li></ol>\r\n'
    raw='<html><head><style>body{background:black}</style></head><body><main><h1>问题</h1><p>request</p><h1>回答</h1>'+body+'<h2>跨工件关系边界（系统确定性）</h2><p>appendix</p></main></body></html>'
    assert answer_html(raw)==body


def test_file_evidence_roster_is_removed_but_conclusion_is_unchanged():
    raw='<main><h1>问题</h1><p>输入</p><h1>回答</h1><p>初步回答</p><ol><li><strong>briefing.json</strong> — 文件证据</li></ol><p><strong>结论：</strong> 证据不足</p><p><strong>引用</strong>：</p><ul><li>raw JSON</li></ul></main>'
    assert answer_html(raw)=='<p>初步回答</p><p><strong>结论：</strong> 证据不足</p>'


def test_numbered_quantitative_reasoning_and_source_text_are_not_a_roster():
    body='<h2>有证据支撑的数量差异</h2><ol><li><code>briefing.json</code> 登记 11/11</li></ol><p>正文中的引用与系统补充不是章节边界。</p>'
    assert answer_html('<main><h1>回答</h1>'+body+'<blockquote><p><strong>系统补充：</strong>证据</p></blockquote></main>')==body


def test_fragment_fallback_and_markdown_fences():
    assert answer_html('<p>legacy &amp; 原文</p>')=='<p>legacy &amp; 原文</p>'
    raw='# 问题\n```text\n# 回答\n输入内容\n```\n# 回答\n正文 **保留**\n\n**引用**：\n- 附件\n'
    assert answer_markdown(raw)=='正文 **保留**\n\n'
