"""RS2 list strategy: contract versions, real delta computation, level-1 limits.

Every case goes through the production native ABI (parser, investigation,
advisor, OptimizationEvidence, list module) with a synthetic Trace and a
caller-attested snapshot pair. No Python fallback, no fabricated root cause:
contract inputs that cannot be justified keep the original level-1 conclusion.
"""
from copy import deepcopy
import hashlib
import random
import re

import pytest

from perfsage import native_unit
from perfsage.vnext.native_execution import _request
from test_native_optimization_evidence import findings, proposal
from test_native_parallel_1_sources_scopes import STARTUP_TRACE, _config, _source

SUPPORT = 'edd8bafb328feda384a1048242a66d77f12b6699'
RECIPE = 'rv_incremental'
CONTENT = 'list-update-contract/1'
STRUCTURE = 'list-update-contract/2'
READY = 'native_full_invalidation_and_computed_positional_notifications'
LEGACY_READY = 'native_full_invalidation_and_computed_content_change_range'
NOTIFY = re.compile(r'^(?P<adapter>\w+)\.(?P<kind>notifyItemRangeRemoved|notifyItemRangeInserted|'
                    r'notifyItemMoved|notifyItemRangeChanged)\((?P<a>\d+), (?P<b>\d+)\);$')


def sha(text):
    return hashlib.sha256(text.encode()).hexdigest()


def items_named(ids, content=None):
    """Unique identity plus the reviewed bind-input hash of each item."""
    return [dict(id=name, bind_sha256=sha(f'{content or "v"}-{name}')) for name in ids]


