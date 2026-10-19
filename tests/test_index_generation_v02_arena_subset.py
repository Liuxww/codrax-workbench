"""Arena-only source checks and an explicitly gated, hash-bound native runner.

Native test remains prepared_not_run until the integration owner runs it on a
stable source snapshot. No default DLL or compiler discovery during IO tests.
"""
from __future__ import annotations

import ast
import collections
import concurrent.futures
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess

import pytest

REL = Path('outputs/sprint-20261018-a01/v02-arena-subset')
PRODUCT = Path('native/unit_investigation.cpp')
TEST_NAME = 'native_index_generation_v02_arena_subset.cpp'
NATIVE_ENV = 'PERFSAGE_V02_PREP_NATIVE'
CPP_SHA = 'f9de0ccf4a21618406e5e7a4ada69e6bd6b11244eab4ff321447de1affaa8883'
TEST_SHA = 'c8587d63190cc6972e238f6bbd54791efe0a3e5b494115eb7534ffc70bc6bdda'


def root():
    for parent in Path(__file__).resolve().parents:
        if (parent / PRODUCT).is_file() and (parent / REL / 'binding.json').is_file():
            return parent
    raise AssertionError('fixed private candidate unavailable')


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def native_enabled():
    return os.environ.get(NATIVE_ENV) == '1'


def resolve_native_test(repository):
    """An integrated TU is usable only if equal to this exact sealed test."""
    product = repository / 'tests' / TEST_NAME
    staged = repository / REL / 'staged/tests' / TEST_NAME
    selected = product if product.is_file() else staged
    if not selected.is_file() or sha(selected) != TEST_SHA:
        raise AssertionError('native test TU does not match sealed arena-subset SHA')
    return selected


def sealed_native_inputs(repository):
    """Fail before compiler discovery if package/test binding was changed."""
    home = repository / REL
    binding = json.loads((home / 'binding.json').read_text('utf-8'))
    assert binding['cpp_sha256'] == CPP_SHA and binding['native_test_sha256'] == TEST_SHA
    manifest_path = home / 'delivery.json'
    status = json.loads((home / 'writer-status.json').read_text('utf-8'))
    assert status['task_id'] == 'V02-ARENA-SUBSET' and status['state'] == 'stopped'
    assert status['delivery_sha256'] == sha(manifest_path)
    delivery = json.loads(manifest_path.read_text('utf-8'))
    assert status['handoff_sha256'] == sha(repository / delivery['handoff'])
    files = delivery['files']
    assert files[(REL / 'binding.json').as_posix()] == sha(home / 'binding.json')
    assert files[(REL / 'staged/native/unit_investigation.cpp').as_posix()] == CPP_SHA
    assert files[(REL / 'staged/tests' / TEST_NAME).as_posix()] == TEST_SHA
    candidate = home / 'staged/native/unit_investigation.cpp'
    assert sha(candidate) == CPP_SHA
    return candidate, resolve_native_test(repository)


def patch_applier(home):
    # Reuse the original frozen patch validator; do not import its native runner.
    source = (home / 'reference/test_index_generation_v02_external.py').read_text('utf-8')
    module = ast.parse(source)
    picked = [n for n in module.body if isinstance(n, (ast.ClassDef, ast.FunctionDef))
              and n.name in ('PatchMismatch', 'apply_unified_diff')]
    namespace = {'HUNK': re.compile(r'^@@ -(\d+)(?:,(\d+))? \+(\d+)(?:,(\d+))? @@')}
    import __future__
    exec(compile(ast.Module(body=picked, type_ignores=[]), '<fixed-original-patch-checker>', 'exec',
                 flags=__future__.annotations.compiler_flag), namespace)
    return namespace['apply_unified_diff'], namespace['PatchMismatch']


