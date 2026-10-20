"""Read-only projection of saved evidence for the existing report sections.

Every value in the result of :func:`project_saved_core_evidence` is copied from
a saved native field or from the existing report projection. This module never
reads a Trace, never calls a backend, never re-runs a frame match, never
recomputes a difference and never promotes a research candidate to an
implementation or a proven benefit.

Missing, unsupported or malformed saved fields stay explicit. A missing value
is never rendered as zero, normal or excluded, and an omitted detail row is not
evidence that the population contains nothing.

The projection is bounded: every list has a fixed cap with an explicit
``*_omitted`` counter, so a large saved result cannot create an unbounded report
payload or DOM. Pagination belongs to the report renderer.
"""
import re

SCHEMA = 'saved-core-evidence/1'

# Fixed caps keep the report payload and the resulting DOM bounded.
MAX_TEXT = 512
MAX_ID = 256
MAX_COHORTS = 64
MAX_COHORT_MEMBERS = 32
MAX_POPULATIONS = 64
MAX_UNAVAILABLE = 32
MAX_LIMITATIONS = 16
MAX_UNITS = 64
MAX_SCOPE_RECORDS = 64
MAX_GAP_TOKENS = 32
MAX_SOLUTIONS = 200
MAX_SOLUTION_FRAMES = 4096
MAX_SOLUTION_REFS = 16
MAX_SOLUTION_GAPS = 16
MAX_COMPARABILITY = 64
MAX_DISTINCT_STATUSES = 12
MAX_GENERIC_KEYS = 12

MEASUREMENT_COUNTERS = (
    'eligible_frames', 'observed_frames', 'partial_frames', 'unmeasured_frames',
    'normal_frames', 'anomaly_frames', 'detection_unknown_frames',
    'available_sources', 'unavailable_sources')
DEPTH_COUNTERS = ('eligible', 'examined', 'not_examined', 'supported', 'partial', 'unexplained')
GAP_COLLECTION_COUNTERS = ('cursor', 'matched', 'unrouted', 'invalid', 'omitted', 'not_recorded')
GAP_FACTORS = ('missing_facts', 'missing_relations', 'unsupported_rules', 'budget_limited',
               'conflicting_evidence')
SOLUTION_STATES = ('candidate', 'ready', 'implemented', 'benefit_verified')

# Status/reason tokens are shape-checked so a hosted report cannot receive
# free-form saved text where a machine status is expected.
_TOKEN = re.compile(r'[A-Za-z0-9][A-Za-z0-9_.:/-]{0,63}\Z')
# Path- and credential-shaped text is redacted for the gap collection adjunct.
_PRIVATE = re.compile(
    r'[\\/]|[A-Za-z]:[\\/]|(?:^|[^a-z])(?:token|secret|password|passwd|credential|'
    r'api[_-]?key|bearer|workspace|userprofile|user name|home dir)', re.IGNORECASE)

LIMITATIONS = (
    'read_only_saved_fields_no_trace_access',
    'no_root_cause_or_difference_recomputation',
    'unknown_is_not_zero_normal_or_excluded',
    'research_candidate_is_not_implementation_or_verified_benefit',
    'omitted_detail_rows_do_not_change_saved_populations',
    'scope_level_evidence_gaps_stay_in_immutable_unit_receipts')


def _counter(value):
    """Accept only a real non-negative integer; bool is not a counter."""
    if type(value) is not int or value < 0 or value >= (1 << 63):
        return None
    return value


def _signed_number(value):
    from math import isfinite
    if isinstance(value, bool):
        return None
    if type(value) is int:
        return value if -(1 << 63) <= value < (1 << 63) else None
    if type(value) is float:
        return value if isfinite(value) and -(1 << 63) <= value < (1 << 63) else None
    return None


def _text(value, limit=MAX_TEXT):
    """Bounded printable text; control characters and blanks are rejected."""
    if not isinstance(value, str) or not value:
        return None
    if len(value) > limit:
        return None
    if any(char < ' ' or char == '\x7f' for char in value):
        return None
    return value


def _identity(value):
    """Identifier text: bounded and free of HTML/attribute delimiter characters.

    Saved identities (observation, proposal, unit, run, metric) never need
    markup delimiters, so a hostile identity cannot reach an HTML attribute.
    Free text such as titles keeps those characters and is escaped at the sink.
    """
    value = _text(value, MAX_ID)
    if value is None or any(char in value for char in '<>"\'&`'):
        return None
    return value