def execute(tmp_path, *, old, new, schema=STRUCTURE, bind=None, invalidate=(1.01, 1.17),
            kind='trace', platform='aosp', render=False, mutate=None, with_context=True):
    """One production analysis-unit execution for a reviewed list snapshot pair."""
    tmp_path.mkdir(parents=True, exist_ok=True)
    shift = 1.02 if kind == 'startup' else 0
    bind = bind if bind is not None else [('RV onBindViewHolder type=0x1', 1.02, 1.15)]
    events = []

    def emit(t, body, tid=100):
        name = 'com.example.app' if tid == 100 else 'worker'
        events.append((t + shift, f'{name}-{tid} (100) [000] .... {t + shift:.9f}: {body}\n'))

    def marker(name, a, b):
        return dict(name=name, start_ns=round((a + shift) * 1e9), end_ns=round((b + shift) * 1e9))

    emit(.9, 'sched_switch: prev_pid=0 prev_prio=120 prev_state=R ==> next_pid=100 next_prio=120')
    emit(1, 'print: B|100|Choreographer#doFrame 91')
    emit(invalidate[0], 'print: B|100|RV FullInvalidate')
    for name, a, b in bind:
        emit(a, f'print: B|100|{name}')
        emit(b, 'print: E')
    emit(invalidate[1], 'print: E')
    emit(1.2, 'print: E')
    emit(1.22, 'sched_switch: prev_pid=100 prev_prio=120 prev_state=S ==> next_pid=0 next_prio=120')
    contract = dict(schema=schema, evidence_ref='reviewed-list-snapshot',
                    full_invalidate=marker('RV FullInvalidate', *invalidate),
                    snapshot_semantics='immutable_complete_bind_inputs',
                    notification_semantics='same_adapter_notifyDataSetChanged_caused_this_full_invalidate',
                    observer_semantics='range_change_equivalent_no_full_refresh_side_effects',
                    publication='same_adapter_main_thread_current_generation',
                    adapter_identity='screen-list-42', generation='update-8',
                    old_items=deepcopy(old), new_items=deepcopy(new), adapter_expression='adapter')
    if schema == STRUCTURE:
        contract.update(bind_semantics='full_rebind_from_snapshot_bind_inputs',
                        identity_semantics='stable_unique_item_identity_across_generations')
    if kind == 'startup':
        for line in STARTUP_TRACE.read_text(encoding='utf8').splitlines(keepends=True):
            t = float(re.search(r' (\d+\.\d+): ', line)[1])
            if t < 2.02:
                events.append((t, line))
        for t, event in [(2.225, 'print: B|100|DrawFrames 91'), (2.24, 'print: E')]:
            events.append((t, f'RenderThread-101 (100) [001] .... {t:.9f}: {event}\n'))
        emit(1.215, 'print: C|100|QueuedBuffer - com.example.app/surface')
    if render:
        transformed = []
        for t, line in events:
            if 1.01 + shift - 1e-8 <= t <= 1.17 + shift + 1e-8:
                line = line.replace('com.example.app-100', 'RenderThread-101').replace('[000]', '[001]')
                line = re.sub(r'(?<=pid=)100\b', '101', line)
            transformed.append((t, line))
        for t, body in [(1.005, 'sched_switch: prev_pid=0 prev_prio=120 prev_state=R ==> next_pid=101 next_prio=120'),
                        (1.006, 'print: B|100|DrawFrames 91'), (1.18, 'print: E'),
                        (1.19, 'sched_switch: prev_pid=101 prev_prio=120 prev_state=S ==> next_pid=0 next_prio=120')]:
            transformed.append((t + shift, f'RenderThread-101 (100) [001] .... {t + shift:.9f}: {body}\n'))
        events = transformed
    path = tmp_path / 'list.ftrace'
    path.write_text(''.join(line for _, line in sorted(events)), encoding='utf8')
    source = _source('list', path, platform=platform, sha256=hashlib.sha256(path.read_bytes()).hexdigest())
    snapshot = tmp_path / 'business.cpp'
    snapshot.write_text('// synthetic source mapping, never a real device attestation\n'
                        'adapter.notifyDataSetChanged();\n', encoding='utf8')
    context = dict(schema='optimization-evidence/1', source_id=source['source_id'],
                   trace_sha256=source['sha256'],
                   scope=dict(thread_id=101 if render else 100, incarnation=1, start_ns=0, end_ns=5_000_000_000),
                   build=dict(schema='codrax-component-build/1', components=[dict(
                       component='recyclerview',
                       repository='https://android.googlesource.com/platform/frameworks/support',
                       commit=SUPPORT, capture=dict(format='atrace', namespace='application'),
                       mapping_evidence='fixture-component-map')]),
                   intent=dict(kind='interactive_rendering', required_outputs=['display'], evidence_ref='fixture-task'),
                   change_site=dict(repository='fixture-app', commit='a' * 40, path='src/business.cpp', line=2,
                                    symbol='update', mapping_evidence='fixture-call-map', snapshot_path=str(snapshot),
                                    sha256=hashlib.sha256(snapshot.read_bytes()).hexdigest()))
    context['list_update'] = contract
    if mutate:
        mutate(contract, path)
    source['sha256'] = hashlib.sha256(path.read_bytes()).hexdigest()
    context['trace_sha256'] = source['sha256']
    if with_context:
        source['optimization_evidence'] = context
    config = _config('frame_duration', startup=dict(application='com.example.app', synthetic=False,
                                                    stop_at_first_frame=True) if kind == 'startup' else None)
    config['frame_platform'] = platform
    manifest = dict(run_id='list', config=config, sources=[source], metrics=[], local_scopes=[],
                    comparison_context={})
    rows = [dict(row=2, source_id='list', kind='fence-gap', platform=platform,
                 application_name='com.example.app', start_ns=1_000_000_000, end_ns=1_220_000_000,
                 threshold_ms=33.3)] if kind == 'fence-gap' else []
    request = _request(manifest, 'list', 'list', native_unit.implementation_identity(), kind=kind, rows=rows)
    request['input_assets'] = [dict(source, cache_directory=str(tmp_path / 'facts'))]
    return native_unit.execute(request)['analysis']


def program(proposal_row):
    return proposal_row['code_changes'][0]['after']


