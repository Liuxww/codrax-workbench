"""Bounded overview and event-aligned detail views from existing frame facts."""
from bisect import bisect_left, bisect_right
from collections import Counter, defaultdict
from heapq import nlargest
from html import escape
from urllib.parse import urlsplit

from .timeline_windows import select_timeline_windows
from .timeline_axis import TimeAxis


COLORS = dict(click='#7c3aed', swipe='#0f9d8a', gesture='#0f9d8a', bind='#0891b2', start='#16a34a', resume='#22c55e',
              pause='#f59e0b', stop='#64748b',navigation='#db2777',window_focus='#2563eb')
LABELS = dict(click='点击', swipe='滑动', gesture='手势', bind='应用绑定', start='生命周期 Start', resume='生命周期 Resume',
              pause='生命周期 Pause', stop='生命周期 Stop',navigation='页面导航',window_focus='窗口焦点切换')
LEFT, WIDTH, BINS = 105, 820, 80
STYLE = """
.frame-timeline .timeline-trial{border:1px solid #dbe3ec;border-radius:8px;padding:12px;margin:14px 0;background:#fff}
.frame-timeline .timeline-heading{display:flex;flex-wrap:wrap;gap:10px 20px;align-items:center;font-size:13px}
.frame-timeline .timeline-heading strong{font-size:13px}.frame-timeline .timeline-heading .regression{color:#c62828;font-weight:700}
.frame-timeline .timeline-legend{display:flex;flex-wrap:wrap;gap:8px 16px;font-size:12px;margin:8px 0}.frame-timeline .timeline-legend span{display:inline-flex;gap:5px;align-items:center}.frame-timeline .timeline-swatch{display:inline-block;width:9px;height:9px;border-radius:50%;background:var(--legend-color,#64748b)}
.frame-timeline .timeline-traces{margin-left:auto;position:relative;font-size:12px}
.frame-timeline .timeline-traces summary{cursor:pointer;color:#2456a6;padding:6px}
.frame-timeline .timeline-traces ul{position:absolute;right:0;top:100%;z-index:2;min-width:240px;max-width:420px;max-height:260px;overflow:auto;list-style:none;margin:0;padding:10px;background:white;border:1px solid #dbe3ec;border-radius:6px;box-shadow:0 4px 14px #0002}
.frame-timeline .timeline-traces li{padding:6px;overflow-wrap:anywhere}.frame-timeline .timeline-traces a{color:#2456a6}
.frame-timeline .timeline-plot{overflow-x:auto}.frame-timeline svg{display:block;width:100%;min-width:620px;max-height:none;height:auto}
.frame-timeline .timeline-controls{display:flex;flex-wrap:wrap;align-items:center;gap:8px;margin:10px 0;font-size:12px}
.frame-timeline select{font:inherit;max-width:100%;padding:5px;border:1px solid #cbd5e1;border-radius:4px}
.frame-timeline .timeline-detail{padding:10px 0 0;border-top:1px solid #e2e8f0;font-size:12px}
.frame-timeline .timeline-fold-note{font-size:11px;color:#64748b;line-height:1.7;margin:4px 0 10px;overflow-wrap:anywhere}
.frame-timeline .timeline-alignment{color:#475569;margin:0 0 6px;line-height:1.6}
.frame-timeline .timeline-window{cursor:pointer;outline:none}
.frame-timeline .timeline-window[aria-pressed="true"] rect{fill-opacity:.32}
.frame-timeline .timeline-window:focus-visible rect{fill-opacity:.44}
.frame-timeline [hidden]{display:none!important}.frame-timeline .timeline-empty{font-size:12px;color:#64748b;margin:8px 0}
"""


def text(value):
    return escape(str(value), quote=True)


