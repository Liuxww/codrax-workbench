"""C++ driver identity and fail-closed Linux shared-library publication."""
import os
from pathlib import Path
import shutil
import subprocess
import sys

import pytest

from perfsage.vnext.native_build_cache import NativeBuild


def test_builder_does_not_resolve_cpp_driver_alias(tmp_path,monkeypatch):
    target=tmp_path/'clang';target.write_bytes(b'compiler binary')
    driver=tmp_path/'clang++';driver.write_bytes(target.read_bytes())
    resolve=Path.resolve
    def resolving(path,*args,**kwargs):
        return target if path==driver else resolve(path,*args,**kwargs)
    monkeypatch.setattr(Path,'resolve',resolving)
    builder=NativeBuild(tmp_path/'cache',driver,dict(os.environ),jobs=1,reuse=True,is_msvc=False)
    try:
        assert builder.compiler==str(driver)
        assert builder.tool['path']==str(driver)
        assert builder.tool['sha256']
    finally:builder.close()


@pytest.mark.parametrize('link_fails',[False,True])
def test_linux_link_preserves_cpp_driver_and_checks_symbols_before_publication(tmp_path,monkeypatch,link_fails):
    from perfsage.vnext import build_native,native_build_cache
    native=tmp_path/'native';native.mkdir()
    for name in ('interval_ops.cpp','trace_lexer.cpp','sys_decoder.cpp'):(native/name).write_text('// fixture\n')
    driver=tmp_path/'clang++';driver.write_bytes(b'compiler')
    target=tmp_path/'clang';target.write_bytes(b'compiler')
    output=tmp_path/'existing.so';output.write_bytes(b'previous accepted library')
    commands=[]
    class Build:
        def __init__(self,cache,compiler,*args,**kwargs):
            assert compiler==driver
            self.work=tmp_path/'work';self.work.mkdir();self.stats={}
        def objects(self,sources,flags):
            assert Path(flags[0])==driver
            return [tmp_path/'fixture.o']
        def validate(self):pass
        def run(self,command):
            commands.append(command)
            assert Path(command[0])==driver
            assert '-Wl,-z,defs' in command and '-ldl' in command
            if link_fails:raise subprocess.CalledProcessError(1,command)
            Path(command[command.index('-o')+1]).write_bytes(b'new accepted library')
        def close(self):pass
    resolve=Path.resolve
    monkeypatch.setattr(Path,'resolve',lambda path,*args,**kwargs:target if path==driver else resolve(path,*args,**kwargs))
    monkeypatch.setattr(build_native.sys,'platform','linux')
    monkeypatch.setattr(build_native,'_source_directory',lambda:native)
    monkeypatch.setattr(native_build_cache,'NativeBuild',Build)
    args=['--compiler',str(driver),'--reference-kernels','--incremental','--output',str(output)]
    if link_fails:
        with pytest.raises(subprocess.CalledProcessError):build_native.main(args)
        assert output.read_bytes()==b'previous accepted library'
        assert not output.with_suffix('.so.build.json').exists()
    else:
        assert build_native.main(args)==0
        assert output.read_bytes()==b'new accepted library'
    assert len(commands)==1


@pytest.mark.skipif(not sys.platform.startswith('linux'),reason='actual Linux runtime/linker acceptance')
def test_linux_cpp_symlink_links_rtti_and_rejects_missing_symbols(tmp_path):
    compiler=shutil.which('clang++')
    if compiler is None:pytest.skip('clang++ required')
    alias=tmp_path/'clang++';alias.symlink_to(Path(compiler).resolve())
    source=tmp_path/'rtti.cpp'
    source.write_text('#include <typeinfo>\n#include <string>\n'
        'struct Base {virtual ~Base()=default;}; struct Child:Base{};\n'
        'extern "C" int check(){Child child; Base* b=&child; '
        'std::string name(typeid(*b).name()); return !name.empty() && dynamic_cast<Child*>(b)!=nullptr;}\n')
    builder=NativeBuild(tmp_path/'cache',alias,dict(os.environ),jobs=1,reuse=True,is_msvc=False)
    try:
        objects=builder.objects([source],[str(alias),'-std=c++17','-O3','-Wall','-Wextra','-Werror','-fPIC'])
        library=tmp_path/'rtti.so'
        builder.run([builder.compiler,'-shared',*map(str,objects),'-Wl,-z,defs','-o',str(library)])
        subprocess.run([sys.executable,'-c',
            'import ctypes,sys; assert ctypes.CDLL(sys.argv[1]).check()==1',str(library)],check=True)
        broken=tmp_path/'broken.cpp';broken.write_text('extern void missing_symbol(); void caller(){missing_symbol();}\n')
        with pytest.raises(subprocess.CalledProcessError):
            builder.run([builder.compiler,'-shared','-fPIC',str(broken),'-Wl,-z,defs','-o',str(tmp_path/'broken.so')])
    finally:builder.close()
