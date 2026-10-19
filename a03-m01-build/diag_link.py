"""Diagnostic link: mixed old/new objects to locate the source-load regression.

Not a product artifact. The earlier verification DLL was built from this tree
when only native/fact_store.cpp, unit_investigation.cpp and unit_sources.cpp
differed; the object cache keeps those earlier objects. Linking the current
tree with one earlier object at a time tells the owning role which change made
every text source fail with `bad variant access`.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys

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
         'unit_optimization_evidence.cpp', 'unit_source_verification.cpp',
         'unit_buffer_solution.cpp', 'unit_resource_solution.cpp', 'unit_list_solution.cpp',
         'unit_io_solution.cpp', 'unit_image_solution.cpp')


def old_objects(cache, wanted):
    """Map source path -> cached object whose recorded digest matches `wanted`."""
    found = {}
    for manifest in Path(cache).glob('*.json'):
        try:
            data = json.loads(manifest.read_text(encoding='utf-8'))
        except (OSError, ValueError):
            continue
        dependencies = (data.get('signature') or {}).get('dependencies') or {}
        for path, digest in dependencies.items():
            name = Path(path).name
            if name in wanted and wanted[name] == digest:
                obj = manifest.with_suffix('.obj')
                if obj.is_file() and hashlib.sha256(obj.read_bytes()).hexdigest() == data.get('object_sha256'):
                    found[name] = (obj, path)
    return found


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--output', required=True)
    parser.add_argument('--cache-dir', required=True)
    parser.add_argument('--old-receipt', required=True)
    parser.add_argument('--old-cache', required=True)
    parser.add_argument('--revert', default='', help='comma separated source names to take from the old build')
    parser.add_argument('--override', default='', help='name=path pairs replacing a source with a diagnostic copy')
    parser.add_argument('--jobs', type=int, default=8)
    args = parser.parse_args()
    native = REPOSITORY / 'native'
    compiler = str(REPOSITORY / '.toolchain' / 'LLVM' / 'bin' / 'clang++.exe')
    sources = [native / name for name in CORE + UNITS]
    flags = [compiler, '-std=c++17', '-O3', '-Wall', '-Wextra', '-Werror']
    environment = _windows_build_environment(dict(os.environ))
    environment['PATH'] = str(Path(compiler).parent) + os.pathsep + environment.get('PATH', '')
    old = json.loads(Path(args.old_receipt).read_text(encoding='utf-8'))['sources']
    wanted = {Path(path).name: digest for path, digest in old.items() if Path(path).suffix == '.cpp'}
    revert = [name.strip() for name in args.revert.split(',') if name.strip()]
    found = old_objects(args.old_cache, {name: wanted[name] for name in revert})
    missing = [name for name in revert if name not in found]
    if missing:
        raise SystemExit('no cached earlier object for: ' + ', '.join(missing))
    builder = NativeBuild(args.cache_dir, compiler, environment, jobs=args.jobs, reuse=True, is_msvc=False)
    try:
        objects = builder.objects(sources, flags)
        builder.validate()
        replaced = []
        for index, source in enumerate(sources):
            if source.name in found:
                objects[index] = found[source.name][0]
                replaced.append(source.name)
        for pair in [item for item in args.override.split(';') if item.strip()]:
            name, path = pair.split('=', 1)
            override_object = builder.compile(Path(path).resolve(), flags + ['-I', str(native)])
            for index, source in enumerate(sources):
                if source.name == name:
                    objects[index] = override_object
                    replaced.append(name + '(patched copy)')
        staged = builder.work / Path(args.output).name
        builder.run([compiler, '-shared', *map(str, objects), '-o', str(staged)])
        Path(args.output).parent.mkdir(parents=True, exist_ok=True)
        staged.replace(args.output)
    finally:
        builder.close()
    print('replaced: ' + (', '.join(replaced) or 'none'))


if __name__ == '__main__':
    main()