def _token(value):
    value = _text(value, 64)
    return value if value is not None and _TOKEN.match(value) else None


def _saved_text(value, limit=MAX_TEXT):
    """Bounded saved free text for the report body.

    Markup characters are kept: the report escapes them at every HTML sink and
    the JSON payload policy escapes them inside the data script. Only control
    characters and over-long values are rejected.
    """
    return _text(value, limit)


def _public_text(value, limit=200):
    """Gap-collection text: shape checked, private-shaped text redacted."""
    value = _text(value, limit)
    if value is None:
        return None
    return 'redacted' if _PRIVATE.search(value) else value


def _row(value):
    return value if isinstance(value, dict) else {}


def _rows(value):
    return value if isinstance(value, list) else []


def _counters(value, fields):
    source = _row(value)
    return {field: _counter(source.get(field)) for field in fields}


# --- measurements -----------------------------------------------------------

def _measurements(result, measurement_view=None):
    """Reuse the existing bilateral measurement projection; never duplicate it.

    Only coverage counters, side coverage status and saved comparability are
    summarised here. Frame/work detail tables stay in the existing overview
    section named by ``detail_section``. When the report already projected the
    measurement block, that saved view is reused instead of projecting twice.
    """
    from .paired_frame_report import project_comparison_measurements
    if isinstance(measurement_view, dict):
        saved = measurement_view or None
    else:
        try:
            saved = project_comparison_measurements(result)
        except (ValueError, KeyError, TypeError, AttributeError):
            return _measurement_unavailable('invalid_saved_comparison_contract')
    if saved is None:
        return _measurement_unavailable('comparison_measurements_not_saved')
    if saved.get('status') == 'unavailable':
        return _measurement_unavailable(saved.get('reason') or 'saved_measurements_unavailable')
    population = _row(saved.get('population'))
    sides = {}
    for side in ('target', 'baseline'):
        native = _row(population.get(side))
        view = _counters(native, MEASUREMENT_COUNTERS)
        view['coverage_status'] = _token(native.get('coverage_status'))
        sides[side] = view
    comparability, omitted = [], 0
    for pair in _rows(saved.get('pair_comparisons')):
        comparability_value = _row(pair).get('comparability')
        if not isinstance(comparability_value, dict):
            continue
        if len(comparability) >= MAX_COMPARABILITY:
            omitted += 1
            continue
        comparability.append(dict(
            comparison_ref=_identity(_row(pair).get('comparison_ref')),
            status=_token(comparability_value.get('status')),
            reasons=[token for token in (_token(item) for item in
                     _rows(comparability_value.get('reasons'))[:8]) if token is not None]))
    statuses = {}
    for measurement in _rows(saved.get('measurements')):
        token = _token(_row(measurement).get('status'))
        if token is None:
            continue
        if token in statuses:
            statuses[token] += 1
        elif len(statuses) < MAX_DISTINCT_STATUSES:
            statuses[token] = 1
    completeness = _counters(saved.get('completeness'), (
        'measurement_rows_omitted', 'source_rows_omitted', 'work_rows_omitted',
        'eligible_pair_comparisons', 'omitted_pair_comparisons', 'pair_reference_ambiguities'))
    native_completeness = _row(saved.get('completeness'))
    for key in ('optional_rows_complete', 'unit_refs_complete', 'population_complete'):
        completeness[key] = native_completeness.get(key) if isinstance(
            native_completeness.get(key), bool) else None
    return dict(status='recorded' if not omitted else 'partial',
                reason=None if not omitted else 'comparability_rows_omitted',
                detail_section='comparison-work-measurements',
                schema=_token(saved.get('schema')),
                native_status=_token(saved.get('status')),
                scope=_token(saved.get('scope')),
                population_aggregation=_token(saved.get('population_aggregation')),
                sides=sides,
                unavailable_sources=_counter(population.get('unavailable_sources')),
                unknown_side_frames=_counter(population.get('unknown_side_frames')),
                pair_comparison_count=len(_rows(saved.get('pair_comparisons'))),
                comparability=comparability,
                comparability_omitted=omitted,
                measurement_status_counts=statuses,
                completeness=completeness)


