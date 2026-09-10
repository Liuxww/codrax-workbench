import fs from 'node:fs/promises';
import { Presentation, PresentationFile } from '@oai/artifact-tool';

const OUT='F:/Pythonproject/PerfSage/outputs/product-intro-v1';
await fs.mkdir(OUT,{recursive:true});
const p=Presentation.create({slideSize:{width:1280,height:720}});
const C={ink:'#152A3A',muted:'#526878',accent:'#087E8B',bg:'#F5F7F8',dark:'#102632',white:'#F5F9FA',lime:'#BDEB87'};
const copy=[];
function t(s,str,x,y,w,h,size=26,color=C.ink,bold=false){
 const a=s.shapes.add({geometry:'textbox',position:{left:x,top:y,width:w,height:h},fill:'none',line:{fill:'none',width:0}});
 a.text=str;a.text.style={fontFamily:'Microsoft YaHei',typeface:'Microsoft YaHei',fontSize:size,color,bold,verticalAlignment:'top',wrap:'square',insets:{left:0,right:0,top:0,bottom:0}};return a;
}
function page(title,{dark=false,sub='',source='',notes=''}={}){
 const s=p.slides.add();s.background.fill=dark?C.dark:C.bg;
 t(s,title,70,60,1140,110,42,dark?C.white:C.ink,true);
 if(sub)t(s,sub,72,166,1130,68,23,dark?'#C1D2DB':C.muted);
 t(s,String(p.slides.items.length).padStart(2,'0'),1164,668,50,25,15,dark?'#A9BDC9':C.muted);
 if(source)t(s,source,72,654,1060,44,14,dark?'#A9BDC9':C.muted);
 s.speakerNotes.textFrame.setText(notes+(source?'\n来源：'+source:''));
 copy.push({title,notes,source});return s;
}
function rows(s,items,{start=260,gap=115,dark=false}={}){items.forEach(([h,b],i)=>{t(s,h,74,start+i*gap,295,75,28,dark?C.lime:C.accent,true);t(s,b,400,start+i*gap,795,90,26,dark?C.white:C.ink);});}
function table(s,values,y=246,height=340,widths=[255,420,465]){
 const tb=s.tables.add({rows:values.length,columns:values[0].length,left:72,top:y,width:1140,height,columnWidths:widths,values});
 tb.borders.assign({fill:'#D9E1E5',width:1,style:'solid'});
 for(let r=0;r<values.length;r++)for(let c=0;c<values[0].length;c++){const cell=tb.getCell(r,c);cell.fill=r===0?C.dark:(r%2?'#FFFFFF':'#EAF0F2');cell.text.style={fontSize:r===0?22:21,typeface:'Microsoft YaHei',fontFamily:'Microsoft YaHei',color:r===0?C.white:C.ink,bold:r===0};}
 return tb;
}

let s=page('Codrax + PerfSage',{dark:true,source:'产品介绍初稿 · 案例采用仓库演示数据',notes:'对外始终作为一套系统介绍，不拆分产品职责。开场承诺是帮助工程师从性能异常走到有证据的优化建议；当前不承诺自动上线和自动实测闭环。'});
t(s,'从一次卡顿，\n走到有依据的改法',72,245,1100,190,64,C.white,true);
t(s,'性能分析与优化系统',75,499,950,58,30,C.lime);
t(s,'把运行事实、系统机制和源码联系起来，让优化有据可查。',75,562,1100,45,24,'#C1D2DB');

s=page('Trace 已经有了，为什么定位仍然很慢？',{sub:'一次性能问题，往往需要工程师反复在多个证据之间切换。',notes:'以大家熟悉的工作经历建立共鸣。这里描述常见工作步骤，不声称已经测量人工耗时。'});
rows(s,[['找到异常','从大量帧与线程事件中，找出影响用户体验的关键片段。'],['解释原因','判断耗时来自执行、等待还是资源竞争，继续追查责任对象。'],['决定改法','回到源码核对机制、业务约束和副作用，再组织验证。']]);

