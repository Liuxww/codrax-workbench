"""Excel/version intake only. All frame/operation decisions live in C++."""
import hashlib
import json
import os
from pathlib import Path
import time
import tempfile
from uuid import uuid4

from perfsage.vnext.case_identity import from_trace_path
from perfsage.vnext.configuration import _merge
from perfsage.vnext.local_tools import collect, directory_scopes, _index_scope_records
from perfsage.workbench.input_inventory import attach_inventory, auxiliary_kind, shared_directory_kind

from .native import execute
from .workbook import read_janks

IGNORED = {'.git', '.pytest_cache', '.codrax', '.venv', 'venv', '__pycache__',
           'node_modules', 'outputs', 'cache', 'stage-cache', 'trace_cache',
           'trace-parse-cache', 'codrax-workspaces', 'converted-traces', 'codrax-text-traces',
           'log', 'logs'}
FORMATS = {'.sys': 'openharmony_sys', '.ftrace': 'text_ftrace', '.systrace': 'text_ftrace'}


def walk_files(root, cancelled=None):
    """Enumerate directories, but inspect only named StepInfo / hitrace files.

    Structural directories locate captures and centralized StepInfo. Capture
    payload directories are terminal except for hitrace / operation folders;
    log directories are never entered. Unrelated leaves have no Path IO.
    """
    pending = [Path(root)]
    while pending:
        if cancelled and cancelled():
            raise InterruptedError('cancelled during directory discovery')
        directory = pending.pop()
        children, candidates = [], []
        in_hitrace = directory.name.lower() == 'hitrace'
        with os.scandir(directory) as entries:
            for entry in entries:
                if cancelled and cancelled():
                    raise InterruptedError('cancelled during directory discovery')
                name = entry.name.lower()
                if name in IGNORED:
                    continue
                if entry.is_dir(follow_symlinks=False):
                    if in_hitrace:
                        continue
                    if getattr(entry, 'is_junction', lambda: False)():
                        continue
                    if os.name == 'nt' and not hasattr(entry, 'is_junction'):
                        if getattr(entry.stat(follow_symlinks=False), 'st_file_attributes', 0) & 0x400:
                            continue
                    children.append(Path(entry.path))
                    continue
                # Name-only filtering precedes any leaf metadata/path lookup.
                if not (name.endswith('_stepinfo.txt') or
                        (in_hitrace and name.endswith(tuple(FORMATS)))):
                    continue
                path = Path(entry.path)
                if shared_directory_kind(path) != 'operations' and not (
                        in_hitrace and path.suffix.lower() in FORMATS):
                    continue
                if entry.is_file(follow_symlinks=False):
                    candidates.append(path)
        yield from sorted(candidates)
        if any(child.name.lower() == 'hitrace' for child in children):
            children = [child for child in children if
                        child.name.lower() in ('hitrace', 'casesteptime') or
                        auxiliary_kind(child.name) == 'operations']
        pending.extend(reversed(sorted(children)))


def digest(path):
    value = hashlib.sha256()
    with Path(path).open('rb') as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b''):
            value.update(block)
    return value.hexdigest()


def discover(root, side, target_paths, identities, cancelled):
    root = Path(root).resolve()
    entries = []
    for path in walk_files(root, cancelled):
        if cancelled and cancelled():
            raise InterruptedError('cancelled during directory discovery')
        path = path.resolve()
        if shared_directory_kind(path) == 'operations':
            kind = 'operations'
        elif path.suffix.lower() in FORMATS:
            identity = from_trace_path(path)
            if side == 'target' and str(path) not in target_paths:
                continue
            if side == 'baseline' and (not identity or
                    (identity['test_case_name'], identity['test_case_execution_id']) not in identities):
                continue
            kind = 'trace'
        else:
            continue
        entries.append(dict(path=str(path), kind=kind, side=side,
                            selection_root=str(root), root_id=side))
    return attach_inventory(entries)