def _measurement_unavailable(reason):
    """One contract shape for every measurement state; unknown stays unknown."""
    return dict(status='unavailable' if reason not in ('comparison_measurements_not_saved',)
                else 'not_recorded', reason=reason,
                detail_section='comparison-work-measurements',
                schema=None, native_status=None, scope=None, population_aggregation=None,
                sides={}, unavailable_sources=None, unknown_side_frames=None,
                pair_comparison_count=None, comparability=[], comparability_omitted=0,
                measurement_status_counts={}, completeness={})


# --- history ----------------------------------------------------------------

def _history_detail_containers(result):
    """Collect every saved history detail container without choosing a winner."""
    found = []

    def collect(contract):
        if not isinstance(contract, dict):
            return
        detail = contract.get('history_comparison_detail')
        if isinstance(detail, dict):
            found.append(detail)
        children = contract.get('by_metric_kind')
        if isinstance(children, dict):
            for child in children.values():
                if isinstance(child, dict) and isinstance(child.get('history_comparison_detail'), dict):
                    found.append(child['history_comparison_detail'])

    collect(result.get('comparison_contract'))
    for contract in _rows(result.get('case_comparison_contracts')):
        collect(contract)
    return found


def _history_identity(detail):
    """Digest the complete saved JSON, without allocating a second full string.

    A matching snapshot/name/count is not content equivalence. Invalid JSON
    input remains unavailable; repr or an omitted suffix is never an identity.
    """
    import json
    from hashlib import sha256
    digest = sha256()
    try:
        encoder = json.JSONEncoder(sort_keys=True, ensure_ascii=True, allow_nan=False)
        for chunk in encoder.iterencode(detail):
            digest.update(chunk.encode('utf-8'))
    except (TypeError, ValueError, OverflowError, RecursionError):
        return None
    return digest.hexdigest()


def _history_base(status, reason):
    """One contract shape for every history state; no cohort is invented."""
    return dict(status=status, reason=reason, schema=None, snapshot_identity=None,
                input_status=None, selected_runs=[], selected_run_count=None,
                selected_revisions=[], selected_revision_count=None,
                cohorts=[], cohorts_omitted=0, members_omitted=0,
                populations=[], populations_omitted=0, unavailable=[],
                limitations=[], measured_samples=None, normal_samples=None,
                unknown_samples=None, comparable_cohorts=None, partial_cohorts=None,
                invalid_rows=0, rejected_members=0)