def apply_program(old_ids, new_ids, after):
    """Sequential model: every notification indexes the state the previous left.

    Positions are read exactly as RecyclerView documents them (removals high to
    low, insertions low to high, then single-item moves), so a program that
    reproduces the new list and the real changed positions is behaviourally
    consistent, not just textually plausible.
    """
    current = list(old_ids)
    changed = []
    for line in after.splitlines():
        match = NOTIFY.match(line)
        assert match, line
        assert match.group('adapter') == 'adapter', line
        a, b = int(match.group('a')), int(match.group('b'))
        kind = match.group('kind')
        if kind == 'notifyItemRangeRemoved':
            removed = current[a:a + b]
            assert len(removed) == b and all(x not in new_ids for x in removed), line
            del current[a:a + b]
        elif kind == 'notifyItemRangeInserted':
            assert b >= 1 and a <= len(current), line
            current[a:a] = new_ids[a:a + b]
        elif kind == 'notifyItemMoved':
            assert 0 <= a < len(current) and 0 <= b <= len(current), line
            current.insert(b, current.pop(a))
        else:
            assert 0 <= a and a + b <= len(current), line
            changed.extend(range(a, a + b))
    assert current == list(new_ids), (current, new_ids, after)
    return changed


def expected_changes(old, new):
    """Final positions whose known item changed content; new items are inserted."""
    old_hash = {row['id']: row['bind_sha256'] for row in old}
    return sorted(position for position, row in enumerate(new)
                  if row['id'] in old_hash and old_hash[row['id']] != row['bind_sha256'])


@pytest.mark.parametrize('kind', ['trace', 'fence-gap', 'startup'])
@pytest.mark.parametrize('platform', ['aosp', 'guest'])
def test_multi_range_change_is_computed_not_widened(tmp_path, kind, platform):
    old = items_named([f'item-{n}' for n in range(10)])
    new = deepcopy(old)
    new[1]['bind_sha256'] = sha('changed-1')
    new[2]['bind_sha256'] = sha('changed-2')
    new[7]['bind_sha256'] = sha('changed-7')
    analysis = execute(tmp_path, old=old, new=new, kind=kind, platform=platform)
    p = proposal(analysis, RECIPE)
    assert p['research_level'] == 2, p.get('solution_evidence_reason')
    assert p['solution_evidence_reason'] == READY
    change = p['code_changes'][0]
    assert change['changed_ranges'] == [dict(start=1, count=2), dict(start=7, count=1)]
    assert program(p) == ('adapter.notifyItemRangeChanged(1, 2);\n'
                          'adapter.notifyItemRangeChanged(7, 1);')
    assert apply_program([row['id'] for row in old], [row['id'] for row in new], program(p)) == \
        expected_changes(old, new)
    assert change['before'] == 'adapter.notifyDataSetChanged();'
    assert p['code_change_approved'] is False
    assert p['expected_effect']['estimated_gain_ns'] is None
    assert all(f['primary_conclusion'] == f['hypotheses'][0] for f in findings(analysis))


def test_contract_one_keeps_the_single_range_shape_and_never_widens(tmp_path):
    old = items_named([f'item-{n}' for n in range(8)])
    single = deepcopy(old)
    single[3]['bind_sha256'] = sha('changed-3')
    p = proposal(execute(tmp_path / 'single', old=old, new=single, schema=CONTENT), RECIPE)
    assert p['research_level'] == 2 and p['solution_evidence_reason'] == LEGACY_READY
    assert p['code_changes'][0]['changed_range'] == dict(start=3, count=1, total=8)
    assert program(p) == 'adapter.notifyItemRangeChanged(3, 1);'
    dispersed = deepcopy(old)
    dispersed[2]['bind_sha256'] = sha('changed-2')
    dispersed[6]['bind_sha256'] = sha('changed-6')
    legacy = proposal(execute(tmp_path / 'legacy', old=old, new=dispersed, schema=CONTENT), RECIPE)
    assert legacy['research_level'] == 1
    assert legacy['solution_evidence_reason'] == 'list_no_single_partial_change_range'


