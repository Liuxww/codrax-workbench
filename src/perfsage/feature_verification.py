"""Verify discovered features across comparable operations, never extrapolate causes."""
from collections import defaultdict

from .analysis_state import fingerprint
from .problem_impact import estimate_impact


def subtype_verification(parent, members, undecidable=()):
    """Partition an already verified feature population without inventing coverage."""
    hits=set(members)
    candidates=set(parent.get('candidate_frame_keys',parent.get('hit_frame_keys',[]))) | hits
    unknown=(set(parent.get('unknown_frame_keys',[])) | set(undecidable)) - hits
    negative=(candidates - hits - unknown)
    return dict(parent,basis='classified_within_verified_feature_population',
        candidate_frame_count=len(candidates),candidate_frame_keys=sorted(candidates),
        hit_frame_keys=sorted(hits),negative_frame_keys=sorted(negative),
        unknown_frame_keys=sorted(unknown),complete=not unknown,causal_claim=False,
        by_trial={})


def operation_identity(row):
    # Trials are independent executions of the same operation, not a continuous timeline.
    # Unknown/different operation semantics are not merged by a coincidental ordinal.
    fields = ('app_name', 'test_scene_name', 'operation_ordinal', 'atom_scene_operation', 'operation_type')
    return tuple(str(row[f]) if row.get(f) is not None else '' for f in fields)


def verify_features(problems, data, reader, mode):
    grouped, retained = {}, []
    for problem in problems:
        evidence = problem.get('evidence', [])
        if not evidence:
            retained.append(problem)
            continue
        # Wait mechanisms have already been classified from every measured
        # member in the task graph. Grouping again only by the wait signature
        # would collapse Runnable, Sleep and upstream-owner explanations into
        # one generic finding and incorrectly expand one mechanism to all waits.
        if problem.get('wait_cause_evidence'):
            item=dict(problem)
            # Already classified input must retain its real verification state;
            # never manufacture complete coverage from its hit list alone.
            if not item.get('verification'):
                keys=sorted({entry['frame_key'] for entry in evidence})
                item['verification']=dict(candidate_frame_keys=keys,hit_frame_keys=keys,
                    unknown_frame_keys=item.get('unknown_frame_keys',[]),complete=False,
                    causal_claim=False,basis='coverage_not_verified')
            retained.append(item)
            continue
        origin = data['target_by_key'][evidence[0]['frame_key']]
        identity = operation_identity(origin)
        # An operation name is needed to expand across trials safely.
        if not identity[3] or any(token in identity[3].lower() for token in ('unknown','unmatched','待调整')):
            retained.append(problem)
            continue
        signature = evidence[0]['signature']
        key = fingerprint([identity, signature])
        if key not in grouped:
            grouped[key] = dict(problem=problem, identity=identity, signature=signature, origins=[])
        grouped[key]['origins'].append(dict(problem_id=problem['problem_id'], scope=problem['scope'],
                                           location=problem.get('location', {})))

    frames = defaultdict(list)
    for key, row in data['target_by_key'].items():
        frames[operation_identity(row)].append(key)
    measured = {}
    # The discovered features have already fixed the verification population.
    # Collect that exact population before querying, so later executions in
    # the same Trace can share one extraction instead of reopening it per
    # frame.  This changes transport only, never expands or samples the scope.
    populations = {}
    prefetch = defaultdict(set)
    for group in grouped.values():
        identity = group['identity']
        if identity not in populations:
            all_keys = sorted(frames[identity])
            populations[identity] = (all_keys, [k for k in all_keys if k in data['target_jank_keys']])
        fact_type = 'frame_call_tree' if group['signature'][0] == 'call' else 'frame_wakeup_tree'
        prefetch[fact_type].update(k for k in populations[identity][1]
                                  if mode != 'difference' or k in data['matches'])
    measure_many = getattr(reader, '_measure_many', None)
    if callable(measure_many):
        for fact_type, keys in prefetch.items():
            if not keys:
                continue
            for key, (values, complete) in measure_many(sorted(keys), fact_type, data).items():
                measured[(key, fact_type)] = (
                    {fingerprint(list(sig)): value for sig, value in values.items()}, complete)
    for problem_id, group in grouped.items():
        signature = group['signature']
        signature_key = fingerprint(signature)
        fact_type = 'frame_call_tree' if signature[0] == 'call' else 'frame_wakeup_tree'
        all_keys, candidates = populations[group['identity']]
        reader._trace(reader._events, 'feature_verification', '扩大核查同类操作',
            '已发现具体特征，逐帧核查同用例同操作各次执行；不拼接时间线、不推定相同根因。',
            next_step='记录命中、未命中和无法判断', status='started',
            problem_id=problem_id, candidate_frames=len(candidates), fact_type=fact_type)
        hits, negative, unknown = [], [], []
        reasons = {}
        for key in candidates:
            if mode == 'difference' and key not in data['matches']:
                unknown.append(key)
                reasons[key] = 'reliable_baseline_missing'
                continue
            identity = (key, fact_type)
            if identity not in measured:
                values, complete = reader._measure(key, fact_type, data)
                measured[identity] = ({fingerprint(list(sig)): value for sig, value in values.items()}, complete)
            values, complete = measured[identity]
            if signature_key in values:
                hits.append(dict(frame_key=key, signature=signature, value_us=values[signature_key]))
            elif complete:
                negative.append(key)
            else:
                unknown.append(key)
                reasons[key] = 'facts_missing_incomplete_or_failed'
        members = [m['frame_key'] for m in hits]
        by_trial = defaultdict(lambda: dict(hit=0, negative=0, unknown=0))
        for status, keys in (('hit',members),('negative',negative),('unknown',unknown)):
            for key in keys:
                by_trial[str(data['target_by_key'][key]['test_scene_trial_id'])][status] += 1
        problem = dict(group['problem'])
        scope = dict(zip(('app_name','test_scene_name','operation_ordinal','atom_scene_operation','operation_type'),group['identity']))
        problem.update(problem_id=problem_id, scope=scope, location={}, discovery_locations=group['origins'],
            evidence=hits, unknown_frame_keys=unknown, affected_jank_frames=len(members),
            impact=estimate_impact(members, [], mode),
            verification=dict(basis='same_operation_jank_feature_verification',
                candidate_frame_count=len(candidates), candidate_frame_keys=candidates,
                hit_frame_keys=members, negative_frame_keys=negative, unknown_frame_keys=unknown,
                unknown_reasons=reasons, complete=not unknown, causal_claim=False,
                by_trial=dict(by_trial),
                light_only_frame_count=len(all_keys)-len(candidates),
                trial_ids=sorted({str(data['target_by_key'][k]['test_scene_trial_id']) for k in candidates})))
        retained.append(problem)
        reader._trace(reader._events, 'feature_verification', '完成特征范围核查',
            '命中%d帧，未命中%d帧，无法判断%d帧；命中仅说明同一特征存在。' % (len(hits),len(negative),len(unknown)),
            next_step='保存范围与逐帧处理计划', status='completed', problem_id=problem_id)
    return retained
