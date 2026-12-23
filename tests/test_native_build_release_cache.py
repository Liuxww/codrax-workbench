"""Tiny real builds prove portable reuse without weakening release receipts."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys

import native_deployment
from perfsage.vnext import build_native
from perfsage.vnext.native_build_cache import NativeBuild
from test_native_build_cache import compiler,fixture_sources,values


EXPORT='#ifdef _WIN32\n#define EXPORT __declspec(dllexport)\n#else\n#define EXPORT\n#endif\n'


def test_python_only_release_reuses_cpp_and_keeps_current_receipt(tmp_path,monkeypatch):
    first=tmp_path/'release one';native=first/'native';native.mkdir(parents=True)
    external=tmp_path/'release one sdk'/'external.h';external.parent.mkdir()
    external.write_text('inline const char* external_file(){return __FILE__;}\n')
    (native/'api.h').write_text('#define NUMBER 7\ninline const char* header_file(){return __FILE__;}\n')
    (native/'interval_ops.cpp').write_text(EXPORT+'#include "api.h"\n#include "'+external.as_posix()+'"\n'
        'extern "C" EXPORT int alpha(){return NUMBER;}\n'
        'extern "C" EXPORT const char* source_name(){return __FILE__;}\n'
        'extern "C" EXPORT const char* header_name(){return header_file();}\n'
        'extern "C" EXPORT const char* external_name(){return external_file();}\n')
    (native/'trace_lexer.cpp').write_text(EXPORT+'extern "C" EXPORT int beta(){return 2;}\n')
    (native/'sys_decoder.cpp').write_text('int unused(){return 3;}\n')
    (native/'window_snapshot.cpp').write_text('int snapshot(){return 4;}\n')
    (first/'orchestration.py').write_text('VERSION=1\n')
    second=tmp_path/'release two';shutil.copytree(first,second)
    (second/'orchestration.py').write_text('VERSION=2\n')
    tool=compiler();cache=tmp_path/'shared cache'

    def run(release,index):
        monkeypatch.setattr(build_native,'_source_directory',lambda:release/'native')
        output=tmp_path/('candidate%d'%index+('.dll' if os.name=='nt' else '.so'))
        assert build_native.main(['--compiler',tool,'--reference-kernels','--incremental',
            '--jobs','2','--cache-dir',str(cache),'--output',str(output)])==0
        receipt=native_deployment.verify_build_receipt(output,release)
        script=('import ctypes,json,sys; d=ctypes.CDLL(sys.argv[1]); '
            'd.source_name.restype=ctypes.c_char_p; d.header_name.restype=ctypes.c_char_p; d.external_name.restype=ctypes.c_char_p; '
            'print(json.dumps([d.alpha(),d.beta(),d.source_name().decode(),d.header_name().decode(),d.external_name().decode()]))')
        actual=json.loads(subprocess.check_output([sys.executable,'-c',script,str(output)],text=True))
        return receipt,actual

    before,original=run(first,1)
    after,reused=run(second,2)
    assert before['build_stats']['production']['compiled']==4
    assert after['build_stats']['production']['compiled']==0
    assert after['build_stats']['production']['cache_hits']==4
    assert original==reused
    assert [Path(name).as_posix() for name in reused[2:4]]==['native/interval_ops.cpp','native/api.h']
    assert Path(reused[4]).is_absolute() and Path(reused[4]).resolve()==external.resolve()
    assert all(Path(name).parent==second/'native' for name in after['sources'])
    assert any('-ffile-prefix-map='+str(second)+os.sep+'=./'==flag for flag in after['flags'])

    # A changed transitive header recompiles its consumer; other objects survive.
    (second/'native/api.h').write_text('#define NUMBER 9\ninline const char* header_file(){return __FILE__;}\n')
    changed,actual=run(second,3)
    assert actual[:2]==[9,2]
    assert changed['build_stats']['production']['compiled']==1
    assert changed['build_stats']['production']['cache_hits']==3
    (second/'native/trace_lexer.cpp').write_text(EXPORT+'extern "C" EXPORT int beta(){return 5;}\n')
    changed,actual=run(second,4)
    assert actual[:2]==[9,5]
    assert changed['build_stats']['production']['compiled']==1
    assert changed['build_stats']['production']['cache_hits']==3
    print('cross_release_build_comparison '+json.dumps({
        'initial':before['build_stats'],'python_only':after['build_stats']},sort_keys=True))


def test_portable_cache_preserves_external_headers_and_literal_flags(tmp_path):
    first,sources=fixture_sources(tmp_path)
    external=tmp_path/'external sdk';external.mkdir()
    (external/'external.h').write_text('#define EXTERNAL 7\n')
    sources[0].write_text(sources[0].read_text().replace('#include "api.h"',
        '#include "api.h"\n#include <external.h>').replace('return NUMBER;','return EXTERNAL;'))
    second=tmp_path/'next release';shutil.copytree(first,second)
    tool=compiler();env=build_native._windows_build_environment(dict(os.environ));cache=tmp_path/'cache'

    def run(root,index,extra=()):
        builder=NativeBuild(cache,tool,env,jobs=2,reuse=True,is_msvc=False,source_root=root)
        flags=[tool,'-std=c++17','-O3','-I',str(root),'-I'+str(external),*extra]
        if os.name!='nt':flags.append('-fPIC')
        try:
            objects=builder.objects([root/source.name for source in sources],flags)
            actual=values(builder,objects,tmp_path,index)
            builder.validate()
            assert str(external/'external.h') in builder.dependencies
            assert str(root/'a.cpp') in builder.dependencies
            return dict(builder.stats),actual
        finally:builder.close()

    stats,actual=run(first,1)
    assert stats['compiled']==2 and actual=='7 2'
    stats,actual=run(second,2)
    assert stats['compiled']==0 and stats['cache_hits']==2 and actual=='7 2'
    (external/'external.h').write_text('#define EXTERNAL 11\n')
    stats,actual=run(second,3)
    assert stats['compiled']==1 and stats['cache_hits']==1 and actual=='11 2'
    stats,_=run(second,4,['-DRELEASE_LITERAL="'+first.as_posix()+'"'])
    assert stats['compiled']==2
    stats,_=run(second,5,['-DRELEASE_LITERAL="'+second.as_posix()+'"'])
    assert stats['compiled']==2
