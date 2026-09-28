"""Self-contained vNext batch report."""
from html import escape
import json
from pathlib import Path


def e(x):return escape(str(x),quote=True)
def trace_link(label,path):
    try:uri=Path(path).resolve().as_uri()
    except (OSError,ValueError,TypeError):return e(label)
    return '<a href="'+e(uri)+'" target="_blank" rel="noopener">'+e(label)+'</a>'
def table(headers,rows,class_name=''):
    css_class=(' '+class_name.strip()) if class_name else ''
    pager='<div class="pager"></div>' if 'paged' in class_name.split() else ''
    return '<div class="table'+css_class+'"><table><thead><tr>'+''.join('<th>'+e(h)+'</th>' for h in headers)+'</tr></thead><tbody>'+''.join('<tr>'+''.join('<td>'+str(x)+'</td>' for x in row)+'</tr>' for row in rows)+'</tbody></table>'+pager+'</div>'


def timeline_pair(target, baseline=None):
    items=[('目标',target)]+([('基线',baseline)] if baseline else [])
    maximum=max(max(1,row['end_ns']-row['start_ns']) for _,row in items)
    lanes=[]
    for label,row in items:
        duration=max(1,row['end_ns']-row['start_ns'])
        spans=[]
        functions=sorted(row.get('result',{}).get('functions',[]),key=lambda x:(x['start_ns'],x['end_ns']))[:24]
        for index,node in enumerate(functions):
            left=max(0,(node['start_ns']-row['start_ns'])/maximum*100)
            width=max(.6,min(node['end_ns'],row['end_ns'])-max(node['start_ns'],row['start_ns']))/maximum*100
            spans.append('<span class="segment s%d" style="left:%.3f%%;width:%.3f%%" title="%s · %.2f ms"></span>' %
                         (index%6,left,width,e(node['name']),(node['end_ns']-node['start_ns'])/1000000))
        lanes.append('<div class="lane"><b>'+label+'</b><div class="track" title="%.2f ms">' % (duration/1000000)+''.join(spans)+'</div><em>%.2f ms</em></div>' % (duration/1000000))
    return '<div class="timeline">'+''.join(lanes)+'</div>'


