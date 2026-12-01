"""Render vnext analysis through the shared report projection."""


def render_saved_chunks(path,transform=None,projection=None,*,frame_rows=None,gap_collection_status=None,
                        verified_source_sha256=None):
    from pathlib import Path
    from .result_store import ResultReader
    from .frame_card_records import SCHEMA
    if ResultReader(path).read(('frame_card_schema',)).get('frame_card_schema')==SCHEMA:
        from .frame_card_report import render_chunks
        yield from render_chunks(path,transform,projection,gap_collection_status=gap_collection_status)
        return
    from .external_report import project_report
    with project_report(path,frame_rows=frame_rows,
                        verified_source_sha256=verified_source_sha256) as (data,result):
        if projection is None:
            yield from _render_projected(data,result,transform,scratch_dir=Path(path).parent,gap_collection_status=gap_collection_status)
        else:
            from .external_rows import JsonRows
            with JsonRows(directory=Path(path).parent) as frames:
                for row in data.get('frame',{}).get('items') or []:frames.append_row(projection(row))
                shell=dict(data,frame=dict(data['frame'],items=[]))
                clean=projection(shell);clean['frame']['items']=frames
                yield from _render_projected(clean,projection(result),transform,scratch_dir=Path(path).parent,gap_collection_status=gap_collection_status)


def _render_projected(data,result,transform,scratch_dir=None,gap_collection_status=None,platform_view=None):
    from perfsage.reporting import ReportRenderer
    from .summary_frame_review import project_reviewed_frames
    data=project_reviewed_frames(data)
    layout=dict(data.get('report_layout') or {})
    layout['pages']=[page for page in layout.get('pages',['overview','frame'])
                     if page in ('overview','frame')]
    data['report_layout']=layout
    # Historical results can carry old page products; they are never consumed
    # or re-published. Current native units do not produce these fields.
    for key in ('operation_page_enabled','application_operation_comparison','application_operation_distribution',
                'root_cause_evidence','root_version_comparison','saved_core_evidence','unified_scope_previews',
                'progressive_diagnosis','cross_scope_mining','solutions','application_resource_previews',
                'application_function_running','application_special_jank','comparison_work_measurements'):
        data.pop(key,None)
    data['overview']=dict(data.get('overview') or {})
    data['overview'].pop('operation_distribution',None)
    overview=data['overview']
    summary=overview.get('agent_version_summary') or {}
    if (layout.get('has_baseline') and summary.get('generation_mode')=='deterministic_saved_operations'
            and '<!-- codrax-investigation-summary -->' in summary.get('html','')):
        from .version_summary import published_operation_findings_html
        rows=(overview.get('operation_comparison') or {}).get('rows') or ()
        html=published_operation_findings_html(rows,overview.get('version_comparison') or {})
        if html:
            summary=dict(summary,html=html,generation_mode='deterministic_published_operation_findings')
            summary.pop('investigation_editor_receipt',None)
            overview['agent_version_summary']=summary
    yield from ReportRenderer().chunks(data,report_title='codrax分析报告',transform=transform,lazy_evidence=True,scratch_dir=scratch_dir,platform_view=platform_view)
