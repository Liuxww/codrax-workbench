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
                from .report_scope_projection import private_object_identities
                yield from _render_projected(clean,projection(private_object_identities(result)),transform,scratch_dir=Path(path).parent,gap_collection_status=gap_collection_status)


def _render_projected(data,result,transform,scratch_dir=None,gap_collection_status=None):
    from perfsage.reporting import ReportRenderer
    from .saved_core_evidence_report import attach_to_report
    frame_items=data.get('frame',{}).get('items',[])
    layout=dict(data.get('report_layout') or {})
    layout['pages']=[page for page in layout.get('pages',['overview','root-cause','application','frame'])
                     if page not in ('test-case','operation')]
    data['report_layout']=layout
    # Historical results can carry old page products; they are never consumed
    # or re-published. Current native units do not produce these fields.
    for key in ('operation_page_enabled','application_operation_comparison','application_operation_distribution'):
        data.pop(key,None)
    data['overview']=dict(data.get('overview') or {})
    data['overview'].pop('operation_distribution',None)
    for key in ('unified_scope_previews','progressive_diagnosis','solutions'):
        if not isinstance(data.get(key),dict):continue
        block=dict(data[key])
        for nested in ('pages','scope_views'):
            if isinstance(block.get(nested),dict):
                block[nested]=dict(block[nested]);block[nested].pop('operation',None)
        block.pop('operation',None);data[key]=block
    from .report_version_comparison import project as version_projection
    data['root_version_comparison']=version_projection(data,result)
    attach_to_report(data,result,frame_items=frame_items,
        gap_collection_status=gap_collection_status)
    from .root_cause_report import attach_to_report as attach_root_causes
    attach_root_causes(data,result,frame_items=frame_items)
    yield from ReportRenderer().chunks(data,report_title='codrax分析报告',transform=transform,lazy_evidence=True,scratch_dir=scratch_dir)