s=page('一次启动变慢，先从哪里查？',{sub:'贯穿案例：启动关键路径上的重复同步 Binder 查询。',source:'合成输入：examples/issue_card.json；非线上实测',notes:'这是一组仓库合成样例。启动P95从1810到2360毫秒，增加550毫秒。318毫秒是输入中的主线程等待事实，不能直接从P95相减，也不能当作可保证的收益。'});
[['1,810 ms','基线启动 P95'],['2,360 ms','当前启动 P95'],['+550 ms','版本差值']].forEach(([n,l],i)=>{t(s,n,74+i*390,276,375,95,52,i===2?C.accent:C.ink,true);t(s,l,77+i*390,383,370,45,24,C.muted);});
t(s,'最显眼的现象：主线程同步等待。\n真正要回答：为什么需要等这么多次？',75,493,1100,100,32,C.ink,true);

s=page('把“主线程在等”追到具体查询行为',{sub:'每一步都能回到运行事实或代码锚点，而不是只给出一个根因标签。',source:'合成输入：examples/issue_card.json；代码与证据 ID 均为样例',notes:'此页重述已提供的结构化事实，未在本轮执行Codrax原始Trace推理。91%是输入给出的重复参数比例，不能推出91%的调用可安全删除。应继续核对调用语义和状态变化。'});
rows(s,[['运行事实','17 次 Binder 调用；重复参数比例 91%；主线程等待 318 ms。'],['代码定位','StateManager.queryState 同步调用 service.queryState。'],['审查方向','核查同阶段查询是否重复，以及调用方能否共享同一份有效状态。']],{gap:112});

s=page('建议要具体到动作，也要带上约束',{sub:'这组样例把优化方向落到“合并关键路径中的重复请求”。',source:'样例输出：outputs/demo-proposal.json；约束：examples/issue_card.json',notes:'demo-proposal是已有样例输出，不是本轮线上运行结果。请求合并是候选建议。这里的审查条件和验证设计结合输入约束展开，不宣称修改已经完成。'});
rows(s,[['候选动作','在协调层合并同一阶段的重复查询，减少关键路径上的同步等待。'],['必须保留','状态一致性、异常行为，以及多用户切换与服务重启后的正确性。'],['如何验证','对照启动 P95、调用次数和等待耗时，并覆盖状态变化与失败回退。']]);

s=page('为什么只配置 Agent + Skill 还不够？',{sub:'Skill 可以表达分析方法；稳定交付还需要把方法变成可执行、可校验的过程。',source:'能力依据：README.md、docs/data-contract-v2.1.md、docs/code-index.md',notes:'这是一张能力需求比较，不是实测榜单。通用Agent如果接入同样的数据、工具和校验，也可以承担这些工作；本系统的价值是已集成的专用工程能力。不要声称通用Agent原理上做不到。'});
table(s,[['任务','仅描述方法仍需补齐','这套系统提供的支撑'],['理解性能事实','时序、单位、责任对象和证据语义','结构化运行事实与领域数据契约'],['查找相关代码','代码版本、调用关系与上下文范围','围绕代码锚点的有界检索'],['提出合适改法','适用条件、反例和业务约束','机制知识、方案分支与案例引用'],['控制结论质量','证据缺失、无效引用和模型失败','证据校验、条件化输出与降级']],245,350);

s=page('同样是 Shader 编译慢，改法也可能不同',{sub:'案例二：仓库演示保持问题类别相同，改变证据条件，得到不同建议。',source:'演示结果：outputs/shader_evidence_sensitivity.md；非线上收益实验',notes:'此处有已有演示输出支撑建议分支变化。不要把证据匹配分数称为准确率，因此不展示这些分数。'});
table(s,[['已具备的证据','建议方向','必须保留的边界'],['稳定 GLSL + 编译工具链','构建期生成 SPIR-V','版本键与运行时回退'],['场景的有限管线集合','进入场景前分批预热','时间预算、容量与取消点'],['可识别的动态变体','按版本键去重和缓存','控制组合数量与失效条件'],['只有编译归因和 GPU 信息','先确认 API、入口和资源身份','不直接给出精确改法']],[245][0],350,[370,370,400]);

