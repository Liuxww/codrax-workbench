"""Run the existing matcher on two captures treated as one supplied operation.

This is a review fixture, not a replacement for local_tools operation scopes.
It does not invent Beijing-time anchors or change production matching rules.
"""
import argparse
from bisect import bisect_left
from collections import Counter,defaultdict
from html import escape
import json
from pathlib import Path
import re
import sys
from time import perf_counter

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'src'))
from perfsage.native_trace import build_compact_trace_index,_COMPACT_STATES
from perfsage.interval_ops import StateDurationOperator
from perfsage.interaction_alignment import InteractionFrameMatcher
from perfsage.frame_behavior_context import compare_behavior
from perfsage.aosp_frame_identity import frame_id
from perfsage.vnext.legacy_frame_matching import (_frame_rows,_provider_events,
    _trace_event_rows,_annotate_provider_lifecycle,DO_FRAME)


def read_frames(path,output,side,scope):
    started=perf_counter()
    print('stage=index side=%s file=%s'%(side,path.name),flush=True)
    index_path=output/(side+'.index')
    with build_compact_trace_index(path,index_path) as index:
        names=index.thread_names();pids=index.thread_process_ids()
        counts=Counter();draw_threads=set()
        for row in index.iter_functions():
            if DO_FRAME.fullmatch(row['function_name']):counts[row['owner_tid']]+=1
            if frame_id(row['function_name'],render=True) is not None:draw_threads.add(row['owner_tid'])
        candidates=[tid for tid in counts if 'qqmusic' in names.get(str(tid),'').lower()
                    and names.get(str(tid),'').lower()!='android.anim']
        if not candidates:raise ValueError('QQ音乐主线程未明确，禁止用android.anim或未知线程替代；候选='+str([(t,names.get(str(t)),n) for t,n in counts.most_common(8)]))
        main=max(candidates,key=lambda tid:(pids.get(str(tid))==tid,counts[tid]))
        pid=pids.get(str(main));render={t for t in draw_threads
            if pid is not None and pids.get(str(t))==pid}
        selected={main}|render|{int(t) for t,n in names.items() if 'InputDispatcher' in n}
        functions=defaultdict(list)
        for row in index.iter_functions():
            if row['owner_tid'] not in selected:continue
            functions[str(row['owner_tid'])].append(dict(id=row['id'],parent_id=row.get('parent_id'),
                name=row['function_name'],start_ns=row['start_ns'],end_ns=row['end_ns']))
        states=[]
        for a,b,tid,cpu,code,first,last in index.iter_state_records():
            if tid==main:states.append((a,b,_COMPACT_STATES.get(code,'unknown'),first,last,cpu))
    raw=dict(functions=dict(functions),thread_names=names,thread_process_ids=pids)
    frames=_frame_rows(raw,dict(source_id=side,path=str(path)),{main},scope)
    events=_provider_events(_trace_event_rows(raw,{main},scope),scope)
    frames=_annotate_provider_lifecycle(frames,events)
    operator=StateDurationOperator(states,('running','runnable','sleep','d','io'))
    measurements=operator.query([(r['_vnext_start_ns'],r['_vnext_end_ns']) for r in frames],'python')
    render_by_vsync=defaultdict(list)
    for tid in render:
        for row in functions.get(str(tid),[]):
            identity=frame_id(row['name'],render=True)
            if identity is not None:render_by_vsync[identity].append((tid,row))
    swap_pattern=re.compile(r'swapbuffers?',re.I)
    swap_by_tid={tid:sorted((s for s in functions[str(tid)] if swap_pattern.search(s['name'])),key=lambda s:s['start_ns']) for tid in render}
    swap_starts={tid:[s['start_ns'] for s in swaps] for tid,swaps in swap_by_tid.items()}
    for frame,values in zip(frames,measurements):
        for key,value in zip(('running_time','runnable_time','sleep_time','interrupt_sleep_time','io_cost'),values):
            frame[key]=float(value)/1e6
        candidates=render_by_vsync.get(frame['_vnext_vsync_id'],[])
        candidates=[(tid,row) for tid,row in candidates if row['end_ns']>frame['_vnext_start_ns']]
        draw=min(candidates,key=lambda pair:abs(pair[1]['start_ns']-frame['_vnext_start_ns'])) if candidates else None
        if draw:
            tid,row=draw
            frame['render_frame']=dict(thread_id=tid,name=row['name'],start_ns=row['start_ns'],end_ns=row['end_ns'])
            lo=bisect_left(swap_starts[tid],row['start_ns']);hi=bisect_left(swap_starts[tid],row['end_ns'])
            frame['is_display']=any(s['end_ns']<=row['end_ns'] for s in swap_by_tid[tid][lo:hi])
        # Missing DrawFrame identity is unknown here, not invented submission.
    meta=dict(path=str(path),main_tid=main,main_name=names[str(main)],pid=pid,
        render_tids=sorted(render),frame_count=len(frames),event_count=len(events),
        event_counts=dict(Counter(r['status']+':'+str(r['type']) for r in events)),
        elapsed_s=round(perf_counter()-started,2))
    print('stage=frames side=%s metadata=%s'%(side,json.dumps(meta,ensure_ascii=False)),flush=True)
    (output/(side+'-facts.json')).write_text(json.dumps(dict(frames=frames,events=events,meta=meta),ensure_ascii=False),encoding='utf-8')
    return frames,events,meta