def _prepare(rows, events):
    if not rows:
        return dict(rows=[], events=[], end=0)
    origin = min(row['_operation_start'] for row in rows)
    frames = [dict(row, _t=(row['frame_start_time_us']-origin)/1000,
                   _d=float(row['frame_duration_ms'])) for row in rows]
    frames.sort(key=lambda row: row['_t'])
    normalized = [dict(event, _t=(event['event_start_time_us']-origin)/1000,
                       _kind=str(event.get('event_type', '')).lower(),
                       _owner=str(event.get('thread_name') or '')) for event in events]
    normalized.sort(key=lambda event: event['_t'])
    end = max([row['_t']+row['_d'] for row in frames] + [0])
    ends = [(row['_operation_end']-origin)/1000 for row in rows if row.get('_operation_end') is not None]
    ends += [(event.get('event_end_time_us') or event['event_start_time_us'])/1000-origin/1000 for event in events]
    return dict(rows=frames, events=normalized, end=max([end]+ends), origin=origin)


def _family(kind):
    return 'input' if kind in ('click', 'swipe') else 'lifecycle' if kind in ('start', 'resume', 'pause', 'stop') else None


def _stream(lane, owner, family):
    return [event for event in lane['events'] if event['_owner']==owner and _family(event['_kind'])==family]


def _contexts(events):
    counts = Counter()
    states = []
    for event in events:
        counts[event['_kind']] += 1
        states.append((event['_kind'], counts[event['_kind']]))
    return [event['_t'] for event in events], states


def _context(index, stamp):
    times, states = index
    position = bisect_right(times, stamp)-1
    return states[position] if position>=0 else None


def _segments(target, baseline):
    """Partition by target events; align only a unique owner and matching sequence.

    A missing/extra event makes precise correspondence ambiguous. Keep target
    phases and use explicitly labelled population references, never time-warp.
    """
    owners = {event['_owner'] for event in target['events'] if _family(event['_kind'])}
    processes = {str(row.get('process_name')) for row in target['rows'] if row.get('process_name')}
    eligible = owners & processes if processes else owners
    owner = next(iter(eligible)) if len(eligible)==1 else None
    # Unknown ownership must never silently turn into operation-start pairing.
    no_events = not target['events'] and not baseline['events']
    segments = [dict(start=0, end=target['end'], baseline_start=0 if no_events and baseline['rows'] else None,
                     baseline_end=baseline['end'], label='操作开始', aligned=no_events and bool(baseline['rows']))]
    if owner is None:
        return _fallback_segments(segments,baseline)
    streams = {side:{family:_stream(lane, owner, family) for family in ('input', 'lifecycle')}
               for side, lane in (('target', target), ('baseline', baseline))}
    matched, contexts = {}, {}
    for family in ('input', 'lifecycle'):
        te, be = streams['target'][family], streams['baseline'][family]
        matched[family] = ([event['_kind'] for event in te]==[event['_kind'] for event in be]
                          and len({event['_t'] for event in te})==len(te)
                          and len({event['_t'] for event in be})==len(be))
        contexts[family] = (_contexts(te), _contexts(be))
    te = sorted(streams['target']['input']+streams['target']['lifecycle'], key=lambda event:event['_t'])
    be = sorted(streams['baseline']['input']+streams['baseline']['lifecycle'], key=lambda event:event['_t'])
    target_times = Counter(event['_t'] for event in te)
    baseline_times = Counter(event['_t'] for event in be)
    baseline_stamps = [event['_t'] for event in be]
    baseline_by_identity = {}
    counts = Counter()
    for event in be:
        counts[event['_kind']] += 1
        baseline_by_identity[(event['_kind'], counts[event['_kind']])] = event
    counts = Counter()
    for event in te:
        counts[event['_kind']] += 1
        if event['_t'] < 0 or event['_t'] > target['end']:
            continue
        family = _family(event['_kind'])
        other = 'lifecycle' if family=='input' else 'input'
        counterpart = baseline_by_identity.get((event['_kind'], counts[event['_kind']]))
        aligned = matched[family] and counterpart is not None and target_times[event['_t']]==1
        if aligned:
            aligned = baseline_times[counterpart['_t']]==1 and matched[other]
            ti, bi = contexts[other]
            aligned = aligned and _context(ti, event['_t'])==_context(bi, counterpart['_t'])
        next_base = bisect_right(baseline_stamps, counterpart['_t']) if aligned else len(be)
        segments[-1]['end'] = event['_t']
        segments.append(dict(start=event['_t'], end=target['end'],
            baseline_start=counterpart['_t'] if aligned else None,
            baseline_end=be[next_base]['_t'] if next_base<len(be) else baseline['end'],
            label='第%d次%s' % (counts[event['_kind']], LABELS[event['_kind']]), aligned=aligned))
    return _fallback_segments(segments,baseline)


