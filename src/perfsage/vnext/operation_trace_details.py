"""Presentation of saved Trace results; no queries or statistical recomputation."""
from html import escape
from math import isfinite


def _number(value, scale=1, suffix=''):
    if type(value) not in (int, float) or not isfinite(value):
        return '未测量'
    return escape(f'{value * scale:.3f}'.rstrip('0').rstrip('.') + suffix)


def plotted_frame_statistics(sides):
    """Describe exactly the samples passed to this execution's timeline."""
    from ..analysis.decision_kernel import project_counts
    from ..analysis.resource_sample_statistics import medians
    records=[];durations=[]
    labels=('绘制帧数','正常帧数','丢帧数','待确认帧数')
    for side_index,side in enumerate(('target','baseline')):
        for identity,row in enumerate(sides[side]):
            verdict=row.get('is_jank')
            flags=(1,int(verdict is False),int(verdict is True),int(type(verdict) is not bool))
            for group,value in enumerate(flags):
                records.append((group,identity,value if side_index==0 else 0,
                                value if side_index==1 else 0,value if side_index==0 else -value))
            durations.append((0,side_index,row['end_ns']-row['start_ns']))
    counts=project_counts(records,len(labels),0)
    html='<section class="operation-plotted-statistics"><h4>时序图绘制帧统计</h4>'
    if counts is None:
        return html+'<p>绘制帧统计暂不可用。</p></section>'
    target,baseline,delta,_,_=medians(durations,1)[0]
    comparable=bool(sides['target'] and sides['baseline'])
    html+='<div class="table-wrap"><table class="data-table"><thead><tr><th>指标</th><th>目标</th><th>基线</th><th>差值（目标 − 基线）</th></tr></thead><tbody>'
    for group,label in enumerate(labels):
        values=counts[group*3:group*3+3]
        html+='<tr><td>'+label+'</td><td>%d</td><td>%d</td><td>%s</td></tr>'%(
            values[0],values[1],str(values[2]) if comparable else '不可比较')
    html+='<tr><td>帧耗时中位数</td><td>%s</td><td>%s</td><td>%s</td></tr>'%(
        _number(target,1e-6,' ms'),_number(baseline,1e-6,' ms'),
        _number(delta,1e-6,' ms') if comparable else '不可比较')
    html+='</tbody></table></div><p>统计范围：本执行时序图中的帧样本。绘制帧数 = 正常帧数 + 丢帧数 + 待确认帧数。待确认表示已发现该帧，但缺少明确的丢帧判定；未进行详细根因分析不代表待确认。</p></section>'
    return html


def operation_statistics(row, has_baseline):
    if not row:
        return ''
    sides=('target','baseline') if has_baseline else ('target',)
    fields=(('execution_count','执行次数',1,''),('frame_count','总帧数',1,''),
            ('normal_frames','正常帧',1,''),('anomaly_frames','丢帧',1,''),
            ('unmeasured_frames','待确认帧',1,''),('anomaly_rate','已测量帧丢帧率',100,'%'),
            ('median_duration_ns','操作执行时长中位数',1e-6,' ms'))
    html='<details class="operation-statistics"><summary>操作完整统计与各次执行</summary><div class="table-wrap"><table class="data-table"><thead><tr><th>指标</th><th>目标</th>'
    if has_baseline:html+='<th>基线</th>'
    html+='</tr></thead><tbody>'
    for field,label,scale,unit in fields:
        html+='<tr><td>'+label+'</td>'
        html+=''.join('<td>'+_number(row.get(side+'_'+field),scale,unit)+'</td>' for side in sides)
        html+='</tr>'
    html+='</tbody></table></div>'
    if has_baseline:
        html+='<p>丢帧率差值（目标 − 基线）：%s；操作执行时长中位数差值：%s。</p>'%(
            _number(row.get('anomaly_rate_delta'),100,' 个百分点'),_number(row.get('median_duration_delta_ns'),1e-6,' ms'))
    html+='<p>总帧数 = 正常帧数 + 丢帧数 + 待确认帧数。待确认表示已发现该帧，但缺少明确的丢帧判定；未进行详细根因分析不代表待确认。丢帧率 = 丢帧数 /（正常帧数 + 丢帧数）。</p>'
    html+='<div class="resource-table"><div class="table-wrap"><table class="data-table"><thead><tr><th>版本</th><th>执行 ID</th><th>Trace 来源</th><th>操作区间（ms）</th><th>总帧</th><th>正常帧</th><th>丢帧</th><th>待确认帧</th></tr></thead><tbody>'
    for member in row.get('executions',[]):
        if member.get('side') not in sides:continue
        html+='<tr><td>'+('目标' if member['side']=='target' else '基线')+'</td>'
        html+=''.join('<td>'+escape(str(member.get(key) or '未提供'))+'</td>' for key in ('test_case_execution_id','source_id'))
        html+='<td>'+_number(member.get('start_ns'),1e-6)+' ～ '+_number(member.get('end_ns'),1e-6)+'</td>'
        html+=''.join('<td>'+_number(member.get(key))+'</td>' for key in ('frame_count','normal_frames','anomaly_frames','unmeasured_frames'))
        html+='</tr>'
    return html+'</tbody></table></div><div class="core-issue-pager"><button type="button" class="pager-btn" data-resource-page="previous">上一页</button><span data-resource-page-status></span><button type="button" class="pager-btn" data-resource-page="next">下一页</button></div></div></details>'


_LABELS=dict(source_id='Trace 来源',observation_id='帧观测',thread_id='线程 ID',source_call='调用 ID',
             start_ns='起点 ns',end_ns='终点 ns',kind='关系类型',task='任务',predecessor_task='前序任务',
             queue='队列',consumer='消费者',consumer_present='存在消费者',required_work='必要工作',
             current_request_generation='当前请求代次',evidence_ref='证据引用')


def _reference(value):
    if isinstance(value,dict):
        return '；'.join(_LABELS[key]+'：'+_reference(item) for key,item in value.items() if key in _LABELS)
    if isinstance(value,(str,int,float,bool)):
        return escape(str(value))
    return ''


def pattern_details(candidate):
    html=''
    for key,label in (('scope_refs','关联帧'),('work_refs','工作对象'),('relation_evidence','任务与工作关系'),('evidence_refs','证据引用')):
        rows=candidate.get(key) or []
        if not rows:continue
        html+='<h5>'+label+'</h5><ul>'
        for row in rows[:30]:
            if isinstance(row,dict) and key=='relation_evidence':
                parts=[_reference(row)]+[name+'：'+_reference(row[field]) for field,name in (('predecessor','前序工作'),('successor','后续工作')) if row.get(field)]
                text='；'.join(part for part in parts if part)
            else:text=_reference(row)
            if text:html+='<li>'+text+'</li>'
        html+='</ul>'
        if len(rows)>30:html+='<p>另有 %d 条已保存记录未在摘要中展开。</p>'%(len(rows)-30)
    return html


def resource_coverage(target, baselines, field):
    parts=[]
    for label,resource in [('目标',target)]+[(f'基线样本{index+1}',value) for index,value in enumerate(baselines)]:
        coverage=(resource.get('coverage') or {}).get(field) or {}
        if not coverage:continue
        values=[name+' '+_number(coverage[key],1e-6,' ms') for key,name in (
            ('known_ns','已覆盖'),('requested_ns','请求区间'),('unknown_ns','未知')) if key in coverage]
        parts.append(label+'：'+('；'.join(values) or ('覆盖完整' if coverage.get('complete') is True else '覆盖不完整')))
    return '<br>'.join(parts) or '未保存覆盖明细'
