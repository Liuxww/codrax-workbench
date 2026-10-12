"""Render vnext analysis through the shared report projection."""


def render(result):
    """Render vNext data with the established six-page product UI."""
    from perfsage.reporting import ReportRenderer
    from .legacy_report_adapter import adapt
    from .operation_report import previews
    data=adapt(result)
    operation_previews=previews(result,frame_items=data.get('frame',{}).get('items',[]))
    if operation_previews:data['unified_scope_previews']=operation_previews
    html=ReportRenderer().render(data,report_title='codrax分析报告')
    pruning=result.get('analysis_pruning') or {}
    messages=[]
    if pruning.get('baseline_statistics_scope')=='admitted_target_problem_scopes':
        messages.append('本报告以目标丢帧为调查范围，基线仅提供对应范围的支撑与对比；未分析的基线范围不代表零丢帧，基线统计不是完整版本总量。')
    if pruning.get('targets_detection_unconfirmed'):
        messages.append('%d 份目标 Trace 的检测证据不足，不能据此判定无丢帧。'%pruning['targets_detection_unconfirmed'])
    if messages:
        import re
        note='<aside role="note" style="margin:64px 24px 12px;padding:12px 16px;border-radius:12px;background:#eff6ff;color:#334155">'+' '.join(messages)+'</aside>'
        html=re.sub(r'(<body\b[^>]*>)',lambda match:match.group(1)+note,html,count=1)
    return html
