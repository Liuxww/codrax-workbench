const fs=require('node:fs');
require('../static/replay_artwork.js');
require('../static/user_operation_replay.js');
require('../static/replay_quality.js');
const quality=globalThis.PerfSageReplayQuality;
const audit=(input,options={deep:true})=>quality.audit(input,options);
module.exports=audit;

const path=require('node:path');
const {fixture,verify}=require('./replay_regression.cjs');
function read(file){
  const data=fs.readFileSync(file,'utf8').replace(/^\uFEFF/,'');
  if(!/\.html?$/i.test(file))return JSON.parse(data);
  // Parse the JSON literal only. Never execute a submitted HTML file.
  const match=/\bconst\s+REPORT_DATA\s*=\s*/.exec(data);
  if(!match)throw new Error('Missing embedded REPORT_DATA; supply a single-platform report or replay JSON');
  const end=data.indexOf(';</script>',match.index+match[0].length);
  if(end<0)throw new Error('Incomplete report data');
  return JSON.parse(data.slice(match.index+match[0].length,end));
}
function compact(input){
  const {frame,overview,report_layout}=quality.reportOf(input);
  const select=(row,keys)=>Object.fromEntries(keys.filter(k=>row[k]!=null).map(k=>[k,row[k]]));
  const cards=list=>list?.map(card=>({
    ...select(card,['frame_key','test_scene_name','atom_scene_operation','operation_ordinal','app_name',
      'replay_clock','display_execution_id','capture_label','drawing_timeline']),
    target:select(card.target||{},['source_id','frame_duration_ms','frame_timing','root_cause','thread_id'])
  }));
  return {frame:{user_operation_replays:frame.user_operation_replays,drawing_series:frame.drawing_series,
    items:cards(frame.items),baseline_items:cards(frame.baseline_items)},
    report_layout:{has_baseline:report_layout?.has_baseline},
    overview:{operation_execution_coverage:{operation_index_coverage:overview?.operation_execution_coverage?.operation_index_coverage},
      operation_comparison:{rows:overview?.operation_comparison?.rows?.filter(x=>x.operation_alignment?.length)
        .map(x=>select(x,['test_scene_name','atom_scene_operation','app_name','operation_alignment']))}}};
}
function html(report,result){
  const asset=name=>fs.readFileSync(path.join(__dirname,'../static',name),'utf8');
  const scripts=['replay_artwork','user_operation_replay','replay_quality','replay_review'].map(k=>asset(k+'.js')).join('\n');
  const json=x=>JSON.stringify(x).replaceAll('<','\\u003c').replaceAll('>','\\u003e').replaceAll('&','\\u0026');
  return '<!doctype html><html lang="zh-CN"><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">'+
    '<title>用户操作回放验收</title><style>'+asset('report.css')+
    'body{background:#edf2fa;margin:0}#quality{max-width:1120px;margin:30px auto}</style><main id="quality"></main>'+
    '<script>'+scripts+'\nPerfSageReplayReview.render(document.getElementById("quality"),'+json(report)+','+json(result)+');</script></html>';
}
function batchIndex(items,summary){
  const esc=s=>String(s).replaceAll('&','&amp;').replaceAll('<','&lt;').replaceAll('>','&gt;');
  const platforms={android:'安卓',harmony:'鸿蒙',guest:'卓易通'};
  const panels=items.map(({stem,platform,scene,stats,note},index)=>{
    const {operations,counts,coverage:c}=stats;
    const issues=counts.error+counts.review;
    const pages=Object.entries(stats.pageComparison).filter(([,n])=>n)
      .map(([k,n])=>quality.pageLabels[k]+' '+n).join(' · ');
    return '<a href="'+encodeURIComponent(stem)+'.acceptance.html">'+
      '<div><span>'+String(index+1).padStart(2,'0')+'</span>　'+esc(platforms[platform]||platform||'平台未知')+'　·　'+
      '仅并排 '+c.stepOnly+' · 时序配对 '+stats.paired+'</div><h2>'+esc(scene)+'</h2>'+
      (pages?'<div>'+pages+'</div>':'')+
      '<p>'+esc(note)+'</p><footer>'+operations+' 个操作　'+c.slowMarks+' 处慢放'+
      '<b class="'+(issues?'bad':counts.gap?'gap':'ok')+'">'+
      (issues?issues+' 项需检查':counts.gap?counts.gap+' 项证据不足':quality.labels.clean)+'　→</b></footer></a>';
  }).join('');
  const {operations,counts,failed}=summary;
  return '<!doctype html><html lang="zh-CN"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">'+
    '<title>用户操作回放 · 批量验收</title><style>'+
    'body{font:14px/1.6 "Microsoft YaHei",system-ui,sans-serif;background:#f1f5fc;color:#193459;margin:0}main{max-width:1060px;margin:auto;padding:48px 24px}'+
    'h1{font-size:26px;margin:0 0 4px}h2{font-size:17px;overflow-wrap:anywhere}small,p{color:#576d8e}'+
    'section{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(360px,100%),1fr));gap:16px}'+
    'a,header{border:1px solid #dde6f6;border-radius:16px;padding:21px;background:white;color:inherit;text-decoration:none}a{display:flex;flex-direction:column}a:hover{border-color:#245cd8}'+
    'header{display:flex;flex-wrap:wrap;gap:12px 38px;margin:24px 0}strong{font-size:23px;margin-left:10px}'+
    'div{font-size:12px;color:#566e94}span{color:#2358ce;font-weight:bold}p{margin:0 0 18px}footer{margin-top:auto;padding-top:14px;border-top:1px solid #edf1fa}b{float:right}.gap{color:#634aba}.bad{color:#ac392d}.ok{color:#09795d}'+
    '</style><main><h1>用户操作回放 · 批量验收</h1><small>按目标与基线分别计数。选择报告可定位到操作和检查时刻。自动检查不能验证模拟画面与实机一致。</small>'+
    '<header>'+[['已检查报告',items.length],['操作',operations],['一致性错误',counts.error],['待复核',counts.review],['证据不足',counts.gap],[quality.labels.clean,counts.clean]]
      .map(([name,n])=>'<div>'+name+'<strong>'+n+'</strong></div>').join('')+'</header>'+
    (failed?'<p class="bad">'+failed+' 份输入未完成，请检查命令行日志。</p>':'')+
    '<section>'+panels+'</section></main></html>';
}
function main(args){
  const files=[];let output,record,check=false,deep=false,strict=false;
  for(let i=0;i<args.length;i++){
    const arg=args[i];
    if(arg==='--out'||arg==='--record'){
      const value=args[++i];if(!value||value.startsWith('--'))throw new Error('Missing directory for '+arg);
      if(arg==='--out')output=value;else record=value;
    }else if(arg==='--verify')check=true;
    else if(arg==='--deep')deep=true;
    else if(arg==='--strict')strict=true;
    else if(arg.startsWith('--'))throw new Error('Unknown option '+arg);
    else files.push(arg);
  }
  if(!files.length||check&&(output||record))throw new Error(
    'node tools/audit_user_replay.cjs [--deep] [--strict] [--out DIR] [--record NEW_DIR] FILE... or --verify FIXTURE...');
  for(const dir of [output,record])if(dir)fs.mkdirSync(dir,{recursive:true});
  const summary={files:0,failed:0,operations:0,samples:0,paired:0,targets:0,flagged:0,coverage:{},reasons:{},pageComparison:{},
    counts:{error:0,review:0,gap:0,clean:0}};
  const used=new Set(),index=[],sequence=new Map();
  const legacy=args.every(x=>!x.startsWith('--'));
  summary.unpairedTargets=0;
  for(const [i,file] of files.entries()){
    try{
      const input=read(file);
      if(check){
        const verdict=verify(input,audit);
        if(!verdict.ok){summary.failed++;process.exitCode=1;}
        summary.files++;summary.operations+=verdict.operations;
        console.log(JSON.stringify({file,...verdict}));continue;
      }
      const report=compact(input);
      const result=audit(report,{deep:deep||legacy});
      if(!result.operations)throw new Error('No operations to verify');
      const base=path.parse(file).name.replace(/\.full$/i,'');
      if(output){
        let n=sequence.get(base)||1,stem=base;
        while(used.has(stem.toLowerCase()))stem=base+'-'+(++n);
        sequence.set(base,n);
        used.add(stem.toLowerCase());
        fs.writeFileSync(path.join(output,stem+'.acceptance.html'),html(report,result));
        fs.writeFileSync(path.join(output,stem+'.acceptance.json'),JSON.stringify(result));
        const first=result.steps[quality.samples(result,1)[0]];
        const issue=result.issues.find(x=>x.step===result.steps.indexOf(first)&&x.status===first.status);
        const note=issue?'#'+(first.ordinal??'—')+' · '+quality.checks[issue.reason][1]+' · '+(issue.us/1e6).toFixed(3)+' s':
          first.insufficient?'未保存可核对的画面或输入':first.diagnostic+' · '+(first.app||'应用待确认')+' · '+first.name;
        index.push({stem,platform:first.platform,scene:first.scene+(result.cases>1?' 等 '+result.cases+' 个用例':''),
          stats:{operations:result.operations,counts:result.counts,coverage:result.coverage,paired:result.paired,
            pageComparison:result.pageComparison},note});
      }
      if(record){
        const sample=fixture(report,audit,result);
        fs.writeFileSync(path.join(record,'sample-'+String(i+1).padStart(4,'0')+'.json'),JSON.stringify(sample),{flag:'wx'});
      }
      const {steps,...stats}=result;
      console.log(JSON.stringify({file,...stats}));
      summary.files++;
      for(const k of ['operations','samples','paired','targets','flagged'])summary[k]+=result[k];
      for(const k of ['coverage','reasons','counts','pageComparison'])for(const [name,n] of Object.entries(result[k]))
        summary[k][name]=(summary[k][name]||0)+n;
      summary.unpairedTargets+=result.unpairedTargets;
      if(result.counts.error||(strict||legacy)&&result.flagged)process.exitCode=1;
    }catch(error){
      summary.failed++;process.exitCode=1;
      console.error(JSON.stringify({file,error:error.message}));
    }
  }
  if(output){
    fs.writeFileSync(path.join(output,'acceptance-index.html'),batchIndex(index,summary));
  }
  summary.passPercent=summary.operations?Math.round(10000*(summary.operations-summary.flagged)/summary.operations)/100:null;
  console.log(JSON.stringify({summary:check?{files:summary.files,failed:summary.failed,operations:summary.operations}:summary}));
}
if(require.main===module)main(process.argv.slice(2));
