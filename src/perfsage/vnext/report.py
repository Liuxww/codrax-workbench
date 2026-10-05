"""Render vnext analysis through the shared report projection."""


def render(result):
    """Render vNext data with the established six-page product UI."""
    from perfsage.reporting import ReportRenderer
    from .legacy_report_adapter import adapt
    return ReportRenderer().render(adapt(result),report_title='codrax分析报告')
