"""Shared native build, validation and publication for Linux deployment."""
import os
import shutil
import hashlib
import json
from pathlib import Path
import sys


def verify_build_receipt(library,repo):
    """Verify the builder's existing complete source and artifact receipt."""
    library=Path(library);native=(Path(repo)/'native').resolve()
    receipt=library.with_suffix(library.suffix+'.build.json')
    if library.is_symlink() or receipt.is_symlink():raise ValueError('native build pair contains a link: '+str(library))
    value=json.loads(receipt.read_text(encoding='utf8'))
    if not isinstance(value,dict):raise ValueError('native build receipt must be an object: '+str(receipt))
    if value.get('artifact_sha256')!=hashlib.sha256(library.read_bytes()).hexdigest():
        raise ValueError('native build artifact SHA256 mismatch: '+str(library))
    sources=value.get('sources')
    if not isinstance(sources,dict) or not sources:raise ValueError('native build source inventory missing: '+str(receipt))
    if any(not isinstance(name,str) or not isinstance(digest,str) for name,digest in sources.items()):
        raise ValueError('native build source inventory must contain path/digest strings: '+str(receipt))
    # Match the builder's complete vendor trees, including licenses.
    expected={path.resolve() for path in native.iterdir() if path.suffix in ('.cpp','.h')}
    expected.update(path.resolve() for folder in ('boost','third_party')
                    for path in (native/folder).rglob('*') if path.is_file())
    observed={Path(name).resolve() for name in sources}
    if observed!=expected or len(observed)!=len(sources):
        missing=sorted(str(path) for path in expected-observed)
        unexpected=sorted(str(path) for path in observed-expected)
        raise ValueError('native build source inventory differs from project: '+str(receipt)+
                         '; missing_from_receipt='+str(missing[:5])+' (total='+str(len(missing))+')'+
                         '; unexpected_in_receipt='+str(unexpected[:5])+' (total='+str(len(unexpected))+')')
    for name,digest in sources.items():
        path=Path(name)
        if path.is_symlink() or native not in path.resolve().parents or hashlib.sha256(path.read_bytes()).hexdigest()!=digest:
            raise ValueError('native build source changed: '+str(path))
    return value


def verify_runtime(library,repo):
    """Run as the service account with its final environment, before ExecStart."""
    import perfsage
    root=Path(repo).resolve()
    if (root/'release.json').exists():
        from release_runtime import verify_release
        verify_release(root)
        if Path(sys.prefix).resolve()!=(root/'venv').resolve():
            raise RuntimeError('service Python environment mismatch: '+sys.prefix)
        identity=json.loads((root/'interpreter.json').read_text(encoding='utf8'))
        if sys.version!=identity['version']:
            raise RuntimeError('service Python version mismatch: '+sys.version)
    package=Path(perfsage.__file__).resolve().parent
    if package!=(root/'src/perfsage').resolve():
        raise RuntimeError('service Python source mismatch: '+str(package))
    from perfsage.native_library import discover_native_library
    selected=discover_native_library()
    if selected is None or selected.resolve()!=Path(library).resolve():
        raise RuntimeError('service native library mismatch: selected='+str(selected)+' expected='+str(library))
    previous=sys.argv
    try:
        sys.argv=['native-check',str(library),str(root)]
        exec(NATIVE_CHECK,{})
    finally:sys.argv=previous


