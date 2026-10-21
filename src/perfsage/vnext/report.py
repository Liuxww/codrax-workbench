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
    if operation_previews is None and isinstance(result.get('operation_frame_observations'),dict):
        # An explicit saved inventory with no target faults owns this page;
        # absence of cards must not reactivate legacy all-operation panels.
        operation_previews=dict(styles='',pages={'operation':
            '<p class="empty-state">当前没有可展示的目标丢帧操作。</p>'})
    if operation_previews:data['unified_scope_previews']=operation_previews
    # Evidence stays in existing root/application/case/operation sections.
    # Saved fields only: no Trace read, root/difference recomputation or
    # change to overview clustering, counts or statistics.
    attach_to_report(data,result,frame_items=frame_items,
        gap_collection_status=gap_collection_status)
    from .root_cause_report import attach_to_report as attach_root_causes
    attach_root_causes(data,result,frame_items=frame_items)
    yield from ReportRenderer().chunks(data,report_title='codrax分析报告',transform=transform,lazy_evidence=True,scratch_dir=scratch_dir)
