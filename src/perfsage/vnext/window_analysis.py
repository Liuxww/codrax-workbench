"""Excel-driven, Trace-local investigation of fence gaps and startup windows.

These externally supplied windows are *not* jank frames.  They deliberately
remain separate from the frame detector's affected-frame counts and matching.
"""
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor, as_completed
from html import escape
from pathlib import Path
import json
import logging
import re

from perfsage.trace_pipeline_vnext import query_snapshot
from perfsage.sys_trace import event_time_bounds_ns
from .engine import _configuration, _parse_source
from .importer import scan
from .investigation import analyze_observation
from .legacy_report_adapter import _hypothesis_title
from .trace_converter import validate_config as validate_conversion
from .window_inputs import acquire_traces, read_windows


LOG = logging.getLogger('perfsage.vnext.windows')
# The resync diagnostic ("Choreographer#doFrame - resynced ...") is not a
# second frame. Require a numeric VSYNC immediately after the doFrame marker.
_DOFRAME = re.compile(r'^\s*(?:Choreographer[#.]doFrame|doFrame)\s+\d+\b', re.I)
_PRESENT = re.compile(r'Waiting for PresentFence', re.I)


def _overlap(left, right, start, end):
    return max(0, min(right, end) - max(left, start))


def _candidate_frames(raw, start_ns, end_ns, limit=256):
    rows = []
    for tid, spans in (raw.get('functions') or {}).items():
        name = (raw.get('thread_names') or {}).get(str(tid), '')
        if name == 'android.anim':
            continue
        for span in spans:
            if not _DOFRAME.search(span.get('name') or ''):
                continue
            left, right = int(span['start_ns']), int(span['end_ns'])
            overlap = _overlap(left, right, start_ns, end_ns)
            if overlap:
                rows.append(dict(thread_id=int(tid), thread_name=name, name=span['name'],
                                 start_ns=left, end_ns=right, overlap_ns=overlap,
                                 marker_complete=span.get('marker_complete', True)))
    rows.sort(key=lambda row: (row['start_ns'], row['thread_id']))
    return rows[:limit], len(rows) > limit


def _fence_markers(raw, start_ns, end_ns):
    markers = []
    for tid, spans in (raw.get('functions') or {}).items():
        for span in spans:
            if _PRESENT.search(span.get('name') or '') and _overlap(
                    int(span['start_ns']), int(span['end_ns']), start_ns, end_ns):
                markers.append(dict(thread_id=int(tid), name=span['name'],
                                    start_ns=int(span['start_ns']), end_ns=int(span['end_ns'])))
    return sorted(markers, key=lambda row: row['start_ns'])[:256]


def _fallback_threads(raw, start_ns, end_ns, limit=4):
    """Find observed work without claiming that display name equals a process."""
    ranked = []
    for tid, intervals in (raw.get('states') or {}).items():
        thread_name = (raw.get('thread_names') or {}).get(str(tid), '')
        if thread_name == 'android.anim':
            continue
        activity = sum(_overlap(int(row[0]), int(row[1]), start_ns, end_ns)
                       for row in intervals if row[2] in ('running', 'runnable', 'd', 'io'))
        if activity:
            ranked.append((activity, int(tid), thread_name))
    ranked.sort(key=lambda row: (-row[0], row[1]))
    return [dict(thread_id=tid, thread_name=name, start_ns=start_ns, end_ns=end_ns,
                 overlap_ns=active, name='区间内活跃线程', marker_complete=False)
            for active, tid, name in ranked[:limit]]


