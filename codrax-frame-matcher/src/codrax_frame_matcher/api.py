"""In-memory batch intake. All frame/operation decisions live in C++."""
import hashlib
import json
import os
from pathlib import Path
import time
import tempfile
from concurrent.futures import ThreadPoolExecutor, wait, FIRST_COMPLETED
from threading import Event
from uuid import uuid4

from perfsage.vnext.case_identity import from_trace_path
from perfsage.vnext.configuration import _merge
from perfsage.vnext.local_tools import collect, directory_scopes, _index_scope_records
from perfsage.workbench.input_inventory import attach_inventory, shared_directory_kind
from perfsage.directory_scan import scan_input, DirectoryScanError
from perfsage.vnext.input_formats import IGNORED, IGNORED_FILES

from .native import execute
from .inputs import validate_target_frames

FORMATS = {'.sys': 'openharmony_sys'}


def walk_files(root, cancelled=None):
    """Use master's directory IO and shared intake rules, excluding inode."""
    found=[]
    try:
        scan_input(root,1,cancelled or (lambda:False),lambda *args:None,
            ignored_names=IGNORED|IGNORED_FILES,
            select_leaf=lambda path:shared_directory_kind(path) in ('operations','trace'),
            on_files=lambda rows:found.extend(path for path,_ in rows))
    except DirectoryScanError as error:
        if error.code=='cancelled':
            raise InterruptedError('cancelled during directory discovery') from error
        raise RuntimeError('directory discovery failed (%s): %s' % (error.code,root)) from error
    yield from sorted(found,key=lambda path:path.parts)


def digest(path, cancelled=None):
    value = hashlib.sha256()
    with Path(path).open('rb') as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b''):
            if cancelled and cancelled():
                raise InterruptedError("frame matching cancelled while hashing: " + str(path))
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


def match_versions(target_frames, baseline_root, *, target_root=None, workers=1,
                   library_path=None, tool_dir=None, frame_platform='auto',
                   tool_timeout_seconds=120, config_path=None, cancelled=None,
                   work_dir=None, on_diagnostics=None):
    """Return an in-memory {(target path, frame ID): baseline dict | None}.

    target_frames contains all target Traces as frame dictionaries. workers
    bounds concurrent (case name, execution ID) groups; each group remains whole.
    No result/diagnostic files are published. The existing operation-tool
    protocol uses private temporary JSON files, removed on success or failure.
    work_dir optionally selects their parent. on_diagnostics receives a dict
    in memory after successful matching; it is never serialized by the SDK.
    """
    if type(workers) is not int or not 1 <= workers <= 64:
        raise ValueError('workers must be an integer in 1..64')
    if cancelled and cancelled():
        raise InterruptedError('frame matching cancelled before preparation')
    if work_dir is not None:
        Path(work_dir).mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix='codrax-frame-match-', dir=work_dir) as scratch:
        return _match_versions(target_frames, baseline_root, Path(scratch), target_root=target_root, workers=workers,
            library_path=library_path, tool_dir=tool_dir, frame_platform=frame_platform,
            tool_timeout_seconds=tool_timeout_seconds, config_path=config_path,
            cancelled=cancelled, on_diagnostics=on_diagnostics)


