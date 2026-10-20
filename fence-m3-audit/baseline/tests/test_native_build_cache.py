"""Compiler-backed dependency/reuse tests; no Trace or analysis changes."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
from threading import Barrier,Lock

import pytest

from perfsage.vnext.native_build_cache import NativeBuild,make_dependencies
from perfsage.vnext.build_native import _windows_build_environment


def compiler():
    local=Path(__file__).resolve().parents[1]/'.toolchain/LLVM/bin/clang++.exe'
    value=str(local) if local.is_file() else shutil.which('clang++') or shutil.which('g++')
    if not value:pytest.skip('Clang/GCC required for real dependency/cache acceptance')
    return value


def test_make_dependencies_preserves_windows_drives_spaces_and_continuations():
    paths=make_dependencies('codrax-object: C:/a\\ b/x.cpp \\\n C:/a\\ b/header.h /sdk/a\\#b.h /sdk/a$$b.h\n')
    assert paths==sorted(str(Path(p).resolve()) for p in ('C:/a b/x.cpp','C:/a b/header.h','/sdk/a#b.h','/sdk/a$b.h'))


def fixture_sources(tmp_path):
    root=tmp_path/'source with spaces';root.mkdir();(root/'detail').mkdir()
    (root/'detail/value.h').write_text('#define NUMBER 7\n',encoding='utf-8')
    (root/'api.h').write_text('#include "detail/value.h"\n',encoding='utf-8')
    export='#ifdef _WIN32\n#define EXPORT __declspec(dllexport)\n#else\n#define EXPORT\n#endif\n'
    (root/'a.cpp').write_text(export+'#include "api.h"\n#if __has_include("optional.h")\n#include "optional.h"\n#endif\nextern "C" EXPORT int alpha(){return NUMBER;}\n',encoding='utf-8')
    (root/'b.cpp').write_text(export+'extern "C" EXPORT int beta(){return 2;}\n',encoding='utf-8')
    return root,[root/'a.cpp',root/'b.cpp']


def values(builder,objects,tmp_path,index):
    output=tmp_path/('result%d'%index+('.dll' if os.name=='nt' else '.so'))
    builder.run([builder.compiler,'-shared',*map(str,objects),'-o',str(output)])
    script='import ctypes,sys; d=ctypes.CDLL(sys.argv[1]); print(d.alpha(),d.beta())'
    return subprocess.check_output([sys.executable,'-c',script,str(output)],text=True).strip()


def test_real_dependencies_reuse_transitive_headers_dynamic_include_and_corruption(tmp_path):
    root,sources=fixture_sources(tmp_path);tool=compiler()
    flags=[tool,'-std=c++17','-O3','-Wall','-Wextra','-Werror']
    if os.name!='nt':flags.append('-fPIC')
    env=_windows_build_environment(dict(os.environ))
    cache=tmp_path/'persistent-cache'
    def run(index,extra=()):
        build=NativeBuild(cache,tool,env,jobs=2,reuse=True,is_msvc=False)
        try:
            objects=build.objects(sources,flags+list(extra))
            actual=values(build,objects,tmp_path,index)
            build.validate()
            return objects,dict(build.stats),actual
        finally:build.close()
    first,stats,actual=run(1)
    assert actual=='7 2' and stats['compiled']==2
    (root/'unrelated.h').write_text('#define UNUSED 1\n')
    unchanged,stats,_=run(2)
    assert unchanged==first and stats['compiled']==0 and stats['cache_hits']==2
    (root/'detail/value.h').write_text('#define NUMBER 9\n')
    changed,stats,actual=run(3)
    assert changed[0]!=first[0] and changed[1]==first[1]
    assert actual=='9 2' and stats['compiled']==1
    (root/'optional.h').write_text('#undef NUMBER\n#define NUMBER 23\n')
    dynamic,stats,actual=run(4)
    assert dynamic[0]!=changed[0] and dynamic[1]==changed[1]
    assert actual=='23 2' and stats['compiled']==1
    dynamic[1].write_bytes(b'corrupted cache')
    repaired,stats,actual=run(5)
    assert actual=='23 2' and stats['compiled']==1
    reused,stats,_=run(6)
    assert reused==repaired and stats['compiled']==0 and stats['cache_hits']==2
    objects,stats,_=run(7,['-DCHANGED_BUILD_FLAG=1'])
    assert objects!=repaired and stats['compiled']==2


def test_parallel_results_keep_source_order(tmp_path,monkeypatch):
    tool=compiler();build=NativeBuild(tmp_path/'cache',tool,dict(os.environ),jobs=2,reuse=True,is_msvc=False)
    barrier=Barrier(2);seen=[];lock=Lock()
    def compile(source,flags):
        with lock:seen.append(source)
        barrier.wait(timeout=5)
        return source
    monkeypatch.setattr(build,'compile',compile)
    try:assert build.objects(['first','second'],[])==['first','second']
    finally:build.close()
    assert set(seen)=={'first','second'}


def test_changed_dependency_during_compilation_is_not_cached(tmp_path,monkeypatch):
    root,sources=fixture_sources(tmp_path);tool=compiler()
    build=NativeBuild(tmp_path/'cache',tool,_windows_build_environment(dict(os.environ)),jobs=1,reuse=True,is_msvc=False)
    run=build.run
    def changing(command,**kwargs):
        run(command,**kwargs)
        if '-c' in command:(root/'detail/value.h').write_text('#define NUMBER 99\n')
    monkeypatch.setattr(build,'run',changing)
    try:
        with pytest.raises(RuntimeError,match='dependency changed'):
            build.objects(sources[:1],[tool,'-std=c++17','-O3','-Wall','-Wextra','-Werror'])
        assert not list(build.cache.glob('*.obj')) and not list(build.cache.glob('*.o'))
    finally:build.close()


def test_msvc_preprocessor_line_records_are_dependencies(tmp_path,monkeypatch):
    source=tmp_path/'test.cpp';source.write_text('')
    header=tmp_path/'sdk header.h';header.write_text('')
    tool=compiler();build=NativeBuild(tmp_path/'cache',tool,dict(os.environ),jobs=1,reuse=True,is_msvc=True)
    def preprocess(command,stdout):
        assert '/E' in command
        stdout.write(('#line 1 "'+str(source)+'"\n#line 1 "'+str(header)+'"\n').encode('utf-8'))
    monkeypatch.setattr(build,'run',preprocess)
    try:assert set(build.scan(source,[],build.work))=={str(source),str(header)}
    finally:build.close()


def test_failed_build_preserves_previous_library(tmp_path,monkeypatch):
    from perfsage.vnext import build_native,native_build_cache
    target=tmp_path/'existing.dll';target.write_bytes(b'previous accepted library')
    class FailedBuild:
        def __init__(self,*args,**kwargs):pass
        def objects(self,*args):raise subprocess.CalledProcessError(2,['synthetic compiler'])
        def close(self):pass
    monkeypatch.setattr(native_build_cache,'NativeBuild',FailedBuild)
    with pytest.raises(subprocess.CalledProcessError):
        build_native.main(['--compiler',compiler(),'--incremental','--output',str(target)])
    assert target.read_bytes()==b'previous accepted library'
    assert not target.with_suffix('.dll.build.json').exists()
