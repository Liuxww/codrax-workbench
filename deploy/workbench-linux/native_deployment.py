"""Shared native build, validation and publication for Linux deployment."""
import os
import shutil


# Run in the deployment/service interpreter, against the exact candidate path.
# Loading alone accepts older kernels that cannot serve the current worker.
NATIVE_CHECK = '''import ctypes,sys
library=ctypes.CDLL(sys.argv[1])
for name in ('perfsage_interval_abi','perfsage_analysis_unit_abi',
             'perfsage_analysis_unit_transport_abi','perfsage_analysis_unit_stream_abi'):
    capability=getattr(library,name,None)
    if capability is None:raise RuntimeError('native validation missing '+name+' in '+sys.argv[1])
    capability.argtypes=();capability.restype=ctypes.c_int
    actual=capability()
    if actual!=1:raise RuntimeError('native validation '+name+' expected=1 actual='+str(actual)+' in '+sys.argv[1])
for name in ('perfsage_execute_analysis_unit','perfsage_reduce_analysis_units',
             'perfsage_analysis_unit_result_free','perfsage_execute_analysis_unit_stream',
             'perfsage_reduce_analysis_units_stream','perfsage_reduce_analysis_units_observed',
             'perfsage_execute_analysis_unit_owned','perfsage_native_outcome_tools',
             'perfsage_native_outcome_checkpoint','perfsage_native_outcome_free'):
    if not hasattr(library,name):raise RuntimeError('native validation missing '+name+' in '+sys.argv[1])
'''


def build_native(repo, stage, python, env, runner, *, smoke_tests=False):
    """Publish only a built and loadable candidate; preserve an existing library."""
    library = stage / 'libperfsage_vnext.so'
    options = ['--smoke-tests'] if smoke_tests else []
    runner([python, '-m', 'perfsage.vnext.build_native', '--incremental',
            *options, '--cache-dir', repo / 'runtime/build/native-cache',
            '--output', library], env)
    if not library.is_file():
        raise ValueError('Native compiler did not produce ' + str(library))
    runner([python, '-c', NATIVE_CHECK, library], env)
    target = repo / 'build/libperfsage_vnext.so'
    if not target.parent.exists():
        target.parent.mkdir(parents=True)
        target.parent.chmod(0o755)
    if target.exists():
        shutil.copy2(target, stage / 'libperfsage_vnext.so.before')
    library.chmod(0o644)
    os.replace(library, target)
