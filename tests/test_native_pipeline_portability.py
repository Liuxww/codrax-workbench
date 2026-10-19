"""Compile the actual tail-bound expression under LP64 and LLP64 deduction."""
from pathlib import Path
import shutil
import subprocess

import pytest


ROOT=Path(__file__).resolve().parents[1]


@pytest.mark.parametrize('target',['x86_64-unknown-linux-gnu','x86_64-pc-windows-msvc'])
def test_pipeline_tail_bound_has_one_integer_type(tmp_path,target):
    compiler=ROOT/'.toolchain/LLVM/bin/clang++.exe'
    if not compiler.is_file():
        found=shutil.which('clang++')
        if not found:pytest.skip('Clang cross-target type checking unavailable')
        compiler=Path(found)
    source=(ROOT/'native/unit_window_submission.cpp').read_text('utf8')
    expression=next(line.strip().rstrip(';') for line in source.splitlines()
                    if 'std::max(b,a<=' in line)
    probe=tmp_path/'tail.cpp'
    # Only the standard two-argument max signature is required to check template
    # deduction; no Linux sysroot is installed on the Windows build machine.
    prefix='namespace std { template<class T> const T& max(const T&,const T&); }\nusing I=__INT64_TYPE__;\n'
    def check(expr):
        probe.write_text(prefix+'I tail(I a,I b) {return '+expr+';}\n',encoding='utf8')
        return subprocess.run([str(compiler),'--target='+target,'-std=c++17','-fsyntax-only',str(probe)],
                              stdout=subprocess.PIPE,stderr=subprocess.PIPE,text=True)
    fixed=check(expression)
    assert fixed.returncode==0,fixed.stderr
    old=check('std::max(b,a<=9007198254740991LL?a+1000000000LL:b)')
    if 'linux' in target:
        assert old.returncode!=0 and 'max' in old.stderr
    else:
        assert old.returncode==0,old.stderr
