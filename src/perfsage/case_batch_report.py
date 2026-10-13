"""Offline preview of current-run stage artifacts, without rerunning analysis."""
from collections import defaultdict
from html import escape
import json
import logging
import math
from pathlib import Path

from .report_recovery import atomic_text

LOGGER = logging.getLogger('perfsage.pipeline')


def text(value):
    return escape(str(value), quote=True)


def number(value):
    if isinstance(value, bool) or not isinstance(value, (int,float)) or not math.isfinite(value):
        return '—'
    return str(value) if isinstance(value,int) else ('%.2f' % value)


def table(headers, rows):
    return '<div class="table-wrap"><table><thead><tr>'+''.join('<th>'+text(h)+'</th>' for h in headers)+\
        '</tr></thead><tbody>'+''.join('<tr>'+''.join('<td>'+c+'</td>' for c in row)+'</tr>' for row in rows)+\
        '</tbody></table></div>'


def totals(result, side):
    groups = result.get('macro_scopes', [])
    # If a compared operation lacks this side, its baseline is unknown, not zero.
    available = [s.get(side,{}) for s in groups if s.get(side,{}).get('frame_count',0)>0]
    return dict(jank=sum(g.get('jank_count',0) for g in available),
                covered=len(available), scopes=len(groups))


def comparison(result):
    target, baseline = totals(result,'target'), totals(result,'baseline')
    comparable = target['covered']==baseline['covered']==target['scopes'] and target['scopes']>0
    return target['jank'], baseline['jank'] if comparable else None


def paired_chart(items, limit=8, *, metric='丢帧数', unit='帧'):
    """Shared zero baseline and scale. Missing baselines are never zero bars."""
    selected=items[:limit]
    maximum=max([v for _,target,baseline in selected for v in (target,baseline) if v is not None]+[1])
    rows=[]
    for label,target,baseline in selected:
        bars=[]
        for kind,value in (('target',target),('baseline',baseline)):
            name='基线' if kind=='baseline' else '目标'
            if value is None:
                bars.append('<div class="bar-line muted">基线数据不完整</div>')
            else:
                bars.append('<div class="bar-line"><span class="bar '+kind+'" style="width:%.2f%%" title="%s"></span><b>%s</b></div>' % (
                    85*value/maximum,text(name+' '+number(value)+' '+unit),number(value)))
        rows.append('<div class="chart-row"><div class="chart-label">'+text(label)+'</div><div>'+''.join(bars)+'</div></div>')
    return '<div class="chart"><p class="legend"><i class="target"></i>目标 <i class="baseline"></i>基线 · '+text(metric)+'（'+text(unit)+'）</p>'+''.join(rows)+\
        ('<p class="muted">图中展示前%d项，其余见下方详情表。</p>' % limit if len(items)>limit else '')+'</div>'


def single_chart(items, limit=8, *, label='丢帧数（帧）'):
    selected=sorted(items,key=lambda r:-r[1])[:limit]
    maximum=max([v for _,v in selected]+[1])
    return '<div class="chart"><p class="legend">'+text(label)+'</p>'+''.join(
        '<div class="chart-row"><div class="chart-label">'+text(label)+'</div><div class="bar-line"><span class="bar target" style="width:%.2f%%"></span><b>%s</b></div></div>' % (85*value/maximum,number(value))
        for label,value in selected)+'</div>'


def change_chart(scopes, limit=8):
    changes=[]
    missing=0
    for s in scopes:
        t,b=s.get('target',{}),s.get('baseline',{})
        if not t.get('frame_count',0) or not b.get('frame_count',0):
            missing+=1
            continue
        label='第%s步 · %s' % (s['scope'].get('operation_ordinal','—'),s['scope'].get('test_scene_trial_id','—'))
        changes.append((label,t.get('jank_count',0)-b.get('jank_count',0)))
    if not changes:
        return '<p class="muted">暂无完整的基线与目标配对数据，暂不绘制增减图。</p>'
    changes.sort(key=lambda r:-abs(r[1]))
    selected=changes[:limit]
    maximum=max([abs(v) for _,v in selected]+[1])
    rows=[]
    for label,value in selected:
        width=42*abs(value)/maximum
        left=50-width if value<0 else 50
        color='improvement' if value<0 else 'worse' if value>0 else 'neutral'
        summary=('劣化 +%s 帧' % value) if value>0 else ('优化 %s 帧' % abs(value)) if value<0 else '无变化'
        rows.append('<div class="chart-row"><div class="chart-label">'+text(label)+
            '</div><div class="change-track"><span class="zero"></span><span class="change-bar '+color+
            '" style="left:%.2f%%;width:%.2f%%" title="%s"></span></div><b class="change-label">%s</b></div>' % (left,width,text(summary),text(summary)))
    note='每行对应一次执行中的一个操作，差值=目标−基线；左侧优化，右侧劣化。'
    if len(changes)>limit:
        note+='图中显示变化最大的%d项，完整数据见表。' % limit
    if missing:
        note+='%d项缺少完整对比数据，未纳入此图。' % missing
    return '<div class="chart"><p class="legend"><i class="improvement"></i>优化 <i class="worse"></i>劣化 · 丢帧变化量（帧）</p>'+''.join(rows)+'<p class="muted">'+text(note)+'</p></div>'