@pytest.mark.parametrize('case', ['remove', 'insert', 'move', 'mixed'])
def test_structural_edits_use_identity_not_position(tmp_path, case):
    ids = ['a', 'b', 'c', 'd']
    old = items_named(ids)
    if case == 'remove':
        new = items_named(['a', 'c', 'd'])
        expected = 'adapter.notifyItemRangeRemoved(1, 1);'
    elif case == 'insert':
        new = items_named(['x', 'a', 'b', 'c', 'd'])
        expected = 'adapter.notifyItemRangeInserted(0, 1);'
    elif case == 'move':
        new = items_named(['b', 'a', 'c', 'd'])
        expected = 'adapter.notifyItemMoved(1, 0);'
    else:
        new = items_named(['d', 'a', 'c'])
        expected = 'adapter.notifyItemRangeRemoved(1, 1);\nadapter.notifyItemMoved(2, 0);'
    p = proposal(execute(tmp_path, old=old, new=new), RECIPE)
    assert p['research_level'] == 2, p.get('solution_evidence_reason')
    assert program(p) == expected
    assert apply_program([row['id'] for row in old], [row['id'] for row in new], program(p)) == []
    assert p['code_changes'][0]['payload'] == 'none_full_rebind_of_notified_positions'


def test_structural_and_content_edits_are_ordered_before_final_rebind(tmp_path):
    old = items_named(['a', 'b', 'c', 'd', 'e'])
    new = items_named(['e', 'a', 'c', 'd', 'x'])
    new[2]['bind_sha256'] = sha('changed-c')
    p = proposal(execute(tmp_path, old=old, new=new), RECIPE)
    assert p['research_level'] == 2, p.get('solution_evidence_reason')
    change = p['code_changes'][0]
    lines = program(p).splitlines()
    assert lines[0].startswith('adapter.notifyItemRangeRemoved(')
    assert lines[1].startswith('adapter.notifyItemRangeInserted(')
    assert lines[2].startswith('adapter.notifyItemMoved(')
    assert lines[-1] == 'adapter.notifyItemRangeChanged(2, 1);'
    assert change['operations'] == dict(removed=1, inserted=1, moved=1, changed=1, statements=4)
    assert change['total_old'] == 5 and change['total_new'] == 5
    assert apply_program([row['id'] for row in old], [row['id'] for row in new], program(p)) == \
        expected_changes(old, new)


def test_unrelated_full_refresh_shapes_keep_level_one(tmp_path):
    old = items_named(['a', 'b', 'c', 'd'])
    cases = {
        'duplicate_identity': (old, [dict(id='a', bind_sha256=sha('v-a')),
                                     dict(id='a', bind_sha256=sha('v-b'))], 'list_identity_not_unique'),
        'replaced_identities': (old, items_named(['w', 'x']), 'list_snapshot_identity_replaced'),
        'all_content_changed': (old, [dict(id=r['id'], bind_sha256=sha('other-' + r['id'])) for r in old],
                                'list_change_covers_all_items'),
        'no_change': (old, deepcopy(old), 'list_no_change_detected'),
        'emptied': (old, [], 'list_snapshot_empty'),
        'over_limit': (items_named([f'i{n}' for n in range(4097)]),
                       items_named(['i4096']), 'list_structure_or_snapshot_limit'),
    }
    for name, (before, after, reason) in cases.items():
        p = proposal(execute(tmp_path / name, old=before, new=after), RECIPE)
        assert p['research_level'] == 1, name
        assert p['solution_evidence_reason'] == reason, (name, p['solution_evidence_reason'])