def _history(result):
    containers = _history_detail_containers(result)
    if not containers:
        return _history_base('not_recorded', 'frozen_history_detail_not_saved')
    identities = {_history_identity(detail) for detail in containers}
    if None in identities:
        return _history_base('unavailable', 'invalid_saved_history_detail')
    if len(identities) > 1:
        return _history_base('unavailable', 'conflicting_frozen_history_detail')
    detail = containers[0]
    if detail.get('schema') != 'history-comparison-detail/1':
        return _history_base('unavailable', 'unsupported_history_detail_schema')
    if detail.get('causal_claim') is not False:
        # A saved causal claim is not trusted into the report projection.
        return _history_base('unavailable', 'invalid_saved_causal_claim')
    invalid, rejected_members = 0, 0
    # Membership uses the complete frozen selection, not its display prefix.
    selected_runs = {run for run in (_identity(item) for item in
                     _rows(detail.get('selected_runs'))) if run is not None}
    cohorts, cohorts_omitted, members_omitted = [], 0, 0
    for cohort in _rows(detail.get('cohorts')):
        if not isinstance(cohort, dict):
            invalid += 1
            continue
        if len(cohorts) >= MAX_COHORTS:
            cohorts_omitted += 1
            continue
        dimensions = _row(cohort.get('dimensions'))
        scope = _row(dimensions.get('scope'))
        members, member_total = [], len(_rows(cohort.get('members')))
        for member in _rows(cohort.get('members'))[:MAX_COHORT_MEMBERS]:
            member = _row(member)
            run_id = _identity(member.get('run_id'))
            if run_id is None or run_id not in selected_runs:
                rejected_members += 1
                continue
            members.append(dict(run_id=run_id,
                                result_revision=_identity(member.get('result_revision')),
                                metric_id=_identity(member.get('metric_id')),
                                value=_signed_number(member.get('value'))))
        members_omitted += max(0, member_total - MAX_COHORT_MEMBERS)
        cohorts.append(dict(
            cohort_id=_identity(cohort.get('cohort_id')),
            status=_token(cohort.get('status')),
            missing=[token for token in (_token(item) for item in _rows(cohort.get('missing'))[:16])
                     if token is not None],
            dimensions=dict(
                hardware=_identity(dimensions.get('hardware')),
                refresh_policy=_identity(dimensions.get('refresh_policy')),
                refresh_hz=_signed_number(dimensions.get('refresh_hz')),
                side=_token(dimensions.get('side')),
                coverage=_token(dimensions.get('coverage')),
                scope=dict(product=_identity(scope.get('product')),
                           platform=_identity(scope.get('platform')),
                           scenario=_identity(scope.get('scenario'))),
                metric=_history_metric(dimensions.get('metric')),
                sampling=_identity(dimensions.get('sampling'))),
            sample_count=_counter(cohort.get('sample_count')),
            measured_samples=_counter(cohort.get('measured_samples')),
            normal_samples=_counter(cohort.get('normal_samples')),
            unknown_samples=_counter(cohort.get('unknown_samples')),
            denominator_basis=_token(cohort.get('denominator_basis')),
            members=members,
            members_omitted=max(0, member_total - MAX_COHORT_MEMBERS)))
    populations, populations_omitted = [], 0
    for population in _rows(detail.get('populations')):
        if len(populations) >= MAX_POPULATIONS:
            populations_omitted += 1
            continue
        population = _row(population)
        populations.append(dict(
            run_id=_identity(population.get('run_id')),
            result_revision=_identity(population.get('result_revision')),
            frame_population=_generic_counters(population.get('frame_population')),
            coverage=_generic_counters(population.get('coverage'))))
    unavailable = [dict(run_id=_identity(_row(item).get('run_id')),
                        reason=_token(_row(item).get('reason')))
                   for item in _rows(detail.get('unavailable'))[:MAX_UNAVAILABLE]]
    limitations = [token for token in (_token(item) for item in
                   _rows(detail.get('limitations'))[:MAX_LIMITATIONS]) if token is not None]
    partial = bool(invalid or rejected_members or cohorts_omitted or members_omitted or populations_omitted)
    return dict(status='partial' if partial else 'recorded',
                reason=_history_partial_reason(invalid, cohorts_omitted, members_omitted, populations_omitted,
                                               rejected_members),
                schema=_token(detail.get('schema')),
                snapshot_identity=_identity(detail.get('snapshot_identity')),
                input_status=_token(detail.get('input_status')),
                selected_runs=[run for run in (_identity(item) for item in
                               _rows(detail.get('selected_runs'))[:MAX_COHORTS]) if run is not None],
                selected_run_count=len(_rows(detail.get('selected_runs'))),
                selected_revisions=[revision for revision in (_identity(item) for item in
                                   _rows(detail.get('selected_revisions'))[:MAX_COHORTS])
                                   if revision is not None],
                selected_revision_count=len(_rows(detail.get('selected_revisions'))),
                cohorts=cohorts, cohorts_omitted=cohorts_omitted,
                members_omitted=members_omitted,
                populations=populations, populations_omitted=populations_omitted,
                unavailable=unavailable, limitations=limitations,
                measured_samples=_sum_counters(cohorts, 'measured_samples'),
                normal_samples=_sum_counters(cohorts, 'normal_samples'),
                unknown_samples=_sum_counters(cohorts, 'unknown_samples'),
                comparable_cohorts=sum(1 for cohort in cohorts if cohort['status'] == 'comparable'),
                partial_cohorts=sum(1 for cohort in cohorts if cohort['status'] == 'partial'),
                invalid_rows=invalid, rejected_members=rejected_members)


def _history_metric(value):
    # Native definition_rows is [kind, definition_id, revision, unit]. Keep
    # these four coordinates intact; older saved named definitions are explicit.
    if isinstance(value, list) and len(value) == 4:
        return [_identity(item) for item in value]
    if isinstance(value, dict):
        return {key: _identity(value.get(key)) for key in
                ('metric_kind', 'metric_definition_id', 'definition_revision', 'unit')
                if key in value}
    return None


def _history_partial_reason(invalid, cohorts_omitted, members_omitted, populations_omitted,
                            rejected_members=0):
    if invalid:
        return 'invalid_saved_history_rows'
    if cohorts_omitted or members_omitted or populations_omitted:
        return 'saved_history_rows_omitted'
    if rejected_members:
        return 'member_outside_frozen_selection'
    return None


