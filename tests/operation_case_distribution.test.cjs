'use strict';
const fs=require('node:fs'),path=require('node:path'),assert=require('node:assert/strict');
const {chromium}=require('playwright');
const root=path.resolve(__dirname,'..');
const source=fs.readFileSync(path.join(root,'static/report.js'),'utf8');
const start=source.indexOf('  function mountUnifiedScopeDashboard(');
const end=source.indexOf('  function renderUnifiedScopeDashboards(',start);
assert(start>=0&&end>start);
async function main(){
  const browser=await chromium.launch({headless:true,chromiumSandbox:true,
    ...(process.env.PERFSAGE_TEST_CHROME?{executablePath:process.env.PERFSAGE_TEST_CHROME}:{channel:'chrome'})});
  try{
    const page=await browser.newPage();
    const sections=[['A','one'],['A','two'],['B','one']];
    const body='<div class="scope-filters"><select id="application-filter"><option>A</option><option>B</option></select><select id="case-filter"></select><span id="filter-status"></span></div>'+
      '<section class="overview"><h2>Operation counts</h2>'+sections.map(([app,testcase])=>`<section data-operation-case-distribution data-distribution-app="${app}" data-distribution-case="${testcase}"><h3>${app}-${testcase}-distribution</h3><p>Saved counts</p></section>`).join('')+'</section>'+sections.map(([app,testcase])=>`<article data-app="${app}" data-case="${testcase}"><h2>${app}-${testcase}</h2><h3>Frame details</h3></article>`).join('');
    await page.setContent('<div id="host"></div>');
    await page.addScriptTag({content:`const REPORT_DATA=${JSON.stringify({unified_scope_previews:{pages:{operation:body}}})};${source.slice(start,end)};mountUnifiedScopeDashboard('host','operation');`});
    const state=()=>page.evaluate(()=>{
      const r=document.getElementById('host').shadowRoot;
      return {visible:[...r.querySelectorAll('[data-operation-case-distribution]')].filter(x=>!x.hidden).map(x=>x.dataset.distributionApp+'-'+x.dataset.distributionCase),
        directory:r.querySelector('.scope-directory ul').textContent};
    });
    assert.deepEqual((await state()).visible,['A-one']);
    assert((await state()).directory.includes('A-one-distribution'));
    assert(!(await state()).directory.includes('A-two-distribution'));
    await page.evaluate(()=>{const r=document.getElementById('host').shadowRoot;const s=r.querySelector('#case-filter');s.value='';s.dispatchEvent(new Event('change'));});
    assert.deepEqual((await state()).visible,['A-one','A-two']);
    await page.evaluate(()=>{const r=document.getElementById('host').shadowRoot;const s=r.querySelector('#application-filter');s.value='B';s.dispatchEvent(new Event('change'));});
    assert.deepEqual((await state()).visible,['B-one']);
    const final=await state();assert(!final.directory.includes('A-two'));assert(!final.directory.includes('A-one'));
    console.log('PASS actual Chrome dashboard: distribution follows application/case filters, all cases retain separate tables.');
  }finally{await browser.close();}
}
main().catch(error=>{console.error(error);process.exitCode=1;});
