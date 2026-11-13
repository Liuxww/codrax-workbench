"""Compile the production source scheduler; do not substitute a Python model."""
import json
import os
from pathlib import Path
import shutil
import subprocess

from perfsage.vnext.build_native import _windows_build_environment
from perfsage.vnext.native_build_cache import NativeBuild


def test_production_source_lanes_refill_admission_order_and_cleanup(tmp_path):
    root=Path(__file__).resolve().parents[1]
    tool=os.environ.get('CXX') or shutil.which('clang++') or shutil.which('g++')
    assert tool,'Set CXX to the configured C++ compiler for native source-lane acceptance'
    environment=_windows_build_environment(dict(os.environ))
    flags=[tool,'-std=c++17','-O2','-Wall','-Wextra','-Werror','-UNDEBUG','-I'+str(root/'native')]
    link=[]
    if os.name=='nt':
        flags+=['-fms-runtime-lib=dll','-D_DISABLE_CONSTEXPR_MUTEX_CONSTRUCTOR']
        link+=['-fms-runtime-lib=dll']
    else:flags+=['-pthread'];link+=['-pthread']
    executable=tmp_path/('source-lanes.exe' if os.name=='nt' else 'source-lanes')
    builder=NativeBuild(tmp_path/'cache',tool,environment,jobs=1,reuse=True,is_msvc=False,source_root=root)
    try:
        objects=builder.objects([root/'tests/native_source_lanes.cpp'],flags)
        builder.run([tool,*map(str,objects),*link,'-o',str(executable)])
        result=subprocess.run([str(executable)],env=environment,capture_output=True,text=True,timeout=15,check=True)
        measurement=json.loads(result.stdout)
        assert measurement['baseline_ms']>0 and measurement['continuous_ms']>0
        (tmp_path/'measurement.json').write_text(json.dumps(measurement,indent=2),encoding='utf8')
        builder.validate()
    finally:builder.close()
