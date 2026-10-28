"""Build and load standard synchronization under the host Python CRT."""
import subprocess
import sys

import pytest

from perfsage.vnext import build_native
from test_native_build_cache import compiler


@pytest.mark.skipif(sys.platform!='win32',reason='Windows MSVC STL runtime compatibility')
def test_built_library_mutex_works_with_python_loaded_runtime(tmp_path,monkeypatch):
    native=tmp_path/'native';native.mkdir()
    (native/'interval_ops.cpp').write_text(
        '#include <mutex>\n#include <condition_variable>\n#include <chrono>\n'
        'extern "C" __declspec(dllexport) int lock_probe(){'
        'std::mutex mutex;std::condition_variable ready;std::unique_lock<std::mutex> hold(mutex);'
        'ready.wait_for(hold,std::chrono::milliseconds(1),[]{return true;});return 1;}\n')
    for name in ('trace_lexer.cpp','sys_decoder.cpp'):(native/name).write_text('// fixture\n')
    monkeypatch.setattr(build_native,'_source_directory',lambda:native)
    output=tmp_path/'mutex.dll'
    assert build_native.main(['--compiler',compiler(),'--reference-kernels',
                              '--incremental','--output',str(output),'--cache-dir',str(tmp_path/'cache')])==0
    script='import ctypes,sys; assert ctypes.CDLL(sys.argv[1]).lock_probe()==1'
    result=subprocess.run([sys.executable,'-B','-c',script,str(output)],capture_output=True,text=True)
    assert result.returncode==0,result.stderr
