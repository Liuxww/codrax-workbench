"""Local verification build for RS2 Agent 2 (IO).

The shared ``build_native`` refuses to publish when any native source changes
while it runs, which is the expected state while RS2 agents edit disjoint
modules in parallel. This script reuses the same source list, flags, object
cache and dependency snapshots, and publishes the candidate outside the
Agent-4-owned default DLL so the IO tests can run against real native code.
It is a verification artifact, not a replacement for the central production
build in ``build/``.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import time

REPOSITORY = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPOSITORY / 'src'))
from perfsage.vnext.build_native import _windows_build_environment  # noqa: E402
from perfsage.vnext.native_build_cache import NativeBuild  # noqa: E402

CORE = ('public_lifecycle.cpp', 'public_mechanisms.cpp', 'interval_ops.cpp', 'interval_sets.cpp',
        'state_queries.cpp', 'span_queries.cpp', 'point_queries.cpp', 'function_tree.cpp',
        'function_load.cpp', 'frequency_queries.cpp', 'thread_names.cpp', 'line_filter.cpp',
        'text_replacements.cpp', 'sequence_matching.cpp', 'decision_projection.cpp',
        'diagnostic_counters.cpp', 'analysis_core.cpp', 'pair_admission.cpp', 'trace_engine.cpp',
        'mechanism_investigation.cpp', 'supplementary_work.cpp', 'scenario_investigation.cpp',
        'investigation_tree.cpp', 'frame_engine.cpp', 'fence_chain.cpp', 'trace_lexer.cpp',
        'sys_decoder.cpp', 'fact_store.cpp', 'analysis_evidence.cpp', 'analysis_dependencies.cpp',
        'analysis_session.cpp')
UNITS = ('analysis_unit.cpp', 'unit_json.cpp', 'unit_clock.cpp', 'unit_business.cpp',
         'unit_continuation.cpp', 'unit_sources.cpp', 'unit_source_projection.cpp',
         'unit_source_probe.cpp', 'unit_scopes.cpp', 'unit_investigation.cpp',
         'unit_verdict_projection.cpp', 'unit_comparison.cpp', 'unit_operations.cpp',
         'unit_population.cpp', 'unit_fragments.cpp', 'unit_frame_matching.cpp',
         'unit_grouping.cpp', 'unit_fragment_catalogues.cpp', 'unit_window_submission.cpp',
         'unit_content_paths.cpp', 'unit_presentation.cpp', 'unit_frame_work_facts.cpp',
         'unit_frame_explanations.cpp', 'unit_supplementary_explanations.cpp',
         'unit_lifecycle_facts.cpp', 'unit_constraint_facts.cpp', 'unit_buffer_dependencies.cpp',
         'unit_optimization_knowledge.cpp', 'unit_optimization_advisor.cpp',
         'unit_optimization_evidence.cpp', 'unit_source_verification.cpp', 'unit_buffer_solution.cpp',
         'unit_resource_solution.cpp', 'unit_list_solution.cpp', 'unit_io_solution.cpp',
         'unit_image_solution.cpp')


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--cache-dir', type=Path, required=True)
    parser.add_argument('--compiler', default=str(REPOSITORY / '.toolchain' / 'LLVM' / 'bin' / 'clang++.exe'))
    parser.add_argument('--jobs', type=int, default=min(8, os.cpu_count() or 1))
    args = parser.parse_args(argv)
    native = REPOSITORY / 'native'
    names = CORE + UNITS
    missing = [name for name in names if not (native / name).is_file()]
    if missing:
        raise FileNotFoundError('native module unavailable: ' + ', '.join(missing))
    sources = [native / name for name in names]
    headers = sorted(native.glob('*.h'))
    snapshot = {str(path.resolve()): hashlib.sha256(path.read_bytes()).hexdigest()
                for path in list(sources) + headers}
    flags = [args.compiler, '-std=c++17', '-O3', '-Wall', '-Wextra', '-Werror']
    environment = _windows_build_environment(dict(os.environ))
    environment['PATH'] = str(Path(args.compiler).resolve().parent) + os.pathsep + environment.get('PATH', '')
    builder = NativeBuild(args.cache_dir, Path(args.compiler), environment,
                          jobs=args.jobs, reuse=True, is_msvc=False)
    started = time.perf_counter()
    try:
        objects = builder.objects(sources, flags)
        builder.validate()
        staged = builder.work / args.output.name
        builder.run([args.compiler, '-shared', *map(str, objects), '-o', str(staged)])
        args.output.parent.mkdir(parents=True, exist_ok=True)
        temporary = args.output.with_name(args.output.name + '.part')
        try:
            shutil.copy2(staged, temporary)
            os.replace(temporary, args.output)
        finally:
            temporary.unlink(missing_ok=True)
        stats = dict(builder.stats, elapsed_seconds=round(time.perf_counter() - started, 3))
    finally:
        builder.close()
    changed = [path for path, digest in snapshot.items()
               if hashlib.sha256(Path(path).read_bytes()).hexdigest() != digest]
    receipt = dict(compiler=str(args.compiler), flags=flags, jobs=args.jobs,
                   artifact=str(args.output.resolve()),
                   artifact_sha256=hashlib.sha256(args.output.read_bytes()).hexdigest(),
                   sources=snapshot, changed_during_build=changed, build_stats=stats,
                   note='verification build; the Agent 4 central build owns the default DLL')
    args.output.with_suffix(args.output.suffix + '.build.json').write_text(
        json.dumps(receipt, indent=2), encoding='utf-8')
    print('verify_build_summary ' + json.dumps(dict(stats=stats, changed=changed), sort_keys=True))
    print(args.output.resolve())
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