def advice_html(problem):
    entries=problem.get('recommendations',[])
    if not entries:
        return text(problem.get('action') or '暂未形成具体处理建议。')
    groups={}
    for entry in entries:
        actions=entry['solution'].get('actions',[])
        if not actions: continue
        signature=tuple(str(a) for a in actions)
        groups.setdefault(signature,set()).add(entry['frame_key'])
    if not groups:
        return text(problem.get('action') or '暂未形成具体处理建议。')
    return ''.join('<div><small>适用范围：%d 帧</small>%s</div>' %
                   (len(keys),'<br>'.join('第%d步：%s' % (i,text(action)) for i,action in enumerate(actions,1)))
                   for actions,keys in groups.items())


def evidence_text(problem, mode='difference'):
    interval=problem.get('interval_evidence')
    if interval:
        return '目标 %d/%d 帧丢帧，基线 %d/%d 帧丢帧；两侧事件顺序一致，但业务量与区间长度可能不同，不能仅据此判断根因。' % (
            interval['target_janks'],interval['target_frames'],interval['baseline_janks'],interval['baseline_frames'])
    if problem.get('origin')=='frame_feedback':
        entries=problem.get('evidence',[])
        lines=[]
        for entry in entries[:3]:
            cause=entry.get('validated_cause',{})
            detail=cause.get('evidence')
            line='帧%s：%s' % (entry['frame_key'],detail if isinstance(detail,str) and detail.strip() else '未提供文字证据')
            if cause.get('impact_ms') is not None:
                line+='；该问题归因时长 %s ms' % number(cause['impact_ms'])
            lines.append(line)
        if len(entries)>3:
            lines.append('另有%d帧，完整逐帧证据保留在分析结果中' % (len(entries)-3))
        return '；'.join(lines)
    single=problem.get('single_dataset_evidence')
    if single:
        lines=[]
        for example in single['examples']:
            p=example.get('profile')
            if p is None:
                lines.append('帧%s：完整明细不足' % example['frame_key']); continue
            if 'mean_ms' in p:
                line='帧%s：调用%s次，总计%s ms，平均单次%s ms' % (example['frame_key'],number(p['count']),number(p['total_ms']),number(p['mean_ms']))
                if p.get('wait_ms') is not None: line+='，其中等待%s ms' % number(p['wait_ms'])
            else:
                line='帧%s：等待%s次，依赖区间累计%s ms' % (example['frame_key'],number(p['count']),number(p['duration_ms']))
                if p.get('states_ms') is not None:
                    line+='；'+ '，'.join('%s %s ms' % (k,number(v)) for k,v in sorted(p['states_ms'].items()) if v>0)
            lines.append(line)
        return '；'.join(lines)+'。单组数据观察，不代表相对历史劣化。'
    waiting=problem.get('wait_change_evidence')
    if waiting:
        descriptions=[]
        for pair in waiting['example_pairs']:
            target,baseline=pair.get('target'),pair.get('baseline')
            if target is None or baseline is None:
                descriptions.append('帧%s：等待明细不足，暂不能拆分状态变化。' % pair['frame_key'])
                continue
            line='帧%s：等待目标 %s 次 / 基线 %s 次，依赖区间累计目标 %s ms / 基线 %s ms' % (
                pair['frame_key'],number(target['count']),number(baseline['count']),number(target['duration_ms']),number(baseline['duration_ms']))
            deltas=pair.get('state_delta_ms')
            if deltas is not None:
                labels={'running':'执行时长','runnable':'等待CPU时长','sleep':'Sleep等待时长','d':'D状态时长','io':'IO状态时长'}
                line+='；'+ '，'.join('%s 目标 %s / 基线 %s ms（变化 %s ms）' % (labels[state],number(target['states_ms'][state]),number(baseline['states_ms'][state]),number(delta)) for state,delta in deltas.items() if abs(delta)>1e-6)
                if 'interval_totals' in target.get('state_basis',[]) or 'interval_totals' in baseline.get('state_basis',[]):
                    line+='；依据各阻塞区间内的调度累计统计，不推断状态先后顺序，未提供的状态不补零'
            descriptions.append(line)
        return '；'.join(descriptions)+'。变化为目标减基线；依赖区间累计时长不等于帧可消减时长。'
    history=problem.get('history_evidence')
    if history:
        return '当前%s；所选历史中位数%s，筛查上界%s；可比历史%d份。这是统计现象，不是根因或显著性检验。' % (
            number(history['current']), number(history['history_median']),number(history['upper_limit']),history['reference_count'])
    change=problem.get('change_evidence')
    if change:
        pairs=change.get('example_pairs',[])
        known=[p for p in pairs if p.get('target') and p.get('baseline')]
        if not known:
            return '已确认该函数耗时变化；完整调用实例不足，尚不能拆分次数与单次耗时。'
        lines=[]
        for p in known:
            t,b=p['target'],p['baseline']
            line='帧%s：调用目标 %s / 基线 %s 次，平均单次目标 %s / 基线 %s ms，总计目标 %s / 基线 %s ms' % (
                p['frame_key'],number(t['count']),number(b['count']),number(t['mean_ms']),number(b['mean_ms']),number(t['total_ms']),number(b['total_ms']))
            if p.get('wait_per_call_delta_ms') is not None:
                line+='，单次等待变化 %s ms' % number(p['wait_per_call_delta_ms'])
            detail=p.get('child_breakdown')
            if detail:
                changed=[c for c in detail['children'] if abs(c['delta_ms'])>1e-6]
                if changed:
                    line+='；直接子调用：'+ '，'.join('%s 目标 %s / 基线 %s ms（次数：目标 %s / 基线 %s）' % (
                        c['name'],number(c['target']['duration_ms']),number(c['baseline']['duration_ms']),
                        number(c['target']['count']),number(c['baseline']['count'])) for c in changed[:5])
                if abs(detail['uncovered_delta_ms'])>1e-6:
                    line+='；未被直接子调用覆盖的耗时变化 %s ms（不等同于CPU执行时间）' % number(detail['uncovered_delta_ms'])
            lines.append(line)
        return '；'.join(lines)+'。变化为目标减基线；列出最多3个已核查帧，单次耗时包含执行与等待。'
    verification=problem.get('verification')
    if verification:
        counts = '逐帧核查：命中%s，未命中%s，无法判断%s；涉及%s次执行。' % (
            len(verification['hit_frame_keys']),len(verification['negative_frame_keys']),
            len(verification['unknown_frame_keys']),len(verification.get('trial_ids',[])))
        durations=[m['value_us']/1000 for m in problem.get('evidence',[])
                   if isinstance(m.get('value_us'),(int,float)) and not isinstance(m.get('value_us'),bool)]
        return counts + (('%s %s～%s ms。' % ('相对匹配基线的该特征额外耗时' if mode=='difference' else '该特征耗时',
                        number(min(durations)),number(max(durations)))) if durations else '')
    direction=problem.get('direction_evidence') or {}
    rows=direction.get('measurements',[])
    if rows:
        unit=direction.get('unit','ms')
        target=[r['target'] for r in rows]
        baseline=[r['baseline'] for r in rows if r.get('baseline') is not None]
        return '%s：目标 %s～%s %s%s（%s帧）。' % (direction.get('label','指标'),
            number(min(target)),number(max(target)),unit,
            '；基线 %s～%s %s' % (number(min(baseline)),number(max(baseline)),unit) if baseline else '',len(rows))
    return problem.get('description') or '依据该操作的帧量、耗时或行为变化识别；尚未确认具体原因。'