s=page('证据不足时，给出下一步调查方向',{dark:true,sub:'Shader 演示中的真实输出片段',source:'outputs/shader_evidence_sensitivity.md · shader-context-limited',notes:'讲解时强调：缺少关键事实会改变输出范围。此处是建议分支中的需核查提示，不等同于所有入口都会返回同一个状态码。'});
t(s,'“需核查：检查当前编译入口使用 shaderc/GLSL、\nOpenGL 编译还是 Vulkan Pipeline 创建，并确认\n真实 Shader 身份与场景有限变体集合。”',75,273,1130,176,33,C.white);
t(s,'下一次采集与源码核查有了明确目标。',75,520,1100,60,32,C.lime,true);

s=page('版本变差时，还要区分存量问题与新增变化',{sub:'案例三：同语义帧对比，帮助确定本次版本排查的范围。',source:'合成演示：outputs/version_evidence_comparison_demo.md；未调用 LLM',notes:'样例包含20个目标帧，16个基线同样丢帧，4个基线未丢帧。基线已丢帧不代表没有进一步恶化，必须核对耗时差异及差异根因。此演示验证结构化方案流程，不能用于证明Codrax真实Trace归因准确率。'});
t(s,'20',75,270,280,95,76,C.ink,true);t(s,'目标帧',80,375,280,48,26,C.muted);
t(s,'16',467,270,280,95,76,C.ink,true);t(s,'基线同样丢帧',472,375,320,48,26,C.muted);
t(s,'4',870,270,280,95,76,C.accent,true);t(s,'基线未丢帧',875,375,320,48,26,C.muted);
t(s,'优先核查新增异常，同时检查持续问题是否进一步恶化。',77,499,1115,86,32,C.ink,true);

s=page('相对人工，价值落在具体工作步骤上',{sub:'工程师把注意力集中到关键判断，系统承担可重复的分析与整理。',notes:'此页是基于现有能力提出的工作方式与预期价值，不是已完成的效率实验。对专家的最终判断和业务约束保留人工审核。'});
table(s,[['工作环节','系统承担','工程师聚焦'],['大量异常的初步梳理','批量处理事实，聚合相同建议','判断重点场景和优先级'],['重复检索与证据整理','关联运行事实、代码和建议依据','核查关键因果与缺失事实'],['方案初稿与风险列举','提供候选动作、条件和验证计划','选择方案并确认业务语义'],['报告交付','生成可审查、可离线查看的报告','审查改动并组织实测']],248,344);

s=page('收益应通过同题对照来证明',{sub:'首轮试用直接记录人工投入、结果质量和改动效果。',notes:'明确说明当前材料没有可信的人工耗时对照和真机收益。可让人工与系统从同一输入独立分析，由专家复核，不把系统等待时间混同人工投入。补齐数据后此页应替换成对照结果。'});
rows(s,[['是否省时间','记录拿到可审查结论的总耗时，以及工程师实际投入时间。'],['是否值得信任','复核根因、关键证据和建议可用性，同时记录误判与补证据次数。'],['是否真的改善','方案实施后对照性能指标，并检查正确性、功耗和资源副作用。']]);

s=page('交付物让工程师可以继续往下做',{sub:'从问题证据到候选改法，每个结论都能被审查。',source:'样例节选：outputs/demo-proposal.json；报告能力：README.md',notes:'这是一页基于实际JSON字段的编辑摘要，不是假冒产品界面截图。可在演示时打开已有离线HTML报告，但其中数据仍是演示数据。'});
t(s,'关键路径请求合并',77,267,1095,58,36,C.accent,true);
t(s,'修改对象   StateManager.queryState\n修改动作   合并同一阶段的重复请求\n风险边界   保留原有异常和失效语义\n收益依据   预计减少重复等待，尚未实测',80,351,1100,212,29,C.ink);