def _fallback_segments(segments, baseline):
    """Retain same-operation populations without claiming precise event alignment."""
    stamps=[r['_t'] for r in baseline['rows']]
    for segment in segments:
        if segment['aligned'] or not stamps:
            continue
        lo,hi=bisect_left(stamps,segment['start']),bisect_left(stamps,segment['end'])
        if hi>lo:
            segment.update(baseline_start=segment['start'],baseline_end=min(segment['end'],baseline['end']),
                           comparison_basis='operation_relative_interval')
        else:
            segment.update(baseline_start=0,baseline_end=baseline['end'],comparison_basis='whole_operation')
    return segments


def _buckets(rows, start, span, count=BINS):
    buckets = defaultdict(list)
    for row in rows:
        bucket = max(0, min(count-1, int((row['_t']-start)*count/max(span, .001))))
        buckets[bucket].append(row)
    return buckets


def build_trial(target_rows, baseline_rows, target_events=(), baseline_events=()):
    target, baseline = _prepare(target_rows, target_events), _prepare(baseline_rows, baseline_events)
    segments = _segments(target, baseline)
    starts = [segment['start'] for segment in segments]
    assigned = defaultdict(list)
    for row in target['rows']:
        assigned[max(0, bisect_right(starts, row['_t'])-1)].append(row)
    baseline_times = [row['_t'] for row in baseline['rows']]
    candidates = []
    for index, segment in enumerate(segments):
        tr = assigned[index]
        if not tr:
            continue
        br = []
        if segment['baseline_start'] is not None:
            # Half-open event phases; boundary frames belong to the new phase.
            lo = bisect_left(baseline_times, segment['baseline_start'])
            hi = bisect_left(baseline_times, segment['baseline_end'])
            br = baseline['rows'][lo:hi]
        span = max(.001, segment['end']-segment['start'],
                   segment['baseline_end']-segment['baseline_start'] if segment['baseline_start'] is not None else 0)
        # Spatial resolution must not collapse widely separated sparse janks
        # merely because there are few frames. A 50 ms minimum locator bucket
        # also avoids splitting a short repeated change into empty micro-bins.
        count = min(BINS, max(1, int(span/50)))
        tb = _buckets(tr, segment['start'], span, count)
        # A whole-operation reference is not a comparable local phase for
        # discovering normal-frame regression windows.
        bb = _buckets(br, segment['baseline_start'], span, count) if br and segment.get('comparison_basis')!='whole_operation' else {}
        for window in select_timeline_windows(tb, bb):
            hit_rows = [row for bucket in range(window['first'], window['last']+1) for row in tb.get(bucket, [])]
            start = min(row['_t']-segment['start'] for row in hit_rows)
            end = max(row['_t']+row['_d']-segment['start'] for row in hit_rows)
            pad = min(250, max(20, (end-start)*.15))
            candidates.append(dict(window, segment=segment, target_rows=tr, baseline_rows=br,
                                   start=start, end=end, view_start=max(0, start-pad), view_end=min(span, end+pad)))
    candidates.sort(key=lambda window: (window['kind']=='target_jank', window['target_janks'],
        window['p90_delta'] or 0), reverse=True)
    selected = []
    for window in candidates:
        if window['kind']=='strong_non_jank' and any(w['kind']=='strong_non_jank' for w in selected):
            continue
        selected.append(window)
        if len(selected)==3:
            break
    return dict(target=target, baseline=baseline, windows=selected,
                span=max(.001, target['end'], baseline['end']))


