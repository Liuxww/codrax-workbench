"""Build the optional PerfSage vNext C++ acceleration library."""
import argparse
import os
from pathlib import Path
import subprocess
import sys
import shutil
import tempfile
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
        if not all((candidate/name).is_file() for name in ('public_lifecycle.cpp','public_lifecycle.h','ffrt_markers.h','fence_chain.cpp','state_queries.h','supplementary_work.cpp','supplementary_work.h','scenario_investigation.cpp','scenario_investigation.h','investigation_tree.cpp','investigation_tree.h')):
            continue
        if all((candidate/name).is_file() for name in ('interval_ops.cpp','interval_sets.cpp','interval_sets.h','state_queries.cpp','span_queries.cpp','point_queries.cpp','function_tree.cpp','function_load.cpp','frequency_queries.cpp','thread_names.cpp','line_filter.cpp','text_replacements.cpp','sequence_matching.cpp','decision_projection.cpp','analysis_core.cpp','analysis_core.h','trace_engine.cpp','trace_engine.h','mechanism_investigation.cpp','mechanism_investigation.h','frame_engine.cpp','frame_engine.h','kernel_api.h','trace_lexer.cpp','sys_decoder.cpp')):
            return candidate
    raise FileNotFoundError('PerfSage native sources are not installed; reinstall the complete package')


def main(argv=None):
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--compiler',help='MSVC, GCC or Clang C++ compiler; auto-detected when omitted')
    parser.add_argument('--output',type=Path,help='output library; defaults to the project build directory')
    parser.add_argument('--reference-kernels',action='store_true',
                        help='Verification only: same parsers and original interval ABI, without optional new numeric kernels')
    parser.add_argument('--reference-decisions',action='store_true',
                        help='Verification only: keep numeric kernels, omit native decisions/projections')
    args=parser.parse_args(argv)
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
        'interval_ops.cpp','interval_sets.cpp','state_queries.cpp','span_queries.cpp','point_queries.cpp','function_tree.cpp','function_load.cpp','frequency_queries.cpp','thread_names.cpp','line_filter.cpp','text_replacements.cpp','sequence_matching.cpp','decision_projection.cpp','diagnostic_counters.cpp','analysis_core.cpp','pair_admission.cpp','trace_engine.cpp','mechanism_investigation.cpp','supplementary_work.cpp','scenario_investigation.cpp','investigation_tree.cpp','frame_engine.cpp','fence_chain.cpp','trace_lexer.cpp','sys_decoder.cpp')]
    if args.reference_decisions:
        sources=[source for source in sources if source.name not in ('decision_projection.cpp','analysis_core.cpp','pair_admission.cpp','trace_engine.cpp','mechanism_investigation.cpp','supplementary_work.cpp','scenario_investigation.cpp','investigation_tree.cpp','frame_engine.cpp')]
    if args.reference_kernels:
        sources=[native/name for name in ('interval_ops.cpp','trace_lexer.cpp','sys_decoder.cpp')]
    args.output.parent.mkdir(parents=True,exist_ok=True)
    compiler=Path(args.compiler)
    compiler_name=compiler.name.lower()
    is_msvc=compiler_name in ('cl','cl.exe')
    is_gcc=compiler_name in ('g++','g++.exe') or compiler_name.startswith('g++-')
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
        else:command+=['-fPIC']
        suffix=['-o',str(args.output.resolve())]
    env=_windows_build_environment(dict(os.environ))
    if compiler.is_file():env['PATH']=str(compiler.resolve().parent)+os.pathsep+env.get('PATH','')
    subprocess.run(command+[str(source) for source in sources]+suffix,check=True,env=env)
    print(args.output.resolve());return 0


if __name__=='__main__':main()
