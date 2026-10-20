"""Knowledge coverage matrix: loader and static cross-check.

A17/K01. The matrix is *data* (``knowledge_coverage_matrix.json``); this module
only loads it and checks that it still matches the actual knowledge and code
inventory, so coverage drift fails loudly instead of silently rotting.

It never classifies root causes, queries a Trace or changes analysis results.
Reads are bounded to the few declared metadata files; the Trace hot path is not
involved.
"""
from __future__ import annotations

import copy
import hashlib
import json
import re
from pathlib import Path

SCHEMA = 'knowledge-coverage-matrix/1'
MATRIX_FILE = 'knowledge_coverage_matrix.json'
MAX_READ_BYTES = 2 * 1024 * 1024

# Identity remaps applied by native/decision_projection.cpp::conclusion_mechanism.
# They are real producer ids (a recipe may reference them) but are not enumerated
# in a table, so they are declared here and each literal is verified in that file.
IDENTITY_ALIASES = (
    'gc_pause', 'shader_compile', 'phase_function_load', 'rare_function_load',
    'java_monitor', 'art_runtime_lock', 'mixed_java_locks',
)

RUNTIME_STATUS = ('production', 'offline_tool', 'test_only', 'doc_only',
                  'none', 'generated_output', 'broken_consumer')
GAP_ID = re.compile(r'^GAP\.(RP\d{2}|X-[A-Z0-9-]+)\.[a-z0-9-]+$')
TOPIC_ID = re.compile(r'^(RP\d{2}|X-[A-Z0-9-]+)$')


class CoverageError(RuntimeError):
    """Raised when the matrix data itself cannot be loaded."""


def repo_root(start=None):
    """Return the repository root (the directory that owns ``native/``)."""
    path = Path(start) if start else Path(__file__).resolve()
    for candidate in [path, *path.parents]:
        if (candidate / 'native' / 'unit_optimization_knowledge.cpp').is_file():
            return candidate
    raise CoverageError('repository root with native/ not found')


def matrix_path(root=None):
    return Path(root) / 'src/perfsage/knowledge' / MATRIX_FILE if root else Path(__file__).with_name(MATRIX_FILE)


def load(root=None):
    """Load the matrix data. Raises CoverageError on unreadable/invalid JSON."""
    path = matrix_path(Path(root) if root else None)
    try:
        raw = path.read_bytes()
    except OSError as error:
        raise CoverageError('coverage matrix unreadable: %s (%s)' % (path, error))
    if len(raw) > MAX_READ_BYTES:
        raise CoverageError('coverage matrix exceeds the metadata read bound')
    try:
        data = json.loads(raw.decode('utf-8'))
    except ValueError as error:
        raise CoverageError('coverage matrix is not valid JSON: %s' % error)
    if data.get('schema') != SCHEMA:
        raise CoverageError('unexpected schema: %r' % data.get('schema'))
    return data


def artifacts(matrix=None, root=None):
    """Explicit asset inventory, including the separately versioned review intake.

    The raw K01 matrix remains the frozen R00 prerequisite. This single declared
    supplement has its own admission snapshot; scanning a JSON file never
    registers it automatically. Duplicate declarations still fail validation.
    """
    data = matrix if matrix is not None else load(root)
    return copy.deepcopy(list(data.get('artifacts') or []) + [dict(
        path='src/perfsage/knowledge/reviewed_research_intake.json',
        kind='reviewed_research_intake', schema='reviewed-research-intake/1',
        registration_revision='reviewed-research-intake/1', runtime_status='offline_tool',
        consumers=[dict(path='src/perfsage/knowledge/reviewed_research.py',
                        symbol='reviewed_research_intake.json')],
        note='Independent research admission metadata; no runtime rule activation',
    )])


def _read(root, relative):
    path = Path(root) / relative
    try:
        raw = path.read_bytes()
    except OSError as error:
        raise CoverageError('metadata file unreadable: %s (%s)' % (relative, error))
    if len(raw) > MAX_READ_BYTES:
        raise CoverageError('metadata file exceeds the read bound: %s' % relative)
    return raw.decode('utf-8', 'replace')


