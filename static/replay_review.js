// Runs after the saved report has loaded. The CLI uses the same renderer.
globalThis.PerfSageReplayReview=(()=>{
  const {inspect,samples,labels,levels,checks}=PerfSageReplayQuality;
  const platforms={android:'安卓',aosp:'安卓',harmony:'鸿蒙',guest:'卓易通'};
  const seconds=t=>(t/1e6).toFixed(3)+' s';
  const side=s=>s==='target'?'目标':'基线';
  function el(tag,text,cls){
    const node=document.createElement(tag);
    if(text!=null)node.textContent=text;
    if(cls)node.className=cls;
    return node;
  }
  function button(label,action,cls){
    const b=el('button',label,cls);
    b.type='button';b.onclick=action;
    return b;
  }
  function download(data){
    const link=el('a');
    link.href=URL.createObjectURL(new Blob([JSON.stringify(data,null,2)],{type:'application/json'}));
    link.download='replay-verdicts.json';link.click();
    setTimeout(()=>URL.revokeObjectURL(link.href),1000);
  }
  function render(root,report,result,close){
    root.replaceChildren();
    root.classList.add('rq');
    const {steps,counts,coverage:c}=result;
    const byStep=new Map();
    for(const issue of result.issues){
      if(!byStep.has(issue.step))byStep.set(issue.step,[]);
      byStep.get(issue.step).push(issue);
    }
    const head=el('div',null,'rq-head');
    const heading=el('div');
    heading.append(el('h2','用户操作回放验收'),el('p',
      [...new Set(steps.map(s=>platforms[s.platform]||s.platform||'平台未知'))].join(' / ')+
      '　'+result.cases+' 个用例　'+result.operations+' 个操作（按侧计）　'+result.samples.toLocaleString('zh-CN')+
      ' 个检查时刻　'+(result.mode==='deep'?'含反向定位复查':'事件边界检查')));
    head.append(heading);
    if(close)head.append(button('关闭',close));
    root.append(head);
    const cards=el('div',null,'rq-counts');
    const picks=samples(result);
    let filter='sample',page=0,keyword='';
    for(const status of levels){
      const b=button(labels[status],()=>select(status),status);
      b.append(el('strong',counts[status]));
      cards.append(b);
    }
    root.append(cards);
    const facts=el('div',null,'rq-facts');
    for(const [name,n] of [['确认应用前台的操作',c.appFocus],['有坐标的操作',c.gesture],
      ['已绘制的应用交接',c.transition],['丢帧慢放标记',c.slowMarks],
      ['双侧可对照步骤',result.paired],['仅按步骤并排',c.stepOnly]]){
      const f=el('span',name+' ');f.append(el('b',n));facts.append(f);
    }
    if(steps.some(s=>s.platform==='guest'))facts.append(el('span','宿主触点 '+c.hostGesture+'　客体触点 '+c.guestGesture+'（按操作计）'));
    const unresolved=steps.filter(s=>s.identity==='unresolved');
    facts.append(el('span','系统轨道 '+steps.filter(s=>s.identity==='system').length+
      '　应用轨道身份未识别 '+unresolved.length+'（其中短名 '+unresolved.filter(s=>s.identityBasis==='short_name').length+'）'));
    root.append(facts);
    const note=el('p','自动检查回放数据与播放器状态的一致性。画面为示意，未核实真实屏幕内容。'+
      (c.limited?c.limited+' 个密集操作只抽查部分边界。':'')+
      (result.hasCards?'':'输入未含报告帧卡，无法核对帧卡位置。'),'rq-note');
    root.append(note);
    const toolbar=el('div',null,'rq-tools');
    const sample=button('优先抽查 '+picks.length,()=>select('sample'));
    const all=button('全部操作',()=>select('all'));
    const search=el('input');search.placeholder='查找用例、执行 ID 或应用';search.setAttribute('aria-label',search.placeholder);
    search.oninput=()=>{keyword=search.value.trim().toLowerCase();select('all');};
    const verdicts=new Map();
    const save=button('导出复核结果',()=>download({schema:'replay-review/1',operations:steps.length,
      decisions:[...verdicts].map(([i,value])=>({step:i,verdict:value,status:steps[i].status,
        side:steps[i].side,us:steps[i].us,reasons:steps[i].reasons}))}));
    save.disabled=true;
    toolbar.append(sample,all,search,save);
    root.append(toolbar);
    const list=el('div',null,'rq-list'),pager=el('div',null,'rq-pager');
    root.append(list,pager);
    const indices=steps.map((_,i)=>i);
    function select(value){filter=value;page=0;paint();}
    function paint(){
      list.replaceChildren();pager.replaceChildren();
      sample.classList.toggle('chosen',filter==='sample');all.classList.toggle('chosen',filter==='all');
      [...cards.children].forEach((b,i)=>b.classList.toggle('chosen',levels[i]===filter));
      const hits=(filter==='sample'?picks:indices).filter(i=>{
        const s=steps[i];
        return (filter==='sample'||filter==='all'||s.status===filter)&&
          (!keyword||[s.scene,s.name,s.execution,s.app,s.source].join(' ').toLowerCase().includes(keyword));
      });
      if(!hits.length)list.append(el('p','当前范围没有符合条件的操作。'));
      const size=10;
      for(const i of hits.slice(page*size,page*size+size)){
        const s=steps[i],issues=byStep.get(i)||[];
        const line=el('article',null,'rq-row');
        const left=el('div');
        left.append(el('small',side(s.side)+' · '+(s.execution==null?'执行 ID 未提供':'执行 ID '+s.execution)+' · '+s.scene),
          el('h3',(s.ordinal!=null?'#'+s.ordinal+'　':'')+(s.name||'未命名操作')+(s.app?'　·　'+s.app:'')));
        left.append(el('small',[s.diagnostic,s.frames+' 帧',s.janks+' 处丢帧',s.transitions?s.transitions+' 次交接':null,
          s.pair==='step'?'按操作起点并排':null,s.omitted?'跳过 '+s.omitted+' 个边界':null].filter(Boolean).join('　')));
        if(s.fidelity)left.append(el('small',s.fidelity.label));
        left.title='来源 '+(s.source||'未提供');
        if(s.identity==='unresolved')left.append(el('small',
          (s.platform==='guest'?'客体应用未识别':'绘制应用未识别')+(s.identityBasis==='short_name'?' · 进程短名缺少完整包名证据':'')));
        if(s.platform==='guest'&&s.layers.includes('host')&&!s.layers.includes('guest'))
          left.append(el('small','未见客体坐标，宿主触点不证明应用内点击目标'));
        const middle=el('div');
        middle.append(el('span',labels[s.status],'rq-tag '+s.status));
        const show=us=>PerfSageReplay.open(report,{...s,us},'review');
        const playable=s.end>0&&!s.reasons.includes('missing_replay');
        for(const x of issues){
          const text=checks[x.reason][1]+' · '+seconds(x.us)+(x.line!=null?' · 行 '+x.line:'');
          middle.append(playable?button(text,()=>show(x.us),'rq-link'):el('small',text));
        }
        if(s.insufficient)middle.append(el('small','无可供核对的画面或输入事件'));
        const right=el('div',null,'rq-actions');
        const play=button(playable?'定位 '+seconds(s.us):'缺少轨道',()=>show(s.us),'rq-play');play.disabled=!playable;
        const verdict=el('select');verdict.setAttribute('aria-label','人工复核结果');
        for(const [k,name] of [['','未复核'],['ok','符合预期'],['wrong','确认异常'],['uncertain','无法判断']])
          verdict.add(new Option(name,k));
        verdict.value=verdicts.get(i)||'';
        verdict.onchange=()=>{
          if(verdict.value)verdicts.set(i,verdict.value);else verdicts.delete(i);
          save.textContent='导出复核结果 ('+verdicts.size+')';save.disabled=!verdicts.size;
        };
        right.append(play,verdict);line.append(left,middle,right);list.append(line);
      }
      if(hits.length>size){
        const prev=button('上一页',()=>{page--;paint();}),next=button('下一页',()=>{page++;paint();});
        prev.disabled=!page;next.disabled=(page+1)*size>=hits.length;
        pager.append(prev,el('span',(page+1)+' / '+Math.ceil(hits.length)),next);
      }
    }
    paint();
  }
  function attach(report){
    if(!report?.frame?.user_operation_replays?.length)return;
    const host=document.querySelector('#operationComparisonPanel .panel-header')||document.querySelector('main')||document.body;
    const entry=button('回放验收 · 检查中',()=>{},'pager-btn rq-entry');
    entry.disabled=true;host.append(entry);
    const work=inspect(report);
    const defer=fn=>window.requestIdleCallback?window.requestIdleCallback(fn,{timeout:1200}):setTimeout(fn,40);
    function run(deadline){
      if(document.querySelector('dialog.user-replay[open]')){setTimeout(()=>defer(run),500);return;}
      const start=performance.now();
      let out;
      try{
        do{out=work.next();}
        while(!out.done&&performance.now()-start<6&&(!deadline||deadline.timeRemaining()>2));
      }catch(error){
        entry.textContent='回放验收未完成';entry.title=error.message;console.error(error);return;
      }
      if(!out.done){defer(run);return;}
      const result=out.value;
      entry.disabled=false;
      const n=result.counts.error+result.counts.review;
      entry.textContent='回放验收 · '+(n?n+' 项需复核':result.counts.gap?result.counts.gap+' 项证据不足':result.operations+' 项');
      let view;
      entry.onclick=()=>{
        if(!view){
          view=el('dialog');view.setAttribute('aria-label','用户操作回放验收');document.body.append(view);
          render(view,report,result,()=>view.close());
        }
        view.showModal();
      };
    }
    defer(run);
  }
  return {attach,render};
})();
if(typeof document!=='undefined'&&typeof REPORT_DATA!=='undefined')PerfSageReplayReview.attach(REPORT_DATA);
