"""Bridge externally supplied startup intervals to the established startup analysis.

An interval locates a launch; it does not supply the response or first-frame
milestones.  Only a Trace-observed launch with both milestones may enter the
startup comparison.  In particular, drawing frames are not a substitute for
the first submitted application buffer.
"""
from collections import defaultdict
from pathlib import Path
import json

from perfsage.startup_auto import scan_startups
from perfsage.startup_pipeline import run_startup_analysis

from .window_inputs import acquire_traces, read_windows


class _WindowStartupProvider:
    def __init__(self, records):
        self.records = records

    def scan_startups(self):
        return self.records


def _match_launch(window, launches):
    """Select by input time, never by a coincidentally similar frame cost."""
    start = window['start_ms'] * 1000
    end = window['end_ms'] * 1000
    eligible = [row for row in launches
                if start <= row['start_us'] < end and
                start < row['response_us'] < row['first_frame_us'] <= end]
    return min(eligible, key=lambda row: abs(row['start_us'] - start)) if eligible else None


def run_startup_workbook(workbook_path, workspace, *, download_workers=4,
                         trace_workers=2, config_path=None, app_name=None):
    """Run the existing startup analyzer on Trace-confirmed Excel launches."""
    workspace = Path(workspace).resolve()
    workspace.mkdir(parents=True, exist_ok=True)
    from .engine import _configuration
    config = _configuration(config_path)
    windows = acquire_traces(read_windows(workbook_path, default_application=app_name),
                             workspace / 'trace-downloads', workers=download_workers,
                             max_bytes=int(config['budgets']['max_trace_bytes']))
    by_trace = defaultdict(list)
    for window in windows:
        by_trace[window['local_trace']].append(window)
    records, errors = [], []
    window_results = {}
    for path, trace_windows in by_trace.items():
        # The lightweight scanner only recognizes explicit Android launcher,
        # Activity, and application-buffer markers in text ftrace/systrace.
        # Unknown/binary formats stay unverified rather than becoming frame
        # analysis or guessed milestone timestamps.
        if Path(path).suffix.lower() not in ('.ftrace', '.systrace', '.trace'):
            errors.extend(dict(startup_id='Excel row %d' % item['row'],
                               error='STARTUP_MILESTONES_UNAVAILABLE: this Trace format has no validated startup milestone scanner')
                          for item in trace_windows)
            window_results.update((item['row'], dict(window=item, status='milestones_unavailable'))
                                  for item in trace_windows)
            continue
        try:
            launches = scan_startups(path)
        except (OSError, ValueError) as exc:
            errors.extend(dict(startup_id='Excel row %d' % item['row'],
                               error='STARTUP_SCAN_FAILED: %s' % exc) for item in trace_windows)
            window_results.update((item['row'], dict(window=item, status='scan_failed'))
                                  for item in trace_windows)
            continue
        for item in trace_windows:
            found = _match_launch(item, launches)
            if found is None:
                errors.append(dict(startup_id='Excel row %d' % item['row'],
                                   error='STARTUP_MILESTONES_UNAVAILABLE: no launcher input, response and application first-buffer chain within the supplied interval'))
                window_results[item['row']] = dict(window=item, status='milestones_unavailable')
                continue
            record = dict(found, startup_id='Excel row %d' % item['row'],
                          start_us=item['start_ms'] * 1000,
                          complete_us=item['end_ms'] * 1000,
                          application_name=item['application_name'],
                          test_case_name=item.get('test_case_name', ''),
                          operation_name=item.get('operation_name', ''),
                          trace_url=item.get('trace_url', ''),
                          milestone_evidence=dict(found['milestone_evidence'],
                              start='external_Excel_interval_start',
                              complete='external_Excel_interval_end'))
            records.append(record)
            window_results[item['row']] = dict(window=item, status='matched',
                                               startup_id=record['startup_id'])
    outcome = run_startup_analysis(_WindowStartupProvider(records), workspace,
                                   workers=trace_workers)
    analysis_path = workspace / 'analysis.json'
    result = json.loads(analysis_path.read_text(encoding='utf-8'))
    result['windows'] = [window_results[item['row']] for item in windows]
    if errors:
        result['errors'].extend(errors)
        result['status'] = 'PARTIAL' if records else 'FAIL'
        analysis_path.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding='utf-8')
        from perfsage.startup_report import render_startup_report
        (workspace / 'report.html').write_text(render_startup_report(result), encoding='utf-8')
    (workspace / 'result.json').write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding='utf-8')
    return workspace / 'report.html'