def _render_compact(result):
    coverage=result['coverage'];ledger=result['ledgers']['overall'];contract=result['comparison_contract']
    groups=result['groups'];findings=result['findings'];grouping=result.get('grouping_coverage',{})
    selected_count=grouping.get('selected',sum(len(g['members']) for g in groups))
    source_rows=[[e(s['source_id']),e(s['side']),e(s['format']),e(s['status']),e(s.get('error') or '')] for s in result['sources']]
    capability_names=sorted({name for source in result['sources'] for name in source.get('fact_capabilities',{})})
    capability_rows=[]
    for name in capability_names:
        observed=sum(source.get('fact_capabilities',{}).get(name,{}).get('status')=='observed'
                     for source in result['sources'])
        facts=sum(source.get('fact_capabilities',{}).get(name,{}).get('count',0)
                  for source in result['sources'])
        capability_rows.append([e(name),observed,facts])
    group_rows=[]
    for g in groups:
        group_rows.append([e(g.get('cause') or g['mechanism']),e(g.get('function') or '—'),e(g['status']),e(g.get('history',{}).get('status','new')),g.get('affected_metric_count',0),g['independent_observations'],
                           '<a href="#'+e(g['id'])+'">查看</a>'])
    details=[]
    by_id={f['observation_id']:f for f in findings}
    for g in groups:
        rows=[]
        timelines=[]
        for oid in g['members']:
            f=by_id[oid];h=f['hypotheses'][0]
            comparison=f.get('comparison',{})
            delta=comparison.get('duration_delta_ns')
            highlight=f.get('comparison_highlight') or {}
            if highlight.get('kind')=='function':
                key_data='%s：Running %+.2f ms，调用 %+.0f 次' % (highlight['name'],
                    highlight['running_delta_ns']/1000000,highlight['call_delta'])
            elif highlight.get('kind')=='state':
                key_data='%s %+.2f ms' % (highlight['name'],highlight['delta_ns']/1000000)
            elif highlight.get('kind')=='resource':
                delta=highlight.get('delta',0)
                key_data=('%s %+.2f ms' % (highlight['name'],delta/1000000)
                          if highlight.get('unit')=='ns' else '%s %+.0f' % (highlight['name'],delta))
            else:key_data='—'
            evidence=f.get('evidence_refs') or []
            trace_cell=trace_link(f.get('trace_id'),evidence[0]) if evidence and isinstance(evidence[0],str) else e(f.get('trace_id'))
            rows.append([e(oid),e(f.get('side')),trace_cell,
                         e(('+' if delta is not None and delta>=0 else '')+('%.2f ms' % (delta/1000000)) if delta is not None else '—'),
                         e(key_data),e(h['reason']),e(h['status'])])
            if len(timelines)<5:
                baseline_id=comparison.get('baseline_observation_id')
                timelines.append(timeline_pair(f,by_id.get(baseline_id)))
        title=e(g.get('cause') or g['mechanism'])+(' · '+e(g['function']) if g.get('function') else '')
        details.append('<details class="problem" id="'+e(g['id'])+'"><summary><b>'+title+'</b><span>'+str(g['independent_observations'])+' 个观测</span></summary><div class="problem-body">'+''.join(timelines)+table(['异常','侧别','Trace','目标-基线','关键差异','判断依据','状态'],rows)+'</div></details>')
    failures=table(['来源','状态','原因'],[[e(s['path']),e(s['status']),e(s.get('error') or s.get('format'))] for s in result['sources'] if s['status']!='observed'])
    association_rows=[[e(row['metric_id']),e(row['side']),e(row['status'])] for row in result.get('metric_associations',[]) if row['status']!='matched']
    associations=table(['指标','侧别','关联状态'],association_rows) if association_rows else ''
    optimization_rows=[]
    for item in result.get('optimizations',[]):
        obj=item.get('object',{})
        source=item.get('source_evidence') or {}
        source_text=(str(source.get('path'))+':'+str(source.get('line'))) if source else item.get('source_status','—')
        optimization_rows.append([e(obj.get('function') or obj.get('thread_id') or '—'),e(item['change']),
            e(item['evidence_level']),e(source_text),e(item.get('expected_direction') or '—'),
            '<br>'.join(e(x) for x in item.get('verification',[]))])
    optimization_section=('<section><h2>优化与验证</h2>'+table(['修改对象','建议','证据','源码核验','预期方向','验证'],optimization_rows)+'</section>') if optimization_rows else ''
    scope_rows=[[e(row['dimension']),e(row['value']),row['affected_metric_count'],row['independent_observations'],row['independent_sources']]
                for row in result.get('scope_views',[])]
    scope_section=('<section><h2>数据维度洞察</h2>'+table(['维度','值','影响指标量','独立观测','独立来源'],scope_rows,'paged')+'</section>') if scope_rows else ''
    limitations='<section><h2>能力边界</h2>'+table(['限制'],[[e(x)] for x in result.get('limitations',[])])+'</section>'
    capabilities=('<section><h2>Trace 事实覆盖</h2>'+table(['事实族','有数据来源','事实量'],capability_rows,'paged')+'</section>') if capability_rows else ''
    if 'target' in ledger:
        metric='目标 '+e(ledger['target'])+' / 基线 '+e(ledger['baseline'])+' / 差值 '+e(ledger['delta'] if ledger['delta'] is not None else '不可计算')+' '+e(ledger.get('unit',''))
    else:metric='包含多个指标类型：'+e('、'.join(ledger.get('kinds',[])))
    css='''body{margin:0;background:#f5f7fa;color:#172033;font:14px/1.6 system-ui,"Microsoft YaHei"}.nav{position:sticky;top:0;z-index:5;background:#152238;color:white;padding:14px 28px}.wrap{max-width:1280px;margin:auto;padding:24px}section,.problem{background:white;border:1px solid #dfe5ee;border-radius:12px;padding:20px;margin:0 0 18px}h1,h2{margin:0 0 12px}.kpis{display:grid;grid-template-columns:repeat(4,1fr);gap:12px}.kpi{background:#eef3fa;padding:14px;border-radius:8px}.kpi b{display:block;font-size:22px}.table{overflow:auto}table{width:100%;border-collapse:collapse}th,td{padding:9px;border-bottom:1px solid #edf0f4;text-align:left}th{color:#607086;font-size:12px}a{color:#2769c5}.problem summary{cursor:pointer;display:flex;justify-content:space-between;gap:16px}.problem summary span{color:#607086}.problem-body{padding-top:14px}.pager{display:flex;gap:6px;justify-content:flex-end;padding-top:10px}.pager button{border:1px solid #ccd5e2;background:white;border-radius:5px;padding:3px 9px}.pager button.active{background:#2769c5;color:white}.timeline{padding:10px 0 14px;border-bottom:1px solid #edf0f4}.lane{display:grid;grid-template-columns:42px 1fr 72px;gap:9px;align-items:center;margin:5px 0}.lane b,.lane em{font-size:12px;font-style:normal;color:#607086}.track{height:18px;background:#edf1f6;border-radius:4px;position:relative;overflow:hidden}.segment{position:absolute;top:2px;height:14px;border-radius:3px;background:#3478c8}.s1{background:#4da57b}.s2{background:#d7953e}.s3{background:#8b6dc1}.s4{background:#cf5d66}.s5{background:#4b9aa9}@media(max-width:700px){.kpis{grid-template-columns:1fr 1fr}}'''
    grouping_note=(' · 分组 '+e(grouping.get('grouped',0))+'/'+e(grouping.get('selected',0))+
                   ('，预算延后 '+e(grouping.get('deferred',0)) if grouping.get('deferred') else '')) if grouping else ''
    script='''<script>document.querySelectorAll('.paged').forEach(function(box){var rows=[].slice.call(box.querySelectorAll('tbody tr')),size=3,pages=Math.max(1,Math.ceil(rows.length/size)),pager=box.querySelector('.pager');function show(p){rows.forEach(function(r,i){r.hidden=!(i>=p*size&&i<(p+1)*size)});[].slice.call(pager.children).forEach(function(b,i){b.classList.toggle('active',i===p)})}for(var i=0;i<pages;i++){var b=document.createElement('button');b.textContent=i+1;(function(p){b.onclick=function(){show(p)}})(i);pager.appendChild(b)}show(0)});</script>'''
    return '<!doctype html><html lang="zh-CN"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>PerfSage vNext 分析报告</title><style>'+css+'</style></head><body><div class="nav">PerfSage vNext · 批量性能分析</div><main class="wrap"><section><h1>分析总览</h1><div class="kpis"><div class="kpi">来源<b>'+str(coverage['sources'])+'</b></div><div class="kpi">已分析<b>'+str(coverage['analyzed'])+'</b></div><div class="kpi">重点异常<b>'+str(selected_count)+'</b></div><div class="kpi">机制分组<b>'+str(len(groups))+'</b></div></div><p>'+metric+'</p><p>比较资格：'+e(contract['method'])+(' · '+e('、'.join(contract['reasons'])) if contract['reasons'] else '')+' · 验收状态：'+e(result.get('acceptance_status','unverified_input'))+grouping_note+'</p></section><section><h2>重点发现</h2>'+table(['机制','具体对象','证据状态','历史','影响指标量','独立观测','详情'],group_rows,'paged')+'</section>'+scope_section+''.join(details)+optimization_section+'<section><h2>输入覆盖与缺口</h2>'+table(['来源ID','侧别','格式','状态','错误'],source_rows)+failures+associations+'</section>'+capabilities+limitations+'</main><script type="application/json" id="perfsage-result">'+e(json.dumps(result,ensure_ascii=False))+'</script>'+script+'</body></html>'


def render(result):
    """Render vNext data with the established six-page product UI."""
    from perfsage.reporting import ReportRenderer
    from .legacy_report_adapter import adapt
    return ReportRenderer().render(adapt(result),report_title='codrax分析报告')
