"""Compile and run the native IO access fact/index behaviour test.

``tests/native_io_solution_rs2_index.cpp`` exercises the narrow capability the
integration owner wires next: typed block-request and official file-access
queries, ordering, explicit truncation, invalid scope rejection, cancellation
and fact-store persistence. It is compiled from the production translation
units, so it fails when the implementation and the documented behaviour drift.
"""
import hashlib
import os
from pathlib import Path
import subprocess

import pytest

REPOSITORY = Path(__file__).resolve().parents[1]
SOURCES = ('fact_store.cpp', 'analysis_evidence.cpp', 'public_mechanisms.cpp', 'trace_engine.cpp',
           'state_queries.cpp', 'interval_ops.cpp', 'interval_sets.cpp')
TEST_SOURCE = REPOSITORY / 'tests' / 'native_io_solution_rs2_index.cpp'


def compiler():
    local = REPOSITORY / '.toolchain' / 'LLVM' / 'bin' / 'clang++.exe'
    if local.is_file():
        return local
    for name in ('clang++', 'g++'):
        found = os.environ.get('PATH', '')
        for directory in found.split(os.pathsep):
            candidate = Path(directory) / (name + ('.exe' if os.name == 'nt' else ''))
            if candidate.is_file():
                return candidate
    return None


def build_environment(binary):
    environment = dict(os.environ)
    environment['PATH'] = str(binary.parent) + os.pathsep + environment.get('PATH', '')
    return environment


def test_native_io_access_index_queries_and_persistence(tmp_path):
    binary = compiler()
    assert binary is not None, 'native acceptance requires a configured C++ compiler'
    native = REPOSITORY / 'native'
    # The sources must be a stable generation; concurrent edits are a test
    # environment problem, not a behavioural failure.
    generation = {name: hashlib.sha256((native / name).read_bytes()).hexdigest()
                  for name in SOURCES + ('analysis_evidence.h', 'fact_store.h')}
    exe = tmp_path / ('io_index_test' + ('.exe' if os.name == 'nt' else ''))
    command = [str(binary), '-std=c++17', '-O1', '-Wall', '-Wextra', '-Werror', '-I', str(native),
               str(TEST_SOURCE)] + [str(native / name) for name in SOURCES] + ['-o', str(exe)]
    environment = build_environment(binary)
    compiled = subprocess.run(command, capture_output=True, text=True, env=environment, timeout=600)
    assert compiled.returncode == 0, compiled.stdout + compiled.stderr
    changed = [name for name, digest in generation.items()
               if hashlib.sha256((native / name).read_bytes()).hexdigest() != digest]
    assert not changed, 'native sources changed during the test build: ' + ', '.join(changed)
    run = subprocess.run([str(exe)], capture_output=True, text=True, env=environment, timeout=300)
    assert run.returncode == 0, run.stdout + run.stderr
    assert 'native_io_solution_rs2_index ok' in run.stdout
