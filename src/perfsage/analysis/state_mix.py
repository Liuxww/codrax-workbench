"""Compose shared deterministic branches for mixed-state observations."""


def analyze_state_mix(observation, result, policy=None):
    from .pipeline import analyze_observation
    states = result.get('states_ns') or {}
    ordered = sorted((s for s in ('running', 'runnable', 'sleep', 'd', 'io')
                      if states.get(s, 0) > 0), key=lambda s: -states[s])
    duration = max(observation['end_ns'] - observation['start_ns'],
                   sum(states.values()) + result.get('unknown_ns', 0))
    selected = ordered[:1] if ordered and states[ordered[0]] > duration * .60 else ordered
    selection = dict(duration_ns=duration, states_ns=dict(states),
                     selected_states=selected, exclusive_dominance_threshold=.60)
    if not selected:
        return analyze_observation(observation, result, policy=policy)[0][:1], selection
    # Keep all original facts. A branch selector must not erase other states,
    # shrink the call boundary or change the supply counterfactual's scope.
    hypotheses = [analyze_observation(observation, result, policy=policy,
                                     selected_state=state)[0][0] for state in selected]
    return hypotheses, selection
