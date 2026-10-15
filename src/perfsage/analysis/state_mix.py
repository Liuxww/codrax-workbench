"""Compose shared deterministic branches for mixed-state observations."""

# Frequent entries alone do not make a waiting state a core frame problem.
MIN_SUPPLEMENTARY_STATE_SHARE = .10


def core_switching_wait_states(summary, selection):
    from .scheduler_patterns import switching_wait_states
    shares = selection.get('shares') or {}
    return [state for state in switching_wait_states(summary)
            if shares.get(state, 0) >= MIN_SUPPLEMENTARY_STATE_SHARE]


def select_scheduler_states(observation, result, *, running_fallback=False):
    states = result.get('states_ns') or {}
    ordered = sorted((s for s in ('running', 'runnable', 'sleep', 'd', 'io')
                      if states.get(s, 0) > 0), key=lambda s: -states[s])
    duration = max(int(observation.get('end_ns') or 0) - int(observation.get('start_ns') or 0),
                   sum(states.values()) + result.get('unknown_ns', 0))
    from .decision_kernel import select_states, running_fallback_states
    names = ('running', 'runnable', 'sleep', 'd', 'io')
    native_order = (running_fallback_states if running_fallback else select_states)(
        [states.get(s, 0) for s in names], duration)
    if native_order is not None:
        selected = [names[i] for i in native_order]
    else:
        count = 1 if ordered and states[ordered[0]] * 100 > duration * 60 else (
            2 if sum(states[s] for s in ordered[:2]) * 100 > duration * 80 else 3)
        selected = ordered[:count]
    return dict(duration_ns=duration, states_ns=dict(states),
                selected_states=selected, exclusive_dominance_threshold=.60,
                cumulative_top_two_threshold=.80, max_states=3,
                shares={s:states[s]/duration if duration else 0 for s in ordered})


def select_attribution_states(observation,result,primary):
    """Compose the native fallback only after Running attribution has failed."""
    return select_scheduler_states(observation,result,running_fallback=(
        primary.get('state')=='running' and primary.get('status')=='insufficient'))


def analyze_state_mix(observation, result, policy=None):
    from .pipeline import analyze_observation
    selection = select_scheduler_states(observation, result)
    selected = selection['selected_states']
    if not selected:
        return analyze_observation(observation, result, policy=policy)[0][:1], selection
    # Keep all original facts. A branch selector must not erase other states,
    # shrink the call boundary or change the supply counterfactual's scope.
    first=analyze_observation(observation,result,policy=policy,selected_state=selected[0])[0][0]
    selection=select_attribution_states(observation,result,first)
    hypotheses = [first]+[analyze_observation(observation, result, policy=policy,
                                     selected_state=state)[0][0] for state in selection['selected_states'][1:]]
    return hypotheses, selection
