import hashlib
import json
import subprocess
from pathlib import Path

root = Path(r'F:\Pythonproject\PerfSage')
snap = root / 'fence-m2-acceptance' / 'source'
head = subprocess.check_output(['git', 'rev-parse', 'HEAD'], cwd=root, text=True).strip()

files = [
    'native/analysis_unit_contract.h',
    'native/unit_buffer_dependencies.cpp',
    'native/unit_buffer_dependencies.h',
    'native/unit_content_paths.cpp',
    'native/unit_content_paths.h',
    'native/unit_population.cpp',
    'native/unit_presentation.cpp',
    'native/unit_presentation.h',
    'native/unit_presentation_ledger.cpp',
    'native/unit_presentation_ledger.h',
    'native/unit_scopes.cpp',
    'src/perfsage/vnext/build_native.py',
    'src/perfsage/vnext/run_admission.py',
    'tests/native_analysis_dependencies_smoke.cpp',
    'tests/native_content_paths.cpp',
    'tests/native_requested_profile_smoke.cpp',
    'tests/test_native_fence_gap_endpoints.py',
    'tests/test_native_parallel_1_sources_scopes.py',
    'tests/test_native_presentation_ledger_m2.py',
    'docs/architecture-v1/contracts.md',
    'docs/architecture-v1/migration.md',
    'docs/architecture-v1/uml-model.json',
    'docs/architecture-v1/04-kernel.dot',
    'docs/architecture-v1/04-kernel.puml',
    'docs/architecture-v1/04-kernel.svg',
    'docs/fence-window-presentation-ledger-interface.md',
    'docs/fence-window-presentation-ledger-plan.md',
    'docs/fence-window-presentation-ledger-review-plan.md',
]
entries = []
for rel in files:
    path = snap / rel
    assert path.is_file(), rel
    try:
        original = subprocess.check_output(['git', 'show', f'HEAD:{rel}'], cwd=root)
        status = 'modified' if original != path.read_bytes() else 'unchanged'
    except subprocess.CalledProcessError:
        status = 'added'
    entries.append({'path': rel, 'status': status,
                    'sha256': hashlib.sha256(path.read_bytes()).hexdigest()})

# Anything in source that is not a HEAD path and not in the explicit whitelist is
# an unexpected copy. Compare only top-level dirs we touched to keep it fast.
head_paths = set(subprocess.check_output(
    ['git', 'ls-tree', '-r', '--name-only', 'HEAD'], cwd=root, text=True).splitlines())
unexpected = []
for rel in ('native', 'tests', 'src', 'docs'):
    for path in (snap / rel).rglob('*'):
        if not path.is_file():
            continue
        item = path.relative_to(snap).as_posix()
        if item not in head_paths and item not in files:
            unexpected.append(item)

manifest = {
    'schema': 'fence-m2-acceptance-source/1',
    'head': head,
    'artifact': {
        'path': 'fence-m2-acceptance/artifacts/perfsage_vnext.dll',
        'sha256': hashlib.sha256(
            (root / 'fence-m2-acceptance/artifacts/perfsage_vnext.dll').read_bytes()).hexdigest(),
    },
    'files': entries,
    'unexpected_files': unexpected,
    'excluded_from_snapshot': [
        'tmp/', 'accessor-build/', 'fence-m2-native-check/', 'fence-m2-acceptance/native-objects/',
        'fence-m2-acceptance/artifacts/*.build.json', 'real traces', 'logs',
        'task-local psutil pydeps', 'active working tree other-task changes',
    ],
}
(root / 'fence-m2-acceptance' / 'source-manifest.json').write_text(
    json.dumps(manifest, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
print('head', head)
print('artifact', manifest['artifact']['sha256'])
for entry in entries:
    print(entry['status'], entry['path'])
print('unexpected', unexpected)