def _segment(text, start, end='\n};'):
    begin = text.find(start)
    if begin < 0:
        raise CoverageError('anchor not found: %s' % start)
    stop = text.find(end, begin)
    if stop < 0:
        raise CoverageError('anchor end not found after: %s' % start)
    return text[begin:stop]


def _parse_recipes(root):
    text = _segment(_read(root, 'native/unit_optimization_knowledge.cpp'), 'const Recipe recipes[]={')
    rows = re.findall(r'\{"([a-z_0-9]+)","([a-z_0-9,]+)","([A-Z0-9.,]+)",', text)
    return {rid: dict(mechanisms=[m for m in mechs.split(',') if m],
                      patterns=[p for p in pats.split(',') if p]) for rid, mechs, pats in rows}


def _parse_producers(root):
    session = _segment(_read(root, 'native/analysis_session.cpp'), 'const char* mechanism_names[]={', '};')
    canonical = set(re.findall(r'"([a-z_]+)"', session))
    supplementary = _read(root, 'native/unit_supplementary_explanations.cpp')
    rules = set(re.findall(r'^    \{"([a-z_0-9]+)", "', _segment(supplementary, 'const Rule rules[] = {'), re.M))
    definitions = set(re.findall(r'\{W::[a-z_]+,"([a-z_0-9]+)",',
                                 _segment(supplementary, 'static const Definition definitions[]={', '\n  };')))
    work_rules = set(re.findall(r'^    \{"([a-z_0-9]+)", "',
                                _segment(supplementary, 'const std::vector<WorkRule> work_rules = {'), re.M))
    labels = set(re.findall(r'^    \{"([a-z_0-9]+)", "[^"]+"\}',
                            _segment(supplementary, 'const std::map<std::string, std::string> blocker_labels = {'), re.M))
    titles = set(re.findall(r'^    \{"([a-z_0-9]+)", "[^"]+"\}',
                            _segment(supplementary, 'const std::map<std::string, std::string> work_titles = {'), re.M))
    baseline = json.loads(_read(root, 'src/perfsage/knowledge/public_mechanism_baseline.json'))
    public = {row['id'] for row in baseline.get('mechanisms', [])}
    projection = _read(root, 'native/decision_projection.cpp')
    aliases = {alias for alias in IDENTITY_ALIASES if '"%s"' % alias in projection}
    return dict(canonical=canonical, rules=rules, definitions=definitions, work_rules=work_rules,
                labels=labels, titles=titles, public=public, aliases=aliases,
                all=canonical | rules | definitions | work_rules | labels | titles | public | aliases)


def _parse_adapters(root):
    text = _read(root, 'native/unit_optimization_evidence.cpp')
    return set(re.findall(r'recipe=="([a-z_]+)"', text)) | {'forced_sync_disable'}


def _parse_pattern_codes(root, doc):
    text = _read(root, doc)
    return set(re.findall(r'P\d{2}\.\d{2}', text))


def _parse_knowledge_files(root):
    directory = Path(root) / 'src/perfsage/knowledge'
    return {'src/perfsage/knowledge/' + path.name for path in sorted(directory.glob('*.json'))}


def _baseline_digest(root, relative):
    value = json.loads(_read(root, relative))
    raw = json.dumps(value, sort_keys=True, separators=(',', ':'), ensure_ascii=False, allow_nan=False).encode()
    return hashlib.sha256(raw).hexdigest()


def _consumer_symbol_present(root, consumer):
    path = Path(root) / consumer['path']
    if not path.is_file():
        return 'consumer file missing: %s' % consumer['path']
    symbol = consumer.get('symbol') or ''
    if symbol and symbol not in _read(root, consumer['path']):
        return 'consumer symbol %r not found in %s' % (symbol, consumer['path'])
    return None


