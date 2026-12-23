"""Build the optional workbench vNext C++ acceleration library."""
import argparse
import os
from pathlib import Path
import subprocess
import sys
import shutil
import tempfile
import hashlib
import json
import time
from perfsage.native_library import default_output_path


def _windows_build_environment(base_environment):
    """Return an environment initialized by the installed VS Build Tools."""
    if sys.platform!='win32' or base_environment.get('INCLUDE'):
        return base_environment
    vswhere_candidates=(
        Path(os.environ.get('ProgramFiles(x86)',''))/'Microsoft Visual Studio'/'Installer'/'vswhere.exe',
        Path(os.environ.get('ProgramFiles',''))/'Microsoft Visual Studio'/'Installer'/'vswhere.exe',
    )
    vswhere=next((path for path in vswhere_candidates if path.is_file()),None)
    if vswhere is None:return base_environment
    try:
        install_path=subprocess.check_output([
            str(vswhere),'-latest','-products','*','-requires',
            'Microsoft.VisualStudio.Component.VC.Tools.x86.x64',
            '-property','installationPath',
        ],text=True,encoding='utf-8',errors='replace').strip()
        devcmd=Path(install_path)/'Common7'/'Tools'/'VsDevCmd.bat'
        if not devcmd.is_file():return base_environment
        # Passing a quoted batch path directly through ``cmd /c`` is fragile
        # on Windows.  A tiny temporary wrapper avoids cmd.exe's special
        # treatment of the first quoted token.
        with tempfile.NamedTemporaryFile('w',suffix='.cmd',delete=False,encoding='utf-8') as wrapper:
            wrapper.write('@echo off\n')
            wrapper.write(f'call "{devcmd}" -arch=x64 -host_arch=x64 >nul\n')
            wrapper.write('if errorlevel 1 exit /b %errorlevel%\nset\n')
            wrapper_path=Path(wrapper.name)
        try:
            output=subprocess.check_output([
                'cmd.exe','/d','/c',str(wrapper_path),
            ],text=True,encoding='mbcs',errors='replace')
        finally:
            wrapper_path.unlink(missing_ok=True)
    except (OSError,subprocess.SubprocessError):
        return base_environment
    environment=dict(base_environment)
    for line in output.splitlines():
        if '=' in line:
            key,value=line.split('=',1);environment[key]=value
    return environment


def _source_directory():
    repository=Path(__file__).resolve().parents[3]/'native'
    installed=Path(sys.prefix)/'share'/'perfsage'/'native'
    for candidate in (repository,installed):
        if not all((candidate/name).is_file() for name in ('analysis_unit_contract.h','unit_json.h',
                'unit_finding_projection.h','unit_finding_rows.h','unit_optional_evidence.h','unit_startup_observations.h','unit_harmony_startup_phases.h','unit_history_differences.h','unit_comparison_frame_work.h','unit_clock.h','unit_business.h','unit_continuation.h','state_source.h')):
            continue
        if not all((candidate/name).is_file() for name in ('analysis_dependencies.cpp','analysis_dependencies.h','public_mechanisms.h','analysis_session.cpp','analysis_session.h','analysis_evidence.cpp','analysis_evidence.h','fact_store.cpp','fact_store.h','mapped_input.h','model_port.h','marker_semantics.h','public_lifecycle.cpp','public_lifecycle.h','ffrt_markers.h','fence_chain.cpp','state_queries.h','supplementary_work.cpp','supplementary_work.h','scenario_investigation.cpp','scenario_investigation.h','investigation_tree.cpp','investigation_tree.h')):
            continue
        if all((candidate/name).is_file() for name in ('interval_ops.cpp','interval_sets.cpp','interval_sets.h','state_queries.cpp','span_queries.cpp','point_queries.cpp','function_tree.cpp','function_load.cpp','frequency_queries.cpp','thread_names.cpp','line_filter.cpp','text_replacements.cpp','sequence_matching.cpp','decision_projection.cpp','analysis_core.cpp','analysis_core.h','trace_engine.cpp','trace_engine.h','mechanism_investigation.cpp','mechanism_investigation.h','frame_engine.cpp','frame_engine.h','kernel_api.h','trace_lexer.cpp','sys_decoder.cpp')):
            return candidate
    raise FileNotFoundError('workbench native sources are not installed; reinstall the complete package')


