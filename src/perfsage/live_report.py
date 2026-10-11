"""Publish the production provider run with the existing six-page renderer."""
import json
from pathlib import Path

from .report_recovery import atomic_text
from .report_service import build_report_data
from .reporting import ReportRenderer
from .scoped_preview import generate_scope_previews
from .stage_frame_report import stage_frame_rows


def save_report_inputs(directory, loaded, batch):
    """Spool validated inputs before the case session is released; never refetch."""
    directory = Path(directory)
    # Opaque conversion payloads belong to the live provider session, not HTML
    # or JSON. Resource evidence has already been materialized in the analysis.
    fields = set(('trace_id frame_id analysis_frame_id frame_identity_requires_locator full_frame_association function_name application_name test_case_name test_case_execution_id '
        'operation_id operation_name operation_index operation_type operation_start_time_us operation_end_time_us operation_duration_s '
        'process_name thread_id thread_name frame_start_time_us frame_duration_ms trace_url is_display '
        'event_type event_start_time_us event_end_time_us running_time_ms runnable_time_ms '
        'sleep_time_ms uninterruptible_sleep_time_ms io_wait_time_ms mean_cpu_supply oss_cause').split())
    raw = {side: {('jank' if name == 'jank_frames' else name):
                  [{key: value for key, value in row.items() if key in fields} for row in rows]
                  for name, rows in tables.items()}
           for side, tables in loaded.items()}
    analyses = []
    for case in batch.get('cases', []):
        stages = case.get('stages', {})
        path = stages.get('feedback') or stages.get('analysis')
        if not path:
            continue
        document = json.loads(Path(path).read_text(encoding='utf-8'))
        frames = stages.get('frames')
        if frames:
            details = json.loads(Path(frames).read_text(encoding='utf-8'))
            document['frame_results'] = details['frames']
            document['coverage'] = details['coverage']
        analyses.append(document)
    path = directory / 'report_inputs.json'
    atomic_text(path, json.dumps({'raw': raw, 'analyses': analyses}, ensure_ascii=False))
    return str(path)


def publish_six_page_report(output, input_paths):
    """Same scope and frame views as the demo, with actual provider measurements."""
    output = Path(output)
    raw = {'target': {'operations': [], 'frames': [], 'jank': [], 'events': []}}
    analyses = []
    for path in input_paths:
        saved = json.loads(Path(path).read_text(encoding='utf-8'))
        analyses.extend(saved['analyses'])
        for side, tables in saved['raw'].items():
            merged = raw.setdefault(side, {key: [] for key in raw['target']})
            for key in merged:
                merged[key].extend(tables.get(key, []))
    generate_scope_previews(output, raw_tables=raw, analysis_results=analyses)
    fragments = json.loads((output / 'scope_fragments.json').read_text(encoding='utf-8'))
    data = build_report_data(stage_frame_rows(raw, analyses),
        portfolio={'status': 'READY_FOR_REVIEW', 'summary': '', 'solutions': []},
        unified_case_analyses=analyses, unified_scope_previews=fragments)
    destination = output / 'report.html'
    from .output_branding import write_report
    destination=write_report(destination, ReportRenderer().render(data, report_title='Codrax 分析报告'),atomic_text)
    return str(destination)
