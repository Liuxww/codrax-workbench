"""Render the native startup calculation contract without legacy recomputation.

Milestones, stages, comparisons and verdicts are supplied by C++. Missing
milestones stay missing; a drawing endpoint is never presented as presentation.
"""
from html import escape
import json
from .output_branding import watermark_html


def render(result):
    from .startup_report import table,fmt
    e=lambda value:escape(str(value),quote=True)
    findings=result['findings']
    summaries=[];details=[]
    for index,row in enumerate(result['startups']):
        observation=row['observation'];start=row['start_ns'];end=row['end_ns']
        endpoint=row.get('first_frame_endpoint') or {}
        label={'application_draw_completed_fallback':'首帧绘制完成',
               'application_QueuedBuffer_not_present_fence':'首帧提交',
               'application_RS_transaction_not_present_fence':'首帧提交'}.get(endpoint.get('kind'),'首帧送显')
        # Formatting already computed timestamps is presentation, not milestone
        # inference or latency statistics. Do not substitute observation end.
        endpoint_text=(label+' · '+fmt((endpoint['timestamp_ns']-start)/1e6,' ms')
                       if endpoint.get('status')=='observed' else '首帧未观测')
        anchor='startup-'+str(index)
        summaries.append([e(row['application_name']),e(row['side']),endpoint_text,
                          '<a href="#'+anchor+'">查看启动过程</a>'])
        stages=table(['开始边界','结束边界','Trace 起点（ms）','Trace 终点（ms）','耗时（ms）'],[
            [e(stage['start_boundary']),e(stage['end_boundary']),fmt(stage['start_ns']/1e6),
             fmt(stage['end_ns']/1e6),fmt(stage['duration_ns']/1e6)] for stage in row['stages']])
        owned=[finding for finding in findings
               if finding.get('source_id')==row.get('source_id') and
               (finding.get('scope_identity') or {}).get('observation')==observation]
        root_rows=[
            [e(finding.get('thread_id')),e(hypothesis.get('cause') or hypothesis.get('reason') or hypothesis.get('mechanism')),
             e(hypothesis.get('status')),e(json.dumps(hypothesis.get('evidence'),ensure_ascii=False))]
            for finding in owned for hypothesis in finding.get('hypotheses',[])]
        for finding in owned:
            seen={h.get('root_cause_id') or h.get('mechanism') for h in finding.get('hypotheses',[])}
            for cause in finding.get('native_frame_explanations') or []:
                identity=cause.get('root_cause_id')
                if not identity or identity in seen:continue
                seen.add(identity)
                root_rows.append([e(cause.get('thread_id',finding.get('thread_id'))),
                    e(cause.get('root_cause')),e(cause.get('status') or '补充结论'),e(cause.get('evidence') or '')])
        roots=table(['线程','结论','状态','证据'],root_rows)
        tracks=[]
        colors={'running':'#628c69','runnable':'#c9984d','sleep':'#91a6bc','d':'#b78187','io':'#8c7cab'}
        for finding in owned:
            for track in (finding.get('frame_trace_window') or {}).get('tracks',[]):
                bars=[]
                for state in track.get('states',[]):
                    # The native track already contains exact clipped scopes.
                    left=100*(state['start_ns']-start)/(end-start)
                    width=100*(state['end_ns']-state['start_ns'])/(end-start)
                    bars.append('<span style="left:%.5f%%;width:%.5f%%;background:%s" title="%s"></span>'%
                        (left,width,colors.get(state['state'],'#aaa'),e(state['state'])))
                tracks.append('<p>'+e(track.get('thread_name') or track['thread_id'])+'</p><div class="track">'+''.join(bars)+'</div>')
        details.append('<article id="'+anchor+'"><h2>'+e(row['application_name'])+' · '+e(row['startup_id'])+
            '</h2><p>'+endpoint_text+'</p><p>Trace 区间 '+fmt(start/1e6)+'～'+fmt(end/1e6,' ms')+
            '</p><h3>启动阶段统计</h3>'+stages+'<h3>关键线程时序</h3>'+''.join(tracks)+
            '<h3>根因详情</h3>'+roots+'</article>')
    statistics=table(['业务范围','阶段','目标中位数（ms）','基线中位数（ms）','差值（ms）','覆盖状态'],[
        [e(json.dumps(row['business_identity'],ensure_ascii=False)),
         e(row['stage']['start_boundary']+' → '+row['stage']['end_boundary']),
         fmt(row['target_median_duration_ns']/1e6 if row['target_median_duration_ns'] is not None else None),
         fmt(row['baseline_median_duration_ns']/1e6 if row['baseline_median_duration_ns'] is not None else None),
         fmt(row['duration_delta_ns']/1e6 if row['duration_delta_ns'] is not None else None),e(row['status'])]
        for row in result['stage_statistics']])
    errors=table(['未完成分析'],[[e(json.dumps(row,ensure_ascii=False))] for row in result.get('errors',[])])
    return watermark_html('<!doctype html><html lang="zh-CN"><meta charset="utf-8"><title>Codrax · 启动分析</title>'+
        '<style>body{font:14px system-ui;margin:32px;background:#f5f6f8;color:#27313d}article{background:white;padding:20px;margin:16px 0;border:1px solid #dde2e8;border-radius:6px}table{border-collapse:collapse;width:100%}td,th{text-align:left;padding:8px;border-bottom:1px solid #e5e8ed}a{color:#3764a0}.table-wrap{overflow:auto}.track{height:18px;position:relative;background:#eee;overflow:hidden}.track span{position:absolute;height:100%}</style>'+
        '<h1>启动分析</h1><p>分析状态：'+e(result['status'])+'。阶段耗时与根因覆盖分别展示；缺少基线或证据不会按零计算。</p>'+
        '<article>'+table(['应用','数据用途','首帧边界','详情'],summaries)+'</article><article><h2>阶段对比</h2>'+statistics+'</article>'+
        ''.join(details)+(errors if result.get('errors') else '')+'</html>')