def case_section(case_id, result):
    scope=result.get('scope',{})
    title=scope.get('test_scene_name') or case_id
    target,baseline=comparison(result)
    header='<section class="case"><h3>'+text(title)+'</h3><p class="muted">丢帧：目标 '+number(target)+\
        ' 帧 · 基线 '+number(baseline)+' 帧</p>'
    single=result.get('mode')=='optimization'
    if single:
        header='<section class="case"><h3>'+text(title)+'</h3><p class="muted">丢帧：'+number(target)+' 帧 · 单组数据分析</p>'
    if not result.get('macro_scopes'):
        header='<section class="case"><h3>'+text(title)+'</h3>'
    review=result.get('review')
    if review:
        header+='<h4>分析覆盖范围</h4>'+table(['丢帧数','已有问题证据的帧','已确认根因的帧','有具体检查或处理方向的帧','尚未形成问题证据的帧'],[[
            number(review['total_jank_frames']),number(review['observed_frames']),
            number(review['confirmed_root_cause_frames']),number(review['frames_with_actions']),
            number(len(review['uncovered_frame_keys']))]])
        header+='<p class="muted">同一帧可能涉及多个问题，以上均按帧去重；已有证据不等于根因已确认。</p>'
    operations=[]
    for s in result.get('macro_scopes',[]):
        t,b=s.get('target',{}),s.get('baseline',{})
        valid=b.get('frame_count',0)>0
        operations.append([text(s['scope'].get('test_scene_trial_id','—')),text(s['scope'].get('operation_ordinal','—')),
            number(t.get('jank_count')),number(b.get('jank_count')) if valid else '—',
            number(t.get('jank_count',0)-b.get('jank_count',0)) if valid else '—',
            number(t.get('median_interval_ms')),number(t.get('max_interval_ms'))])
    if operations:
        if single:
            header+='<h4>丢帧集中在哪些执行和操作</h4>'+single_chart([
                ('执行 '+str(s['scope'].get('test_scene_trial_id','—'))+' · 操作 '+str(s['scope'].get('operation_ordinal','—')),s.get('target',{}).get('jank_count',0)) for s in result.get('macro_scopes',[])])
            header+='<h4>执行与操作详情</h4>'+table(['测试执行ID','操作步骤','丢帧数','帧间隔中位数 ms','最大帧间隔 ms'],[[r[0],r[1],r[2],r[5],r[6]] for r in operations])
        else:
            header+='<h4>哪些执行、哪些操作丢帧增加了</h4>'+change_chart(result.get('macro_scopes',[]))
            header+='<h4>执行与操作详情</h4>'+table(['测试执行ID','操作步骤','目标丢帧','基线丢帧','差值','目标帧间隔中位数 ms','目标最大帧间隔 ms'],operations)
    rows=[]
    problems=result.get('problems',[])
    titles={p['problem_id']:p.get('title','') for p in problems if p.get('problem_id')}
    children={}
    for relation in (review or {}).get('relationships',[]):
        children.setdefault(relation['parent_problem_id'],[]).append(relation)
    from .finding_links import presentation_sort_key
    for p in sorted(problems,key=lambda p:(*presentation_sort_key(p),-(p.get('impact',{}).get('expected_benefit_frames') or 0))):
        impact=p.get('impact',{})
        scope=p.get('scope',{})
        location='操作 '+str(scope.get('operation_ordinal','—'))
        if scope.get('test_scene_trial_id'):
            location+=' · '+str(scope['test_scene_trial_id'])
        related=''.join('<small>其中包含：'+text(titles.get(r['child_problem_id'],''))+'（共同涉及'+number(len(r['frame_keys']))+'帧；调用嵌套关系，非因果判定）</small>' for r in children.get(p.get('problem_id'),[]))
        rows.append([text(p.get('title',''))+'<small>'+text(location)+' · '+('根因' if p.get('result_type')=='root_cause' else '现象')+'</small>'+related,
            text(evidence_text(p,result.get('mode','difference'))),number(impact.get('affected_frames')),
            number(impact.get('expected_benefit_frames')),
            advice_html(p)])
    if rows:
        header+='<h4>问题与处理方向</h4><p class="muted">影响范围按问题分别计数，可能重叠，不可相加。预期收益为理想消除贡献后降至100ms以内的帧数；— 表示无法估算。</p>'
        header+=table(['问题','判断依据','影响帧数','预期收益（帧）','处理方向'],rows)
    else:
        header+='<p class="muted">当前仅展示已有的粗扫数据。</p>'
    historical = [r for r in (result.get('history_reference') or {}).get('comparisons',[])
                  if r.get('status')=='historical_increase']
    if historical:
        header += '<h4>相对所选历史数据新增的异常</h4>'
        for entry in historical:
            series = entry['history'] + [{'dataset_id':'当前','value':entry['current']}]
            maximum=max([p['value'] for p in series if p['value'] is not None]+[1])
            bars=''.join('<div class="chart-row"><span>'+text(p['dataset_id'])+'</span><div class="bar-line"><span class="bar target" style="width:%.2f%%"></span><b>%s</b></div></div>' % (
                85*p['value']/maximum,number(p['value'])) if p['value'] is not None else
                '<div class="chart-row"><span>'+text(p['dataset_id'])+'</span><span>无可比数据</span></div>' for p in series)
            header += '<p>'+text(entry['label']+' · 执行 '+entry['scope'][2]+' · 操作 '+entry['scope'][3])+'</p><div class="chart">'+bars+'</div>'
            header += table(['历史数据（人工指定顺序）','指标值'],[[text(p['dataset_id']),number(p['value'])] for p in series])
    archive = result.get('problem_history') or {}
    tracking = archive.get('tracking', [])
    if tracking:
        labels={'present':'仍存在（同一特征）','not_observed':'本次未检出','unknown':'无法判断'}
        header += '<h4>历史问题跟踪</h4><p class="muted">核查对应操作的目标丢帧，未检出不等于彻底修复；普通帧仅轻量扫描。命中特征不等于确认同一根因。未知收益不填零。</p>'
        header += single_chart([(label,sum(r['status']==status for r in tracking)) for status,label in labels.items()], label='历史问题核查结果（条）')
        header += table(['历史问题 / 档案','当前核查结果','历史影响帧数','当前命中帧数','预期收益（帧）','判断依据与处理方向'],[
            [text(r['title'])+'<small>'+text(r['archive_id'])+'</small>',text(labels[r['status']]),
             number(r.get('historical_affected_frames')),
             number(r['impact']['affected_frames']) if r['status']!='unknown' else '—',
             number(r['impact']['expected_benefit_frames']),
             text(r.get('reason') or '历史判据不受当前版本支持')+'<small>'+text(r.get('action') or '')+'</small>'+
             '<small>未完成核查 '+number(len(r.get('unknown_frame_keys',[])))+' 帧；普通帧未深查 '+number(r.get('light_only_frame_count'))+' 帧</small>']
            for r in tracking])
    if archive.get('archive_id'):
        header += '<p class="muted">本次问题档案ID：'+text(archive['archive_id'])+'</p>'
    frame_results = result.get('frame_results', [])
    completed = [r for r in frame_results if r.get('status') in {'explained', 'phenomenon'}]
    if completed:
        header += '<h4>逐帧分析结果</h4>' + table(['帧ID', '结论类型', '结论', '支撑数据'], [
            [text(r['frame_key']), '根因' if r['status']=='explained' else '现象',
             text(r.get('detail',{}).get('summary') or '未提供结论文本'),
             text(json.dumps(r.get('detail',{}).get('evidence',[]), ensure_ascii=False))]
            for r in completed])
    return header+'</section>'


