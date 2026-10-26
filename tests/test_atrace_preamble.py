"""Recognize the atrace envelope without hiding actual malformed event text."""
import pytest

from test_native_source_integrity import execute
from test_native_cpu_frequency_domains import _trace


@pytest.mark.parametrize('prefix',['capturing trace... done\nTRACE:\n','TRACE:\r\n'])
def test_atrace_preamble_does_not_reject_startup_roots(tmp_path,prefix):
    path=tmp_path/'capture.ftrace';_trace(path)
    path.write_bytes((prefix+path.read_text('utf-8')).encode('utf-8'))
    findings=execute(tmp_path,path,'startup')
    assert findings
    assert any(row['primary_conclusion']['status']=='supported' for row in findings)
    assert all((row.get('query_coverage') or {}).get('trace_integrity',{}).get('status')!='loss_observed'
               for row in findings)


@pytest.mark.parametrize('text,prepend',[
    ('capturing trace... failed',True),('TRACE: damaged',True),('TRACE:',False)])
def test_unknown_header_and_midstream_text_keep_integrity_gate(tmp_path,text,prepend):
    path=tmp_path/'capture.ftrace';_trace(path);body=path.read_text('utf-8')
    path.write_bytes((text+'\n'+body if prepend else body+'\n'+text+'\n').encode('utf-8'))
    findings=execute(tmp_path,path,'startup')
    assert findings
    assert all(row['primary_conclusion']['reason']=='trace_capture_integrity_incomplete' for row in findings)
