/* Local artifact QA only; does not operate the running workbench. */
'use strict';
const assert=require('assert'),fs=require('fs'),path=require('path');
const {pathToFileURL}=require('url');
const {chromium}=require('playwright');
(async()=>{
 const browser=await chromium.launch({channel:'msedge',headless:true});
 try {
  const page=await browser.newPage({viewport:{width:1440,height:1000}});
  const errors=[];page.on('pageerror',e=>errors.push(String(e)));
  await page.goto(pathToFileURL(path.join(__dirname,'index.html')).href);
  const count=await page.locator('button[data-view]').count();
  assert.equal(count,8);
  for(let i=0;i<count;i++){
   await page.locator('button[data-view]').nth(i).click();
   assert.equal(await page.locator('section:visible').count(),1);
   await page.locator('section:visible img').evaluate(img=>img.decode());
   assert(await page.locator('section:visible img').evaluate(img=>img.naturalWidth>0));
   assert.equal(await page.locator('button[aria-pressed=true]').count(),1);
  }
  for(const width of [1440,736,360]){
   await page.setViewportSize({width,height:1000});
   assert(await page.evaluate(()=>document.documentElement.scrollWidth<=window.innerWidth+1));
  }
  assert.deepEqual(errors,[]);
  console.log(JSON.stringify({views:count,images:'loaded',tab_navigation:'passed',outer_overflow:'none',page_errors:errors}));
 } finally {await browser.close();}
})().catch(e=>{console.error(e);process.exitCode=1;});