def _generic_counters(value, limit=MAX_GENERIC_KEYS):
    """Copy bounded saved counters and status words; never invent or default one."""
    source = _row(value)
    result = {}
    for key in sorted(source):
        if len(result) >= limit:
            break
        if not isinstance(key, str) or not _TOKEN.match(key):
            continue
        counter = _counter(source[key])
        if counter is not None:
            result[key] = counter
            continue
        token = _token(source[key])
        if token is not None:
            result[key] = token
    return result


def _sum_counters(rows, field):
    """Sum only when every row is recorded; one unknown keeps the total unknown."""
    total = 0
    for row in rows:
        value = row.get(field)
        if value is None:
            return None
        total += value
    return total


# --- responsibility evidence gaps -------------------------------------------

def _responsibility_base(status, reason):
    """One contract shape for every depth state; unknown counters stay unknown."""
    return dict(status=status, reason=reason, schema=None, contract_revision=None,
                native_status=None, native_scopes_omitted=None,
                population_ref={}, counts={key: None for key in DEPTH_COUNTERS},
                count_lower_bounds=_counters({}, DEPTH_COUNTERS), count_unit=None,
                population_coverage={}, normal_population={}, units=[], units_omitted=0,
                unrecorded_units=None, unknown_count_units=None, scopes=[], scopes_omitted=0,
                gap_counts={factor: None for factor in GAP_FACTORS},
                gap_counts_status='not_recorded', scope_records_location=None,
                complete=None, capacity_limited=None, work={}, invalid_rows=0)


def _responsibility(result):
    depth = result.get('analysis_depth_summary')
    work = result.get('work_evidence_summary')
    if not isinstance(depth, dict):
        return _responsibility_base('not_recorded', 'analysis_depth_summary_not_saved')
    if depth.get('schema') != 'analysis-depth-summary/1':
        return _responsibility_base('unavailable', 'unsupported_analysis_depth_schema')
    counts = _row(depth.get('counts'))
    recorded_counts = {key: _counter(counts.get(key)) for key in DEPTH_COUNTERS}
    if any(value is None for value in recorded_counts.values()):
        # One unknown counter makes the whole count view unknown, not zero.
        recorded_counts = {key: None for key in DEPTH_COUNTERS}
    units, invalid, units_omitted = [], 0, 0
    for unit in _rows(depth.get('unit_summaries')):
        if not isinstance(unit, dict):
            invalid += 1
            continue
        if len(units) >= MAX_UNITS:
            units_omitted += 1
            continue
        reference = _row(unit.get('summary_ref'))
        units.append(dict(
            unit_identity=_identity(unit.get('unit_identity')),
            status=_token(unit.get('status')),
            complete=unit.get('complete') if isinstance(unit.get('complete'), bool) else None,
            counts=_counters(unit.get('counts'), DEPTH_COUNTERS),
            normal_population=_generic_counters(unit.get('normal_population'), 6),
            summary_ref=dict(container=_token(reference.get('container')),
                             unit_identity=_identity(reference.get('unit_identity')),
                             fields=[token for token in (_token(item) for item in
                                     _rows(reference.get('fields'))[:4]) if token is not None])))
    # Global reductions keep per-scope records in immutable unit receipts. An
    # absent list means the gap detail is not recorded here, never "no gaps".
    scope_rows = depth.get('scope_records')
    native_status = _token(depth.get('status'))
    native_omitted = _counter(depth.get('omitted_scopes'))
    invalid_omission = 'omitted_scopes' in depth and native_omitted is None
    if invalid_omission:
        invalid += 1
    scopes, scopes_omitted = [], 0
    gap_counts = ({factor: 0 for factor in GAP_FACTORS}
                  if isinstance(scope_rows, list) else {factor: None for factor in GAP_FACTORS})
    gap_counts_status = 'recorded' if isinstance(scope_rows, list) else 'not_recorded'
    for scope in _rows(scope_rows):
        if not isinstance(scope, dict):
            invalid += 1
            continue
        if len(scopes) >= MAX_SCOPE_RECORDS:
            scopes_omitted += 1
            continue
        reference = _row(scope.get('scope_ref'))
        row_gaps = {}
        for factor in GAP_FACTORS:
            tokens = [token for token in (_token(item) for item in _rows(scope.get(factor))[:8])
                      if token is not None]
            row_gaps[factor] = tokens
            gap_counts[factor] += len(tokens)
        scopes.append(dict(
            source_id=_identity(reference.get('source_id')),
            side=_token(reference.get('side')),
            observation_id=_identity(reference.get('observation_id')),
            thread_id=_signed_number(reference.get('thread_id')),
            assessment=_token(scope.get('assessment')),
            examined=scope.get('examined') if isinstance(scope.get('examined'), bool) else None,
            status=_token(scope.get('status')),
            responsibility_paths=[token for token in (_token(item) for item in
                                  _rows(scope.get('responsibility_path_refs'))[:MAX_GAP_TOKENS])
                                  if token is not None],
            fact_refs=[token for token in (_token(item) for item in
                       _rows(scope.get('fact_refs'))[:MAX_GAP_TOKENS]) if token is not None],
            gaps=row_gaps,
            continuation_ref=_identity(scope.get('continuation_ref')),
            stop_reason=_token(scope.get('stop_reason'))))
    work_view = {}
    if isinstance(work, dict):
        work_view = dict(schema=_token(work.get('schema')),
                         storage=_token(work.get('storage')),
                         projection_status=_token(work.get('projection_status')),
                         complete=work.get('complete') if isinstance(work.get('complete'), bool) else None,
                         capacity_limited=work.get('capacity_limited')
                         if isinstance(work.get('capacity_limited'), bool) else None)
    partial = bool(invalid or units_omitted or scopes_omitted or native_omitted
                   or native_status == 'partially_recorded')
    if isinstance(scope_rows, list) and partial:
        gap_counts_status = 'partial'  # retained-detail lower bounds only
    return dict(status='partial' if partial else 'recorded',
                reason=_responsibility_partial_reason(invalid, units_omitted, scopes_omitted,
                                                      native_omitted, native_status),
                schema=_token(depth.get('schema')),
                native_status=native_status, native_scopes_omitted=native_omitted,
                contract_revision=_token(depth.get('contract_revision')),
                population_ref=_generic_counters(depth.get('population_ref'), 8),
                counts=recorded_counts,
                count_lower_bounds=_counters(depth.get('count_lower_bounds'), DEPTH_COUNTERS),
                count_unit=_token(depth.get('count_unit')),
                population_coverage=_generic_counters(depth.get('population_coverage'), 8),
                normal_population=_generic_counters(depth.get('normal_population'), 6),
                units=units, units_omitted=units_omitted,
                unrecorded_units=_counter(depth.get('unrecorded_units')),
                unknown_count_units=_counter(depth.get('unknown_count_units')),
                scopes=scopes, scopes_omitted=scopes_omitted, gap_counts=gap_counts,
                gap_counts_status=gap_counts_status,
                scope_records_location=_token(depth.get('scope_records_location')),
                complete=depth.get('complete') if isinstance(depth.get('complete'), bool) else None,
                capacity_limited=depth.get('capacity_limited')
                if isinstance(depth.get('capacity_limited'), bool) else None,
                work=work_view, invalid_rows=invalid)


