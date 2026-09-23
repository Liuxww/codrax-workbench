"""Optional, descriptive distribution analysis. No IID claim or extra queries.

The generic numeric component is usable for durations, intervals and startup
metrics. Domain adapters own population boundaries and impact verification.
"""
from functools import lru_cache
from numbers import Real
import logging
import math
from time import perf_counter

LOGGER = logging.getLogger('perfsage.pipeline')
ALGORITHM_VERSION = 'wasserstein_population_v1'
MAX_VALUES_PER_SIDE = 2_000_000


@lru_cache(maxsize=1)
def _backend():
    try:
        import numpy as np
        import scipy
        from scipy.stats import wasserstein_distance
        # Import success alone is insufficient for a mixed binary environment.
        if abs(wasserstein_distance([0., 1.], [2., 3.])-2.) > 1e-9:
            raise RuntimeError('distribution_backend_self_check_failed')
        return dict(status='available', numpy=np, distance=wasserstein_distance,
                    scipy_version=scipy.__version__, numpy_version=np.__version__)
    except Exception as exc:
        LOGGER.warning('stage=distribution_analysis status=unsupported reason=%s '
                       'action=retain_existing_analysis install_extra=statistics', type(exc).__name__)
        return dict(status='unavailable', reason=type(exc).__name__)


def backend_identity():
    return {k:v for k,v in _backend().items() if k not in ('numpy','distance')}


def compare_distributions(target, baseline):
    """Exact 1-D distance; O(n log n) time/O(n) space, never a distance matrix.

    Population size differences are normalized by SciPy. No sampling means
    rare long-tail values remain present. Missing values are not zeros.
    """
    base = dict(algorithm=ALGORITHM_VERSION, causal_claim=False,
                inference='descriptive_only', p_value=None, extra_trace_queries=0)
    if not len(target) or not len(baseline):
        return dict(base, status='insufficient_data')
    if max(len(target),len(baseline)) > MAX_VALUES_PER_SIDE:
        return dict(base, status='budget_exceeded', limit=MAX_VALUES_PER_SIDE)
    backend = _backend()
    if backend['status']!='available':
        return dict(base, **backend)
    started = perf_counter()
    try:
        np = backend['numpy']
        arrays = {}
        for side, values in (('target',target),('baseline',baseline)):
            # Keep Python bools out without treating numeric strings as data.
            arrays[side] = np.asarray([v for v in values if not isinstance(v,bool)
                and isinstance(v,Real) and math.isfinite(v) and v>=0],dtype=float)
        if not all(len(a) for a in arrays.values()):
            return dict(base, status='insufficient_data')
        summaries = {}
        for side, values in arrays.items():
            qs = np.percentile(values,[50,95,99,99.9])
            summaries[side] = dict(zip(('p50','p95','p99','p99_9'),map(float,qs)))
            summaries[side].update(count=len(values), mean=float(np.mean(values)),
                                   maximum=float(np.max(values)), excluded=len(target if side=='target' else baseline)-len(values))
        distance = float(backend['distance'](arrays['target'], arrays['baseline']))
        return dict(base, status='available', **summaries, wasserstein_distance=distance,
                    mean_delta=summaries['target']['mean']-summaries['baseline']['mean'],
                    quantile_deltas={k:summaries['target'][k]-summaries['baseline'][k] for k in ('p50','p95','p99','p99_9')},
                    backend=backend_identity(),elapsed_ms=(perf_counter()-started)*1000)
    except Exception as exc:
        LOGGER.warning('stage=distribution_analysis status=failed reason=%s action=retain_existing_analysis',type(exc).__name__)
        return dict(base, status='error', reason=type(exc).__name__)


def duration_finding(data, scope, policy=None):
    """Reuse loaded whole populations; verify membership on actual target janks."""
    from .analysis_directions import DirectionPolicy, valid
    from .analysis_state import fingerprint
    from .diagnosis_orchestrator import _frame_key
    from .problem_impact import estimate_impact
    policy = policy or DirectionPolicy()
    comparison=compare_distributions([r.get('function_cost') for r in data['target_frames']],
                                     [r.get('function_cost') for r in data['baseline_frames']])
    if comparison['status']!='available':
        return comparison, None
    t,b=comparison['target'],comparison['baseline']
    delta=comparison['quantile_deltas']
    def changed(q):
        return delta[q] >= max(policy.minimum_delta_ms,b[q]*policy.relative_delta)
    q=next((q for q in ('p50','p95','p99','p99_9') if changed(q)),None)
    if q is None:
        return comparison,None
    threshold=b[q]+max(policy.minimum_delta_ms,b[q]*policy.relative_delta)
    members=sorted({_frame_key(r) for r in data['target_jank']
                    if valid(r.get('function_cost')) and r['function_cost']>=threshold})
    if not members:
        return comparison,None
    # This threshold is an investigation policy, not a statistical significance test.
    label={'p50':'中位帧长','p95':'P95帧长','p99':'P99帧长','p99_9':'P99.9帧长'}[q]
    metric=dict(label=label,unit='ms',target=t[q],baseline=b[q],delta=delta[q],
                statistic='population_quantile',target_values=[t[q]],baseline_values=[b[q]])
    finding=dict(problem_id=fingerprint([ALGORITHM_VERSION,scope,q]),scope=scope,
        result_type='phenomenon',observation_kind='distribution_shift',
        title=('整体帧耗时劣化' if q=='p50' else '长尾帧耗时劣化')+'：'+label+'增加 %.2f ms' % delta[q],
        root_causes=[],evidence=[],action=None,
        impact=estimate_impact(members,[],'difference'),
        distribution_evidence=dict(comparison,selected_quantile=q,investigation_threshold_ms=threshold,
                                   verified_target_jank_count=len(members)),
        operation_comparison=dict(basis='whole_operation',scope=scope,paired_frames=False,
                                  causal_claim=False,metrics=[metric]))
    return comparison,finding
