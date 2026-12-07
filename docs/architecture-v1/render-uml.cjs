/* Documentation-only generator. npm: @viz-js/viz; optional PNG: sharp. */
'use strict';
const fs = require('fs'), path = require('path');
const { instance } = require('@viz-js/viz');
const root = __dirname;
const model = JSON.parse(fs.readFileSync(path.join(root,'uml-model.json'),'utf8'));
const esc = text => String(text).replace(/&/g,'&amp;').replace(/</g,'&lt;').replace(/>/g,'&gt;').replace(/"/g,'&quot;');
const q = text => JSON.stringify(String(text));
const relation = {
 inheritance:['--|>','solid','empty','none'],
 dependency:['..>','dashed','normal','none'],
 association:['-->','solid','normal','none'],
 composition:['*--','solid','none','diamond'],
 realization:['..|>','dashed','empty','none']
};
function validate() {
 const ids=new Set();
 for(const v of model.views) {
  if(ids.has(v.id)) throw Error('duplicate diagram '+v.id);
  ids.add(v.id);
  if(new Set(v.nodes).size!==v.nodes.length) throw Error('duplicate node '+v.id);
  for(const n of v.nodes) if(!model.classes[n]) throw Error('undefined class '+n);
  for(const [a,b,type] of v.edges) {
   if(!v.nodes.includes(a)||!v.nodes.includes(b)) throw Error('edge outside view '+v.id);
   if(!relation[type]) throw Error('unknown relation '+type);
   if(type==='realization'&&model.classes[b].kind!=='interface') throw Error('not an interface '+b);
   if(type==='realization') {
    for(const member of model.classes[b].members) {
     if(!model.classes[a].members.includes(member)) throw Error('interface member mismatch '+a+' -> '+b+': '+member);
    }
   }
  }
 }
 for(const n of Object.keys(model.classes)) if(!model.views.some(v=>v.nodes.includes(n))) throw Error('orphan '+n);
}
function sources(v) {
 const uml=['@startuml','title '+v.title,'hide empty members','skinparam shadowing false','skinparam classAttributeIconSize 0','skinparam defaultFontName Microsoft YaHei','left to right direction'];
 const dot=['digraph UML {','graph [rankdir=LR,bgcolor="white",pad="0.35",nodesep="0.45",ranksep="0.9",splines=polyline];','node [shape=plain,fontname="Microsoft YaHei"];','edge [fontname="Microsoft YaHei",fontsize=11,color="#6b7280",fontcolor="#374151",arrowsize=0.8];'];
 for(const n of v.nodes) {
  const c=model.classes[n],tag=c.kind==='cpp'?'C++':c.kind, members=v.summary?c.members.slice(0,1):c.members;
  uml.push((c.kind==='interface'?'interface':'class')+' '+n+' <<'+tag+'>> {',...members.map(x=>'  +'+x),'}');
  const header='<TR><TD ALIGN="CENTER" BGCOLOR="#f3f4f6"><FONT POINT-SIZE="11">&lt;&lt;'+esc(tag)+'&gt;&gt;</FONT><BR/><B>'+esc(n)+'</B></TD></TR>';
  const body=members.map(x=>'<TR><TD ALIGN="LEFT"><FONT FACE="Consolas" POINT-SIZE="12">+'+esc(x)+'</FONT></TD></TR>').join('');
  dot.push(q(n)+' [label=<<TABLE BORDER="1" CELLBORDER="0" CELLSPACING="0" CELLPADDING="8" COLOR="#9ca3af">'+header+'<HR/>'+body+'</TABLE>>];');
 }
 for(const [a,b,type,label] of v.edges) {
  const [symbol,style,head,tail]=relation[type];
  uml.push(a+' '+symbol+' '+b+' : '+label);
  dot.push(q(a)+' -> '+q(b)+' [style='+q(style)+',arrowhead='+q(head)+',arrowtail='+q(tail)+',dir=both,label='+q(label)+'];');
 }
 uml.push('@enduml');dot.push('}');
 return {uml:uml.join('\n')+'\n',dot:dot.join('\n')+'\n'};
}
function html() {
 const buttons=model.views.map((v,i)=>'<button type="button" data-view="'+esc(v.id)+'" aria-pressed="'+(i===0)+'">'+esc(v.title)+'</button>').join('');
 const panels=model.views.map((v,i)=>'<section id="'+esc(v.id)+'"'+(i?' hidden':'')+'><h2>'+esc(v.title)+'</h2><p><a href="'+v.id+'.svg" target="_blank" rel="noopener">打开矢量图</a> · <a href="'+v.id+'.puml">PlantUML 源码</a></p><div class="diagram"><img src="'+v.id+'.svg" alt="'+esc(v.title)+' UML 类图"></div></section>').join('');
 return '<!doctype html><html lang="zh-CN"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>codrax workbench 开发架构 UML</title><style>body{font-family:system-ui,"Microsoft YaHei",sans-serif;margin:0;color:#171717;background:#fafafa}main{max-width:1600px;margin:auto;padding:28px}h1{font-size:25px}h2{font-size:20px}p{line-height:1.7}nav{display:flex;gap:8px;flex-wrap:wrap}button{font:inherit;padding:9px 13px;border:1px solid #d4d4d4;border-radius:9px;background:white;cursor:pointer}button[aria-pressed=true]{background:#171717;color:white}a{color:#254d83}.diagram{background:white;border:1px solid #e5e5e5;border-radius:12px;padding:16px;overflow:auto}.diagram img{display:block;width:100%;min-width:900px}section{margin-top:24px}footer{margin-top:22px;color:#666}</style><main><h1>codrax workbench 开发架构 UML V1</h1><p>契约修订 '+esc(model.contract_revision || 'v1')+'，待评审冻结；不是当前实现说明。Python 业务编排，C++ 分析内核。单机 4000 Trace 上线底线 ≤8 小时，分布式理想目标 2–4 小时；环境配置待冻结。</p><p>实线菱形＝所有权组合；虚线三角＝接口实现；虚线箭头＝依赖；实线箭头＝关联。箭头表示代码依赖，不表示执行顺序。</p><nav>'+buttons+'</nav>'+panels+'<footer><a href="README.md">开发设计说明</a> · <a href="contracts.md">契约与验收</a> · <a href="migration.md">迁移计划</a> · <a href="acceptance-cases.json">验收场景</a> · <a href="performance-profile.json">性能目标</a><p>Codrax · 无外部资源，无真实 Trace 或私人配置。</p></footer></main><script>document.querySelectorAll("[data-view]").forEach(b=>b.addEventListener("click",()=>{document.querySelectorAll("section").forEach(s=>s.hidden=s.id!==b.dataset.view);document.querySelectorAll("[data-view]").forEach(x=>x.setAttribute("aria-pressed",String(x===b)))}));</script></html>';
}
(async()=>{
 validate();const viz=await instance();
 const selected=process.argv.find(arg=>arg.startsWith('--view='));
 const views=selected?model.views.filter(v=>v.id===selected.slice(7)):model.views;
 if(!views.length) throw Error('unknown diagram '+selected);
 for(const v of views) {
  const s=sources(v), svg=viz.renderString(s.dot,{format:'svg',engine:'dot'});
  if(!svg.includes('<svg')||!svg.includes('</svg>')) throw Error('invalid SVG '+v.id);
  fs.writeFileSync(path.join(root,v.id+'.puml'),s.uml);
  fs.writeFileSync(path.join(root,v.id+'.dot'),s.dot);
  fs.writeFileSync(path.join(root,v.id+'.svg'),svg);
  if(process.argv.includes('--png')) await require('sharp')(Buffer.from(svg)).resize({width:2200,withoutEnlargement:true}).png().toFile(path.join(root,v.id+'.png'));
 }
 if(!selected) fs.writeFileSync(path.join(root,'index.html'),html());
 console.log(JSON.stringify({classes:Object.keys(model.classes).length,views:views.length,validation:'passed'}));
})().catch(e=>{console.error(e);process.exitCode=1;});
