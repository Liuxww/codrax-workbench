"""Build the optional PerfSage vNext C++ acceleration library."""
import argparse
import os
from pathlib import Path
import subprocess
import sys
import shutil
import tempfile
import hashlib
import json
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
                'unit_finding_projection.h','unit_clock.h','unit_business.h','unit_continuation.h','state_source.h')):
            continue
        if not all((candidate/name).is_file() for name in ('analysis_dependencies.cpp','analysis_dependencies.h','public_mechanisms.h','analysis_session.cpp','analysis_session.h','analysis_evidence.cpp','analysis_evidence.h','fact_store.cpp','fact_store.h','mapped_input.h','model_port.h','marker_semantics.h','public_lifecycle.cpp','public_lifecycle.h','ffrt_markers.h','fence_chain.cpp','state_queries.h','supplementary_work.cpp','supplementary_work.h','scenario_investigation.cpp','scenario_investigation.h','investigation_tree.cpp','investigation_tree.h')):
            continue
        if all((candidate/name).is_file() for name in ('interval_ops.cpp','interval_sets.cpp','interval_sets.h','state_queries.cpp','span_queries.cpp','point_queries.cpp','function_tree.cpp','function_load.cpp','frequency_queries.cpp','thread_names.cpp','line_filter.cpp','text_replacements.cpp','sequence_matching.cpp','decision_projection.cpp','analysis_core.cpp','analysis_core.h','trace_engine.cpp','trace_engine.h','mechanism_investigation.cpp','mechanism_investigation.h','frame_engine.cpp','frame_engine.h','kernel_api.h','trace_lexer.cpp','sys_decoder.cpp')):
            return candidate
    raise FileNotFoundError('PerfSage native sources are not installed; reinstall the complete package')