# Run in the deployment/service interpreter, against the exact candidate path.
# Loading alone accepts older kernels that cannot serve the current worker.
NATIVE_CHECK = '''import ctypes,json,sys
from pathlib import Path
if len(sys.argv)!=3:raise RuntimeError('native validation requires library and project root')
sys.path.insert(0,str(Path(sys.argv[2])/'deploy/workbench-linux'))
from native_deployment import verify_build_receipt
receipt=verify_build_receipt(sys.argv[1],sys.argv[2])
library=ctypes.CDLL(sys.argv[1])
for name in ('perfsage_interval_abi','perfsage_analysis_unit_abi',
             'perfsage_analysis_unit_transport_abi','perfsage_analysis_unit_stream_abi',
             'perfsage_analysis_unit_stream64_abi','perfsage_analysis_unit_tool_pipeline_abi',
             'perfsage_analysis_unit_io_mapping_abi','perfsage_sys_text_export_abi',
             'perfsage_ftrace_text_export_abi'):
    capability=getattr(library,name,None)
    if capability is None:raise RuntimeError('native validation missing '+name+' in '+sys.argv[1])
    capability.argtypes=();capability.restype=ctypes.c_int
    actual=capability()
    if actual!=1:raise RuntimeError('native validation '+name+' expected=1 actual='+str(actual)+' in '+sys.argv[1])
for name in ('perfsage_execute_analysis_unit','perfsage_reduce_analysis_units',
             'perfsage_execute_analysis_unit_consume_sources','perfsage_execute_analysis_unit_read_files',
             'perfsage_execute_analysis_unit_read_snapshots',
             'perfsage_snapshot_create','perfsage_snapshot_append','perfsage_snapshot_free',
             'perfsage_snapshot_storage_bytes',
             'perfsage_analysis_unit_result_free','perfsage_execute_analysis_unit_stream',
             'perfsage_reduce_analysis_units_stream','perfsage_reduce_analysis_units_observed',
             'perfsage_execute_analysis_unit_stream64','perfsage_reduce_analysis_units_stream64',
             'perfsage_execute_analysis_unit_owned','perfsage_native_outcome_tools',
             'perfsage_native_outcome_checkpoint','perfsage_native_outcome_checkpoint64','perfsage_native_outcome_free',
             'perfsage_sys_export_text','perfsage_sys_text_export_error',
             'perfsage_ftrace_export_text','perfsage_ftrace_text_export_error'):
    if not hasattr(library,name):raise RuntimeError('native validation missing '+name+' in '+sys.argv[1])
print('native_validation '+json.dumps(dict(library=str(Path(sys.argv[1]).resolve()),
    source=str(Path(sys.argv[2]).resolve()),artifact_sha256=receipt['artifact_sha256'],stream64_abi=1)),flush=True)
'''


def build_native(repo, stage, python, env, runner, *, smoke_tests=False,cache_dir=None):
    """Publish only a built and loadable candidate; preserve an existing library."""
    library = stage / 'libperfsage_vnext.so'
    options = ['--smoke-tests'] if smoke_tests else []
    runner([python, '-m', 'perfsage.vnext.build_native', '--incremental',
            *options, '--cache-dir', cache_dir or repo / 'runtime/build/native-cache',
            '--output', library], env)
    if not library.is_file():
        raise ValueError('Native compiler did not produce ' + str(library))
    verify_build_receipt(library,repo)
    runner([python, '-c', NATIVE_CHECK, library,repo], env)
    verify_build_receipt(library,repo)  # Source changes during load are not a valid candidate.
    target = repo / 'build/libperfsage_vnext.so'
    if not target.parent.exists():
        target.parent.mkdir(parents=True)
        target.parent.chmod(0o755)
    if target.exists():
        shutil.copy2(target, stage / 'libperfsage_vnext.so.before')
    receipt=library.with_suffix(library.suffix+'.build.json')
    target_receipt=target.with_suffix(target.suffix+'.build.json')
    had_library=target.exists();had_receipt=target_receipt.exists()
    if had_receipt:shutil.copy2(target_receipt,stage/'libperfsage_vnext.so.build.json.before')
    library.chmod(0o644)
    receipt.chmod(0o644)
    published=False
    try:
        os.replace(library,target);published=True
        os.replace(receipt,target_receipt)
    except Exception as publication_error:
        if published:
            try:
                if had_library:shutil.copy2(stage/'libperfsage_vnext.so.before',target)
                else:target.unlink()
                if had_receipt:shutil.copy2(stage/'libperfsage_vnext.so.build.json.before',target_receipt)
                else:target_receipt.unlink(missing_ok=True)
            except Exception as rollback_error:raise publication_error from rollback_error
        raise


if __name__=='__main__':
    if len(sys.argv)!=4 or sys.argv[1]!='--runtime':
        raise SystemExit('usage: native_deployment.py --runtime LIBRARY PROJECT_ROOT')
    verify_runtime(sys.argv[2],sys.argv[3])
