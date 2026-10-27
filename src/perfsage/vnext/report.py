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
    from .operation_report import previews
    from .saved_core_evidence_report import attach_to_report
    from .report_scope_projection import prepare as prepare_scopes
    operation_page=result.get('operation_page_enabled') is not False and result.get('analysis_mode')!='single_dataset'
    if operation_page:result=prepare_scopes(result)
    else:
        data['operation_page_enabled']=False
        # Old saved results can still contain page inventories. Do not feed
        # them back into report consumers or revive the retired single page.
        result={key:value for key,value in result.items() if key not in (
            'operation_frame_inventory','operation_frame_observations',
            'operation_comparisons','operation_execution_comparisons','cross_frame_opportunities')}
        result['operation_page_enabled']=False
    frame_items=data.get('frame',{}).get('items',[])
    from .report_operation_statistics import project as project_operation_statistics,overview_distribution
    projected_statistics=project_operation_statistics(result) if operation_page else []
    statistics_known=operation_page and isinstance(result.get('operation_frame_inventory'),dict)
    if projected_statistics or statistics_known:result=dict(result,_report_operation_comparisons=projected_statistics)
    layout=dict(data.get('report_layout') or {})
    layout['pages']=[page for page in layout.get('pages',['overview','root-cause','application','operation','frame'])
                     if page!='test-case' and (operation_page or page!='operation')]
    layout.update(show_case_distribution=False,show_operation_distribution=operation_page)
    data['report_layout']=layout
    if projected_statistics or statistics_known:
        data['application_operation_comparison']=projected_statistics
        data['overview']=dict(data.get('overview') or {},
            operation_distribution=overview_distribution(result,projected_statistics))
    from .report_version_comparison import project as version_projection
    data['root_version_comparison']=version_projection(data,result)
    operation_previews=previews(result,frame_items=frame_items,work_measurements=data.get('comparison_work_measurements')) if operation_page else None
    if operation_page and operation_previews is None and isinstance(result.get('operation_frame_observations'),dict):
        # An explicit saved inventory with no target faults owns this page;
        # absence of cards must not reactivate legacy all-operation panels.
        operation_previews=dict(styles='',pages={'operation':
            '<p class="empty-state">当前没有可展示的目标丢帧操作。</p>'})
    if operation_previews:data['unified_scope_previews']=operation_previews
    if not operation_page:
        for key in ('application_operation_comparison','application_operation_distribution'):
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
    # Evidence stays in existing root/application/case/operation sections.
    # Saved fields only: no Trace read, root/difference recomputation or
    # change to overview clustering, counts or statistics.
    attach_to_report(data,result,frame_items=frame_items,
        gap_collection_status=gap_collection_status)
    from .root_cause_report import attach_to_report as attach_root_causes
    attach_root_causes(data,result,frame_items=frame_items)
    yield from ReportRenderer().chunks(data,report_title='codrax分析报告',transform=transform,lazy_evidence=True,scratch_dir=scratch_dir)
