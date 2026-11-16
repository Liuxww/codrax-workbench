"""Transport saved agent frame comparisons; never infer a frame's cause."""
import json
from pathlib import Path

from perfsage.report_recovery import atomic_json
from .contracts import stable_id

INPUT_SCHEMA = 'codrax-operation-frame-input/1'
OUTPUT_SCHEMA = 'codrax-operation-frame-comparisons/1'


def write_catalog(directory, operations, sources, rows, index, check):
    """Index original fact identities, including embedded baseline references."""
    directory = Path(directory)
    source_map = {s['source_id']: s for s in sources}
    fact_paths = {s['source_id']: s['facts_path'] for s in index}
    line_numbers = {}
    frames, candidates = {}, []

    def add(row, operation_id, facts_path, line, pointer=''):
        if not isinstance(row, dict):
            return None
        source = source_map.get(row.get('source_id'), {})
        identity = row.get('observation_id')
        start, end, thread = (row.get(k) for k in ('start_ns', 'end_ns', 'thread_id'))
        execution = source.get('test_case_execution_id')
        if (not identity or not operation_id or not execution or
                source.get('side') not in ('target', 'baseline') or
                row.get('side') not in (None, source.get('side')) or
                any(type(v) is not int for v in (start, end, thread)) or not 0 <= start < end or thread < 0):
            return None
        value = dict(observation_id=identity, source_id=row['source_id'], side=source['side'],
            operation_id=operation_id, execution_id=execution, thread_id=thread,
            start_ns=start, end_ns=end, facts_path=facts_path, facts_line=line)
        if pointer:
            value['fact_pointer'] = pointer
        previous = frames.get(identity)
        if previous and any(previous[k] != value[k] for k in
                ('source_id', 'side', 'operation_id', 'execution_id', 'thread_id', 'start_ns', 'end_ns')):
            raise ValueError('frame comparison catalog has conflicting observation identity: ' + identity)
        # Prefer a standalone saved record over its paired reference.
        if previous is None or (previous.get('fact_pointer') and not pointer):
            frames[identity] = value
        return identity

    for row in rows:
        check()
        sid = row.get('source_id')
        if sid not in fact_paths:
            continue
        line_numbers[sid] = line_numbers.get(sid, 1) + 1
        line = line_numbers[sid]
        oid = row.get('operation_id')
        target = add(row, oid, fact_paths[sid], line)
        baseline = add(row.get('baseline') or {}, oid, fact_paths[sid], line, '/baseline')
        if target and baseline and frames[target]['side'] == 'target':
            a, b = frames[target], frames[baseline]
            if b['side'] == 'baseline' and a['execution_id'] == b['execution_id']:
                match = row.get('comparison') or {}
                candidates.append(dict(target_observation_id=target, baseline_observation_ids=[baseline],
                    relation='saved_match' if match.get('matched') else 'saved_reference',
                    **({'score': match['score']} if match.get('score') is not None else {})))
    packet = dict(schema=INPUT_SCHEMA, task_id=directory.name,
        operations=[{k: op.get(k) for k in ('operation_id', 'app_name', 'test_scene_name', 'atom_scene_operation')}
                    for op in operations], frames=list(frames.values()), candidate_pairs=candidates)
    path = directory / 'frame-comparison-input.json'
    atomic_json(path, packet, ensure_ascii=False, indent=2)
    return path


def read_results(path, catalog_path, check):
    """Admit explicit saved answers only; malformed rows do not kill summaries."""
    path = Path(path)
    if not path.is_file():
        return [], []
    try:
        packet = json.loads(path.read_text(encoding='utf-8-sig'))
        catalog = json.loads(Path(catalog_path).read_text(encoding='utf-8-sig'))
        if catalog.get('schema') != INPUT_SCHEMA:
            raise ValueError('unknown frame comparison input schema')
        if packet.get('schema') != OUTPUT_SCHEMA or packet.get('task_id') != catalog['task_id']:
            raise ValueError('frame comparison result schema/task identity mismatch')
        if not isinstance(packet.get('comparisons'), list):
            raise ValueError('frame comparison results must be an array')
    except (OSError, ValueError, KeyError, TypeError) as error:
        return [], [dict(step='frame_comparison_results', error=str(error))]
    frames = {r['observation_id']: r for r in catalog['frames']}
    def report_frame(frame):
        # Saved paired references and independent analyses may name the same
        # physical frame differently. Exact source/thread/bounds, never rematch.
        keys = ('source_id', 'side', 'operation_id', 'execution_id', 'thread_id', 'start_ns', 'end_ns')
        aliases = [r['observation_id'] for r in frames.values()
                   if all(r[k] == frame[k] for k in keys)]
        return dict(frame, report_frame_keys=aliases)
    results, errors, seen = [], [], set()
    for position, row in enumerate(packet['comparisons']):
        check()
        try:
            if not isinstance(row, dict):
                raise ValueError('comparison must be an object')
            target = frames.get(row.get('target_observation_id'))
            ids = row.get('candidate_observation_ids')
            if not target or target['side'] != 'target' or row.get('operation_id') != target['operation_id']:
                raise ValueError('unknown target frame or wrong operation/side')
            if not isinstance(ids, list) or not ids or len(set(ids)) != len(ids):
                raise ValueError('comparison must identify distinct baseline candidates')
            for identity in ids:
                base = frames.get(identity)
                if (not base or base['side'] != 'baseline' or
                        any(base[k] != target[k] for k in ('operation_id', 'execution_id'))):
                    raise ValueError('baseline candidate is outside the same execution/operation')
            if row.get('status') not in ('compared', 'inconclusive', 'partial'):
                raise ValueError('unknown frame comparison status')
            answer = row.get('answer_markdown')
            if not isinstance(answer, str) or not answer.strip():
                raise ValueError('frame comparison has no original answer')
            identity = row.get('comparison_id') or stable_id('agent-frame-comparison',
                [catalog['task_id'], target['observation_id'], ids, answer])
            if identity in seen:
                raise ValueError('duplicate frame comparison identity')
            seen.add(identity)
            results.append(dict(row, comparison_id=identity,
                target_frame=report_frame(target), baseline_frames=[report_frame(frames[i]) for i in ids],
                source_task_id=catalog['task_id']))
        except (ValueError, KeyError, TypeError) as error:
            errors.append(dict(step='frame_comparison_results', index=position, error=str(error)))
    return results, errors