def validate(root=None, matrix=None):
    """Return a list of coverage problems. Empty list means the matrix matches.

    Every check is a static metadata/identity check. It never runs analysis.
    """
    root = repo_root(root)
    data = matrix if matrix is not None else load(root)
    problems = []

    if data.get('schema') != SCHEMA:
        problems.append('schema is not %s' % SCHEMA)
    if not data.get('revision'):
        problems.append('revision missing')
    vocabulary = data.get('vocabulary') or {}

    def allowed(name):
        return set(vocabulary.get(name) or [])

    # --- knowledge artifacts: every packaged JSON has exactly one entry --------
    declared = {}
    for artifact in artifacts(data):
        path = artifact.get('path', '')
        if path in declared:
            problems.append('artifact declared twice: %s' % path)
        declared[path] = artifact
    for path in _parse_knowledge_files(root):
        if path.endswith('/' + MATRIX_FILE):
            continue  # the matrix is the index itself, not a knowledge artifact
        if path not in declared:
            problems.append('knowledge artifact not registered in matrix: %s' % path)
    for path, artifact in declared.items():
        if not (Path(root) / path).is_file():
            problems.append('artifact path does not exist: %s' % path)
        status = artifact.get('runtime_status')
        if status not in RUNTIME_STATUS:
            problems.append('artifact %s has unknown runtime_status %r' % (path, status))
        consumers = artifact.get('consumers') or []
        for consumer in consumers:
            message = _consumer_symbol_present(root, consumer)
            if message:
                problems.append('artifact %s: %s' % (path, message))
        if status in ('production', 'broken_consumer') and not consumers:
            problems.append('artifact %s claims %s without a consumer' % (path, status))

    # --- producer coverage: every produced id has exactly one owner -----------
    producers = _parse_producers(root)
    recipes = _parse_recipes(root)
    axes = data.get('axes') or {}
    matrix_recipes = {row['id']: row for row in axes.get('recipes') or []}
    stage = {row['id'] for row in axes.get('stage_mechanisms') or []}
    uncovered = {}
    for row in axes.get('uncovered_mechanisms') or []:
        if row.get('id') in uncovered:
            problems.append('uncovered mechanism declared twice: %s' % row.get('id'))
        uncovered[row.get('id')] = row
    extra_ids = {row.get('id') for row in axes.get('code_emitted_extra_ids') or []}
    for row in axes.get('code_emitted_extra_ids') or []:
        text = _read(root, row['evidence'])
        if row['literal'] not in text:
            problems.append('code_emitted_extra_id %s not found in %s' % (row['id'], row['evidence']))
    producer_ids = producers['all'] | extra_ids

    if set(matrix_recipes) != set(recipes):
        problems += ['recipe in code but not in matrix: %s' % rid for rid in sorted(set(recipes) - set(matrix_recipes))]
        problems += ['recipe in matrix but not in code: %s' % rid for rid in sorted(set(matrix_recipes) - set(recipes))]
    for rid, parsed in recipes.items():
        row = matrix_recipes.get(rid)
        if not row:
            continue
        if list(row.get('mechanisms') or []) != parsed['mechanisms']:
            problems.append('recipe %s mechanisms differ from source' % rid)
        if list(row.get('patterns') or []) != parsed['patterns']:
            problems.append('recipe %s patterns differ from source' % rid)
        for mechanism in parsed['mechanisms']:
            if mechanism not in producer_ids:
                problems.append('recipe %s references unknown mechanism %s' % (rid, mechanism))

    adapters = _parse_adapters(root)
    declared_adapters = {rid for rid, row in matrix_recipes.items() if row.get('l2_adapter')}
    if adapters != declared_adapters:
        problems.append('L2 adapter set differs: code=%s matrix=%s'
                        % (sorted(adapters), sorted(declared_adapters)))

    stage_role = {row['id']: row.get('proposal_role') for row in axes.get('stage_mechanisms') or []}
    covered = {mechanism for row in matrix_recipes.values() for mechanism in row['mechanisms']}
    # A stage mechanism with proposal_role=1 is excluded from proposals by the
    # advisor, so it must not be recipe-covered; role 0 stage mechanisms are
    # ordinary proposal mechanisms and may be.
    conflicts = (covered & set(uncovered)) | (stage & set(uncovered))
    conflicts |= {mechanism for mechanism in covered & stage if stage_role.get(mechanism) == 1}
    for mechanism in sorted(conflicts):
        problems.append('mechanism %s has a conflicting owner (recipe/stage/uncovered)' % mechanism)
    for mechanism in sorted(producer_ids - covered - stage - set(uncovered)):
        problems.append('produced mechanism has no owner in matrix: %s' % mechanism)
    for mechanism in sorted((covered | stage | set(uncovered)) - producer_ids):
        problems.append('matrix declares an id no producer emits: %s' % mechanism)
    for mechanism, row in uncovered.items():
        if row.get('kind') not in allowed('gap_kind'):
            problems.append('uncovered %s has unknown kind %r' % (mechanism, row.get('kind')))
    for row in axes.get('stage_mechanisms') or []:
        if row.get('proposal_role') not in (0, 1):
            problems.append('stage mechanism %s has invalid proposal_role' % row.get('id'))

    # --- pattern catalog ------------------------------------------------------
    catalogue = data.get('baselines', {}).get('pattern_catalog', {})
    codes = _parse_pattern_codes(root, catalogue.get('doc', ''))
    if len(codes) != catalogue.get('count'):
        problems.append('pattern catalog count mismatch: doc=%d declared=%s'
                        % (len(codes), catalogue.get('count')))
    for row in matrix_recipes.values():
        for code in row['patterns']:
            if code not in codes:
                problems.append('recipe %s uses unknown pattern %s' % (row['id'], code))
    catalog_flag = catalogue.get('consumed_by_code')
    if catalog_flag is not False:
        problems.append('pattern catalog is documented as consumed by code; update the matrix if that changed')

    # --- baselines ------------------------------------------------------------
    baseline = data.get('baselines', {}).get('public_mechanism_baseline', {})
    digest = _baseline_digest(root, baseline.get('file', 'src/perfsage/knowledge/public_mechanism_baseline.json'))
    if digest != baseline.get('canonical_json_sha256'):
        problems.append('public mechanism baseline canonical digest changed: %s' % digest)
    kernel = _read(root, 'native/public_mechanisms.cpp')
    if digest not in kernel:
        problems.append('compiled kernel baseline digest differs from the knowledge file')
    recipe_revision = data.get('baselines', {}).get('recipe_knowledge', {}).get('revision', '')
    if ('"%s"' % recipe_revision) not in _read(root, 'native/unit_optimization_knowledge.h'):
        problems.append('recipe knowledge revision differs from native header')

    # --- topics ---------------------------------------------------------------
    topics = data.get('topics') or []
    seen = set()
    gaps = {gap.get('id'): gap for gap in data.get('gaps') or []}
    if len(gaps) != len({gap.get('id') for gap in data.get('gaps') or []}):
        problems.append('gap ids are not unique')
    research_ids = {'RP%02d' % index for index in range(1, 33)}
    for topic in topics:
        tid = topic.get('id', '')
        if tid in seen:
            problems.append('topic declared twice: %s' % tid)
        seen.add(tid)
        if not TOPIC_ID.match(tid):
            problems.append('topic id is not stable: %r' % tid)
        status = topic.get('status') or {}
        for axis, name in (('research', 'research'), ('observability', 'observability'),
                           ('verification', 'verification')):
            value = (status.get(name) or {}).get('state') if isinstance(status.get(name), dict) else status.get(name)
            if value not in allowed(axis):
                problems.append('topic %s has unknown %s state %r' % (tid, name, value))
        for axis in ('analysis', 'action'):
            state = (status.get(axis) or {}).get('state')
            if state not in allowed(axis + '_state'):
                problems.append('topic %s has unknown %s state %r' % (tid, axis, state))
        if status.get('observability') == 'unobservable_private' and not [
                gap for gap in topic.get('gaps') or []
                if gaps.get(gap, {}).get('kind') == 'unobservable_private']:
            problems.append('topic %s claims unobservable without an unobservable gap' % tid)
        if status.get('action', {}).get('state') in ('wired_solution', 'wired_proposal') and not (
                topic.get('recipes') or (status.get('action') or {}).get('refs')):
            problems.append('topic %s claims wired action without a recipe or code reference' % tid)
        for doc in topic.get('docs') or []:
            if not (Path(root) / doc).is_file():
                problems.append('topic %s references missing document %s' % (tid, doc))
        for reference in topic.get('code') or []:
            source = reference.split('::')[0]
            if not (Path(root) / source).exists():
                problems.append('topic %s references missing code %s' % (tid, source))
        for reference in (topic.get('recipes') or []):
            if reference not in matrix_recipes:
                problems.append('topic %s references unknown recipe %s' % (tid, reference))
        for reference in (topic.get('mechanisms') or []) + (topic.get('rules') or []):
            if reference not in producer_ids:
                problems.append('topic %s references unknown mechanism %s' % (tid, reference))
        for gap_id in topic.get('gaps') or []:
            gap = gaps.get(gap_id)
            if not gap:
                problems.append('topic %s references unknown gap %s' % (tid, gap_id))
            elif gap.get('topic') != tid:
                problems.append('gap %s belongs to %s but is referenced by %s' % (gap_id, gap.get('topic'), tid))
        if not (topic.get('gaps') or []):
            problems.append('topic %s has no gap and no explicit boundary' % tid)
        if topic.get('foundation'):
            known = {row['id'] for row in axes.get('foundation_topics') or []}
            for prefix in topic['foundation']:
                if prefix not in known:
                    problems.append('topic %s references unknown foundation topic %s' % (tid, prefix))
    for missing in sorted(research_ids - seen):
        problems.append('research topic missing from matrix: %s' % missing)

    for gap_id, gap in gaps.items():
        if not GAP_ID.match(gap_id or ''):
            problems.append('gap id is not stable: %r' % gap_id)
        if gap.get('kind') not in allowed('gap_kind'):
            problems.append('gap %s has unknown kind %r' % (gap_id, gap.get('kind')))
        if gap.get('state') not in allowed('gap_state'):
            problems.append('gap %s has unknown state %r' % (gap_id, gap.get('state')))
        if gap.get('topic') not in seen:
            problems.append('gap %s references unknown topic %s' % (gap_id, gap.get('topic')))
        if gap.get('state') == 'open' and not gap.get('required_facts') and gap.get('kind') not in (
                'unobservable_private', 'design_boundary'):
            problems.append('open gap %s lists no required facts' % gap_id)

    # canonical mechanisms must be reachable from at least one topic, or be
    # explicitly declared as an uncovered mechanism
    referenced = set()
    for topic in topics:
        referenced |= set(topic.get('mechanisms') or []) | set(topic.get('rules') or [])
    for mechanism in sorted(producers['canonical'] - referenced - set(uncovered)):
        problems.append('canonical mechanism has no topic: %s' % mechanism)
    return problems


