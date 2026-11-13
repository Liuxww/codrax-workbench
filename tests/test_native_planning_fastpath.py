"""Compile the production prefix guards against the unchanged regex oracle."""
import json
import os
from pathlib import Path
import shutil
import subprocess

from perfsage.vnext.build_native import _windows_build_environment
from perfsage.vnext.native_build_cache import NativeBuild


def test_prefix_guards_keep_regex_language_and_bounded_timing(tmp_path):
    root=Path(__file__).resolve().parents[1]
    tool=os.environ.get('CXX') or shutil.which('clang++') or shutil.which('g++')
    assert tool,'Set CXX to the configured native compiler'
    env=_windows_build_environment(dict(os.environ))
    flags=[tool,'-std=c++17','-O2','-Wall','-Wextra','-Werror','-UNDEBUG','-I'+str(root/'native')]
    extra=['-fms-runtime-lib=dll','-D_DISABLE_CONSTEXPR_MUTEX_CONSTRUCTOR'] if os.name=='nt' else ['-pthread']
    flags+=extra
    binary=tmp_path/('prefix.exe' if os.name=='nt' else 'prefix')
    builder=NativeBuild(tmp_path/'cache',tool,env,jobs=1,reuse=True,is_msvc=False,source_root=root)
    try:
        objects=builder.objects([root/'tests/native_frame_prefix.cpp'],flags)
        builder.run([tool,*map(str,objects),*extra,'-o',str(binary)])
        result=subprocess.run([str(binary)],env=env,capture_output=True,text=True,timeout=30,check=True)
        measurement=json.loads(result.stdout)
        assert measurement['corpus']>500 and measurement['baseline_ms']>0
        assert 'group=scope_plan status=completed' in result.stderr
        assert 'scope_collect_frames_ms=' in result.stderr and 'scope_finalize_ms=' in result.stderr
        assert result.stderr.count('scope_collect_frames_ms=')==result.stderr.count('scope_finalize_ms=')==1
        (tmp_path/'measurement.json').write_text(json.dumps(measurement,indent=2),encoding='utf8')
        builder.validate()
    finally:builder.close()
