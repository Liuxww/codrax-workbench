"""Build Fence-only docs in the isolated acceptance snapshot.

The shared working tree contains other tasks' docs. This script copies only the
M2 Fence sections (contracts/migration) and applies only the Fence class changes
to the HEAD UML model; it never copies external class entries.
"""
import json
from pathlib import Path

ROOT = Path(r'F:\Pythonproject\PerfSage')
SNAP = ROOT / 'fence-m2-acceptance' / 'source'


def split_at(text, marker):
    index = text.index(marker)
    return text[:index]


def prepend_sections(target, source, stop_marker):
    base = target.read_text(encoding='utf-8')
    current = source.read_text(encoding='utf-8')
    prefix = split_at(current, stop_marker)
    title, _, body = prefix.partition('\n')
    base_title, _, base_body = base.partition('\n')
    assert base_title.startswith('# '), base_title
    target.write_text(base_title + '\n' + body.rstrip() + '\n\n' + base_body,
                      encoding='utf-8')


prepend_sections(SNAP / 'docs/architecture-v1/contracts.md',
                 ROOT / 'docs/architecture-v1/contracts.md',
                 '## 2026-10-20 M2 Buffer 账本接线（diagnose-only）')
prepend_sections(SNAP / 'docs/architecture-v1/migration.md',
                 ROOT / 'docs/architecture-v1/migration.md',
                 '## 2026-10-20 Fence M2 提交关联与截断修正')

model_path = SNAP / 'docs/architecture-v1/uml-model.json'
model = json.loads(model_path.read_text(encoding='utf-8'))
classes = model['classes']

buffer = classes['BufferDependencyIndex']
buffer['implementation'] = (
    'native/unit_buffer_dependencies.h/.cpp; source-local borrowed resource markers owned by '
    'UnitQueryPort, reuses existing budgeted dependency graphs; M2 diagnose ledger consumes the '
    'generation window accessor')
for member in [
    'buffer_lifecycle(start, end, limit, control): source-stable acquire/release generation window facts; strict half-open bounds; release is resource return, never display end',
    'lifecycle index derived lazily on the first diagnose query only; cancellable with no partial publication; exact unique eligible/omitted rows; per-resource bounded lookup instead of a flat release rescan',
    'resource/submission identities carry the analysis source namespace; layer anchor and identity stay candidate/unavailable without thread lifecycle proof',
    'previous_release_ns / prior_generation_unresolved: source-wide submit lower-bound evidence derived from the whole index; unchanged by window slices or row truncation',
    'M2 ledger composition: plan_scopes caches one read-only index per source for the whole planning call (owned and destroyed by that call, off never constructs it); investigation may separately keep its own lazy per-source index',
    'actual window cost O(resources * log(generations per resource) + emitted rows); 128-row truncation is reported in truncated_scopes, never treated as absent events',
]:
    if member not in buffer['members']:
        buffer['members'].append(member)

content = classes['ContentPathIndex']
members = content['members']
old_match = next(item for item in members if item.startswith('match_fence_window('))
new_match = (
    'match_fence_window(frames, start, end, harmony, control): strict predecessor Fence bracket '
    'through final Fence.end; exact identities and typed frame bounds; read-only endpoint_facts '
    '(adjacent, serial-continuous, both serials) admits a single wait-return gap only for a proven '
    'adjacent pair; explicit gaps')
members[members.index(old_match)] = new_match
for member in [
    'flush_candidates(queue, sequence, start, end, limit, control): exact source-wide flush count plus bounded earliest rows; a submit candidate proof, never a window-local uniqueness or display verdict',
    'commit_facts(start, end, limit, control): lazy start+max-end interval index over collected CommitLayers; batch/vsync/now/size/Names/zorder, scan receipt rows_examined/index_rows; names are candidates, layer_identity_complete stays false; truncation or missing fields never prove a layer unchanged',
]:
    if member not in members:
        members.append(member)

frames = classes['FramePresentationIndex']
frames['implementation'] = (
    'native/unit_presentation.h/.cpp; borrowed compact Perfetto SQLite FrameTimeline facts; '
    'instance presentation validation, operation visibility unresolved; M2 diagnose ledger '
    'projects rows, never an association verdict; one lazy start+max-end interval index per '
    'source; diagnose ledger also borrows one time-sorted Trace present-signal scan per source '
    '(no display clock inferred)')
for member in [
    'window_index(control): lazy start-sorted rows + max-end tree; interval query keeps long/open spans that start before the window; never rescans out-of-window rows per window',
    'window_facts(start, end, source, limit, control): actual/expected rows with ref containing source + actual|expected + row id, raw tokens/time/domain/layer candidates, duplicate token+layer stays ambiguous, scan receipt rows_examined/index_rows; presentation_claim and delivery_eligible false',
]:
    if member not in frames['members']:
        frames['members'].insert(frames['members'].index(
            'preserve application ready / display actual end / expected work boundaries'), member)

model_path.write_text(json.dumps(model, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
print('snapshot docs written')