def summary(matrix=None, root=None):
    """Small deterministic summary used by tests and the handoff."""
    data = matrix if matrix is not None else load(root)
    topics = data.get('topics') or []
    gaps = data.get('gaps') or []
    status = {'research': {}, 'observability': {}, 'analysis': {}, 'action': {}, 'verification': {}}
    for topic in topics:
        row = topic.get('status') or {}
        status['research'][row.get('research')] = status['research'].get(row.get('research'), 0) + 1
        status['observability'][row.get('observability')] = status['observability'].get(row.get('observability'), 0) + 1
        for axis in ('analysis', 'action', 'verification'):
            state = (row.get(axis) or {}).get('state')
            status[axis][state] = status[axis].get(state, 0) + 1
    return dict(
        revision=data.get('revision'),
        topics=len(topics),
        research_topics=sum(1 for topic in topics if (topic.get('id') or '').startswith('RP')),
        cross_topics=sum(1 for topic in topics if (topic.get('id') or '').startswith('X-')),
        gaps=len(gaps),
        open_gaps=sum(1 for gap in gaps if gap.get('state') == 'open'),
        recipes=len((data.get('axes') or {}).get('recipes') or []),
        uncovered_mechanisms=len((data.get('axes') or {}).get('uncovered_mechanisms') or []),
        stage_mechanisms=len((data.get('axes') or {}).get('stage_mechanisms') or []),
        artifacts=len(artifacts(data)),
        supplement_revision='reviewed-research-intake/1',
        by_state=status,
    )