@pytest.mark.parametrize('field,value,reason', [
    ('bind_semantics', 'payload_requires_three_arg_bind', 'list_bind_or_identity_semantics_unknown'),
    ('identity_semantics', 'position_based', 'list_bind_or_identity_semantics_unknown'),
    ('notification_semantics', 'first_layout', 'list_identity_effects_or_generation_unknown'),
    ('publication', 'stale_generation', 'list_identity_effects_or_generation_unknown'),
    ('snapshot_semantics', 'mutable_working_copy', 'list_identity_effects_or_generation_unknown'),
    ('observer_semantics', 'unknown', 'list_identity_effects_or_generation_unknown'),
    ('generation', '', 'list_identity_effects_or_generation_unknown'),
])
def test_first_layout_payload_and_stale_generation_never_promote(tmp_path, field, value, reason):
    old = items_named(['a', 'b', 'c', 'd'])
    new = deepcopy(old)
    new[1]['bind_sha256'] = sha('changed-b')
    p = proposal(execute(tmp_path, old=old, new=new,
                         mutate=lambda contract, _: contract.update({field: value})), RECIPE)
    assert p['research_level'] == 1
    assert p['solution_evidence_reason'] == reason


def test_payload_is_never_emitted_even_when_reviewed_as_discardable(tmp_path):
    old = items_named(['a', 'b', 'c'])
    new = deepcopy(old)
    new[1]['bind_sha256'] = sha('changed-b')
    ready = proposal(execute(tmp_path, old=old, new=new), RECIPE)
    assert ready['research_level'] == 2
    assert 'payload' not in program(ready)
    assert ready['code_changes'][0]['payload'] == 'none_full_rebind_of_notified_positions'


def test_bind_work_outside_the_invalidation_cannot_be_borrowed(tmp_path):
    old = items_named(['a', 'b', 'c'])
    new = deepcopy(old)
    new[1]['bind_sha256'] = sha('changed-b')
    # A long admitted bind that happens after the short invalidation ended: the
    # level-1 diagnosis exists, but no RV work lies inside the invalidate range.
    outside = [('RV onBindViewHolder type=0x1', 1.06, 1.16)]
    p = proposal(execute(tmp_path, old=old, new=new, bind=outside, invalidate=(1.01, 1.05)), RECIPE)
    assert p['research_level'] == 1
    assert p['solution_evidence_reason'] == 'list_bind_create_work_not_core_inside_invalidation'


def test_fragmented_bind_calls_count_as_a_union_and_need_the_shared_threshold(tmp_path):
    old = items_named(['a', 'b', 'c'])
    new = deepcopy(old)
    new[1]['bind_sha256'] = sha('changed-b')
    fragments = [('RV onBindViewHolder type=0x1', 1.02, 1.05),
                 ('RV onCreateViewHolder type=0x1', 1.10, 1.14)]
    union = proposal(execute(tmp_path / 'union', old=old, new=new, bind=fragments), RECIPE)
    assert union['research_level'] == 2
    assert union['impact_basis']['kind'] == 'measured_diagnostic_contribution'
    # Two short RV fragments stay below the shared exact-10% threshold even
    # though the admitted create diagnosis is dominated by an unrelated inflate
    # row inside the same invalidation; the union is never padded.
    tiny = [('RV onBindViewHolder type=0x1', 1.02, 1.025),
            ('RV onCreateViewHolder type=0x1', 1.10, 1.105),
            ('inflate', 1.13, 1.17)]
    weak = proposal(execute(tmp_path / 'weak', old=old, new=new, bind=tiny), RECIPE)
    assert weak['research_level'] == 1
    assert weak['solution_evidence_reason'] == 'list_bind_create_work_not_core_inside_invalidation'