def _hint(rows):
    names = list(dict.fromkeys(str(row.get('function_name') or '帧 '+str(row['frame_id']))
                              for row in nlargest(3, rows, key=lambda row: row['_d'])))
    return ('包含 %d 帧｜其中丢帧 %d 帧｜最大耗时 %.2f ms · %s' %
            (len(rows), sum(bool(row['_jank']) for row in rows), max(row['_d'] for row in rows), '、'.join(names)))


def _axis(start, end, y, axis=None):
    if axis is not None:
        return axis.ticks(y)
    return ''.join('<text x="%.2f" y="%d" fill="#64748b" font-size="12" text-anchor="%s">%.2f ms</text>' %
                   (LEFT+WIDTH*i/4, y, 'end' if i==4 else 'start', start+(end-start)*i/4) for i in range(5))


def _event_marks(events, origin, start, end, y, axis=None):
    groups = defaultdict(list)
    for event in events:
        stamp = event['_t']-origin
        if start <= stamp <= end:
            position=(axis.x(stamp)-LEFT)/WIDTH if axis else (stamp-start)/max(.001,end-start)
            groups[(int(position*BINS), event['_kind'])].append(event)
    html = ''
    for (_, kind), members in sorted(groups.items()):
        stamp = members[0]['_t']-origin
        x = axis.x(stamp) if axis else LEFT+WIDTH*(stamp-start)/max(.001, end-start)
        hint = '%s · %.2f ms' % (LABELS.get(kind, kind), stamp)
        meanings=list(dict.fromkeys(str(event.get('semantic_identity')) for event in members if event.get('semantic_identity')))
        if meanings:hint+=' · '+'、'.join(meanings)
        if len(members)>1:
            hint += '～%.2f ms · %d 个事件' % (members[-1]['_t']-origin, len(members))
        color=COLORS.get(kind,'#334155')
        html+='<g class="timeline-event" data-event-kind="%s" role="img" aria-label="%s"><title>%s</title><line x1="%.2f" x2="%.2f" y1="%d" y2="%d" stroke="%s" stroke-dasharray="2 2"/>'%(text(kind),text(hint),text(hint),x,x,y-24,y-4,color)
        html+='<circle cx="%.2f" cy="%d" r="4" fill="%s"/></g>'%(x,y,color)
    return html


def event_legend(model):
    kinds=dict.fromkeys(event['_kind'] for side in ('target','baseline') for event in model[side]['events'])
    if not kinds:return ''
    return '<div class="timeline-legend" aria-label="事件标记图例">'+''.join(
        '<span><i class="timeline-swatch" style="--legend-color:%s"></i>%s</span>'%(COLORS.get(kind,'#334155'),text(LABELS.get(kind,kind)))
        for kind in kinds)+'</div><p class="timeline-fold-note">圆点与虚线表示已记录事件的位置；悬停查看类型、操作内时间与组件。密集同类标记按显示位置合并，不表示逐帧对应。</p>'