def _analyze_one_trace(path, rows, kind, config, backend):
    sources = scan([path], workers=1, max_bytes=int(config['budgets']['max_trace_bytes']),
                   trace_conversion=validate_conversion(config.get('trace_conversion')))
    source = sources[0].to_dict()
    if source['status'] != 'observed':
        raise ValueError('Trace is not readable: %s (%s)' % (path, source['format']))
    limits = dict(
        max_bytes=int(config['budgets']['max_trace_bytes']),
        max_events=int(config['budgets']['max_events_per_trace']),
        compact_direct_max_bytes=int(config['budgets'].get('compact_direct_max_bytes', 8388608)),
        trace_conversion=config['trace_conversion'],
        function_candidate_policy=config.get('function_candidate_policy'),
        present_fence_adapter=(config.get('present_fence') or {}).get('adapter') or {})
    cache_root = Path(config['_workspace']) / 'trace-parse-cache'
    cache_root.mkdir(parents=True, exist_ok=True)
    cache_path = cache_root / (source['sha256'] + '.sqlite')
    _, raw, parse_status = _parse_source((source, cache_path, limits))
    if raw is None:
        raise ValueError('Trace parse failed: %s' % parse_status.get('error', 'unknown error'))
    results = []
    policy = config.get('analysis_policy') or {}
    policy = dict(policy, **{key: value for key, value in (config.get('thresholds') or {}).items()
                             if value is not None})
    trace_first=raw.get('first_ns');trace_last=raw.get('last_ns')
    physical_checked=False
    for window in rows:
        start_ns, end_ns = window['start_us'] * 1000, window['end_us'] * 1000
        # The trace bound is an event timestamp, not an interval end.  A
        # window containing the final event is still inside the trace.
        outside=(trace_first is not None and trace_last is not None and
                 (end_ns <= trace_first or start_ns > trace_last))
        if outside and source['format']=='openharmony_sys' and not physical_checked:
            physical_checked=True
            physical_first,physical_last=event_time_bounds_ns(path)
            if physical_first is not None:
                trace_first=min(trace_first,physical_first)
                trace_last=max(trace_last,physical_last)
                outside=end_ns<=trace_first or start_ns>trace_last
        if outside:
            bounds_us=(trace_first//1000,trace_last//1000)
            LOG.warning('stage=interval_trace status=outside_trace row=%d '
                        'input_us=%d..%d trace_us=%d..%d format=%s',
                        window['row'],window['start_us'],window['end_us'],
                        *bounds_us,source['format'])
            results.append(dict(window=window, status='outside_trace', conclusion='时间区间不在 Trace 内',
                                trace_bounds_us=bounds_us,
                                frame_count=0, details=[], findings=[], fence_markers=[]))
            continue
        frames, truncated = _candidate_frames(raw, start_ns, end_ns)
        fence_markers = _fence_markers(raw, start_ns, end_ns)
        candidates = frames if kind == 'fence-gap' and frames else _fallback_threads(raw, start_ns, end_ns)
        queries = [dict(thread_id=frame['thread_id'],
                        start_time_us=max(frame['start_ns'], start_ns) // 1000,
                        end_time_us=max(max(frame['start_ns'], start_ns) // 1000 + 1,
                                        (min(frame['end_ns'], end_ns) + 999) // 1000),
                        analysis_depth='deep', max_wakeup_depth=8, max_wakeup_nodes=256)
                   for frame in candidates]
        facts = query_snapshot(raw, queries, backend) if queries else []
        details = []
        for frame, fact in zip(candidates, facts):
            observation = dict(thread_id=frame['thread_id'],
                               start_ns=max(frame['start_ns'], start_ns),
                               end_ns=min(frame['end_ns'], end_ns), result=fact,
                               observation_id='%s:%s:%s' % (window['row'], frame['thread_id'], frame['start_ns']))
            hypotheses, _, _ = analyze_observation(observation, fact, policy=policy)
            hypothesis = hypotheses[0] if hypotheses else {}
            title = _hypothesis_title(hypothesis) if hypothesis.get('status') == 'supported' else '原因待确认'
            impact_ns = int(hypothesis.get('candidate_impact_ns') or 0)
            if hypothesis.get('mechanism') == 'function_load':
                impact_ns = max(impact_ns, int((hypothesis.get('function_detail') or {}).get(
                    'exclusive_running_ns') or 0))
            if hypothesis.get('mechanism') == 'cpu_supply':
                impact_ns = max(impact_ns, int((hypothesis.get('supply_counterfactual') or {}).get(
                    'impact_duration_ns') or 0))
            details.append(dict(frame=frame, conclusion=title,
                                evidence_status=hypothesis.get('status', 'insufficient'),
                                mechanism=hypothesis.get('mechanism'),
                                impact_ms=round(impact_ns / 1e6, 3),
                                states_ms={key: round(value / 1e6, 3)
                                           for key, value in (fact.get('states_ns') or {}).items()},
                                function=hypothesis.get('function'),
                                reason=hypothesis.get('reason')))
        grouped = defaultdict(lambda: dict(affected_frames=0, impact_ms=0.0))
        for detail in details:
            if detail['conclusion'] == '原因待确认':
                continue
            item = grouped[detail['conclusion']]
            item['affected_frames'] += 1
            item['impact_ms'] += detail['impact_ms']
        findings = [dict(conclusion=title, affected_frames=value['affected_frames'],
                         impact_ms=round(value['impact_ms'], 3))
                    for title, value in grouped.items()]
        findings.sort(key=lambda item: (-item['affected_frames'], -item['impact_ms'], item['conclusion']))
        if kind == 'fence-gap':
            if frames and findings:
                conclusion = ('%d 个候选绘帧中，%d 个出现%s；与应用及 Fence 的关联未确认' % (
                    len(frames), findings[0]['affected_frames'], findings[0]['conclusion']))
            elif frames:
                conclusion = '已观测到绘帧，但现有证据未确认导致 Fence 间隔的原因'
            elif any(_DOFRAME.search(span.get('name') or '') for spans in raw.get('functions', {}).values()
                     for span in spans):
                conclusion = '该区间未观测到 doFrame，应用归属待确认'
            else:
                conclusion = 'Trace 未提供可用 doFrame 证据，无法判断应用是否绘制'
        else:
            conclusion = (('候选耗时来源：' + findings[0]['conclusion'] + '；应用线程归属未确认') if findings else
                          '区间内尚未确认导致启动耗时的具体线程或函数')
        results.append(dict(window=window, status='analyzed', conclusion=conclusion,
                            frame_count=len(frames), frames_truncated=truncated,
                            candidate_thread_count=len({item['thread_id'] for item in candidates}),
                            application_attribution='unverified', details=details, findings=findings,
                            fence_markers=fence_markers))
    return results


def _html(result):
    stylesheet = (Path(__file__).resolve().parents[3] / 'static' / 'report.css').read_text(encoding='utf-8')
    def h(value):
        return escape(str(value), quote=True)
    cards = []
    for row in result['windows']:
        item = row['window']
        bounds=row.get('trace_bounds_us')
        bounds_note=('<p class="window-boundary">Trace 范围：%d～%d μs</p>' % tuple(bounds)
                     if row['status']=='outside_trace' and bounds else '')
        details = ''.join('<tr><td>%s</td><td>%s</td><td>%.2f ms</td><td>%s</td><td>%s</td></tr>' % (
            h(detail['frame']['thread_name'] or detail['frame']['thread_id']),
            h(detail['frame']['name']), detail['frame']['overlap_ns'] / 1e6,
            h(detail['conclusion']),
            ('%.2f ms' % detail['impact_ms'] if detail['evidence_status'] == 'supported' else '—'))
            for detail in row['details'])
        findings = ''.join('<tr><td>%s</td><td>%d 帧</td><td>%.2f ms</td></tr>' % (
            h(finding['conclusion']), finding['affected_frames'], finding['impact_ms'])
            for finding in row['findings'])
        fence_rows = ''.join('<tr><td>%s</td><td>%.2f ms</td><td>%.2f ms</td></tr>' % (
            h(marker['name']), marker['start_ns'] / 1e6, marker['end_ns'] / 1e6)
            for marker in row['fence_markers'])
        cards.append('<section class="panel window-panel" id="window-%d"><div class="panel-header"><div>'
                     '<div class="panel-kicker">区间 #%d</div><h2>%s · %d～%d μs</h2><p>%s</p></div></div>'
                     '<p><strong>%s</strong></p><p>观测到 %d 个 doFrame、%d 个 PresentFence 等待片段。'
                     '应用线程归属：%s%s</p>%s%s%s%s</section>' % (
                         item['row'], item['row'], h(item['application_name']), item['start_us'], item['end_us'],
                         h(Path(item['local_trace']).name), h(row['conclusion']), row['frame_count'],
                         len(row['fence_markers']), '未验证',
                         '；候选帧超过 256，仅分析前 256 帧' if row.get('frames_truncated') else '',
                         bounds_note,
                         ('<div class="table-wrap"><table class="data-table"><thead><tr><th>结论</th>'
                          '<th>候选绘帧</th><th>线程内候选耗时</th></tr></thead><tbody>%s</tbody></table></div>' % findings
                          if findings else ''),
                         ('<details><summary>查看区间证据</summary><div class="table-wrap"><table class="data-table">'
                          '<thead><tr><th>线程</th><th>函数</th><th>区间重叠</th><th>分析结论</th>'
                          '<th>候选影响时长</th></tr></thead><tbody>%s</tbody></table></div></details>' % details
                          if details else ''),
                         ('<details><summary>查看 PresentFence 片段</summary><div class="table-wrap">'
                          '<table class="data-table"><thead><tr><th>打点</th><th>开始 (ms)</th>'
                          '<th>结束 (ms)</th></tr></thead><tbody>%s</tbody></table></div></details>' % fence_rows
                          if fence_rows else '')))
    analyzed=sum(row['status']=='analyzed' for row in result['windows'])
    identified=sum(bool(row.get('findings')) for row in result['windows'])
    return ('<!doctype html><html lang="zh-CN"><head><meta charset="utf-8"><meta name="viewport" '
            'content="width=device-width,initial-scale=1"><title>codrax分析报告</title><style>%s'
            '.window-layout{display:grid;grid-template-columns:220px minmax(0,1fr);gap:20px;align-items:start}'
            '.window-index{position:sticky;top:16px;max-height:calc(100vh - 32px);overflow:auto;padding:14px}'
            '.window-index summary{cursor:pointer;font-weight:600;color:var(--text-strong)}'
            '.window-index a{display:block;padding:8px 6px;color:var(--primary);text-decoration:none;'
            'border-radius:6px;font-size:13px}.window-index a:hover{background:var(--primary-soft)}'
            '.window-panel{margin-bottom:20px;scroll-margin-top:20px}.window-panel>p{line-height:1.65}'
            '.window-boundary{color:var(--text-muted);font-size:13px}.window-main{min-width:0}'
            '.window-main .metric-grid{margin-bottom:20px}.data-table{min-width:650px}details{margin-top:14px}'
            '@media(max-width:820px){.window-layout{grid-template-columns:1fr}.window-index{position:static;max-height:none}}'
            '</style></head><body><div class="app-shell"><header class="top-nav"><div class="brand">'
            '<span class="brand-mark"></span><div><div class="brand-title">codrax分析报告</div>'
            '<div class="brand-subtitle">%s</div></div></div>'
            '<nav class="tabs"><button class="tab active" type="button">区间分析</button></nav>'
            '</header><main class="page-container"><div class="window-layout">'
            '<aside class="panel window-index"><details open><summary>目录</summary>%s</details></aside>'
            '<div class="window-main"><div class="page-heading"><h1>区间分析</h1>'
            '<p>按输入区间展示可核查的 Trace 事实与结论</p></div>'
            '<section class="metric-grid"><article class="metric-card"><div class="metric-label">输入区间</div>'
            '<div class="metric-value">%d</div></article><article class="metric-card">'
            '<div class="metric-label">已分析区间</div><div class="metric-value">%d</div></article>'
            '<article class="metric-card"><div class="metric-label">有具体发现的区间</div>'
            '<div class="metric-value">%d</div></article><article class="metric-card">'
            '<div class="metric-label">Trace 数</div><div class="metric-value">%d</div></article></section>'
            '%s</div></div></main></div></body></html>') % (
                stylesheet, 'PresentFence 间隔' if result['kind'] == 'fence-gap' else '应用启动',
                ''.join('<a href="#window-%d">%s · #%d</a>' % (
                    row['window']['row'], h(row['window']['application_name']), row['window']['row'])
                    for row in result['windows']), len(result['windows']), analyzed, identified,
                result['trace_count'], ''.join(cards))


def run_window_workbook(workbook_path, workspace, *, kind, download_workers=4,
                        trace_workers=2, backend='numpy', config_path=None, app_name=None):
    if kind not in ('fence-gap', 'startup'):
        raise ValueError('kind must be fence-gap or startup')
    if not 1 <= int(trace_workers) <= 32:
        raise ValueError('Trace workers must be between 1 and 32')
    workspace = Path(workspace).resolve()
    workspace.mkdir(parents=True, exist_ok=True)
    config = _configuration(config_path)
    config['_workspace'] = str(workspace)
    conversion = validate_conversion(config.get('trace_conversion'))
    config['trace_conversion'] = conversion
    rows = acquire_traces(read_windows(workbook_path, default_application=app_name),
                          workspace / 'trace-downloads',
                          workers=download_workers,
                          max_bytes=int(config['budgets']['max_trace_bytes']))
    by_trace = defaultdict(list)
    for row in rows:
        by_trace[row['local_trace']].append(row)
    results = []
    with ThreadPoolExecutor(max_workers=min(max(1, int(trace_workers)), len(by_trace))) as pool:
        futures = {pool.submit(_analyze_one_trace, path, windows, kind, config, backend): path
                   for path, windows in by_trace.items()}
        for future in as_completed(futures):
            path = futures[future]
            try:
                batch = future.result()
            except Exception:
                LOG.exception('stage=interval_trace status=failed trace=%s', Path(path).name)
                raise
            results.extend(batch)
            LOG.warning('stage=interval_trace status=completed trace=%s windows=%d',
                        Path(path).name, len(batch))
    results.sort(key=lambda row: row['window']['row'])
    report = dict(kind=kind, trace_count=len(by_trace), windows=results)
    (workspace / 'result.json').write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding='utf-8')
    (workspace / 'report.html').write_text(_html(report), encoding='utf-8')
    return workspace / 'report.html'
