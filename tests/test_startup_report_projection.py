from perfsage.startup_report_projection import without_request_html,without_request_markdown


def test_only_transcript_request_removed_and_answer_preserved():
    answer='<h1 id="answer">回答</h1><h2>问题</h2><p>证据与建议</p><script>const x="<h1>问题</h1>";</script>'
    text='<html><body><h1 id="question"><span>问题</span></h1><pre>RAW_JSON</pre><table><tr><td>附件</td></tr></table>'+answer+'</body></html>'
    assert without_request_html(text)=='<html><body>'+answer+'</body></html>'
    assert without_request_html(answer)==answer
    markdown='# 问题\nRAW_JSON\n\n# 回答\n## 问题\n证据与建议\n'
    assert without_request_markdown(markdown)=='# 回答\n## 问题\n证据与建议\n'
    assert without_request_markdown('# 问题\n只有正文，没有回答边界')=='# 问题\n只有正文，没有回答边界'