def _overview(model, trial):
    span = model['span']
    intervals=[(r['_t'],r['_t']+r['_d']) for side in ('target','baseline') for r in model[side]['rows']]
    intervals += [(e['_t'],e['_t']) for side in ('target','baseline') for e in model[side]['events']]
    axis=TimeAxis(0,span,intervals,LEFT,WIDTH)
    buckets = {side:axis.buckets(model[side]['rows']) for side in ('target','baseline')}
    html = '<div class="timeline-plot"><svg class="timeline-overview" viewBox="0 0 950 155" role="img" aria-label="真实时间下的丢帧分布">'
    html += _axis(0, span, 18, axis)
    for side, y, label in (('target', 60, '目标'), ('baseline', 120, '基线')):
        lane = model[side]
        html += '<text class="lane-label" data-trial="%s" x="10" y="%d" font-size="13">%s</text>' % (text(trial), y, label)
        if not lane['rows']:
            html += '<text x="105" y="%d" fill="#64748b" font-size="12">无帧数据</text>' % y
            continue
        html += '<rect class="timeline-extent" x="105" y="%d" width="%.2f" height="5" fill="#e2e8f0"><title>操作时长 %.2f ms</title></rect>' % (y, axis.x(lane['end'])-LEFT, lane['end'])
        for bucket, rows in sorted(buckets[side].items()):
            start=min(row['_t'] for row in rows)
            end=max(row['_t']+row['_d'] for row in rows)
            x = axis.x(start)
            count = sum(bool(row['_jank']) for row in rows)
            unknown=any(row.get('_jank') is None for row in rows)
            color='#c65d51' if count else '#d6a545' if unknown else '#477ac0' if side=='target' else '#a4b1c2'
            html += '<rect class="timeline-frame" x="%.2f" y="%d" width="%.2f" height="16" rx="2" fill="%s"><title>%s</title></rect>' % (x,y,max(1,axis.x(end)-axis.x(start)),color,text(_hint(rows)))
    for index, window in enumerate(model['windows']):
        for side, top in (('target', 29), ('baseline', 89)):
            segment = window['segment']
            origin = segment['start'] if side=='target' else segment['baseline_start']
            if origin is None or not model[side]['rows']:
                continue
            # Each side keeps its real position. Never draw one shared rectangle
            # over two different event positions on the overview.
            phase_end = segment['end'] if side=='target' else segment['baseline_end']
            start, end = origin+window['start'], min(phase_end, origin+window['end'])
            if side=='baseline' and segment.get('comparison_basis')=='whole_operation':
                start,end=0,segment['baseline_end']
            if end <= start:
                continue
            x, width = axis.x(start), max(3, axis.x(end)-axis.x(start))
            html += '<g class="timeline-window" role="button" tabindex="0" data-timeline-select="%d" aria-label="查看区间 %d"><rect class="difference-window" data-kind="%s" data-trial="%s" x="%.2f" y="%d" width="%.2f" height="51" fill="#f6c86d" fill-opacity=".20" stroke="none"/><title>区间 %d · %s</title></g>' % (index, index+1, window['kind'], text(trial), x, top, width, index+1, text(segment['label']))
    for side,y in (('target',83),('baseline',143)):
        html+=_event_marks(model[side]['events'],0,0,span,y,axis)
    return html+axis.marks(28,145)+'</svg></div>'+axis.note()


