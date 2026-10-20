"""Shared native build, validation and publication for Linux deployment."""
import os
import shutil


def build_native(repo, stage, python, env, runner, *, smoke_tests=False):
    """Publish only a built and loadable candidate; preserve an existing library."""
    library = stage / 'libperfsage_vnext.so'
    options = ['--smoke-tests'] if smoke_tests else []
    runner([python, '-m', 'perfsage.vnext.build_native', '--incremental',
            *options, '--cache-dir', repo / 'runtime/build/native-cache',
            '--output', library], env)
    if not library.is_file():
        raise ValueError('Native compiler did not produce ' + str(library))
    runner([python, '-c', 'import ctypes,sys; ctypes.CDLL(sys.argv[1])', library], env)
    target = repo / 'build/libperfsage_vnext.so'
    if not target.parent.exists():
        target.parent.mkdir(parents=True)
        target.parent.chmod(0o755)
    if target.exists():
        shutil.copy2(target, stage / 'libperfsage_vnext.so.before')
    library.chmod(0o644)
    os.replace(library, target)
