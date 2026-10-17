

def data(target, baseline):
    return dict(target_by_key={'t':target},baseline_by_key={'b':baseline},
                target_jank=[],baseline_jank=[],matches={'t':{'baseline_frame_key':'b'}})


def active(rows):
    return {r['metric']:r for r in rows if r['measurements']}














def population_data(deltas, jank=()):
    target = {}
    baseline = {}
    matches = {}
    for index, delta in enumerate(deltas):
        target_key, baseline_key = 't%d' % index, 'b%d' % index
        baseline[baseline_key] = {'running_time': 10.0}
        target[target_key] = {'running_time': 10.0 + delta}
        matches[target_key] = {'baseline_frame_key': baseline_key}
    return dict(target_by_key=target, baseline_by_key=baseline,
        target_jank=[], baseline_jank=[], matches=matches,
        target_jank_keys=set(jank))






