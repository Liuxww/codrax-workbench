"""Overlay upgrades retire code, preserve its bytes, and leave data alone."""
import json
from pathlib import Path

import pytest

from source_runtime import retire_sources


def write_manifest(root, paths):
    path = root/'deploy/workbench-linux/retired-source.json'
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(dict(schema='codrax-retired-source/1', paths=paths)), encoding='utf-8')


def test_overlay_update_archives_only_explicit_retired_code_and_is_repeatable(tmp_path):
    old = tmp_path/'src/perfsage/provider_v2.py'
    old.parent.mkdir(parents=True)
    old.write_bytes(b'operator local changes\n')
    data = tmp_path/'runtime/data/private.sys'
    data.parent.mkdir(parents=True)
    data.write_bytes(b'keep original trace')
    write_manifest(tmp_path, ['src/perfsage/provider_v2.py'])
    stage = tmp_path/'runtime/build/update'
    saved = retire_sources(tmp_path, stage)
    assert [row['path'] for row in saved] == ['src/perfsage/provider_v2.py']
    assert (stage/'retired-source/src/perfsage/provider_v2.py').read_bytes() == b'operator local changes\n'
    assert not old.exists()
    assert data.read_bytes() == b'keep original trace'
    assert retire_sources(tmp_path, stage) == []


@pytest.mark.parametrize('path', [
    '../outside.py', '/absolute.py', 'runtime/data/trace.py',
    'src/perfsage/../../private.py', 'src\\perfsage\\old.py',
    'native/analysis_unit.cpp', 'native/other.obj', 'private.obj',
    'static/report.js', 'templates/report.html',
])
def test_retirement_manifest_cannot_delete_data_or_escape_code_roots(tmp_path, path):
    write_manifest(tmp_path, [path])
    with pytest.raises(ValueError):
        retire_sources(tmp_path, tmp_path/'stage')


def test_release_manifest_protects_latest_evolution_and_runtime_modules():
    root = Path(__file__).resolve().parents[1]
    value = json.loads((root/'deploy/workbench-linux/retired-source.json').read_text(encoding='utf-8'))
    assert not any(path.startswith(('src/perfsage/evolution/', 'src/perfsage/runtime/'))
                   for path in value['paths'])
    assert all(not (root/path).exists() for path in value['paths'])


def test_every_deleted_master_runtime_file_is_registered():
    root=Path(__file__).resolve().parents[1]
    baseline=json.loads((root/'tests/fixtures/deployment/master_cleanup_removed_runtime.json').read_text('utf8'))
    manifest=json.loads((root/'deploy/workbench-linux/retired-source.json').read_text('utf8'))
    assert set(baseline['paths'])<=set(manifest['paths'])
    assert all(not (root/name).exists() for name in baseline['paths'])


@pytest.mark.parametrize('name', ['aosp_frame_identity', 'timeline_axis', 'timeline_windows'])
def test_unused_frame_helpers_are_retired_in_overlay_updates(name):
    root = Path(__file__).resolve().parents[1]
    manifest = json.loads((root/'deploy/workbench-linux/retired-source.json').read_text('utf8'))
    relative = 'src/perfsage/' + name + '.py'
    assert relative in manifest['paths']
    assert not (root/relative).exists()


@pytest.mark.parametrize('relative', [
    'native/CMakeLists.txt', 'clang_wrapper.obj',
    'native/operation_target_fault.h',
    'native/unit_cross_frame_opportunities.cpp',
    'native/unit_cross_frame_opportunities.h',
    'native/unit_oh_rs_frames.cpp',
    'native/unit_oh_rs_frames.h',
    'native/unit_work_evidence.cpp',
    'native/unit_work_evidence_budget.h',
    'static/frame_timeline.js', 'static/scope_comparison.css',
    'templates/pages/test_case.html',
])
def test_exact_retired_files_are_archived_without_touching_the_kernel(tmp_path, relative):
    old=tmp_path/relative
    old.parent.mkdir(parents=True,exist_ok=True)
    old.write_bytes(b'obsolete build entry or object')
    kernel=tmp_path/'native/analysis_unit.cpp'
    kernel.parent.mkdir(parents=True,exist_ok=True)
    kernel.write_bytes(b'current kernel')
    write_manifest(tmp_path,[relative])
    retire_sources(tmp_path,tmp_path/'stage')
    assert not old.exists()
    assert (tmp_path/'stage/retired-source'/relative).read_bytes()==b'obsolete build entry or object'
    assert kernel.read_bytes()==b'current kernel'
