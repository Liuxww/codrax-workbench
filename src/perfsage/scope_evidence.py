"""Compact, measured evidence for scope reports; no prose-to-fact inference."""
import math
from statistics import median

from .case_batch_report import number, text


def _numeric(value):
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)


def evidence_metrics(problem):
    """Use all measured pairs when available; never extrapolate missing evidence.

    Target, baseline and delta medians use exactly the same complete pairs.
    The delta is the median of individual paired deltas, not a subtraction of
    unrelated medians. Missing sides are shown only when no complete pair exists.
    """
    if problem.get('operation_comparison'):
        from .operation_comparison import comparison_metrics
        metrics=comparison_metrics(problem['operation_comparison'])
        if metrics:
            from .call_states import LABELS
            metrics.sort(key=lambda m: (not (m['label'] in LABELS.values() and (m.get('delta') or 0)>0),
                                        -(m.get('delta') or 0) if m['label'] in LABELS.values() else 0))
            return metrics[:2]
    wait = problem.get('wait_change_evidence') or problem.get('target_wait_evidence') or {}
    change = problem.get('change_evidence') or {}
    field = 'wait_change' if wait else 'explanation'
    pairs = []
    seen = set()
    for entry in problem.get('evidence', []):
        pair = entry.get(field)
        if not pair:
            continue
        key = entry.get('frame_key')
        if key is not None and key in seen:
            continue
        if key is not None:
            seen.add(key)
        pairs.append(pair)
    pairs = pairs or (wait or change).get('example_pairs', [])
    rows = []

    def add(label, unit, getter, source=pairs):
        values = [(getter(p.get('target') or {}), getter(p.get('baseline') or {})) for p in source]
        complete = [(t, b) for t, b in values if _numeric(t) and _numeric(b)]
        if complete:
            target = median(t for t, _ in complete)
            baseline = median(b for _, b in complete)
            delta = median(t - b for t, b in complete)
            count = len(complete)
        else:
            targets = [t for t, _ in values if _numeric(t)]
            bases = [b for _, b in values if _numeric(b)]
            if not targets and not bases:
                return
            target = median(targets) if targets else None
            baseline = median(bases) if bases else None
            delta = None
            count = 0
        rows.append(dict(label=label, unit=unit, target=target, baseline=baseline,
                         delta=delta, pair_count=count))

    if problem.get('statistics_evidence'):
        label='IO等待' if problem['statistics_evidence']['kind']=='blocker_io' else 'CPU执行'
        add(label,'ms',lambda p:p.get('value'),[
            dict(target={'value':e['statistic']['value_ms']}) for e in problem['evidence']])
    elif wait:
        kind = wait.get('kind', '')
        state = kind[:-len('_increase')] if kind.endswith('_increase') else kind[:-len('_cost')] if kind.endswith('_cost') else kind
        labels = {'running': '执行耗时', 'runnable': '等待CPU', 'sleep': 'Sleep等待', 'd': 'D状态', 'io': 'IO等待'}
        if state in labels:
            add(labels[state], 'ms', lambda p: (p.get('states_ms') or {}).get(state))
        elif kind == 'more_waits':
            add('等待次数', '次', lambda p: p.get('count'))
        add('阻塞耗时', 'ms', lambda p: p.get('duration_ms'))
    elif change:
        from .call_states import LABELS
        for state,label in LABELS.items():
            add(label,'ms',lambda p,s=state:(p.get('states_ms') or {}).get(s))
        rows.sort(key=lambda m:-(m.get('delta') or 0))
        if 'more_calls' in change.get('kind', ''):
            add('调用次数', '次', lambda p: p.get('count'))
        add('调用经过时间（含等待）', 'ms', lambda p: p.get('total_ms'))
    elif problem.get('interval_evidence'):
        interval = problem['interval_evidence']
        add('区间丢帧', '帧', lambda p: p.get('value'), [dict(
            target={'value': interval.get('target_janks')}, baseline={'value': interval.get('baseline_janks')})])
    elif problem.get('direction_evidence'):
        direction = problem['direction_evidence']
        add(direction.get('label', '指标'), direction.get('unit', 'ms'), lambda p: p.get('value'),
            [dict(target={'value': m.get('target')}, baseline={'value': m.get('baseline')})
             for m in direction.get('measurements', [])])
    else:
        examples = [dict(profile=e['observed_profile']) for e in problem.get('evidence',[]) if e.get('observed_profile')]
        examples = examples or (problem.get('single_dataset_evidence') or {}).get('examples', [])
        source=[dict(target=e['profile']) for e in examples if e.get('profile')]
        is_call=any(e.get('signature') and e['signature'][0]=='call' for e in problem.get('evidence',[]))
        if is_call:
            from .call_states import LABELS
            for state,label in LABELS.items():
                add(label,'ms',lambda p,s=state:(p.get('states_ms') or {}).get(s),source)
            rows.sort(key=lambda m:-(m.get('target') or 0))
        add('调用经过时间（含等待）' if is_call else '目标耗时', 'ms', lambda p: p.get('total_ms', p.get('duration_ms')),source)
    if problem.get('reference_comparison',{}).get('pairs'):
        samples=problem['reference_comparison']['pairs']
        metric='duration_ms' if wait else 'total_ms'
        add('参照样本耗时','ms',lambda p:p.get(metric),samples)
        return rows[:1]+rows[-1:]
    return rows[:2]


def compact_evidence(problem, *, headline=False):
    rows = evidence_metrics(problem)
    if headline:
        if not rows:
            return ''
        row = rows[0]
        label = '差值' if row['delta'] is not None else '目标'
        value = row['delta'] if row['delta'] is not None else row['target']
        sign = '+' if row['delta'] is not None and value > 0 else ''
        return '<span class="focus-delta">'+text(row['label'])+' '+label+' <b>'+sign+number(value)+' '+text(row['unit'])+'</b></span>'
    if not rows:
        verification = problem.get('verification') or {}
        if verification:
            return '<span class="evidence-note">命中 '+str(len(verification.get('hit_frame_keys', [])))+' 帧 · 待确认 '+str(len(verification.get('unknown_frame_keys', [])))+' 帧</span>'
        return '<span class="evidence-note">见取证明细</span>'
    out = '<div class="evidence-compact"><div class="evidence-grid evidence-grid-head"><span>指标</span><span>目标</span><span>基线</span><span>差值</span></div>'
    for row in rows:
        out += '<div class="evidence-grid"><span class="evidence-metric">'+text(row['label'])+'<em>'+text(row['unit'])+'</em></span>'
        for side in ('target', 'baseline'):
            value = row[side]
            out += '<span class="evidence-value evidence-'+side+'"><b>'+number(value)+'</b></span>'
        delta = row['delta']
        cls = ' evidence-increase' if delta is not None and delta > 0 else ''
        out += '<span class="evidence-delta'+cls+'">'+('+' if delta is not None and delta > 0 else '')+number(delta)+'</span></div>'
    behavior=problem.get('drawing_behavior_evidence')
    if behavior:
        out+='<p class="evidence-note">操作净增 %d 次；该行为差异区间增加 %d 次，其余区间净差值 %+d 次。采集完整性待核实，区间增量不可与其他问题的影响帧数相加。</p>' % (
            behavior['operation_net_delta'],behavior['interval_jank_delta'],behavior['remaining_net_delta'])
    return out+'</div>'