def _match_versions(target_frames, baseline_root, work, *, target_root, workers,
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
    targets = validate_target_frames(target_frames, target_root)
    identity_by_path = {}
    for row in targets:
        identity = from_trace_path(row['trace_path'])
        if not identity:
            raise ValueError('cannot identify case/execution; expected <case>_<execution>/hitrace/: ' + row['trace_path'])
        if shared_directory_kind(row['trace_path']) != 'trace':
            raise ValueError('master shared intake requires a .sys file directly under hitrace/: ' + row['trace_path'])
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
    config['workers'] = 1  # Concurrency belongs to whole execution groups.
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
    grouped_sources = {}
    grouped_rows = {}
    grouped_scopes = {}
    for source in sources:
        key = (source['test_case_name'], source['test_case_execution_id'])
        grouped_sources.setdefault(key, []).append(source)
    for row in targets:
        grouped_rows.setdefault(identity_by_path[row['trace_path']], []).append(row)
    for scope in facts['scopes']:
        key = (scope['test_case_name'], scope['test_case_execution_id'])
        grouped_scopes.setdefault(key, []).append(scope)
    stopped = Event()

    def is_cancelled():
        return stopped.is_set() or bool(cancelled and cancelled())

    def run_group(group_index, case, execution_id):
        if is_cancelled():
            raise InterruptedError('frame matching cancelled between execution groups')
        key = (case, execution_id)
        group = [dict(s) for s in grouped_sources.get(key, [])]
        rows = grouped_rows[key]
        if not any(s['side'] == 'baseline' for s in group):
            return dict(test_case=case, execution_id=execution_id, status='unmatched',
                        reason='baseline_execution_not_found', targets=rows, rows=[])
        group_dir = work / str(group_index)
        group_dir.mkdir()
        for source in group:
            before = Path(source['path']).stat()
            source['sha256'] = digest(source['path'], is_cancelled)
            if (before.st_size, before.st_mtime_ns) != (Path(source['path']).stat().st_size, Path(source['path']).stat().st_mtime_ns):
                raise RuntimeError('Trace changed while hashing: ' + source['path'])
        group_scopes = grouped_scopes.get(key, [])
        manifest = dict(run_id=group_dir.name, config=config, sources=group, metrics=[],
                        local_scopes=group_scopes, comparison_context={})
        request = dict(schema='native-analysis-unit-request/1', kind='trace', planning_mode='frame_matching',
                       unit_identity='standalone-' + group_dir.name, analysis_fingerprint='standalone-' + uuid4().hex,
                       attempt=uuid4().hex, manifest=manifest, continuation={}, budget_receipt={},
                       input_assets=[dict(s, cache_directory=str(group_dir / s['source_id'])) for s in group],
                       target_janks=[dict(r, source_id=by_path[r['trace_path']]['source_id']) for r in rows])
        document = execute(request, library_path, is_cancelled)
        document.update(test_case=case, execution_id=execution_id)
        return document

    def checked_group(index, identity):
        case, execution_id = identity
        try:
            return run_group(index, case, execution_id)
        except InterruptedError:
            raise
        except Exception as error:
            raise RuntimeError('frame matching failed: case=%r execution_id=%r: %s' %
                               (case, execution_id, error)) from error

    def merge_document(document):
        if on_diagnostics is not None:
            documents.append(document)
        for row in document['rows']:
            key = (row['target']['trace_path'], str(row['target']['frame_id']))
            value = row['baseline']
            if value is not None:
                value = dict(value, frame_id=str(value['frame_id']))
            mapping[key] = value

    groups = iter(enumerate(sorted(identities)))
    # Bound both active tasks and queued work. The executor joins all native calls
    # before TemporaryDirectory can clean their files, including on failure.
    with ThreadPoolExecutor(max_workers=min(workers, len(identities)),
                            thread_name_prefix='codrax-frame-match') as pool:
        pending = {}

        def submit_next():
            if is_cancelled():
                raise InterruptedError('frame matching cancelled between execution groups')
            item = next(groups, None)
            if item is not None:
                index, identity = item
                pending[pool.submit(checked_group, index, identity)] = index

        try:
            for _ in range(min(workers, len(identities))):
                submit_next()
            while pending:
                done, _ = wait(pending, timeout=.05, return_when=FIRST_COMPLETED)
                if is_cancelled():
                    raise InterruptedError('frame matching cancelled')
                # Read all completed outcomes before scheduling further work.
                completed = [(future, future.result()) for future in done]
                for future, document in completed:
                    pending.pop(future)
                    merge_document(document)
                for _ in completed:
                    submit_next()
        except BaseException:
            stopped.set()
            for future in pending:
                future.cancel()
            raise
    if on_diagnostics is not None:
        documents.sort(key=lambda document: (document['test_case'], document['execution_id']))
        on_diagnostics(dict(schema='codrax-frame-matcher-diagnostics/1',
            elapsed_s=time.perf_counter()-started, target_count=len(targets),
            matched_count=sum(v is not None for v in mapping.values()),
            operation_metadata=operation_metadata, groups=documents))
    return mapping
