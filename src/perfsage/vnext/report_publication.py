"""Render only saved native conclusions; no execution, Catalog or task transitions."""

def render_trace_report(run, result):
    from .result_store import ResultReader
    from .frame_card_records import SCHEMA
    if ResultReader(run/'analysis.json').read(('frame_card_schema',)).get('frame_card_schema')==SCHEMA:
        from .frame_card_report import render_chunks
        from ..output_branding import write_report
        from .artifact_io import write_text_chunks
        from ..trace_validity import annotate_report,save_notice
        invalid=result.get('coverage',{}).get('invalid_traces',0)
        save_notice(run,invalid)
        return write_report(run/'report.html',lambda:(annotate_report(chunk,invalid) for chunk in render_chunks(run/'analysis.json')),write_text_chunks)
    from .frame_explanation_assets import prepare
    from ..output_branding import write_report
    from ..trace_validity import annotate_report,save_notice
    invalid=result.get('coverage',{}).get('invalid_traces',0)
    save_notice(run,invalid)
    from .artifact_io import write_text_chunks
    from .report import render_saved_chunks
    from .prepared_report_frames import PreparedReportFrames
    with PreparedReportFrames(run) as frame_rows:
        prepare(run/'analysis.json',frame_rows=frame_rows)
        path=write_report(run/'report.html',lambda:render_saved_chunks(run/'analysis.json',
            transform=lambda html:annotate_report(html,invalid),frame_rows=frame_rows),write_text_chunks)
    return path


def render_mode_report(run, result, kind):
    from perfsage.output_branding import write_report
    from perfsage.report_recovery import atomic_text
    from perfsage.trace_validity import annotate_report, save_notice
    if kind=='startup':
        if result.get('schema_version')=='startup-agent-report/1':
            from .startup_agent import render
            html=render(result)
        else:
            from perfsage.startup_report import render_startup_report
            html=render_startup_report(result)
    else:
        from .window_report import render_fence_window_report
        html=render_fence_window_report(result)
    invalid=result.get('invalid_traces', 0); save_notice(run, invalid)
    return write_report(run/'report.html', annotate_report(html, invalid), atomic_text)