def main(argv=None):
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--compiler',help='MSVC, GCC or Clang C++ compiler; auto-detected when omitted')
    parser.add_argument('--output',type=Path,help='output library; defaults to the project build directory')
    parser.add_argument('--incremental',action='store_true',
                        help='Reuse verified compiler/source/header object files under the output directory')
    parser.add_argument('--smoke-tests',action='store_true',
                        help='Build/run native query and population smoke against the SAME production objects (requires --incremental)')
    parser.add_argument('--reference-kernels',action='store_true',
                        help='Verification only: same parsers and original interval ABI, without optional new numeric kernels')
    parser.add_argument('--reference-decisions',action='store_true',
                        help='Verification only: keep numeric kernels, omit native decisions/projections')
    args=parser.parse_args(argv)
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
    native=_source_directory();sources=[native/name for name in ('public_lifecycle.cpp','public_mechanisms.cpp',
        'interval_ops.cpp','interval_sets.cpp','state_queries.cpp','span_queries.cpp','point_queries.cpp','function_tree.cpp','function_load.cpp','frequency_queries.cpp','thread_names.cpp','line_filter.cpp','text_replacements.cpp','sequence_matching.cpp','decision_projection.cpp','diagnostic_counters.cpp','analysis_core.cpp','pair_admission.cpp','trace_engine.cpp','mechanism_investigation.cpp','supplementary_work.cpp','scenario_investigation.cpp','investigation_tree.cpp','frame_engine.cpp','fence_chain.cpp','trace_lexer.cpp','sys_decoder.cpp','fact_store.cpp','analysis_evidence.cpp','analysis_dependencies.cpp','analysis_session.cpp')]
    if not (args.reference_decisions or args.reference_kernels):
        unit_names=('analysis_unit.cpp','unit_json.cpp','unit_clock.cpp','unit_business.cpp','unit_continuation.cpp','unit_sources.cpp','unit_scopes.cpp',
                    'unit_investigation.cpp','unit_verdict_projection.cpp','unit_comparison.cpp',
                    'unit_operations.cpp','unit_population.cpp')
        missing=[name for name in unit_names if not (native/name).is_file()]
        if missing:raise FileNotFoundError('complete native unit modules not delivered: '+', '.join(missing))
        sources.extend(native/name for name in unit_names)
    if args.reference_decisions:
        sources=[source for source in sources if source.name not in ('decision_projection.cpp','analysis_core.cpp','pair_admission.cpp','trace_engine.cpp','mechanism_investigation.cpp','supplementary_work.cpp','scenario_investigation.cpp','investigation_tree.cpp','frame_engine.cpp','fact_store.cpp','analysis_evidence.cpp','analysis_dependencies.cpp','analysis_session.cpp')]
    if args.reference_kernels:
        sources=[native/name for name in ('interval_ops.cpp','trace_lexer.cpp','sys_decoder.cpp')]
    def source_snapshot():
        paths=sorted(set(sources)|set(native.glob('*.h')))
        return {str(path.resolve()):hashlib.sha256(path.read_bytes()).hexdigest() for path in paths}
    frozen_sources=source_snapshot()
    args.output.parent.mkdir(parents=True,exist_ok=True)
    compiler=Path(args.compiler)
    compiler_name=compiler.name.lower()
    is_msvc=compiler_name in ('cl','cl.exe')
    is_gcc=compiler_name in ('g++','g++.exe') or compiler_name.startswith('g++-')
    suffix_link=[]
    if is_msvc:
        if sys.platform!='win32':parser.error('MSVC is only supported on Windows')
        command=[args.compiler,'/nologo','/std:c++17','/O2','/EHsc','/LD','/W4','/WX']
        suffix=['/Fe:'+str(args.output.resolve())]
    else:
        command=[args.compiler,'-std=c++17','-O3','-Wall','-Wextra','-Werror','-shared']
        # These flags belong to the MinGW/GCC runtime.  LLVM's Windows
        # toolchain targets MSVC and rejects them under -Werror.
        if sys.platform=='win32':
            if is_gcc:command+=['-static-libgcc','-static-libstdc++']
        else:
            command+=['-fPIC','-pthread']
            if sys.platform.startswith('linux'):suffix_link=['-ldl']
        suffix=['-o',str(args.output.resolve())]
    if args.reference_kernels or args.reference_decisions:
        command.append('/DPERFSAGE_REFERENCE_PARSERS_ONLY' if is_msvc else '-DPERFSAGE_REFERENCE_PARSERS_ONLY')
    env=_windows_build_environment(dict(os.environ))
    if compiler.is_file():env['PATH']=str(compiler.resolve().parent)+os.pathsep+env.get('PATH','')
    if args.incremental:
        tool=Path(shutil.which(args.compiler) or args.compiler).resolve()
        attributes=tool.stat()
        headers=hashlib.sha256()
        for header in sorted(native.glob('*.h')):
            headers.update(header.name.encode('utf-8'));headers.update(header.read_bytes())
        identity=json.dumps(dict(compiler=str(tool),size=attributes.st_size,mtime=attributes.st_mtime_ns,
            flags=command,headers=headers.hexdigest(),include=env.get('INCLUDE'),platform=sys.platform),sort_keys=True)
        cache=args.output.parent/'native-objects'/hashlib.sha256(identity.encode('utf-8')).hexdigest()[:20]
        cache.mkdir(parents=True,exist_ok=True);objects=[]
        for index,source in enumerate(sources,1):
            digest=hashlib.sha256(source.read_bytes()).hexdigest()
            obj=cache/(source.stem+'-'+digest+('.obj' if sys.platform=='win32' else '.o'))
            if not obj.is_file():
                temporary=obj.with_suffix(obj.suffix+'.building')
                compile_flags=[part for part in command if part not in ('-shared','/LD')]
                compile_suffix=['/c','/Fo:'+str(temporary.resolve())] if is_msvc else ['-c','-o',str(temporary.resolve())]
                print('native_compile %d/%d %s'%(index,len(sources),source.name),flush=True)
                try:
                    subprocess.run(compile_flags+[str(source)]+compile_suffix,check=True,env=env)
                    if hashlib.sha256(source.read_bytes()).hexdigest()!=digest:
                        raise RuntimeError('native source changed during compilation; retry the build: '+source.name)
                    os.replace(temporary,obj)
                finally:
                    temporary.unlink(missing_ok=True)
            objects.append(str(obj))
        link=[args.compiler,'/nologo','/LD'] if is_msvc else [args.compiler,'-shared']
        if not is_msvc and sys.platform!='win32':link+=['-pthread']
        if is_gcc and sys.platform=='win32':link+=['-static-libgcc','-static-libstdc++']
        if source_snapshot()!=frozen_sources:raise RuntimeError('native sources/headers changed during build; retry from a stable source generation')
        subprocess.run(link+objects+suffix+suffix_link,check=True,env=env)
        if args.smoke_tests:
            tests=native.parent/'tests'
            for name in ('native_analysis_unit_query_smoke','native_analysis_unit_population_smoke',
                         'native_main_source_adaptation','native_parallel_2_investigation',
                         'native_parallel_3_continuation','native_parallel_4_population_history'):
                source=tests/(name+'.cpp')
                if not source.is_file():raise FileNotFoundError('native smoke source unavailable: '+str(source))
                target=args.output.parent/(name+('.exe' if sys.platform=='win32' else ''))
                if is_msvc:
                    flags=[args.compiler,'/nologo','/std:c++17','/EHsc','/O2','/W4','/WX','/UNDEBUG','/I'+str(native)]
                    destination=['/Fe:'+str(target.resolve())]
                else:
                    flags=[args.compiler,'-std=c++17','-O2','-Wall','-Wextra','-Werror','-UNDEBUG','-I'+str(native)]
                    if sys.platform!='win32':flags+=['-pthread']
                    destination=['-o',str(target.resolve())]
                subprocess.run(flags+[str(source)]+objects+destination+suffix_link,check=True,env=env)
                fixture_args=([str(tests/'fixtures'/'native_parallel'/'4'/'population_history.json')]
                    if name=='native_parallel_4_population_history' else [])
                subprocess.run([str(target.resolve())]+fixture_args,check=True,env=env)
    else:
        subprocess.run(command+[str(source) for source in sources]+suffix+suffix_link,check=True,env=env)
    if source_snapshot()!=frozen_sources:
        raise RuntimeError('native sources/headers changed during build; candidate was not accepted')
    args.output.with_suffix(args.output.suffix+'.build.json').write_text(json.dumps(dict(
        compiler=str(compiler),sources=frozen_sources,flags=command,incremental=args.incremental,
        artifact_sha256=hashlib.sha256(args.output.read_bytes()).hexdigest()),indent=2),encoding='utf-8')
    print(args.output.resolve());return 0


if __name__=='__main__':main()
