/* Shared presentation branding; does not inspect or change analysis facts. */
(() => {
  'use strict';
  function mount(root=document) {
    const selector='svg[viewBox]:not([aria-hidden="true"])';
    const candidates=[...(root.matches?.(selector)?[root]:[]),...root.querySelectorAll(selector)];
    for(const svg of candidates) {
      if(svg.hasAttribute('data-codrax-watermark') || svg.getAttribute('aria-hidden')==='true') continue;
      const box=(svg.getAttribute('viewBox') || '').trim().split(/\s+/).map(Number);
      if(box.length!==4 || !box.every(Number.isFinite) || box[2]<100 || box[3]<=0) continue;
      svg.setAttribute('data-codrax-watermark','true');
      const margin=Math.max(18,box[2]*.018),y=box[1]+box[3];
      svg.setAttribute('viewBox',`${box[0]} ${box[1]} ${box[2]} ${box[3]+margin}`);
      const text=document.createElementNS(svg.namespaceURI,'text');
      for(const [key,value] of Object.entries({x:box[0]+box[2]-8,y:y+margin*.72,'text-anchor':'end',fill:'#777',stroke:'none','font-family':'Arial, sans-serif','font-size':margin*.66,'font-weight':500,'pointer-events':'none','aria-hidden':'true'})) text.setAttribute(key,String(value));
      text.textContent='workbench';svg.append(text);
    }
  }
  window.CodraxWatermark={mount};
  const start=()=>{mount();if(typeof MutationObserver!=='undefined') new MutationObserver(records=>{for(const record of records) for(const added of record.addedNodes) if(added.nodeType===1) mount(added);}).observe(document.body,{childList:true,subtree:true});};
  if(document.readyState==='loading') document.addEventListener('DOMContentLoaded',start,{once:true});else start();
})();
