"""Render vnext analysis through the shared report projection."""


def render(result):
    """Render vNext data with the established six-page product UI."""
    from perfsage.reporting import ReportRenderer
    from .legacy_report_adapter import adapt
    from .operation_report import previews
    data=adapt(result)
    operation_previews=previews(result,frame_items=data.get('frame',{}).get('items',[]))
    if operation_previews:data['unified_scope_previews']=operation_previews
    return ReportRenderer().render(data,report_title='codrax分析报告')
