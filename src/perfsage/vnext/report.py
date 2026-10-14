"""Render vnext analysis through the shared report projection."""


def render_saved_chunks(path,transform=None,projection=None,*,frame_rows=None):
    from pathlib import Path
    from .external_report import project_report
    with project_report(path,frame_rows=frame_rows) as (data,result):
        if projection is None:
            yield from _render_projected(data,result,transform,scratch_dir=Path(path).parent)
        else:
            from .external_rows import JsonRows
            with JsonRows(directory=Path(path).parent) as frames:
                for row in data.get('frame',{}).get('items') or []:frames.append_row(projection(row))
                shell=dict(data,frame=dict(data['frame'],items=[]))
                clean=projection(shell);clean['frame']['items']=frames
                yield from _render_projected(clean,projection(result),transform,scratch_dir=Path(path).parent)


def _render_projected(data,result,transform,scratch_dir=None):
    from perfsage.reporting import ReportRenderer
    from .operation_report import previews
    operation_previews=previews(result,frame_items=data.get('frame',{}).get('items',[]))
    if operation_previews:data['unified_scope_previews']=operation_previews
    pruning=result.get('analysis_pruning') or {}
    messages=[]
    if pruning.get('baseline_statistics_scope')=='admitted_target_problem_scopes':
        messages.append('本报告以目标丢帧为调查范围，基线仅提供对应范围的支撑与对比；未分析的基线范围不代表零丢帧，基线统计不是完整版本总量。')
    if pruning.get('targets_detection_unconfirmed'):
        messages.append('%d 份目标 Trace 的检测证据不足，不能据此判定无丢帧。'%pruning['targets_detection_unconfirmed'])
    def shell_transform(html):
        if messages:
            import re
            note='<aside role="note" style="margin:64px 24px 12px;padding:12px 16px;border-radius:12px;background:#eff6ff;color:#334155">'+' '.join(messages)+'</aside>'
            html=re.sub(r'(<body\b[^>]*>)',lambda match:match.group(1)+note,html,count=1)
        return transform(html) if transform is not None else html
    yield from ReportRenderer().chunks(data,report_title='codrax分析报告',transform=shell_transform,lazy_evidence=True,scratch_dir=scratch_dir)