def project_frame(frame,first):
    anchors=frame.get('_behavior_anchor_evidence') or [dict(name=name,
        start_ns=int(frame['kernel_time']*1000-offset*1000),
        relation='in_frame' if offset<=0 else 'preceding') for name,offset in frame.get('_behavior_anchors',())]
    return dict(frame=frame['function_name'],timestamp_ms=frame['kernel_time']/1000,
        relative_ms=(frame['kernel_time']-first['kernel_time'])/1000,duration_ms=frame['function_cost'],
        lifecycle=frame.get('_lifecycle_anchor'),running_ms=frame.get('running_time'),
        runnable_ms=frame.get('runnable_time'),sleep_ms=frame.get('sleep_time'),
        render_frame=frame.get('render_frame'),is_display=frame.get('is_display'),
        leaf_functions=[name for name,count in frame.get('_alignment_stack_profile') or []][:6],
        render_functions=list(frame.get('_render_behavior_profile') or {}),
        anchor_evidence=anchors)


def review_rows(target,baseline,aligned,threshold_ms=33.3):
    rows=[]
    matched_indices=set()
    for match in aligned['matches']:
        a,b=target[match['target_index']],baseline[match['baseline_index']]
        matched_indices.add(match['target_index'])
        if a['function_cost']<threshold_ms:continue
        rows.append(dict(match,target=project_frame(a,target[0]),baseline=project_frame(b,baseline[0]),
            duration_delta_ms=a['function_cost']-b['function_cost']))
    for i,a in enumerate(target):
        if i not in matched_indices and a['function_cost']>=threshold_ms:
            rows.append(dict(target_index=i,target=project_frame(a,target[0]),baseline=None,
                quality='unmatched',score=None,reasons=['未找到基线对应帧'],duration_delta_ms=None))
    return sorted(rows,key=lambda row:row['target_index'])


