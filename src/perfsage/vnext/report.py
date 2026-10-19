"""Render vnext analysis through the shared report projection."""


def render_saved_chunks(path,transform=None,projection=None,*,frame_rows=None,gap_collection_status=None):
    from pathlib import Path
    from .external_report import project_report
    with project_report(path,frame_rows=frame_rows) as (data,result):
        if projection is None:
            yield from _render_projected(data,result,transform,scratch_dir=Path(path).parent,gap_collection_status=gap_collection_status)
        else:
            from .external_rows import JsonRows
            with JsonRows(directory=Path(path).parent) as frames:
                for row in data.get('frame',{}).get('items') or []:frames.append_row(projection(row))
                shell=dict(data,frame=dict(data['frame'],items=[]))
                clean=projection(shell);clean['frame']['items']=frames
                yield from _render_projected(clean,projection(result),transform,scratch_dir=Path(path).parent,gap_collection_status=gap_collection_status)


def _render_projected(data,result,transform,scratch_dir=None,gap_collection_status=None):
    from perfsage.reporting import ReportRenderer
    from .operation_report import previews
    from .saved_core_evidence_report import attach_to_report
    frame_items=data.get('frame',{}).get('items',[])
    operation_previews=previews(result,frame_items=frame_items)
    if operation_previews:data['unified_scope_previews']=operation_previews
    # Evidence stays in existing root/application/case/operation sections.
    # Saved fields only: no Trace read, root/difference recomputation or
    # change to overview clustering, counts or statistics.
    attach_to_report(data,result,frame_items=frame_items,
        gap_collection_status=gap_collection_status)
    from .root_cause_report import attach_to_report as attach_root_causes
    attach_root_causes(data,result,frame_items=frame_items)
    pruning=result.get('analysis_pruning') or {}
    messages=[]
    if pruning.get('targets_detection_unconfirmed'):
        messages.append('%d 份目标 Trace 的检测证据不足，不能据此判定无丢帧。'%pruning['targets_detection_unconfirmed'])
    def shell_transform(html):
        if messages:
            import re
            note='<aside role="note" style="margin:64px 24px 12px;padding:12px 16px;border-radius:12px;background:#eff6ff;color:#334155">'+' '.join(messages)+'</aside>'
            html=re.sub(r'(<body\b[^>]*>)',lambda match:match.group(1)+note,html,count=1)
        return transform(html) if transform is not None else html
    yield from ReportRenderer().chunks(data,report_title='codrax分析报告',transform=shell_transform,lazy_evidence=True,scratch_dir=scratch_dir)