def _detail(window, index):
    segment = window['segment']
    start, end = window['view_start'], max(window['view_start']+.001, window['view_end'])
    alignment = '按%s对齐' % segment['label'] if segment['aligned'] else '%s后 · 无可靠基线对齐' % segment['label']
    if segment.get('comparison_basis'):
        alignment='操作内相对时间对照' if segment['comparison_basis']=='operation_relative_interval' else '基线整操作参照（非事件对齐）'
    if segment['aligned']:
        alignment += '｜事件位置：目标 %.2f ms / 基线 %.2f ms' % (segment['start'], segment['baseline_start'])
    html = '<section class="timeline-detail" data-timeline-panel="%d"%s><p class="timeline-alignment">%s</p>' % (index, ' hidden' if index else '', text(alignment))
    html += '<div class="timeline-legend" role="list" aria-label="放大图图例"><span role="listitem"><i class="timeline-swatch" style="--legend-color:#aab8c8"></i>正常帧</span><span role="listitem"><i class="timeline-swatch" style="--legend-color:#c65d51"></i>丢帧</span></div>'
    html += '<div class="timeline-plot"><svg class="timeline-zoom" viewBox="0 0 950 195" role="img" aria-label="异常区间的帧耗时对比">'
    visible = {}
    views={side:(start,end) for side in ('target','baseline')}
    if segment.get('comparison_basis')=='whole_operation':
        views['baseline']=(0,max(.001,segment['baseline_end']))
    for side in ('target', 'baseline'):
        origin = segment['start'] if side=='target' else segment['baseline_start']
        low,high=views[side]
        visible[side] = [row for row in window[side+'_rows'] if origin is not None and row['_t']-origin < high and row['_t']-origin+row['_d'] > low]
    origins={side:segment['start'] if side=='target' else segment['baseline_start'] for side in ('target','baseline')}
    intervals={side:[(r['_t']-origins[side],r['_t']-origins[side]+r['_d']) for r in visible[side]] for side in visible}
    if segment.get('comparison_basis')=='whole_operation':
        axes={side:TimeAxis(*views[side],intervals[side],LEFT,WIDTH) for side in visible}
        html+=_axis(*views['baseline'],113,axes['baseline'])
    else:
        shared=TimeAxis(start,end,intervals['target']+intervals['baseline'],LEFT,WIDTH)
        axes=dict(target=shared,baseline=shared)
    html+=_axis(start,end,18,axes['target'])
    peak = max([row['_d'] for rows in visible.values() for row in rows]+[1])
    for side, y, label in (('target', 85, '目标'), ('baseline', 165, '基线')):
        rows = visible[side]
        html += '<text x="10" y="%d" font-size="13">%s</text>' % (y, label)
        if not rows:
            message = '无基线帧数据' if side=='baseline' and segment['baseline_start'] is None else '该区间无帧数据'
            html += '<text x="105" y="%d" font-size="12" fill="#64748b">%s</text>' % (y, message)
            continue
        html += '<line x1="105" x2="925" y1="%d" y2="%d" stroke="#dbe3ec"/>' % (y, y)
        origin = segment['start'] if side=='target' else segment['baseline_start']
        low,high=views[side]
        axis=axes[side]
        buckets = axis.buckets(rows, origin)
        for bucket, members in sorted(buckets.items()):
            normal = [row for row in members if not row['_jank']]
            jank = [row for row in members if row['_jank']]
            for items, color, shift in ((normal, '#aab8c8', 0), (jank, '#c65d51', 3)):
                if not items:
                    continue
                height = max(2, 45*max(row['_d'] for row in items)/peak)
                html += '<rect class="timeline-frame" x="%.2f" y="%.2f" width="3" height="%.2f" fill="%s"><title>%s</title></rect>' % (min(LEFT+WIDTH-3,axis.x(min(r['_t'] for r in items)-origin)+shift), y-height, height, color, text(_hint(items)))
        html += _event_marks(window.get(side+'_events',()),origin,low,high,y+25,axis)
        html += '<text x="105" y="%d" font-size="11" fill="#64748b">%d 帧 · 丢帧 %d 帧 · 最大耗时 %.2f ms</text>' % (y+17, len(rows), sum(bool(r['_jank']) for r in rows), max(r['_d'] for r in rows))
    html += '<text x="925" y="35" text-anchor="end" font-size="11" fill="#64748b">柱高：帧耗时（共同上限 %.2f ms）</text>' % peak
    if axes['target'] is axes['baseline']:
        html+=axes['target'].marks(38,165)
        notes=axes['target'].note()
    else:
        html+=axes['target'].marks(38,85)+axes['baseline'].marks(118,165)
        notes=('目标：'+axes['target'].note() if axes['target'].gaps else '')+('基线：'+axes['baseline'].note() if axes['baseline'].gaps else '')
    return html+'</svg></div>'+notes+'</section>'


def trace_links(sides):
    """Use provider links only; each side/Trace gets one entry in this execution."""
    entries = []
    for side, label in (('target', '目标'), ('baseline', '基线')):
        traces = {}
        for row in sides.get(side, []):
            trace_id = row.get('trace_id')
            if trace_id is None:
                continue
            trace_id = str(trace_id)
            url = row.get('trace_url')
            try:
                parsed = urlsplit(url) if isinstance(url, str) else None
                valid = parsed and parsed.scheme.lower() in ('http', 'https') and parsed.netloc
            except ValueError:
                valid = False
            if trace_id not in traces or not traces[trace_id]:
                traces[trace_id] = url if valid else None
        for trace_id, url in traces.items():
            name = text(label+' · '+trace_id)
            entries.append('<li>'+('<a href="'+text(url)+'" target="_blank" rel="noopener noreferrer">'+name+'</a>'
                if url else name+' · 未提供链接')+'</li>')
    return '<details class="timeline-traces"><summary>打开 Trace</summary><ul>'+(''.join(entries) or '<li>未提供链接</li>')+'</ul></details>'


