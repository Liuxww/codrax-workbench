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
    assert '<title>codrax workbench · 报告</title>' in marked
    assert 'aria-label="由 codrax workbench 生成">workbench</div>' in marked
    assert '<meta name="generator" content="Codrax">' in marked
    assert 'rel="icon"' in marked and 'data:image/svg+xml;base64,' in marked


def test_branded_filename_publishes_only_one_report(tmp_path):
    from perfsage.output_branding import write_report,report_path,public_output_name
    from perfsage.report_recovery import atomic_text
    legacy=tmp_path/'report.html'
    output=write_report(legacy,'first',atomic_text)
    assert output.name=='codrax-report.html' and output.read_text()=='first'
    assert not legacy.exists()
    write_report(legacy,'second',atomic_text)
    assert output.read_text()=='second' and not legacy.exists()
    assert report_path(tmp_path)==output
    assert public_output_name('report.html')=='codrax-report.html'
    assert public_output_name('result.json')=='result.json'


def test_custom_filename_and_historical_report_lookup(tmp_path):
    from perfsage.output_branding import write_report,report_path
    from perfsage.report_recovery import atomic_text
    legacy=tmp_path/'report.html'
    legacy.write_text('historical')
    assert report_path(tmp_path)==legacy
    output=write_report(tmp_path/'report.html','content',atomic_text)
    assert output.name=='codrax-report.html'
    assert legacy.read_text()=='historical'
    assert report_path(tmp_path)==output
    custom=tmp_path/'review.html'
    assert write_report(custom,'custom',atomic_text)==custom


@pytest.mark.parametrize('report_name',['report.html','codrax-report.html'])
def test_engine_status_resolves_actual_report_file(tmp_path,monkeypatch,report_name):
    from perfsage.vnext import engine
    (tmp_path/'import.json').write_text('{"run_id":"test"}',encoding='utf8')
    (tmp_path/report_name).write_text('report',encoding='utf8')
    class Catalog:
        def __init__(self,path):pass
        def stages(self,run_id):return []
    monkeypatch.setattr(engine,'Catalog',Catalog)
    status=engine.run_status(tmp_path)
    assert status['artifacts']['report.html']==str(tmp_path/report_name)
    assert len(status['artifacts'])==2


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
assert.equal(chart.children.length,1);assert.equal(chart.children[0].textContent,'workbench');
assert.equal(chart.attrs.viewBox,'0 0 720 348');assert(Number(chart.children[0].attrs.y)>330);
assert.equal(chart.children[0].attrs['pointer-events'],'none');
const icon=new Svg('0 0 24 24');window.CodraxWatermark.mount(icon);assert.equal(icon.children.length,0);
'''
    result=subprocess.run([node,'-e',code,str(script)],capture_output=True,text=True,timeout=20)
    assert result.returncode==0,result.stderr
