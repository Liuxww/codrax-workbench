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
  let operations=0,samples=0,paired=0,targets=0,flagged=0;
  const coverage={gesture:0,touchTarget:0,route:0,control:0,media:0,window:0,focus:0,appFocus:0,referenceOnly:0,multipleApps:0,web:0,appSwitch:0};
  const cases=new Map(),reasons={};
  for(const row of rows){
    if(!cases.has(row.test_scene_name))cases.set(row.test_scene_name,[]);
    cases.get(row.test_scene_name).push(row);
  }
  for(const [scene,group] of cases){
    const {runs}=buildCase({frame:{...frame,user_operation_replays:group},overview:input.overview||frame.overview},scene);
    for(const run of runs){
      const seen=new Set();
      for(const op of run.operations){
        const track=timeline(op),v=track.visual;
        const found=new Set();
        const flag=(reason,us)=>{
          if(found.has(reason))return;
          if(!found.size)flagged++;
          found.add(reason);
          reasons[reason]=(reasons[reason]||0)+1;
          issues.push({reason,scene,side:run.side,execution:run.display??run.id,ordinal:op.ordinal,source:op.source,us});
        };
        operations++;
        if(run.side==='target')targets++;
        if(!v){flag('missing_replay',0);continue;}
        const kinds=new Set(v.signals.filter(e=>e[6]==='owner'&&(v.platform!=='guest'||e[4]==='guest')).map(e=>e[1]));
        coverage.gesture+=Number(v.contacts.some(c=>c.state==='complete'));
        coverage.touchTarget+=Number(kinds.has('touch_listener')||kinds.has('text_click'));
        coverage.route+=Number(['router_main','router_page','nav_destination','performResume'].some(k=>kinds.has(k)));
        coverage.control+=Number(kinds.has('view_type')||kinds.has('node_update'));
        coverage.media+=Number(!!v.media.length);
        coverage.window+=Number(!!v.sessions.length||kinds.has('modal_visible')||!!v.primary);
        coverage.focus+=Number(kinds.has('field_focus'));
        const packages=new Set(v.foreground.flatMap(([,f])=>f?.package&&!f.reference?[f.package]:[]));
        coverage.appFocus+=Number(!!packages.size);
        coverage.referenceOnly+=Number(!packages.size&&v.foreground.some(([,f])=>f?.reference));
        coverage.appSwitch+=Number(packages.size>1);
        coverage.multipleApps+=Number(!!op.peers?.length);
        coverage.web+=Number(v.media.some(m=>m[0].startsWith('web_')));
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
        // Limit the uniform sweep for long captures. Always retain observed boundaries.
        const stride=Math.max(16667,Math.ceil((track.end-track.start)/1800));
        for(let t=track.start;t<track.end;t+=stride)times.add(t);
        for(const lane of [track,...(track.peers?.values()||[])]){
          if(!lane)continue;
          const ui=lane.visual;
          for(const series of [lane.events,ui.pages,ui.signals,ui.foreground])for(const [t] of series)
            if(t>=track.start&&t<track.end)times.add(t);
          for(const [kind,,points] of ui.media)if(kind.startsWith('web_'))for(const [t] of points)times.add(t);
        }
        const ordered=[...times].sort((a,b)=>a-b);
        const snapshot=t=>{
          const s=phoneStateAt(track,t);
          const active=s.displayTrack,ui=active.visual,front=s.foreground;
          const owner=active.raw?.application_identity?.name?.split(':')[0];
          if(s.unbound)flag('focus_without_producer',t);
          else if(front?.package&&!front.reference&&owner&&front.package!==owner&&
                  active.raw.application_identity.basis!=='short_name')flag('foreground_artwork_mismatch',t);
          if(s.pageState?.kind==='web'&&!s.pageState.component)flag('unrouted_web_takeover',t);
          const p=pageOffset(ui,s.pageState,s.motionAt);
          const kind=s.recent?'tasks':s.page?s.splash?'launch':'app':s.home?'home':'blank';
          const skin=kind==='app'&&(s.mini?'mini':s.script?.view||illustratedPage(ui.profile,s.pageState)?.kind);
          return [kind,s.pageState?.component,s.panel?.view,s.floating.map(x=>x.panel.windowKey),
            s.primary?.rect,p.rows,p.clip,s.pageState?.modal?.line,s.pageState?.field,skin,owner,front?.package,front?.window,!!front?.reference,active.raw?.thread_id,s.motionAt];
        };
        const history=[];
        let previous,prior,changed,lastRoute,priorRoute,routeAt,lastSkin,priorSkin,component;
        for(const [t,page] of v.pages){
          const name=page?.component;
          if(!name){lastRoute=priorRoute=undefined;continue;}
          if(lastRoute===name)continue;
          if(name===priorRoute&&t-routeAt<80000)flag('check_short_route',routeAt);
          priorRoute=lastRoute;lastRoute=name;routeAt=t;
        }
        for(const t of ordered){
          const state=snapshot(t),kind=state[0];
          samples++;
          const route=[state[10],state[1]].join('/');
          if(kind!=='app'||component!==route){
            lastSkin=priorSkin=undefined;
            component=route;
          }
          if(state[9]&&state[9]!==lastSkin){
            if(state[9]===priorSkin)flag('check_same_route_switch',t);
            priorSkin=lastSkin;lastSkin=state[9];
          }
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
          if(start.displayTrack!==track||end.displayTrack!==track||!start.page||!end.page||start.pageState?.component!==end.pageState?.component||
             start.pageState?.modal||end.pageState?.modal||end.pageState?.range||end.motionAt<=start.motionAt)continue;
          const delta=pageOffset(v,end.pageState,end.motionAt).rows-pageOffset(v,start.pageState,start.motionAt).rows;
          if(delta*(a[2]-b[2])<=0)flag('check_touch_direction',drag.a);
        }
      }
    }
  }
  // Pass share measures consistency of checked operations, never visual fidelity.
  return {operations,samples,paired,targets,coverage,flagged,reasons,
    unpairedTargets:targets-paired,passPercent:operations?Math.round(10000*(operations-flagged)/operations)/100:null,issues};
}
module.exports=audit;
if(require.main===module){
  if(process.argv.length<3)throw new Error('Expected at least one replay JSON file');
  const summary={files:0,failed:0,operations:0,samples:0,paired:0,targets:0,flagged:0,coverage:{},reasons:{}};
  for(const file of process.argv.slice(2)){
    try{
      const result=audit(JSON.parse(fs.readFileSync(file,'utf8')));
      console.log(JSON.stringify({file,...result}));
      summary.files++;
      for(const key of ['operations','samples','paired','targets','flagged'])summary[key]+=result[key];
      for(const key of ['coverage','reasons'])for(const [name,n] of Object.entries(result[key]))
        summary[key][name]=(summary[key][name]||0)+n;
      if(result.issues.length||!result.operations)process.exitCode=1;
    }catch(error){
      summary.failed++;process.exitCode=1;
      console.error(JSON.stringify({file,error:error.message}));
    }
  }
  summary.unpairedTargets=summary.targets-summary.paired;
  summary.passPercent=summary.operations?Math.round(10000*(summary.operations-summary.flagged)/summary.operations)/100:null;
  console.log(JSON.stringify({summary}));
}