def timeline(sides, event_sides=None, *, baseline_available=None):
    event_sides = event_sides or {}
    if baseline_available is None:
        baseline_available = 'baseline' in sides
    rows, events = {}, {}
    for side in ('target', 'baseline'):
        rows[side], events[side] = defaultdict(list), defaultdict(list)
        for row in sides.get(side, []):
            rows[side][str(row['test_case_execution_id'])].append(row)
        for event in event_sides.get(side, []):
            events[side][str(event['test_case_execution_id'])].append(event)
    html = '<section class="frame-timeline"><div class="timeline-legend" role="list" aria-label="时间轴图例"><span role="listitem"><i class="timeline-swatch" style="--legend-color:#477ac0"></i>目标正常帧</span><span role="listitem"><i class="timeline-swatch" style="--legend-color:#a4b1c2"></i>基线正常帧</span><span role="listitem"><i class="timeline-swatch" style="--legend-color:#c65d51"></i>丢帧</span><span role="listitem"><i class="timeline-swatch window"></i>重点异常区间</span>'
    present = {str(event.get('event_type', '')).lower() for members in event_sides.values() for event in members}
    for kind in COLORS:
        if kind in present:
            html += '<span role="listitem"><i class="timeline-swatch event" style="--legend-color:%s"></i>%s</span>' % (COLORS[kind], LABELS[kind])
    html += '</div>'
    trials = sorted(set(rows['target']) | set(rows['baseline']))
    counts = {trial: (sum(bool(row['_jank']) for row in rows['target'][trial]),
                      sum(bool(row['_jank']) for row in rows['baseline'][trial]) if baseline_available else None)
              for trial in trials}
    trials.sort(key=lambda trial: (-(counts[trial][0]-(counts[trial][1] or 0)),
                                   -counts[trial][0], counts[trial][1] or 0))
    for trial in trials:
        model = build_trial(rows['target'][trial], rows['baseline'][trial] if baseline_available else [],
                            events['target'][trial], events['baseline'][trial] if baseline_available else [])
        target, baseline = counts[trial]
        summary = '目标 %d 帧｜基线 %s 帧｜差值 ' % (target, str(baseline) if baseline is not None else '—')
        delta = '%+d 帧' % (target-baseline) if baseline is not None else '—'
        html += '<section class="timeline-trial trial-block"><div class="timeline-heading"><strong>%s</strong><span>%s<span class="%s">%s</span></span>' % (text(trial), summary, 'regression' if baseline is not None and target>baseline else '', delta)
        html += trace_links(dict(target=rows['target'][trial], baseline=rows['baseline'][trial] if baseline_available else []))+'</div>'
        html += _overview(model, trial)
        if model['windows']:
            html += '<details class="timeline-optional-detail"><summary>放大异常区间</summary><div class="timeline-controls"><label>区间 <select data-timeline-window aria-label="选择异常区间">'
            for index, window in enumerate(model['windows']):
                label = '目标丢帧 %d 帧' % window['target_janks'] if window['kind']=='target_jank' else '无丢帧但耗时明显增加'
                html += '<option value="%d">%d · %s后 %.2f～%.2f ms · %s</option>' % (index, index+1, text(window['segment']['label']), window['start'], window['end'], label)
            html += '</select></label></div>'
            html += ''.join(_detail(window, index) for index, window in enumerate(model['windows']))
            html += '</details>'
        html += '</section>'
    return html+'</section>'