def render_batch_report(index, cases, *, introduction=''):
    from .output_branding import watermark_html
    return watermark_html(_render_batch_report_content(index,cases,introduction=introduction))


def _render_batch_report_content(index, cases, *, introduction=''):
    apps=defaultdict(list)
    for case_id,result in cases:
        apps[str(result.get('scope',{}).get('app_name') or '未标明应用')].append((case_id,result))
    overview=[]
    for app,items in apps.items():
        counts=[comparison(r) for _,r in items]
        target=sum(t for t,b in counts)
        baseline=sum(b for t,b in counts) if all(b is not None for t,b in counts) else None
        overview.append((app,len(items),target,baseline))
    overview.sort(key=lambda r: (r[3] is None,-(r[2]-r[3]) if r[3] is not None else -r[2]))
    ranking=paired_chart([(app,target,base) for app,_,target,base in overview])+'<h4>应用对比详情</h4>'+table(['应用','已纳入用例','目标丢帧','基线丢帧','差值'],[
        [text(app),number(count),number(target),number(base),number(target-base) if base is not None else '—']
        for app,count,target,base in overview])
    all_single=bool(cases) and all(r.get('mode')=='optimization' for _,r in cases)
    if all_single:
        ranking=single_chart([(app,target) for app,_,target,_ in overview])+table(['应用','已纳入用例','丢帧数'],[
            [text(app),number(count),number(target)] for app,count,target,_ in overview])
    sections=''.join('<article><h2>'+text(app)+'</h2>'+''.join(case_section(k,r) for k,r in apps[app])+'</article>' for app,_,_,_ in overview)
    return '''<!doctype html><html lang="zh-CN"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>codrax分析报告</title><style>
*{box-sizing:border-box}body{margin:0;background:#f3f5f8;color:#202c3a;font:14px/1.65 system-ui,"Microsoft YaHei",sans-serif}
main{max-width:1500px;margin:auto;padding:32px}header{margin-bottom:24px}h1{margin:0;font-size:28px}h2{font-size:22px;margin:0 0 20px}h3{font-size:18px;margin:0}h4{margin:22px 0 10px}
article,.overview{background:white;border:1px solid #dfe5ec;border-radius:12px;padding:24px;margin-bottom:24px}.case+.case{border-top:2px solid #e4e9ef;margin-top:28px;padding-top:24px}.muted,small{color:#64748b}small{display:block;margin-top:6px}table{border-collapse:collapse;width:100%;min-width:780px}th{background:#edf2f7;color:#475569;text-align:left;white-space:nowrap}td,th{padding:12px 14px;border-bottom:1px solid #e5eaf0;vertical-align:top}td{overflow-wrap:anywhere}td:first-child{min-width:150px;max-width:300px}td:nth-child(2){max-width:390px}.table-wrap{overflow-x:auto}a{color:#2456a6}button{float:right;border:1px solid #ccd5e1;border-radius:6px;padding:8px 16px;background:white;cursor:pointer}@media(max-width:700px){main{padding:14px}article,.overview{padding:16px}}
.chart{padding:12px 0 18px;max-width:1050px}.chart-row{display:grid;grid-template-columns:minmax(130px,220px) minmax(120px,1fr) auto;gap:14px;align-items:center;margin:14px 0}.chart-label{overflow-wrap:anywhere;color:#334155}.bar-line{display:flex;align-items:center;gap:8px;height:25px}.bar{display:block;height:13px;border-radius:3px}.baseline{background:#a4b1c2}.target{background:#477ac0}.worse{background:#c65d51}.improvement{background:#348879}.neutral{background:#a4b1c2}.legend{display:flex;gap:8px;align-items:center;color:#526176}.legend i{display:inline-block;width:12px;height:12px;border-radius:3px;margin-left:12px}.legend i:first-child{margin-left:0}.change-track{position:relative;height:28px;background:#f5f7fa;border-radius:4px}.zero{position:absolute;left:50%;height:100%;border-left:1px solid #8f9db0}.change-bar{position:absolute;top:6px;height:16px;border-radius:3px}.change-label{min-width:100px;font-size:13px}@media(max-width:700px){.chart-row{grid-template-columns:100px minmax(90px,1fr) auto;gap:6px}.change-label{min-width:75px;font-size:12px}}
</style></head><body><main><header><button onclick="location.reload()">刷新已保存结果</button><h1>分阶段分析预览</h1><p class="muted">'''+\
        '已纳入 %s / %s 个用例。仅统计本次已保存数据，未纳入用例不计为零。' % (len(cases),index.get('total_cases',len(cases)))+\
        '</p></header>'+introduction+('<section class="overview"><h2>'+('应用丢帧分布' if all_single else '应用丢帧对比')+'</h2>'+ranking+'</section>' if any(r.get('macro_scopes') for _,r in cases) else '')+sections+'</main></body></html>'


def publish_batch_report(index, output_dir):
    root=Path(output_dir).resolve()
    cases=[]
    for entry in index.get('cases',[]):
        stages=entry.get('stages',{})
        source=stages.get('feedback') or stages.get('analysis') or stages.get('scan')
        if not source:
            continue
        try:
            path=Path(source).resolve()
            path.relative_to(root)
            from .vnext.result_store import read_result
            result=read_result(path)
            if stages.get('frames'):
                frame_path = Path(stages['frames']).resolve()
                frame_path.relative_to(root)
                frame_result = json.loads(frame_path.read_text(encoding='utf-8'))
                result['frame_results'] = frame_result['frames']
                result['coverage'] = frame_result['coverage']
            cases.append((entry['case_id'],result))
        except Exception:
            LOGGER.exception('stage=batch_report case_id=%s artifact_read_failed',entry['case_id'])
    output=root/'report.html'
    from .output_branding import write_report
    output=write_report(output,render_batch_report(index,cases),atomic_text)
    return str(output)