def test_arena_patch_roundtrip_and_original_consumer_contract():
    home = root() / REL
    before = (home / 'preimages/native/unit_investigation.cpp').read_text('utf-8')
    after = (home / 'staged/native/unit_investigation.cpp').read_text('utf-8')
    patch = (home / 'patches/native__unit_investigation.cpp.patch').read_text('utf-8')
    apply, _ = patch_applier(home)
    assert apply(before.splitlines(), patch) == after.splitlines()
    prefix = '        // Registration builds owned StateAxes.'
    new_prefix = '        // V02-ARENA-SUBSET:'
    tail = '        const auto running_status=perfsage_running_source_from_states'
    assert before.split(prefix)[0] == after.split(new_prefix)[0]
    assert before.split(tail, 1)[1] == after.split(tail, 1)[1]
    eager = 'io_index=std::make_unique<perfsage::analysis::IoSourceIndex>(store,control->cancelled);'
    assert before.count(eager) == after.count(eager) == 1
    assert 'acquire_io_index' not in after
    assert before.count('io_source_index(query,scope.source_index)') == after.count('io_source_index(query,scope.source_index)') == 3
    validator = 'if(!valid_span(row.start,row.end)||row.kind<1||row.kind>5||row.start<previous_end)'
    assert before.count(validator) == after.count(validator) == 1
    assert 'state_ptrs.push_back(length?packed.data()+packed_offset:nullptr);' in after
    assert after.index('perfsage_state_source_update(nullptr') < after.index('std::vector<I>().swap(packed);') < after.index(tail)
    assert sha(home / 'staged/native/unit_investigation.cpp') == CPP_SHA


def test_patch_context_corruption_is_rejected():
    home = root() / REL
    before = (home / 'preimages/native/unit_investigation.cpp').read_text('utf-8')
    patch = (home / 'patches/native__unit_investigation.cpp.patch').read_text('utf-8')
    apply, mismatch = patch_applier(home)
    bad = patch.replace('Registration builds owned StateAxes.', 'Corrupt context.', 1)
    with pytest.raises(mismatch):
        apply(before.splitlines(), bad)


def test_original_three_groups_and_every_assertion_are_preserved():
    home = root() / REL
    binding = json.loads((home / 'binding.json').read_text('utf-8'))
    original = home / 'reference/native_index_generation_v02_external.cpp'
    assert sha(original) == binding['original_native_test_sha256'] == '3e44a9d95fdbe21f0713d8c8ad38741120720f074f856bbcd0eedc8ac9b87611'
    assert sha(home / 'reference/test_index_generation_v02_external.py') == binding['original_runner_sha256']
    old = original.read_text('utf-8')
    new = (home / 'staged/tests' / TEST_NAME).read_text('utf-8')
    # Original A/lazy-fresh-B remain textually intact under explicit #if 0;
    # they are not weakened into passing eager assertions or claimed executed.
    checks = lambda text: collections.Counter(line.strip() for line in text.splitlines() if 'CHECK(' in line)
    assert not (checks(old) - checks(new))
    c_start = '        // ---- C. single-arena staging keeps every thread and every query -----'
    old_c = old.split(c_start, 1)[1].split('        std::cout << "v02_index_generation checks="', 1)[0]
    assert old_c in new
    assert '#if 0 // lazy-only A' in new and '#if 0 // lazy-only fresh-generation B' in new
    assert 'not_applicable_no_contract' in new
    assert sha(home / 'staged/tests' / TEST_NAME) == TEST_SHA


@pytest.mark.parametrize('value,expected', [(None,False), ('',False), ('0',False), ('true',False), ('01',False), ('1',True)])
def test_native_gate_is_exactly_one(monkeypatch, value, expected):
    if value is None:
        monkeypatch.delenv(NATIVE_ENV, raising=False)
    else:
        monkeypatch.setenv(NATIVE_ENV, value)
    assert native_enabled() is expected


def test_same_name_unbound_product_tu_is_rejected(tmp_path):
    product = tmp_path / 'tests' / TEST_NAME
    product.parent.mkdir()
    product.write_text('int main(){return 0;}\n', 'utf-8')
    staged = tmp_path / REL / 'staged/tests' / TEST_NAME
    staged.parent.mkdir(parents=True)
    staged.write_bytes((root() / REL / 'staged/tests' / TEST_NAME).read_bytes())
    with pytest.raises(AssertionError, match='sealed arena-subset SHA'):
        resolve_native_test(tmp_path)