def main(argv=None):
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--compiler',help='MSVC, GCC or Clang C++ compiler; auto-detected when omitted')
    parser.add_argument('--output',type=Path,help='output library; defaults to the project build directory')
    parser.add_argument('--incremental',action='store_true',
                        help='Reuse verified compiler/source/header object files under the output directory')
    parser.add_argument('--cache-dir',type=Path,help='Persistent object cache, independent of staging/output paths')
    parser.add_argument('--jobs',type=int,default=min(8,os.cpu_count() or 1),help='Parallel compiler processes (default: up to 8 CPUs)')
    parser.add_argument('--smoke-tests',action='store_true',
                        help='Build/run native query and population smoke against the SAME production objects (requires --incremental)')
    parser.add_argument('--reference-kernels',action='store_true',
                        help='Verification only: same parsers and original interval ABI, without optional new numeric kernels')
    parser.add_argument('--reference-decisions',action='store_true',
                        help='Verification only: keep numeric kernels, omit native decisions/projections')
    args=parser.parse_args(argv)
    if args.jobs<1:parser.error('--jobs must be positive')
    started=time.perf_counter()
    if args.smoke_tests and (not args.incremental or args.reference_kernels or args.reference_decisions):
        parser.error('--smoke-tests requires a complete --incremental build')
    if not args.compiler:
        repository=Path(__file__).resolve().parents[3]
        local_clang=repository/'.toolchain'/'LLVM'/'bin'/'clang++.exe'
        args.compiler=(str(local_clang) if local_clang.is_file() else
                       next((value for name in ('cl','clang++','g++')
                             for value in [shutil.which(name)] if value),None))
        if not args.compiler:parser.error('no C++ compiler found; install MSVC, Clang or GCC or pass --compiler')
    if args.output is None:
        args.output=default_output_path()
    native=_source_directory();sources=[native/name for name in ('trace_source_metadata.cpp','cpu_frequency_domains.cpp','public_lifecycle.cpp','public_mechanisms.cpp',
        'interval_ops.cpp','interval_sets.cpp','state_queries.cpp','span_queries.cpp','point_queries.cpp','function_tree.cpp','function_load.cpp','frequency_queries.cpp','thread_names.cpp','line_filter.cpp','text_replacements.cpp','sequence_matching.cpp','decision_projection.cpp','diagnostic_counters.cpp','analysis_core.cpp','pair_admission.cpp','trace_engine.cpp','mechanism_investigation.cpp','supplementary_work.cpp','scenario_investigation.cpp','investigation_tree.cpp','frame_engine.cpp','fence_chain.cpp','trace_lexer.cpp','sys_decoder.cpp','fact_store.cpp','analysis_evidence.cpp','analysis_dependencies.cpp','analysis_session.cpp')]
    if not (args.reference_decisions or args.reference_kernels):
        unit_names=('analysis_unit.cpp','unit_json.cpp','unit_clock.cpp','unit_business.cpp','unit_continuation.cpp','unit_sources.cpp','unit_source_projection.cpp','unit_source_probe.cpp','unit_summary_scan.cpp','unit_scopes.cpp',
                    'unit_investigation.cpp','unit_frame_mechanism_tags.cpp','frame_work_analysis.cpp','frame_attribution.cpp','unit_frame_difference.cpp','unit_comparison_frame_work.cpp','unit_render_ui_rt.cpp','unit_startup_observations.cpp','unit_harmony_startup_phases.cpp','unit_history_differences.cpp','unit_verdict_projection.cpp','unit_comparison.cpp',
                    'unit_operations.cpp','unit_population.cpp','unit_reduction_inputs.cpp','unit_fragments.cpp',
                    'unit_frame_matching.cpp','unit_trace_context.cpp','unit_grouping.cpp','oh_trace_semantics.cpp','unit_fragment_catalogues.cpp',
                    'unit_window_submission.cpp','unit_frame_experience.cpp','unit_content_paths.cpp','unit_presentation.cpp','unit_presentation_ledger.cpp','unit_frame_work_facts.cpp',
                    'unit_frame_explanations.cpp','unit_supplementary_explanations.cpp','unit_marker_statistics.cpp','oh_object_evidence.cpp',
                    'unit_lifecycle_facts.cpp','lock_owner_resolution.cpp','unit_constraint_facts.cpp','unit_buffer_dependencies.cpp',
                    'unit_optimization_knowledge.cpp','unit_optimization_advisor.cpp',
                    'unit_optimization_evidence.cpp','unit_source_verification.cpp','unit_buffer_solution.cpp','unit_resource_solution.cpp',
                    'unit_list_solution.cpp','unit_io_solution.cpp','unit_image_solution.cpp','unit_oh_frame_diagnosis.cpp',
                    'unit_startup_handoff.cpp')
        missing=[name for name in unit_names if not (native/name).is_file()]
        if missing:raise FileNotFoundError('complete native unit modules not delivered: '+', '.join(missing))
        sources.extend(native/name for name in unit_names)
    if args.reference_decisions:
        sources=[source for source in sources if source.name not in ('trace_source_metadata.cpp','cpu_frequency_domains.cpp','decision_projection.cpp','analysis_core.cpp','pair_admission.cpp','trace_engine.cpp','mechanism_investigation.cpp','supplementary_work.cpp','scenario_investigation.cpp','investigation_tree.cpp','frame_engine.cpp','fact_store.cpp','analysis_evidence.cpp','analysis_dependencies.cpp','analysis_session.cpp')]
    if args.reference_kernels:
        sources=[native/name for name in ('interval_ops.cpp','trace_lexer.cpp','sys_decoder.cpp')]
    sources.append(native/'window_snapshot.cpp')
    def source_snapshot():
        paths=sorted(set(sources)|set(native.glob('*.h'))|
                     {path for folder in ('boost','third_party') for path in (native/folder).rglob('*') if path.is_file()})
        return {str(path.resolve()):hashlib.sha256(path.read_bytes()).hexdigest() for path in paths}
    frozen_sources=source_snapshot()
    args.output.parent.mkdir(parents=True,exist_ok=True)
    compiler=Path(args.compiler)
    compiler_name=compiler.name.lower()
    is_msvc=compiler_name in ('cl','cl.exe')
    is_gcc=compiler_name in ('g++','g++.exe') or compiler_name.startswith('g++-')
    suffix_link=[]
    # CPython redirects CRT file descriptors during capture/log management.
    # A private static CRT can retain a closed OS stderr handle and overwrite
    # an unrelated file after handle reuse. Share the Windows CRT with Python.
    if is_msvc:
        if sys.platform!='win32':parser.error('MSVC is only supported on Windows')
        command=[args.compiler,'/nologo','/std:c++17','/O2','/EHsc','/MD','/LD','/W4','/WX']
        suffix=['/Fe:'+str(args.output.resolve())]
    else:
        command=[args.compiler,'-std=c++17','-O3','-Wall','-Wextra','-Werror','-shared']
        # These flags belong to the MinGW/GCC runtime.  LLVM's Windows
        # toolchain targets MSVC and rejects them under -Werror.
        if sys.platform=='win32':
            if is_gcc:command+=['-static-libgcc','-static-libstdc++']
            else:command+=['-fms-runtime-lib=dll']
        else:
            command+=['-fPIC','-pthread']
            if sys.platform.startswith('linux'):suffix_link=['-Wl,-z,defs','-ldl']
        suffix=['-o',str(args.output.resolve())]
    command.append(('/I' if is_msvc else '-I')+str(native))
    # New MSVC STL headers default to a constexpr mutex constructor that older
    # MSVCP140 runtimes (including Python distributions) cannot lock. Use the
    # supported runtime-initialized constructor consistently in every object.
    stl_compatibility_flags=[]
    if sys.platform=='win32' and not is_gcc:
        stl_compatibility_flags=['/D_DISABLE_CONSTEXPR_MUTEX_CONSTRUCTOR' if is_msvc else
                                 '-D_DISABLE_CONSTEXPR_MUTEX_CONSTRUCTOR']
    if args.reference_kernels or args.reference_decisions:
        command.append('/DPERFSAGE_REFERENCE_PARSERS_ONLY' if is_msvc else '-DPERFSAGE_REFERENCE_PARSERS_ONLY')
    env=_windows_build_environment(dict(os.environ))
    if compiler.is_file():env['PATH']=str(compiler.resolve().parent)+os.pathsep+env.get('PATH','')
    from .native_build_cache import NativeBuild,source_flags
    # Preserve the C++ driver's invocation name; clang++ -> clang symlinks
    # must not turn object-only linking into a C-driver link without libstdc++.
    tool=Path(os.path.abspath(shutil.which(args.compiler) or args.compiler))
    cache=args.cache_dir or args.output.parent/'native-objects'
    builder=NativeBuild(cache,tool,env,jobs=args.jobs,reuse=args.incremental,is_msvc=is_msvc,source_root=native.parent)
    stats={}
    try:
        command=source_flags(command,None if is_msvc else native.parent)
        command+=stl_compatibility_flags
        compile_flags=[part for part in command if part not in ('-shared','/LD')]
        objects=builder.objects(sources,compile_flags)
        stats['production']=dict(builder.stats)
        link=[str(tool),'/nologo','/LD'] if is_msvc else [str(tool),'-shared']
        if sys.platform=='win32' and not is_gcc:
            link+=['/MD'] if is_msvc else ['-fms-runtime-lib=dll']
        if not is_msvc and sys.platform!='win32':link+=['-pthread']
        if is_gcc and sys.platform=='win32':link+=['-static-libgcc','-static-libstdc++']
        candidate=builder.work/args.output.name
        destination=['/Fe:'+str(candidate)] if is_msvc else ['-o',str(candidate)]
        if source_snapshot()!=frozen_sources:raise RuntimeError('native sources/headers changed during build; retry from a stable source generation')
        builder.validate()
        builder.run(link+list(map(str,objects))+destination+suffix_link)
        if args.smoke_tests:
            tests=native.parent/'tests'
            names=('native_value_array_ownership','native_execution_progress_smoke','native_oh_frame_diagnosis','native_source_residency','native_resource_measurement_index','native_cpu_frequency_domains','native_analysis_unit_query_smoke','native_analysis_unit_population_smoke',
                   'native_main_source_adaptation','native_parallel_2_investigation',
                   'native_parallel_3_continuation','native_parallel_4_population_history',
                   'native_requested_profile_smoke','native_dirty_layout_running','native_gc_wait_workers','native_grouping_oracle_smoke',
                   'native_content_paths','native_record_merge','native_receipt_io','native_global_finding_rows','native_analysis_dependencies_smoke','native_optimization_advisor',
                   'native_list_solution_rs2','native_io_solution_rs2_index','native_render_ui_rt_r12',
                   'native_frame_experience','native_window_pre_frame','native_checkpoint_subtrees','native_frame_difference','native_stream_capacity_limits','native_function_load_identity','native_harmony_startup_phases','native_frame_matching_score','native_frame_matching_global','native_trace_context')
            test_sources=[tests/(name+'.cpp') for name in names]
            for source in test_sources:
                if not source.is_file():raise FileNotFoundError('native smoke source unavailable: '+str(source))
            if is_msvc:
                flags=[str(tool),'/nologo','/std:c++17','/EHsc','/MD','/O2','/W4','/WX','/UNDEBUG','/I'+str(native)]
            else:
                flags=[str(tool),'-std=c++17','-O2','-Wall','-Wextra','-Werror','-UNDEBUG','-I'+str(native)]
                if sys.platform=='win32' and not is_gcc:flags+=['-fms-runtime-lib=dll']
                if sys.platform!='win32':flags+=['-pthread']
            flags+=stl_compatibility_flags
            test_objects=builder.objects(test_sources,flags)
            for name,test_object in zip(names,test_objects):
                target=builder.work/(name+('.exe' if sys.platform=='win32' else ''))
                destination=['/Fe:'+str(target)] if is_msvc else ['-o',str(target)]
                test_link=[str(tool),'/nologo'] if is_msvc else [str(tool)]
                if sys.platform=='win32' and not is_gcc:
                    test_link+=['/MD'] if is_msvc else ['-fms-runtime-lib=dll']
                if not is_msvc and sys.platform!='win32':test_link+=['-pthread']
                builder.run(test_link+[str(test_object)]+list(map(str,objects))+destination+suffix_link)
                fixture_args=([str(tests/'fixtures'/'native_parallel'/'4'/'population_history.json')]
                    if name=='native_parallel_4_population_history' else
                    [str(tests/'fixtures'/'native_parallel'/'population_groups.json')]
                    if name=='native_grouping_oracle_smoke' else
                    ['--large'] if name=='native_stream_capacity_limits' else [])
                builder.run([str(target)]+fixture_args)
        builder.validate()
        if source_snapshot()!=frozen_sources:
            raise RuntimeError('native sources/headers changed during build; candidate was not accepted')
        # Validate before publication; compiler/test failures retain the prior library.
        import uuid
        publication=args.output.with_name(args.output.name+'.'+uuid.uuid4().hex+'.part')
        try:
            shutil.copy2(candidate,publication)
            os.replace(publication,args.output)
        finally:publication.unlink(missing_ok=True)
        stats.update(total=dict(builder.stats),elapsed_seconds=round(time.perf_counter()-started,3))
    finally:builder.close()
    if source_snapshot()!=frozen_sources:
        raise RuntimeError('native sources/headers changed during build; candidate was not accepted')
    args.output.with_suffix(args.output.suffix+'.build.json').write_text(json.dumps(dict(
        compiler=str(compiler),sources=frozen_sources,flags=command,incremental=args.incremental,
        artifact_sha256=hashlib.sha256(args.output.read_bytes()).hexdigest(),build_stats=stats),indent=2),encoding='utf-8')
    print("native_build_summary "+json.dumps(stats,sort_keys=True),flush=True)
    print(args.output.resolve());return 0


if __name__=='__main__':main()