def _responsibility_partial_reason(invalid, units_omitted, scopes_omitted,
                                   native_omitted=None, native_status=None):
    if invalid:
        return 'invalid_saved_depth_rows'
    if units_omitted or scopes_omitted:
        return 'saved_depth_rows_omitted'
    if native_omitted:
        return 'saved_scope_records_omitted'
    if native_status == 'partially_recorded':
        return 'native_summary_partially_recorded'
    return None


# --- solution readiness -----------------------------------------------------

def _solution_state(proposal):
    """Three saved advice states only; implementation and benefit are never inferred."""
    status = _token(proposal.get('status'))
    readiness = _token(proposal.get('readiness'))
    if readiness == 'ready_for_implementation' or status == 'proposed':
        return 'ready'
    if status == 'candidate' or readiness == 'conditions_required':
        return 'candidate'
    return 'unrecorded'


def _solution_row(proposal, frame):
    """One saved advice reference.

    Proposal detail (change site, preconditions, verification, risks) already
    renders in the frame card, so this projection keeps the state and the gaps
    only; duplicating the whole proposal here would create a second report view.
    """
    state = _solution_state(proposal)
    conditions = _row(proposal.get('presentation'))
    gaps = [token for token in (_token(item) for item in
            _rows(proposal.get('unresolved_gaps'))[:MAX_SOLUTION_GAPS]) if token is not None]
    impact = _row(proposal.get('impact_basis'))
    return dict(
        state=state,
        status=_token(proposal.get('status')),
        readiness=_token(proposal.get('readiness')),
        research_level=_counter(proposal.get('research_level')),
        target_research_level=_counter(proposal.get('target_research_level')),
        presentation_status=_saved_text(conditions.get('status'), MAX_TEXT),
        presentation_note=_saved_text(conditions.get('note'), MAX_TEXT),
        proposal_id=_identity(proposal.get('proposal_id')),
        recipe_id=_identity(proposal.get('recipe_id')),
        root_cause_id=_identity(proposal.get('root_cause_id')),
        title=_saved_text(proposal.get('title'), MAX_TEXT),
        unresolved_gaps=gaps,
        diagnosis_refs=[token for token in (_token(item) for item in
                        _rows(proposal.get('diagnosis_refs'))[:MAX_SOLUTION_REFS])
                        if token is not None],
        source_content_verified=proposal.get('source_content_verified')
        if isinstance(proposal.get('source_content_verified'), bool) else None,
        device_source_location_verified=proposal.get('device_source_location_verified')
        if isinstance(proposal.get('device_source_location_verified'), bool) else None,
        code_change_approved=proposal.get('code_change_approved')
        if isinstance(proposal.get('code_change_approved'), bool) else None,
        expected_effect_validated=(_row(proposal.get('expected_effect')).get('validated')
                                   if isinstance(_row(proposal.get('expected_effect')).get('validated'), bool)
                                   else None),
        estimated_gain_ns=_signed_number(_row(proposal.get('expected_effect')).get('estimated_gain_ns')),
        impact_basis_observed_ns=_signed_number(impact.get('observed_contribution_ns')),
        impact_accounting=_token(impact.get('accounting')),
        frame_key=_identity(frame.get('frame_key')),
        implemented='not_recorded',
        benefit_verified='not_recorded')