def test_only_exact_staged_or_integrated_test_tu_is_usable(tmp_path):
    staged = tmp_path / REL / 'staged/tests' / TEST_NAME
    staged.parent.mkdir(parents=True)
    staged.write_bytes((root() / REL / 'staged/tests' / TEST_NAME).read_bytes())
    assert resolve_native_test(tmp_path) == staged
    product = tmp_path / 'tests' / TEST_NAME
    product.parent.mkdir()
    product.write_bytes(staged.read_bytes())
    assert resolve_native_test(tmp_path) == product
    product.write_bytes(product.read_bytes() + b'// drift\n')
    with pytest.raises(AssertionError):
        resolve_native_test(tmp_path)


def test_sealed_binding_accepts_exact_files_and_rejects_tampered_test_digest(tmp_path):
    source = root() / REL
    home = tmp_path / REL
    for relative in ('binding.json','staged/native/unit_investigation.cpp','staged/tests/' + TEST_NAME):
        destination = home / relative
        destination.parent.mkdir(parents=True, exist_ok=True)
        destination.write_bytes((source / relative).read_bytes())
    handoff = tmp_path / 'test-handoff.md'
    handoff.write_text('private fixture, not author attestation\n', 'utf-8')
    delivery = dict(handoff='test-handoff.md',files={
        (REL / 'binding.json').as_posix():sha(home / 'binding.json'),
        (REL / 'staged/native/unit_investigation.cpp').as_posix():CPP_SHA,
        (REL / 'staged/tests' / TEST_NAME).as_posix():TEST_SHA})
    def seal_fixture():
        (home / 'delivery.json').write_text(json.dumps(delivery), 'utf-8')
        (home / 'writer-status.json').write_text(json.dumps(dict(task_id='V02-ARENA-SUBSET',
            state='stopped',delivery_sha256=sha(home / 'delivery.json'),handoff_sha256=sha(handoff))), 'utf-8')
    seal_fixture()
    candidate, test = sealed_native_inputs(tmp_path)
    assert sha(candidate) == CPP_SHA and sha(test) == TEST_SHA
    delivery['files'][(REL / 'staged/tests' / TEST_NAME).as_posix()] = '0' * 64
    seal_fixture()
    with pytest.raises(AssertionError):
        sealed_native_inputs(tmp_path)


@pytest.mark.skipif(not native_enabled(), reason='prepared_not_run; only explicit PERFSAGE_V02_PREP_NATIVE=1 permits a stable-source build')
def test_native_arena_subset(tmp_path):
    repository = root()
    candidate, test_source = sealed_native_inputs(repository)
    native = repository / 'native'
    before = {p.name:sha(p) for p in native.glob('*') if p.suffix in ('.cpp','.h')}
    local = repository / '.toolchain/LLVM/bin/clang++.exe'
    compiler = str(local) if local.is_file() else (shutil.which('clang++') or shutil.which('g++'))
    assert compiler, 'actual native build requires a compiler'
    sources = [p for p in sorted(native.glob('*.cpp')) if p.name != PRODUCT.name] + [candidate, test_source]
    flags = [compiler,'-std=c++17','-O3','-Wall','-Wextra','-Werror','-UNDEBUG','-I',str(native)]
    if os.name != 'nt': flags += ['-pthread']
    objects = tmp_path / 'objects'
    objects.mkdir()
    tasks = [(p, objects / (p.name + '.o')) for p in sources]
    def run(command):
        result = subprocess.run(command,cwd=repository,capture_output=True,text=True,timeout=1800)
        assert result.returncode == 0, result.stdout[-4000:] + result.stderr[-4000:]
        return result
    def compile_one(pair):
        source, target = pair
        run(flags + ['-c',str(source),'-o',str(target)])
    with concurrent.futures.ThreadPoolExecutor(max_workers=min(4,os.cpu_count() or 1)) as pool:
        list(pool.map(compile_one,tasks))
    assert sha(test_source) == TEST_SHA and sha(candidate) == CPP_SHA
    exe = tmp_path / ('v02-arena.exe' if os.name == 'nt' else 'v02-arena')
    link_flags = [] if os.name == 'nt' else ['-pthread']
    run([compiler] + [str(p) for _,p in tasks] + link_flags + ['-o',str(exe)])
    result = run([str(exe)])
    assert 'v02_index_generation ok' in result.stdout and 'failures=0' in result.stdout
    assert 'not_applicable_no_contract' in result.stdout
    assert before == {p.name:sha(p) for p in native.glob('*') if p.suffix in ('.cpp','.h')}
