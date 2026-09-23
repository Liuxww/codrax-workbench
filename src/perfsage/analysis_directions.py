"""Deterministic direction hints from measured states, not root-cause labels."""
from dataclasses import dataclass, asdict
import math
from statistics import mean, median


@dataclass(frozen=True)
class DirectionPolicy:
    minimum_delta_ms: float = 1.0
    relative_delta: float = 0.2
    supply_drop: float = 0.05
    minimum_work_ms: float = 1.0

    def __post_init__(self):
        if any(isinstance(v, bool) or not isinstance(v, (int, float)) or
               not math.isfinite(v) or v < 0 for v in asdict(self).values()):
            raise ValueError('direction thresholds must be finite nonnegative numbers')


METRICS = (
    ('running_time', 'workload', 'CPU运行时长', 'frame_call_tree'),
    ('runnable_time', 'scheduling_wait', '等待CPU调度时长', 'frame_wakeup_tree'),
    ('sleep_time', 'blocking', 'Sleep状态时长', 'frame_wakeup_tree'),
    ('interrupt_sleep_time', 'uninterruptible_wait', 'D状态时长', 'frame_wakeup_tree'),
    ('io_cost', 'io', 'IO状态时长', 'frame_wakeup_tree'),
    ('mean_supply', 'running_supply', '运行供给', 'frame_call_tree'),
)

STATE_ANALYSIS_TARGETS = {
    'running': ['cpu_supply', 'running_functions'],
    'runnable': ['thread_priority', 'cpu_scheduling'],
    'io': ['io_files'],
    'd': ['blocking_lock', 'lock_owner'],
    'sleep': ['recursive_blocking_thread_states'],
}


def valid(value):
    return not isinstance(value, bool) and isinstance(value, (int, float)) and math.isfinite(value) and value >= 0


def directional_shift_gate(positive_count, negative_count, minimum_samples=8):
    """Distribution-free consistency gate for a population regression claim."""
    material_count = positive_count + negative_count
    if material_count < minimum_samples or positive_count < 3:
        return False
    return (positive_count / material_count >= 0.65 and
            positive_count-negative_count >= max(3, math.ceil(2*math.sqrt(material_count))))


def scan_directions(data, mode, policy=None):
    policy = policy or DirectionPolicy()
    if mode not in {'difference', 'optimization'}:
        raise ValueError('unknown analysis mode')
    # Jank detail tables may contain measurements absent from the light table.
    indexes = {}
    from .diagnosis_orchestrator import _frame_key
    for side in ('target', 'baseline'):
        detail = {_frame_key(r): r for r in data[side+'_jank']}
        indexes[side] = {k: dict(r, **{f:v for f,v in detail.get(k, {}).items() if v is not None})
                         for k,r in data[side+'_by_key'].items()}
    output = []
    for prefix, role in (('', 'main'), ('rt_', 'render_thread')):
        for field, direction, label, fact_type in METRICS:
            metric = prefix + field
            observations, missing, eligible, values = [], [], 0, []
            negative_material = []
            signed_deltas = []
            for key, target in indexes['target'].items():
                t = target.get(metric)
                match = data['matches'].get(key)
                base = indexes['baseline'].get(match['baseline_frame_key'], {}) if match else {}
                b = base.get(metric)
                if not valid(t) or (mode == 'difference' and not valid(b)):
                    missing.append(key)
                    continue
                eligible += 1
                values.append(t)
                if field == 'mean_supply':
                    # Supply describes running, never runnable. Single-set low supply
                    # needs a device/workload reference; do not invent an absolute cutoff.
                    if mode != 'difference':
                        continue
                    tr, br = target.get(prefix+'running_time'), base.get(prefix+'running_time')
                    if not valid(tr) or not valid(br) or tr == 0 or br == 0:
                        continue
                    if tr-br < max(policy.minimum_delta_ms,br*policy.relative_delta) or tr<=br:
                        continue
                    delta, threshold = b-t, policy.supply_drop
                else:
                    delta = t-b if mode == 'difference' else t
                    threshold = max(policy.minimum_delta_ms, b*policy.relative_delta) if mode == 'difference' else policy.minimum_work_ms
                if mode == 'difference':
                    signed_deltas.append(delta)
                    reverse_threshold = (policy.supply_drop if field == 'mean_supply' else
                        max(policy.minimum_delta_ms, t*policy.relative_delta))
                    if delta < 0 and abs(delta) >= reverse_threshold:
                        negative_material.append(key)
                if delta > 0 and delta >= threshold:
                    observations.append(dict(frame_key=key, target=t,
                        baseline=b if mode == 'difference' else None,
                        difference=t-b if mode == 'difference' else None, threshold=threshold))

            # Pair-wise differences in a stable population can be large merely because
            # two independent executions are not identical.  Keep local regressions on
            # actual jank frames, but only treat non-jank full-frame differences as a
            # population shift when the positive direction clearly dominates the
            # equally material reverse direction.  This is a deterministic sign-test
            # style gate; it does not assume a normal distribution.
            systematic_shift = False
            positive_count = len(observations)
            negative_count = len(negative_material)
            if mode == 'difference' and eligible >= 8:
                systematic_shift = directional_shift_gate(positive_count, negative_count)
                jank_keys = set(data.get('target_jank_keys', ()))
                observations = [item for item in observations
                    if item['frame_key'] in jank_keys or systematic_shift]
            med = median(signed_deltas) if signed_deltas else None
            mad = median([abs(value-med) for value in signed_deltas]) if signed_deltas else None
            output.append(dict(direction=direction, thread_role=role, metric=metric,
                label=label, fact_type=fact_type, measurements=observations,
                eligible_frames=eligible, unknown_frame_keys=missing,
                target_mean=mean(values) if values else None,
                population_check=dict(positive_material_frames=positive_count,
                    negative_material_frames=negative_count, paired_frames=eligible,
                    median_delta=med, mad_delta=mad,
                    systematic_shift=systematic_shift,
                    method='jank_or_directional_sign_gate' if mode == 'difference' else 'not_applicable'),
                unit='ratio' if field == 'mean_supply' else 'ms',
                basis='paired_measurements' if mode == 'difference' else 'target_measurements',
                causal_claim=False))
    return output


def evidence_routes(directions, frame_keys):
    """All supported directions, deduplicated by fact type; not a TOP-1 vote."""
    selected = set(frame_keys)
    routes = {}
    for d in directions:
        hits = selected & {m['frame_key'] for m in d['measurements']}
        if hits and d['fact_type']:
            routes.setdefault(d['fact_type'], set()).update(hits)
    return {kind: sorted(keys) for kind, keys in routes.items()}