def _solutions(result, frame_items):
    """Group saved advice by readiness; implementation/benefit stay unrecorded."""
    portfolio = _row(result.get('native_optimization_portfolio'))
    scanned = recorded_frames = unrecorded_frames = invalid = 0
    rows, seen, rows_omitted = [], set(), 0
    counts = {'candidate': 0, 'ready': 0, 'unrecorded': 0}
    frames_total = None
    try:
        frames_total = len(frame_items)
    except TypeError:
        frames_total = None
    for item in frame_items:
        if not isinstance(item, dict):
            invalid += 1
            continue
        if scanned >= MAX_SOLUTION_FRAMES:
            break
        scanned += 1
        target = _row(item.get('target'))
        proposals = target.get('optimization_proposals')
        if proposals is None:
            unrecorded_frames += 1
            continue
        if not isinstance(proposals, list):
            invalid += 1
            continue
        recorded_frames += 1
        for proposal in proposals:
            if not isinstance(proposal, dict):
                invalid += 1
                continue
            state = _solution_state(proposal)
            identity = _identity(proposal.get('proposal_id'))
            if identity and identity in seen:
                continue
            if identity:
                seen.add(identity)
            counts[state] += 1
            if len(rows) >= MAX_SOLUTIONS:
                rows_omitted += 1
                continue
            rows.append(_solution_row(proposal, item))
    unscanned = max(0, frames_total - scanned) if frames_total is not None else None
    partial = bool(invalid or rows_omitted or unrecorded_frames or unscanned)
    if frames_total == 0:
        status, reason = 'not_recorded', 'report_has_no_frame_rows'
    elif scanned == 0:
        status, reason = 'not_recorded', 'no_frame_rows_scanned'
    else:
        status = 'partial' if partial else 'recorded'
        reason = _solution_partial_reason(invalid, rows_omitted, unrecorded_frames, unscanned)
    recorded = status != 'not_recorded'
    return dict(status=status, reason=reason, states=list(SOLUTION_STATES),
                counts=dict(candidate=counts['candidate'] if recorded else None,
                            ready=counts['ready'] if recorded else None,
                            implemented=None, benefit_verified=None),
                unrecorded_state_count=counts['unrecorded'] if recorded else None,
                unresolved_states={'implemented': 'not_recorded',
                                   'benefit_verified': 'not_recorded'},
                unresolved_state_reason='no_approved_saved_implementation_or_benefit_field',
                rows=rows, rows_omitted=rows_omitted,
                frames_scanned=scanned, frames_unscanned=unscanned,
                recorded_frames=recorded_frames, unrecorded_frames=unrecorded_frames,
                invalid_rows=invalid, complete=not partial,
                knowledge_revision=_identity(portfolio.get('knowledge_revision')),
                portfolio_schema=_token(portfolio.get('schema')),
                portfolio_group_count=(len(_rows(portfolio.get('groups')))
                                       if isinstance(portfolio.get('groups'), list) else None),
                portfolio_cross_scope_causal_claim=(portfolio.get('cross_scope_causal_claim')
                                                    if isinstance(portfolio.get('cross_scope_causal_claim'), bool)
                                                    else None))