def match_versions(input_excel, baseline_root, *, target_root=None,
                   library_path=None, tool_dir=None, frame_platform='auto',
                   tool_timeout_seconds=120, config_path=None, cancelled=None,
                   work_dir=None, on_diagnostics=None):
    """Return an in-memory {(target path, frame ID): baseline dict | None}.

    No result/diagnostic files are published. The existing operation-tool
    protocol uses private temporary JSON files, removed on success or failure.
    work_dir optionally selects their parent. on_diagnostics receives a dict
    in memory after successful matching; it is never serialized by the SDK.
    """
    if work_dir is not None:
        Path(work_dir).mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix='codrax-frame-match-', dir=work_dir) as scratch:
        return _match_versions(input_excel, baseline_root, Path(scratch), target_root=target_root,
            library_path=library_path, tool_dir=tool_dir, frame_platform=frame_platform,
            tool_timeout_seconds=tool_timeout_seconds, config_path=config_path,
            cancelled=cancelled, on_diagnostics=on_diagnostics)


def _match_versions(input_excel, baseline_root, work, *, target_root,
                    library_path, tool_dir, frame_platform, tool_timeout_seconds,
                    config_path, cancelled, on_diagnostics):
    started = time.perf_counter()
    if target_root is None:
        raise ValueError('target_root is required: select the shared version root containing Traces and named StepInfo files')
    target_root = Path(target_root).resolve()
    baseline_root = Path(baseline_root).resolve()
    if (target_root is not None and not target_root.is_dir()) or not baseline_root.is_dir():
        raise NotADirectoryError('target_root and baseline_root must be existing directories')
    if frame_platform not in ('auto', 'aosp', 'harmony'):
        raise ValueError('frame_platform must be auto, aosp or harmony')
    targets = read_janks(input_excel, target_root)
    identity_by_path = {}
    for row in targets:
        identity = from_trace_path(row['trace_path'])
        if not identity:
            raise ValueError('cannot identify case/execution; expected <case>_<execution>/hitrace/: ' + row['trace_path'])
        if Path(row['trace_path']).suffix.lower() not in FORMATS:
            raise ValueError('v1 supports native .sys and text .ftrace/.systrace: ' + row['trace_path'])
        identity_by_path[row['trace_path']] = (identity['test_case_name'], identity['test_case_execution_id'])
    identities = set(identity_by_path.values())
    paths = set(identity_by_path)
    entries = discover(target_root, 'target', paths, identities, cancelled)
    entries += discover(baseline_root, 'baseline', paths, identities, cancelled)
    package_root = Path(__file__).resolve().parents[2]
    tools = Path(tool_dir).resolve() if tool_dir else package_root / 'local_tools'
    if not (tools / 'scope_catalog.py').is_file():
        raise FileNotFoundError('operation adapter missing; place existing scope_catalog.py in ' + str(tools))
    library_path = Path(library_path) if library_path else package_root / 'lib' / (
        'codrax_matching.dll' if os.name == 'nt' else 'codrax_matching.dylib' if os.sys.platform == 'darwin' else 'codrax_matching.so')
    default_config = Path(__file__).resolve().parents[1] / 'perfsage' / 'vnext' / 'default_config.json'
    config = json.loads(default_config.read_text('utf-8'))
    native_platform = 'all' if frame_platform == 'auto' else frame_platform
    config.update(frame_platform=native_platform, workers=1)
    config['jank_detection']['mode'] = 'frame_duration'
    if config_path is not None:
        _merge(config, json.loads(Path(config_path).read_text('utf-8-sig')))
    if config['jank_detection'].get('mode') not in ('frame_duration', 'jank_event_sync'):
        raise ValueError('standalone matching requires frame_duration or jank_event_sync detection')
    for name in ('llm', 'codrax', 'trace_streamer', 'trace_conversion', 'io_conversion'):
        config[name] = {'enabled': False}
    sources = []
    for entry in entries:
        if entry['kind'] != 'trace':
            continue
        source = dict(entry)
        source.pop('kind')
        identity = from_trace_path(source['path'])
        source.update(identity)
        context = source.pop('prepared_context')
        source.update(context)
        source.update(source_id=hashlib.sha256((source['side'] + '\0' + source['path']).encode()).hexdigest(),
                      status='observed', business_identity_required=True,
                      format=FORMATS[Path(source['path']).suffix.lower()], platform=native_platform)
        sources.append(source)
    by_path = {s['path']: s for s in sources if s['side'] == 'target'}
    if not paths <= set(by_path):
        raise ValueError('some target Traces were excluded by directory discovery')
    # Same shared-directory preparation order as prepared_metadata.prepare:
    # selected root inventory -> named auxiliary binding -> collect -> exact
    # directory qualification. Do this once before grouping or reading Traces.
    facts = collect(work / 'shared-metadata', sources, 'frame_duration', tool_dir=tools,
                    timeout_seconds=tool_timeout_seconds, workers=1)
    facts['scopes'] = directory_scopes(facts['scopes'], sources)
    status = facts['status']['scope_catalog']
    if status['status'] != 'succeeded' or not facts['scopes']:
        raise RuntimeError('shared-directory operation preparation failed: %s' % status)
    qualified, _ = _index_scope_records({s['source_id']: s for s in sources}, facts['scopes'])
    missing = [dict(side=s['side'], trace_path=s['path'], test_case=s['test_case_name'],
                    execution_id=s['test_case_execution_id'], operation_files=s['operation_files'])
               for s in sources if not qualified[s['source_id']]]
    if missing:
        raise RuntimeError('shared-directory operation catalog missing for case/execution: %s' % missing)
    operation_metadata = dict(schema='codrax-shared-operation-metadata/1',
        scopes=facts['scopes'], status=facts['status'],
        sources=[{k:s[k] for k in ('source_id','side','path','data_directory','operation_files',
                                  'test_case_name','test_case_execution_id')} for s in sources])
    mapping = {(r['trace_path'], str(r['frame_id'])): None for r in targets}
    documents = []
    for group_index, (case, execution_id) in enumerate(sorted(identities)):
        if cancelled and cancelled():
            raise InterruptedError('frame matching cancelled between execution groups')
        group = [s for s in sources if (s['test_case_name'], s['test_case_execution_id']) == (case, execution_id)]
        rows = [r for r in targets if identity_by_path[r['trace_path']] == (case, execution_id)]
        if not any(s['side'] == 'baseline' for s in group):
            if on_diagnostics is not None:
                documents.append(dict(test_case=case, execution_id=execution_id, status='unmatched',
                                      reason='baseline_execution_not_found', targets=rows))
            continue
        group_dir = work / str(group_index)
        group_dir.mkdir()
        for source in group:
            before = Path(source['path']).stat()
            source['sha256'] = digest(source['path'])
            if (before.st_size, before.st_mtime_ns) != (Path(source['path']).stat().st_size, Path(source['path']).stat().st_mtime_ns):
                raise RuntimeError('Trace changed while hashing: ' + source['path'])
        group_scopes = [r for r in facts['scopes'] if
                        (r['test_case_name'], r['test_case_execution_id']) == (case, execution_id)]
        manifest = dict(run_id=group_dir.name, config=config, sources=group, metrics=[],
                        local_scopes=group_scopes, comparison_context={})
        request = dict(schema='native-analysis-unit-request/1', kind='trace', planning_mode='frame_matching',
                       unit_identity='standalone-' + group_dir.name, analysis_fingerprint='standalone-' + uuid4().hex,
                       attempt=uuid4().hex, manifest=manifest, continuation={}, budget_receipt={},
                       input_assets=[dict(s, cache_directory=str(group_dir / s['source_id'])) for s in group],
                       target_janks=[dict(r, source_id=by_path[r['trace_path']]['source_id']) for r in rows])
        document = execute(request, library_path, cancelled)
        document.update(test_case=case, execution_id=execution_id)
        if on_diagnostics is not None:
            documents.append(document)
        for row in document['rows']:
            key = (row['target']['trace_path'], str(row['target']['frame_id']))
            value = row['baseline']
            if value is not None:
                value = dict(value, frame_id=str(value['frame_id']))
            mapping[key] = value
    if on_diagnostics is not None:
        on_diagnostics(dict(schema='codrax-frame-matcher-diagnostics/1',
            elapsed_s=time.perf_counter()-started, target_count=len(targets),
            matched_count=sum(v is not None for v in mapping.values()),
            operation_metadata=operation_metadata, groups=documents))
    return mapping
