"""Conservative early stopping from measured scope, never from missing evidence.

Light scans retain every frame. Pruning only postpones expensive investigation;
its coverage accounting is not a claim that any cause has been ruled out.
"""
from collections import defaultdict
from dataclasses import asdict, dataclass
import math

from .analysis_state import fingerprint
from .feature_verification import operation_identity


@dataclass(frozen=True)
class FocusPolicy:
    enabled: bool = True
    coverage_ratio: float = 0.9
    minor_branch_share: float = 0.05
    protect_frame_ms: float = 1000.0
    tiny_feature_delta_ms: float = 1.0
    tiny_feature_share: float = 0.01

    def __post_init__(self):
        if not isinstance(self.enabled, bool):
            raise ValueError('analysis_focus.enabled must be boolean')
        for key, value in asdict(self).items():
            if key == 'enabled': continue
            if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) or value <= 0:
                raise ValueError('analysis_focus.'+key+' must be positive and finite')
        if not 0 < self.coverage_ratio <= 1 or not 0 < self.minor_branch_share < 1 or not 0 < self.tiny_feature_share < 1:
            raise ValueError('analysis_focus coverage/share must be ratios in (0, 1], (0, 1), (0, 1)')


def load_focus_policy(config=None):
    if config is None:
        from .config import DEFAULT_CONFIG_PATH, load_config
        config = load_config(DEFAULT_CONFIG_PATH).get('analysis_focus', {}) if DEFAULT_CONFIG_PATH.exists() else {}
    if isinstance(config, FocusPolicy): return config
    if not isinstance(config, dict): raise ValueError('analysis_focus must be an object')
    return FocusPolicy(**config)


def _duration(row):
    value = row.get('function_cost')
    return value if isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value) and value > 0 else None


def select_branches(data, policy, protected_operations=()):
    """Aggregate executions before pruning; count/duration coverage use unique frames."""
    groups = defaultdict(list)
    protected_operations = {tuple(op) for op in protected_operations}
    for key in sorted(data['target_jank_keys']):
        groups[operation_identity(data['target_by_key'][key])].append(key)
    total = len(data['target_jank_keys'])
    durations = {key: _duration(data['target_by_key'][key]) for key in data['target_jank_keys']}
    total_duration = sum(v for v in durations.values() if v is not None)
    branches = []
    for identity, keys in groups.items():
        known = [durations[key] for key in keys if durations[key] is not None]
        branches.append(dict(branch_id=fingerprint(identity),
            scope=dict(zip(('app_name','test_scene_name','operation_ordinal','atom_scene_operation','operation_type'),identity)),
            frame_keys=keys, candidate_frames=len(keys), frame_duration_upper_bound_ms=sum(known),
            unknown_duration_frames=len(keys)-len(known), max_frame_ms=max(known,default=None),
            historical_reference=identity in protected_operations))
    branches.sort(key=lambda b:(-b['candidate_frames'],-b['frame_duration_upper_bound_ms'],b['branch_id']))
    selected, deferred = set(), set()
    selected_duration = 0.0
    for branch in branches:
        count, duration = branch['candidate_frames'], branch['frame_duration_upper_bound_ms']
        protected = branch['historical_reference'] or branch['unknown_duration_frames'] or (branch['max_frame_ms'] or 0) >= policy.protect_frame_ms
        covered = len(selected) >= total*policy.coverage_ratio and selected_duration >= total_duration*policy.coverage_ratio
        small = count < total*policy.minor_branch_share and duration < total_duration*policy.minor_branch_share
        postpone = policy.enabled and covered and small and not protected
        branch.update(status='deferred' if postpone else 'selected',
            reason='minor_tail_branch' if postpone else 'historical_reference' if branch['historical_reference'] else 'protected_or_needed_for_coverage',
            frame_share=count/max(total,1), duration_share=duration/total_duration if total_duration else None)
        if postpone:
            deferred.update(branch['frame_keys'])
        else:
            selected.update(branch['frame_keys'])
            selected_duration += duration
    return dict(policy=asdict(policy), basis='potential_scope_not_confirmed_cause_impact',
        total_jank_frames=total, selected_frame_keys=sorted(selected), deferred_frame_keys=sorted(deferred),
        selected_duration_ms=selected_duration, total_duration_ms=total_duration, branches=branches)


def deferred_branch_findings(selection, mode):
    from .problem_impact import estimate_impact
    return [dict(problem_id=fingerprint(['deferred_branch',b['branch_id']]), scope=b['scope'],
        title=(b['scope'].get('atom_scene_operation') or '当前操作')+'：暂未深入分析',
        result_type='phenomenon', observation_kind='deferred_investigation', analysis_deferred=True,
        stop_reason='minor_tail_branch', action=None, root_causes=[], evidence=[],
        impact=estimate_impact(b['frame_keys'],[],mode)) for b in selection['branches'] if b['status']=='deferred']


def _signature(value):
    return tuple(_signature(v) if isinstance(v,(list,tuple)) else v for v in value)


def partition_small_features(problems, data, measured, policy):
    """Stop tiny features only after the full candidate operation was measured.

Sparse representative evidence cannot establish a small global impact. Unknown
members therefore always keep their branch. Large individual costs and possible
100ms threshold recoveries also survive, irrespective of frequency.
"""
    if not policy.enabled: return list(problems), []
    populations = defaultdict(list)
    for key in data['target_jank_keys']:
        populations[operation_identity(data['target_by_key'][key])].append(key)
    proofs = {}
    retained, deferred = [], []
    for problem in problems:
        evidence = problem.get('evidence') or []
        if not evidence or problem.get('result_type') == 'root_cause':
            retained.append(problem); continue
        sig = _signature(evidence[0]['signature'])
        if sig[0] not in {'call','wait'}:
            retained.append(problem); continue
        origin = data['target_by_key'][evidence[0]['frame_key']]
        identity = operation_identity(origin)
        kind = 'frame_call_tree' if sig[0]=='call' else 'frame_wakeup_tree'
        proof_key = (identity, sig)
        if proof_key not in proofs:
            keys = populations[identity]
            complete = all((key,kind) in measured and measured[(key,kind)][1] and
                           _duration(data['target_by_key'][key]) is not None for key in keys)
            values = {key:measured[(key,kind)][0].get(sig,0)/1000 for key in keys} if complete else {}
            duration = sum(_duration(data['target_by_key'][key]) for key in keys) if complete else 0
            recoverable = any(_duration(data['target_by_key'][key]) > 100 and
                _duration(data['target_by_key'][key])-max(value,0.1) <= 100 for key,value in values.items())
            # The measurement projection omits differences below 100us. An
            # omitted value must not rule out a recovery right at the boundary.
            small = (complete and bool(values) and not recoverable and
                     max(values.values()) < policy.tiny_feature_delta_ms and
                     sum(values.values()) < duration*policy.tiny_feature_share)
            proofs[proof_key] = dict(small=small, candidate_frames=len(keys),
                max_delta_ms=max(values.values(),default=None), total_delta_ms=sum(values.values()) if complete else None)
        proof = proofs[proof_key]
        if proof['small']:
            deferred.append(dict(problem, analysis_deferred=True, stop_reason='tiny_verified_feature', action=None,
                                 pruning_evidence={k:v for k,v in proof.items() if k!='small'}))
        else:
            retained.append(problem)
    return retained, deferred