def write_report(output,data):
    target=data['target'];baseline=data['baseline'];summary=data['summary']
    metadata='<p>目标：%s · %s（TID %s）<br>基线：%s · %s（TID %s）</p>'%tuple(escape(str(v)) for v in (
        Path(target['path']).name,target['main_name'],target['main_tid'],Path(baseline['path']).name,baseline['main_name'],baseline['main_tid']))
    payload=json.dumps(data,ensure_ascii=False).replace('<','\\u003c')
    html='''<!doctype html><html lang="zh-CN"><meta charset="utf-8"><title>QQ音乐帧匹配评审</title>
<style>body{font:14px system-ui;margin:32px;color:#202124;background:#fafafa}main{max-width:1600px;margin:auto}h1{font-size:24px}.note{background:#fff6de;padding:16px;border-radius:12px;line-height:1.8}.summary{display:flex;gap:16px;flex-wrap:wrap;margin:24px 0}.summary div{background:white;padding:16px;border:1px solid #ddd;border-radius:12px}table{width:100%;border-collapse:collapse;background:white}th,td{padding:12px;border-bottom:1px solid #ddd;text-align:left;vertical-align:top}th{position:sticky;top:0;background:#eee}small{color:#666;line-height:1.7}.bad{background:#fff0ec}.tools{display:flex;gap:12px;margin:16px 0;align-items:center}button,select,input{padding:8px;border:1px solid #ccc;border-radius:6px}details{margin:8px 0}summary{cursor:pointer}.scroll{overflow-x:auto}</style>
<main><h1>QQ音乐 · 单操作帧匹配评审</h1><div class="note">测试假设：两份完整采集暂归为同一个“QQ音乐启动”操作。未接入真实操作列表，不伪造北京时间边界；采集中的滑动仍可能在这个测试范围内。<br>原样运行现有交互／生命周期锚点＋单调序列匹配；帧号不跨版本直接对齐。评分与“高／中／低”是算法标签，不等于匹配正确率。<br>相对时间以各侧第一帧doFrame为零；帧耗时是doFrame切片耗时，不是送显间隔。只用于检查匹配，不冒充正式启动或版本劣化报告。</div>'''+metadata
    html=html.replace('原样运行现有交互／生命周期锚点＋单调序列匹配','帧级 IDF 余弦相似度＋加权序列距离＋相对时间高斯核＋有序动态规划')
    html+='<div class="summary">'+''.join('<div>%s<br><strong>%s</strong></div>'%(escape(k),escape(str(v))) for k,v in summary.items())+'</div>'
    if data.get('review_notes'):
        html+='<div class="note">'+''.join('<p>'+escape(note)+'</p>' for note in data['review_notes'])+'</div>'
    segmentation=(data.get('algorithm') or {}).get('event_segments')
    if segmentation:
        html+='<h2>先对齐事件时间片，再匹配片内帧</h2><p>点击／生命周期优先；唯一根事件还需双侧相邻事件顺序、间距相互印证。孤立点位只辅助评分，不强切。按帧开始时间归属半开区间，不截断帧或根因。未确认边界时保留操作范围，不强求每帧都有对应帧。</p>'
        html+='<p>采用 %d 个边界；%d 个孤立根事件未用于切分。相对时间单位：ms。</p>'%(len(segmentation['boundaries']),segmentation.get('unconfirmed_root_count',0))
        html+='<details open><summary>双侧事件边界</summary><table><tr><th>关键点位</th><th>目标</th><th>基线</th><th>依据</th></tr>'
        for boundary in segmentation['boundaries']:
            basis=('同类型同次序且含义确认的事件' if boundary.get('semantic_confirmed') else '输入／生命周期（含义未确认，仅范围参照）') if boundary['basis']=='paired_explicit_event' else '相邻事件印证（推断）'
            html+='<tr><td>%s</td><td>%.3f</td><td>%.3f</td><td>%s</td></tr>'%(escape(boundary['name']),boundary['target_us']/1000,boundary['baseline_us']/1000,basis)
        html+='</table></details>'
    model=(data.get('algorithm') or {}).get('population_model')
    if model:
        algorithm=data['algorithm']
        html+='<div class="note"><strong>群体建模诊断（不是准确率）</strong><p>遮蔽扰动样本 %d；未标注背景候选 %d；已标注训练帧对 0。拒绝阈值 %.3f；时间尺度 %.2f ms（%s）。代理样本可分离：%s。</p></div>'%(model['augmentation_count'],model['background_count'],algorithm['minimum_similarity'],algorithm['time_sigma_us']/1000,escape(algorithm['time_scale_basis']),'是' if model['separable'] else '否')
        if model.get('warning'):html+='<p class="note">'+escape(model['warning'])+'。当前配对仅供人工核对。</p>'
        if model.get('event_sequence_policy'):
            html+='<p>事件后前序行为序列允许中间短帧增删，不按第几帧硬配；每端点最多32个前序帧、64个点位。单侧新增点位完整保留。行为相似之外，前后独特行为帧可夹定位置；紧邻双侧可信事件、事件偏移接近且候选明确时也可位置配对。这些路径不以当前帧内部相似度作准入条件，证据不足时不强配。</p>'
            html+='<p>本次独立位置候选：%d；对应依据在每组取证中展示。阈值是保守先验，不代表已校准正确率。</p>'%model.get('positional_proposal_count',0)
            html+='<p>首帧语义路径要求同含义、同次序的resume或同类型同次序的点击。Activity／component含义缺失时不启用resume首帧强配。首个主线程帧、首个绘制帧不等同首个送显帧。</p>'
        if model.get('time_policy') in ('paired_anchor_exponential_decay_ranking_identity_gate','fixed_target_anchor_gaussian_decay_ranking_identity_gate'):
            html+='<p>先固定目标侧最近的双侧可关联事件；时间权重随目标距事件的距离高斯衰减。基线候选均比较同一个参照，不能因离事件更远而更换参照。行为身份分数判定是否可配对，时间融合分数用于有序候选选择。衰减尺度 %.2f ms，最大融合权重 %.0f%%。</p>'%(algorithm['time_decay_us']/1000,algorithm['maximum_anchor_time_weight']*100)
        elif algorithm['component_weights'].get('time')==0:
            html+='<p>时间仅用于候选范围及行为总收益相等时的辅助排序，不参与行为身份分数和拒绝阈值。</p>'
        html+='<table><tr><th>相似度维度</th><th>拟合系数</th><th>扰动均值</th><th>背景均值</th><th>背景95%%分位</th></tr>'
        for feature,values in model['features'].items():
            html+='<tr><td>%s</td><td>%.4f</td><td>%.3f</td><td>%.3f</td><td>%.3f</td></tr>'%(escape(feature),algorithm['component_weights'][feature],values['augmentation_mean'],values['background_mean'],values['background_p95'])
        html+='</table>'
    for finding in data.get('operation_findings',[]):
        html+='<div class="note"><strong>%s</strong><p>目标覆盖 %d 帧，基线 %d 帧；高风险帧目标 %d / 基线 %d。行为耗时至少占帧耗时 10%%，不据此认定布局触发原因。</p></div>'%(escape(finding['title']),finding['target_frame_count'],finding['baseline_frame_count'],finding['target_risk_count'],finding['baseline_risk_count'])
    html+='<details><summary>匹配取证：渲染行为与特殊点位实际位置</summary>'
    for row in data['matches']:
        if not row['baseline']: continue
        html+='<h4>%s ↔ %s</h4>'%(escape(row['target']['frame']),escape(row['baseline']['frame']))
        basis={'position':'位置对应（允许行为差异）','behavior':'行为相似＋事件约束','position_and_behavior':'位置与行为证据共同支持'}.get(row.get('match_basis'),'旧版匹配')
        html+='<p>配对路径：%s</p>'%basis
        if row.get('position_conflict_baseline_frame_key'):
            html+='<p class="note">位置路径另指向 %s，与当前行为路径存在分歧，不能视为唯一对应。</p>'%escape(row['position_conflict_baseline_frame_key'])
        chain=row.get('event_sequence_evidence')
        if chain:
            html+='<details><summary>事件后的前序帧链（允许短帧增删）</summary>'
            for side,label in (('target','目标'),('baseline','基线')):
                html+='<p>%s：%s%s → 当前帧</p>'%(label,escape(' → '.join(chain[side+'_frames']) or '无前序帧'),'（前序已按预算截断）' if chain[side+'_truncated'] else '')
            html+='</details>'
        for label, frame in (('目标',row['target']),('基线',row['baseline'])):
            html+='<p>%s RenderThread：%s</p>'%(label,escape('；'.join(frame.get('render_functions',[])) or '未关联'))
            html+='<small>'+escape('；'.join('%s @ %.3f ms [%s]'%(e['name'],e['start_ns']/1e6,e['relation']) for e in frame.get('anchor_evidence',[])))+'</small>'
    html+='</details>'
    paired=[row for row in data['matches'] if row['baseline'] is not None]
    html+='<p>仅展示目标 doFrame 耗时 ≥ %.1f ms 的丢帧候选。正常帧仅作为序列匹配上下文；基线对应帧不要求丢帧。这是本次评审筛选口径，不修改生产丢帧检测规则。</p>'%data['threshold_ms']
    if paired:
        largest=max(paired,key=lambda row:abs(row['duration_delta_ms']))
        html+='<div class="note"><p>优先核对的最大耗时差配对：目标 %s（%.2f ms） ↔ 基线 %s（%.2f ms）。请打开该行叶子函数，确认是相同绘制工作；不能仅凭这条配对认定版本改善或劣化。</p></div>'%(
            escape(largest['target']['frame']),largest['target']['duration_ms'],escape(largest['baseline']['frame']),largest['baseline']['duration_ms'])
    html+='''<div class="tools"><select id="filter"><option value="all">全部目标丢帧</option><option value="unmatched">基线未匹配</option><option value="low">低评分配对</option><option value="delta">耗时差≥10ms</option><option value="shape">调用栈不同</option></select><input id="search" placeholder="搜索帧号或函数"><button id="prev">上一页</button><span id="page"></span><button id="next">下一页</button></div>
<div class="scroll"><table><thead><tr><th>匹配依据</th><th>目标丢帧</th><th>基线对应帧</th><th>耗时差</th><th>绘制工作</th></tr></thead><tbody id="rows"></tbody></table></div></main><script>
const data='''+payload+''';let page=0;const esc=v=>String(v??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));const fmt=v=>Number(v||0).toFixed(2);function cell(r){if(!r)return '<strong>未找到基线对应帧</strong>';return `<strong>${esc(r.frame)}</strong><br>相对 ${fmt(r.relative_ms)} ms · 耗时 ${fmt(r.duration_ms)} ms<br><small>Trace ${fmt(r.timestamp_ms)} ms<br>Running ${fmt(r.running_ms)} / Runnable ${fmt(r.runnable_ms)} / Sleep ${fmt(r.sleep_ms)} ms<br>生命周期 ${esc(JSON.stringify(r.lifecycle))}<br>渲染 ${esc(r.render_frame?.name||'帧号未关联')} · swapBuffers ${r.is_display===true?'有':r.is_display===false?'无':'未确认'}</small>`};function draw(){let list=data.matches.filter(r=>{let f=document.querySelector('#filter').value;return (f==='all'||f==='unmatched'&&!r.baseline||f==='low'&&r.quality==='low'||f==='delta'&&Math.abs(r.duration_delta_ms)>=10||f==='shape'&&r.baseline&&JSON.stringify(r.target.leaf_functions)!==JSON.stringify(r.baseline.leaf_functions))&&JSON.stringify(r).includes(document.querySelector('#search').value)});let count=Math.max(1,Math.ceil(list.length/30));page=Math.min(page,count-1);document.querySelector('#page').textContent=`${page+1}/${count} · ${list.length} 对`;document.querySelector('#rows').innerHTML=list.slice(page*30,page*30+30).map(r=>`<tr class="${r.quality==='low'?'bad':''}"><td>#${data.matches.indexOf(r)+1}<br>${esc(r.quality==='unmatched'?'未匹配':r.quality)}${r.score===null?'':' · '+r.score}<br><small>${esc(r.reasons.join('；'))}</small>${r.similarity_components?`<details><summary>相似度分项</summary><small>${Object.entries(r.similarity_components).map(([k,v])=>esc(k)+': '+fmt(v)).join('<br>')}</small></details>`:''}</td><td>${cell(r.target)}</td><td>${cell(r.baseline)}</td><td>${r.baseline?fmt(r.duration_delta_ms)+' ms':'—'}</td><td><details><summary>目标／基线叶子函数</summary><small>目标：${esc(r.target.leaf_functions.join('；'))}<hr>基线：${esc(r.baseline?.leaf_functions.join('；')||'未匹配')}</small></details></td></tr>`).join('')};document.querySelector('#prev').onclick=()=>{page=Math.max(0,page-1);draw()};document.querySelector('#next').onclick=()=>{page++;draw()};for(let id of ['filter','search'])document.getElementById(id).oninput=()=>{page=0;draw()};draw();</script></html>'''
    (output/'matching-review.html').write_text(html,encoding='utf-8')
    (output/'matching-review.json').write_text(json.dumps(data,ensure_ascii=False,indent=2),encoding='utf-8')


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--target',type=Path,required=True);parser.add_argument('--baseline',type=Path,required=True)
    parser.add_argument('--output',type=Path,required=True)
    parser.add_argument('--render-only',action='store_true')
    parser.add_argument('--reuse-facts',action='store_true')
    args=parser.parse_args();args.output.mkdir(parents=True,exist_ok=True)
    if args.render_only:
        data=json.loads((args.output/'matching-review.json').read_text(encoding='utf-8'))
        if 'threshold_ms' not in data:
            parser.error('旧评审数据缺少未匹配目标帧的耗时，请重新运行而非仅渲染')
        write_report(args.output,data);return
    scope=dict(app_name='com.tencent.qqmusic',test_scene_name='QQ音乐启动匹配评审',test_scene_trial_id='simulation-1',operation_ordinal='1')
    def load(side,path):
        saved=args.output/(side+'-facts.json')
        if args.reuse_facts and saved.is_file():
            data=json.loads(saved.read_text(encoding='utf-8'))
            if data['meta']['path']!=str(path): raise ValueError('facts path mismatch')
            return data['frames'],data['events'],data['meta']
        return read_frames(path,args.output,side,scope)
    target,te,tm=load('target',args.target)
    baseline,be,bm=load('baseline',args.baseline)
    selected={'%s::%s'%(r['trace_path_id'],r['function_name']) for r in target if r['function_cost']>=33.3}
    aligned=InteractionFrameMatcher().match_target_frames(target,baseline,selected,te,be)[0]['alignment']
    matches=review_rows(target,baseline,aligned)
    paired=[row for row in matches if row['baseline'] is not None]
    summary={'目标丢帧候选':len(matches),'找到基线对应帧':len(paired),
        '未找到基线对应帧':len(matches)-len(paired)}
    data=dict(assumption='whole captures as a single QQMusic startup operation; no supplied wall-clock boundaries',
        target=tm,baseline=bm,summary=summary,threshold_ms=33.3,matches=matches,
        operation_findings=compare_behavior(target,baseline),candidates=aligned.get('candidates',[]),algorithm=aligned.get('algorithm'))
    data['review_notes']=[
        '只输出目标丢帧匹配。IDF余弦、加权序列距离及高斯时间核组成相似度，有序动态规划允许跳过。相似度不是准确率；系数与阈值尚未经过人工样本校准。未硬编码人工确认帧号。',
        '人工评审：154049322 应对应 154039477；154049514 对应 154039657 也是合理候选，不能以未命中 154039578/583 判为错误。这些评审判断不写入匹配规则。',
        '目标丢帧的配对中，叶子函数展示列表不同：%d 对（不代表这些配对必然错误）。'%sum(r['target']['leaf_functions']!=r['baseline']['leaf_functions'] for r in paired)]
    write_report(args.output,data)
    print(json.dumps(summary,ensure_ascii=False),flush=True)
    print(str((args.output/'matching-review.html').resolve()),flush=True)


if __name__=='__main__':main()
