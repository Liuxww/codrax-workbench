// Offline QA only. Run with node tools/audit_user_replay.cjs <replay.json> ...
// Accept the saved replay array, a frame report or the native analysis object.
const fs=require('node:fs');
require('../static/replay_artwork.js');
require('../static/user_operation_replay.js');
const {buildCase,timeline,phoneStateAt,pageOffset,illustratedPage,counterpart,pairedLayouts}=globalThis.PerfSageReplay;

function audit(input){
  const frame=Array.isArray(input)?{user_operation_replays:input}:input.frame||input.analysis||input;
  const rows=frame.user_operation_replays;
  if(!Array.isArray(rows)||!rows.length)throw new Error('No user_operation_replays in input');
  const issues=[];
  let operations=0,samples=0,paired=0;
  for(const scene of new Set(rows.map(r=>r.test_scene_name))){
    const {runs}=buildCase({frame,overview:input.overview},scene);
    for(const run of runs){
      const seen=new Set();
      for(const op of run.operations){
        const track=timeline(op),v=track.visual;
        if(!v)continue;
        operations++;
        const flag=(reason,us)=>issues.push({reason,side:run.side,execution:run.id,ordinal:op.ordinal,source:op.source,us});
        const key=JSON.stringify([op.ordinal,op.name]);
        if(seen.has(key))flag('duplicate_step',0);
        seen.add(key);
        const peer=run.side==='target'&&counterpart(runs,op);
        if(peer){
          paired++;
          const other=timeline(peer).visual;
          const layouts=pairedLayouts(v,other);
          for(const [name,kind] of layouts){
            for(const side of [v,other]){
              const page=side.pages.find(([,x])=>x?.component===name)?.[1];
              if(page&&!page.search&&illustratedPage(side.profile,page,layouts)?.kind!==kind)
                flag('check_paired_layout',page.since);
            }
          }
        }
        // Probe event boundaries in addition to a display-rate sweep.
        const times=new Set([track.start,track.end]);
        for(let t=track.start;t<track.end;t+=16667)times.add(t);
        for(const [t] of track.events)if(t>=track.start&&t<=track.end)times.add(t);
        const ordered=[...times].sort((a,b)=>a-b);
        const snapshot=t=>{
          const s=phoneStateAt(track,t);
          const p=pageOffset(v,s.pageState,s.content);
          const kind=s.recent?'tasks':s.page?s.splash?'launch':'app':s.home?'home':'blank';
          return [kind,s.pageState?.component,s.panel?.view,s.floating.map(x=>x.panel.windowKey),
            s.primary?.rect,p.rows,p.clip];
        };
        const history=[];
        let previous,prior,changed;
        for(const t of ordered){
          const state=snapshot(t),kind=state[0];
          samples++;
          if(kind!==previous){
            if(kind==='blank')flag('empty_display',t);
            if(kind==='launch'&&previous==='app')flag('check_relaunch',t);
            if(kind===prior&&t-changed<80000)flag('check_short_transition',changed);
            prior=previous;previous=kind;changed=t;
          }
          if(!Number.isFinite(state[5]+state[6]))flag('invalid_motion',t);
          history.push(JSON.stringify(state));
        }
        for(let i=ordered.length-1;i>=0;i--){
          if(history[i]!==JSON.stringify(snapshot(ordered[i]))){flag('seek_mismatch',ordered[i]);break;}
        }
        for(const [,drag] of v.motion.swipes){
          const [a,b]=[drag.coords[0],drag.coords.at(-1)];
          const start=phoneStateAt(track,drag.a),end=phoneStateAt(track,drag.b);
          if(!start.page||!end.page||start.pageState?.component!==end.pageState?.component||
             end.pageState?.range||end.content<=start.content)continue;
          const delta=pageOffset(v,end.pageState,end.content).rows-pageOffset(v,start.pageState,start.content).rows;
          if(delta*(a[2]-b[2])<=0)flag('check_touch_direction',drag.a);
        }
      }
    }
  }
  return {operations,samples,paired,issues};
}
module.exports=audit;
if(require.main===module){
  if(process.argv.length<3)throw new Error('Expected at least one replay JSON file');
  for(const file of process.argv.slice(2)){
    const result=audit(JSON.parse(fs.readFileSync(file,'utf8')));
    console.log(JSON.stringify({file,...result}));
    if(result.issues.length||!result.operations)process.exitCode=1;
  }
}