s=page('第一次试用，从一个已分析过的问题开始',{dark:true,sub:'让熟悉这个问题的工程师，直接判断系统有没有帮助。',notes:'这是建议的试用流程，不暗示已有自助产品入口。真实入口、联系人和所需原始数据格式由部署环境确认；本版不虚构链接。'});
rows(s,[['准备同一份输入','选一个已有人工结论的案例，准备运行证据、版本与相关源码。'],['独立跑一遍分析','查看系统给出的根因依据、候选动作和待确认事项。'],['一起核对结果','记录节省的工作、遗漏的判断，以及值得进入实测的建议。']],{dark:true,gap:113});

s=page('让每次性能排查，\n更快走到有依据的行动。',{dark:true,notes:'收尾回到用户价值。邀请听众提供已知问题进行对照，不承诺未经验证的准确率、耗时或修复收益。'});
t(s,'Codrax + PerfSage',75,302,1100,76,52,C.lime,true);
t(s,'带一个你熟悉的问题来，\n看它能替你完成哪些工作。',77,441,1110,140,39,C.white);

for(let i=0;i<p.slides.items.length;i++){
 const slide=p.slides.items[i];
 const img=await p.export({slide,format:'png',scale:1});
 await fs.writeFile(`${OUT}/slide-${String(i+1).padStart(2,'0')}.png`,new Uint8Array(await img.arrayBuffer()));
 console.log(`Rendered ${i+1}/${p.slides.items.length}`);
}
await (await PresentationFile.exportPptx(p)).save(`${OUT}/Codrax_PerfSage_产品介绍_v1.pptx`);
await fs.writeFile(`${OUT}/讲解与来源.md`,copy.map((x,i)=>`## ${i+1}. ${x.title}\n\n${x.notes}\n\n${x.source}`).join('\n\n'));
const html=`<!doctype html><html lang="zh-CN"><meta charset="utf-8"><title>Codrax + PerfSage 产品介绍</title><style>body{margin:0;background:#0c1c26;color:#edf3f6;font:16px 'Microsoft YaHei',sans-serif}header{padding:22px 5%;position:sticky;top:0;background:#0c1c26ee;display:flex;justify-content:space-between}a{color:#bdeb87}main{max-width:1280px;margin:auto}figure{margin:24px 0 55px}img{width:100%;display:block}figcaption{padding:12px 5%;color:#b9ccd6}button{background:none;border:0;color:#bdeb87;font-size:16px;cursor:pointer}</style><header><b>Codrax + PerfSage · 产品介绍初稿</b><span><a href="Codrax_PerfSage_产品介绍_v1.pptx">下载 PPTX</a>　<button onclick="document.documentElement.requestFullscreen()">全屏预览</button></span></header><main>${copy.map((x,i)=>`<figure id="s${i+1}"><img src="slide-${String(i+1).padStart(2,'0')}.png" alt="${x.title}"><figcaption>${String(i+1).padStart(2,'0')} / ${copy.length}　${x.title}</figcaption></figure>`).join('')}</main><script>let n=1;document.addEventListener('keydown',e=>{if(['ArrowRight','ArrowDown','PageDown',' '].includes(e.key)){e.preventDefault();n=Math.min(${copy.length},n+1)}else if(['ArrowLeft','ArrowUp','PageUp'].includes(e.key)){e.preventDefault();n=Math.max(1,n-1)}else{return}document.getElementById('s'+n).scrollIntoView({behavior:'smooth',block:'start'})});</script></html>`;
await fs.writeFile(`${OUT}/preview.html`,html);
console.log('Done: '+OUT);
