"""Render only saved native conclusions; no execution, Catalog or task transitions."""


def report_file_identity(path):
    try:
        stat=path.stat()
    except FileNotFoundError:
        return None
    return path,stat.st_dev,stat.st_ino,stat.st_size,stat.st_mtime_ns,stat.st_ctime_ns


def frame_render_identity(result):
    """Non-frame HTML inputs within one immutable sequence of published cards."""
    from hashlib import sha256
    from perfsage.json_stream import utf8_chunks
    from perfsage.output_branding import WATERMARK_ASSETS
    from perfsage.reporting import ReportRenderer
    from .frame_card_report import REPORT_FIELDS
    from .result_store import ENCODER
    digest=sha256()
    # Keep mapping order: the order of links, evidence and groups is significant.
    for chunk in utf8_chunks({k:result[k] for k in REPORT_FIELDS if k in result},ENCODER):
        digest.update(chunk)
    return (digest.digest(),result.get('coverage',{}).get('invalid_traces',0),
            tuple(report_file_identity(p) for p in (*ReportRenderer().asset_paths(),*WATERMARK_ASSETS)))

def render_trace_report(run, result, *, output=None,analysis_path=None,frame_scan=None):
    output=run if output is None else output
    analysis_path=output/'analysis.json' if analysis_path is None else analysis_path
    from .result_store import ResultReader
    from .frame_card_records import SCHEMA
    reader=ResultReader(analysis_path)
    if reader.read(('frame_card_schema',)).get('frame_card_schema')==SCHEMA:
        from .frame_card_report import render_chunks
        from ..output_branding import write_report
        from .artifact_io import write_text_chunks
        from ..trace_validity import annotate_report,save_notice
        invalid=result.get('coverage',{}).get('invalid_traces',0)
        save_notice(output,invalid)
        return write_report(output/'report.html',lambda:(annotate_report(chunk,invalid)
            for chunk in render_chunks(reader,frame_scan=frame_scan,run_dir=run)),write_text_chunks)
    del reader
    from .frame_explanation_assets import prepare
    from ..output_branding import write_report
    from ..trace_validity import annotate_report,save_notice
    invalid=result.get('coverage',{}).get('invalid_traces',0)
    save_notice(output,invalid)
    from .artifact_io import write_text_chunks
    from .report import render_saved_chunks
    from .prepared_report_frames import PreparedReportFrames
    with PreparedReportFrames(run) as frame_rows:
        prepare(analysis_path,frame_rows=frame_rows)
        path=write_report(output/'report.html',lambda:render_saved_chunks(analysis_path,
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