def _solution_partial_reason(invalid, rows_omitted, unrecorded_frames, unscanned):
    if invalid:
        return 'invalid_saved_advice_rows'
    if rows_omitted:
        return 'saved_advice_rows_omitted'
    if unrecorded_frames:
        return 'frames_without_saved_advice_audit'
    if unscanned:
        return 'frames_not_scanned'
    return None


# --- gap collection adjunct -------------------------------------------------

def _gap_collection(status):
    """Show only the already sanitized saved collection state.

    The producer hands over an HTTP-safe subset. This projection is a second,
    independent barrier: unknown keys, path-shaped values and credential-shaped
    values cannot reach the report.
    """
    empty = {field: None for field in GAP_COLLECTION_COUNTERS}
    if status is None:
        return dict(status='not_recorded', reason='gap_collection_status_not_saved',
                    coverage='unknown', counters=empty, state=None, error=None)
    if not isinstance(status, dict):
        return dict(status='unavailable', reason='invalid_gap_collection_status',
                    coverage='unknown', counters=empty, state=None, error=None)
    # Only current producer states (and explicit read failures) are public.
    # Generic identity tokens allow slashes/colons and are not a status contract.
    state = status.get('status')
    if not isinstance(state, str) or state not in (
            'pending', 'collected', 'partial', 'failed', 'not_configured',
            'not_applicable', 'not_recorded', 'unavailable', 'unknown'):
        state = 'unknown'
    return dict(status=state,
                reason=_public_text(status.get('reason')),
                coverage=_public_text(status.get('coverage')) or 'unknown',
                state=state,
                error=_public_text(status.get('error')),
                counters=_counters(status, GAP_COLLECTION_COUNTERS))


# --- entry point ------------------------------------------------------------

def project_saved_core_evidence(result, *, frame_items=(), gap_collection_status=None,
                                measurement_view=None):
    """Project one saved analysis result into the report's evidence section.

    ``result`` is the saved result metadata (same object the report projection
    already received). ``frame_items`` are the already projected report frame
    rows, read only for saved optimization advice. ``measurement_view`` is the
    already projected ``comparison_work_measurements`` block when the report
    built it, so the measurement population is never projected twice.
    ``gap_collection_status`` is the producer-sanitized collection state or
    ``None``; nothing else is read.
    """
    result = result if isinstance(result, dict) else {}
    collection=_gap_collection(gap_collection_status)
    # This is an internal offline ledger, not a request to recapture Trace.
    import logging
    import json
    logging.getLogger(__name__).info('stage=report_gap_collection status=%s counters=%s',
        collection['status'], json.dumps(collection['counters'], separators=(',', ':')))
    return dict(
        schema=SCHEMA,
        source='saved_result_only',
        causal_claim=False,
        measurements=_measurements(
            result, measurement_view if isinstance(measurement_view, dict) else None),
        history=_history(result),
        responsibility=_responsibility(result),
        solutions=_solutions(result, frame_items if frame_items is not None else ()),
        gap_collection=collection,
        limitations=list(LIMITATIONS),
        read_only=True,
        trace_access=False,
        recomputed_root_cause=False,
        recomputed_difference=False)


def attach_to_report(report_data, result, *, frame_items=(), gap_collection_status=None):
    """Attach the projected section to an already built report payload.

    This supplies evidence sections inside existing analysis pages. The retired
    standalone evidence tab is removed; overview statistics stay untouched. The
    report's existing ``comparison_work_measurements`` block is reused when the
    payload already carries it.
    """
    if not isinstance(report_data, dict):
        raise ValueError('report payload must be an object')
    projection = project_saved_core_evidence(
        result, frame_items=frame_items, gap_collection_status=gap_collection_status,
        measurement_view=report_data.get('comparison_work_measurements'))
    layout = report_data.get('report_layout')
    if isinstance(layout, dict):
        pages = layout.get('pages')
        if isinstance(pages, list):
            pages[:] = [name for name in pages if name != 'saved-evidence']
    report_data['saved_core_evidence'] = projection
    return projection
