import shutil
import subprocess
from pathlib import Path

import pytest

from perfsage.output_branding import MARKER,watermark_html


def test_offline_report_watermark_is_idempotent_and_preserves_content():
    original='<html><head><title>报告</title></head><body><p>原始证据 123ms</p></body></html>'
    marked=watermark_html(original)
    assert MARKER in marked and '原始证据 123ms' in marked
    assert 'codrax-output-watermark' in marked and 'CodraxWatermark' in marked
    assert watermark_html(marked)==marked
    assert 'src="http' not in marked
    assert '<title>Codrax · 报告</title>' in marked
    assert '<meta name="generator" content="Codrax">' in marked
    assert 'rel="icon"' in marked and 'data:image/svg+xml;base64,' in marked


def test_branded_filename_republishes_legacy_alias_without_stale_content(tmp_path):
    from perfsage.output_branding import write_report,report_path,public_output_name
    from perfsage.report_recovery import atomic_text
    legacy=tmp_path/'report.html'
    output=write_report(legacy,'first',atomic_text)
    assert output.name=='codrax-report.html' and output.read_text()=='first'
    assert legacy.read_text()=='first' and legacy.samefile(output)
    write_report(legacy,'second',atomic_text)
    assert legacy.read_text()=='second' and legacy.samefile(output)
    assert report_path(tmp_path)==output
    assert public_output_name('report.html')=='codrax-report.html'
    assert public_output_name('result.json')=='result.json'


def test_custom_filename_and_unsupported_link_storage(tmp_path,monkeypatch):
    import os
    from perfsage.output_branding import write_report
    from perfsage.report_recovery import atomic_text
    def unsupported(*args):raise OSError('no hardlinks')
    monkeypatch.setattr(os,'link',unsupported)
    output=write_report(tmp_path/'report.html','content',atomic_text)
    assert output.name=='codrax-report.html'
    assert (tmp_path/'report.html').read_text()=='content'
    assert not list(tmp_path.glob('.report-link-*'))
    custom=tmp_path/'review.html'
    assert write_report(custom,'custom',atomic_text)==custom


def test_svg_watermark_has_its_own_space_and_skips_icons():
    node=shutil.which('node')
    if not node:pytest.skip('Node unavailable')
    script=Path(__file__).parents[1]/'src/perfsage/workbench/web/watermark.js'
    code=r'''
const assert=require('node:assert/strict');
class Svg {
  constructor(box){this.attrs={viewBox:box};this.children=[];}
  matches(){return true;}
  querySelectorAll(){return [];}
  hasAttribute(key){return key in this.attrs;}
  getAttribute(key){return this.attrs[key] ?? null;}
  setAttribute(key,value){this.attrs[key]=value;}
  append(child){this.children.push(child);}
}
global.window={};global.document={readyState:'loading',addEventListener(){},createElementNS(){return new Svg('');}};
eval(require('node:fs').readFileSync(process.argv[1],'utf8'));
const chart=new Svg('0 0 720 330');window.CodraxWatermark.mount(chart);window.CodraxWatermark.mount(chart);
assert.equal(chart.children.length,1);assert.equal(chart.children[0].textContent,'Codrax');
assert.equal(chart.attrs.viewBox,'0 0 720 348');assert(Number(chart.children[0].attrs.y)>330);
assert.equal(chart.children[0].attrs['pointer-events'],'none');
const icon=new Svg('0 0 24 24');window.CodraxWatermark.mount(icon);assert.equal(icon.children.length,0);
'''
    result=subprocess.run([node,'-e',code,str(script)],capture_output=True,text=True,timeout=20)
    assert result.returncode==0,result.stderr