@pytest.mark.parametrize('case', ['dispersed_content', 'alternating_removals'])
def test_program_larger_than_the_reviewed_line_budget_stays_level_one(tmp_path, case):
    if case == 'dispersed_content':
        old = items_named([f'i{n}' for n in range(1100)])
        new = deepcopy(old)
        for n in range(0, 1100, 2):
            new[n]['bind_sha256'] = sha(f'changed-{n}')
    else:
        old = items_named([f'i{n}' for n in range(1100)])
        new = items_named([row['id'] for row in old[::2]])
    p = proposal(execute(tmp_path, old=old, new=new), RECIPE)
    assert p['research_level'] == 1
    assert p['solution_evidence_reason'] == 'list_change_program_too_large'


def test_missing_contract_keeps_level_one_and_preserves_the_original_result(tmp_path):
    old = items_named(['a', 'b', 'c', 'd'])
    new = deepcopy(old)
    new[1]['bind_sha256'] = sha('changed-b')
    with_contract = execute(tmp_path, old=old, new=new)
    without = execute(tmp_path, old=old, new=new, with_context=False)
    assert proposal(without, RECIPE)['research_level'] == 1
    for key in ('metrics', 'groups', 'formal_groups', 'ledgers', 'frame_inventory',
                'impact_attribution', 'jank_detection'):
        assert with_contract.get(key) == without.get(key), key
    for first, second in zip(findings(with_contract), findings(without)):
        for key in ('primary_conclusion', 'hypotheses', 'native_frame_explanations', 'states_ns',
                    'unknown_ns', 'frame_responsibility', 'frame_timeline'):
            assert first.get(key) == second.get(key), key


def test_render_thread_keeps_the_admitted_level_one_decision(tmp_path):
    old = items_named(['a', 'b', 'c', 'd'])
    new = deepcopy(old)
    new[1]['bind_sha256'] = sha('changed-b')
    analysis = execute(tmp_path, old=old, new=new, render=True)
    rows = [p for f in findings(analysis) for p in f.get('native_optimization_proposals', [])
            if p['recipe_id'] == RECIPE]
    # The joint-render investigation admits generic function_load for these
    # synthetic CPU calls; a caller-attested contract cannot supply the missing
    # typed level-1 decision, and this module never invents one.
    assert not rows
    assert any(conclusion.get('root_cause_id') == 'function_load' and
               conclusion.get('root_cause_thread_id') == 101
               for f in findings(analysis) for conclusion in f.get('native_frame_explanations', []))


def generated_cases():
    """Deterministic snapshot pairs whose notifications must reproduce the list."""
    out = []
    seed = 0
    while len(out) < 8 and seed < 200:
        rng = random.Random(seed)
        seed += 1
        current = [f'i{n}' for n in range(12)]
        rng.shuffle(current)
        new = [name for name in current if rng.random() > .25]
        for extra in range(rng.randrange(0, 3)):
            new.insert(rng.randrange(0, len(new) + 1), f'x{seed}-{extra}')
        old_rows = [dict(id=name, bind_sha256=sha(f'{name}-old')) for name in current]
        new_rows = [dict(id=name, bind_sha256=sha(f'{name}-old' if rng.random() > .4 else f'{name}-new'))
                    for name in new]
        if not new_rows or not set(current) & set(new):
            continue
        old_hash = {row['id']: row['bind_sha256'] for row in old_rows}
        changed = [position for position, row in enumerate(new_rows)
                   if old_hash.get(row['id']) != row['bind_sha256']]
        structural = current != new
        if not changed and not structural:
            continue
        if not structural and len(changed) == len(new_rows):
            continue
        out.append(pytest.param(seed, old_rows, new_rows, id=f'seed-{seed}'))
    return out


@pytest.mark.parametrize('seed,old,new', generated_cases())
def test_generated_snapshot_pairs_reproduce_the_new_list(tmp_path, seed, old, new):
    p = proposal(execute(tmp_path, old=old, new=new), RECIPE)
    assert p['research_level'] == 2, (seed, p.get('solution_evidence_reason'))
    changed = apply_program([row['id'] for row in old], [row['id'] for row in new], program(p))
    assert changed == expected_changes(old, new)
    assert p['code_changes'][0]['operations']['statements'] == len(program(p).splitlines())
