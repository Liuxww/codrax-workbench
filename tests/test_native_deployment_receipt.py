"""A loadable DLL alone does not prove that its source/build identity matches."""
import hashlib
import json
from pathlib import Path
import sys
import os
import subprocess

import pytest

import native_deployment as deployment
from source_deployment_fixture import native_candidate


def candidate(root):
    source=root/'native/core.cpp';source.parent.mkdir();source.write_bytes(b'controlled source')
    library=root/'candidate.so';library.write_bytes(b'candidate')
    receipt=library.with_suffix(library.suffix+'.build.json')
    value=dict(artifact_sha256=hashlib.sha256(library.read_bytes()).hexdigest(),
        sources={str(source.resolve()):hashlib.sha256(source.read_bytes()).hexdigest()})
    receipt.write_text(json.dumps(value),encoding='utf8')
    return library,receipt,source,value


@pytest.mark.parametrize('fault',['missing','library','source','added_source','outside_source','empty'])
def test_candidate_build_receipt_rejects_drift_before_abi_load(tmp_path,fault):
    library,receipt,source,value=candidate(tmp_path)
    if fault=='missing':receipt.unlink()
    elif fault=='library':library.write_bytes(b'other candidate')
    elif fault=='source':source.write_bytes(b'changed source')
    elif fault=='added_source':(source.parent/'new.h').write_bytes(b'new header')
    elif fault=='outside_source':
        value['sources']={str(tmp_path/'outside.cpp'):'a'*64};receipt.write_text(json.dumps(value))
    else:
        value['sources']={};receipt.write_text(json.dumps(value))
    with pytest.raises((ValueError,OSError)):deployment.verify_build_receipt(library,tmp_path)


def test_complete_current_build_receipt_is_accepted(tmp_path):
    library,_,_,value=candidate(tmp_path)
    assert deployment.verify_build_receipt(library,tmp_path)==value


def test_overlay_oh_dependencies_are_archived_before_receipt_validation(tmp_path):
    from source_runtime import retire_sources
    library,_,_,value=candidate(tmp_path)
    root=Path(__file__).resolve().parents[1]
    manifest=tmp_path/'deploy/workbench-linux/retired-source.json'
    manifest.parent.mkdir(parents=True)
    manifest.write_bytes((root/'deploy/workbench-linux/retired-source.json').read_bytes())
    paths=['native/unit_oh_frame_dependencies.cpp','native/unit_oh_frame_dependencies.h']
    for name in paths:(tmp_path/name).write_bytes(b'old operator source')
    with pytest.raises(ValueError,match='missing_from_receipt=.*unit_oh_frame_dependencies'):
        deployment.verify_build_receipt(library,tmp_path)
    stage=tmp_path/'stage'
    assert {row['path'] for row in retire_sources(tmp_path,stage)}==set(paths)
    for name in paths:
        assert not (tmp_path/name).exists()
        assert (stage/'retired-source'/name).read_bytes()==b'old operator source'
    assert deployment.verify_build_receipt(library,tmp_path)==value
    assert retire_sources(tmp_path,stage)==[]
    # Retirement never exempts unrelated source drift from the receipt gate.
    (tmp_path/'native/unexpected.cpp').write_bytes(b'unexpected source')
    with pytest.raises(ValueError,match='missing_from_receipt=.*unexpected.cpp'):
        deployment.verify_build_receipt(library,tmp_path)


def vendored_candidate(root):
    library,receipt,source,value=candidate(root)
    header=source.parent/'boost/container/small_vector.hpp'
    header.parent.mkdir(parents=True);header.write_bytes(b'controlled vendored header')
    license=source.parent/'boost/LICENSE_1_0.txt';license.write_bytes(b'controlled license')
    codec=source.parent/'third_party/lz4/lz4.c'
    codec.parent.mkdir(parents=True);codec.write_bytes(b'controlled codec')
    for path in (header,license,codec):
        value['sources'][str(path.resolve())]=hashlib.sha256(path.read_bytes()).hexdigest()
    receipt.write_text(json.dumps(value),encoding='utf8')
    return library,receipt,header,license,value


def test_complete_build_receipt_includes_nested_vendor_files(tmp_path):
    library,_,_,_,value=vendored_candidate(tmp_path)
    assert deployment.verify_build_receipt(library,tmp_path)==value


@pytest.mark.parametrize('fault',['changed','deleted','added','omitted','outside'])
def test_vendored_build_receipt_still_rejects_source_drift(tmp_path,fault):
    library,receipt,header,_,value=vendored_candidate(tmp_path)
    if fault=='changed':header.write_bytes(b'changed vendor header')
    elif fault=='deleted':header.unlink()
    elif fault=='added':(header.parent/'new.hpp').write_bytes(b'new dependency')
    elif fault=='omitted':value['sources'].pop(str(header.resolve()))
    else:
        outside=tmp_path/'outside.hpp';outside.write_bytes(b'outside source')
        value['sources'][str(outside.resolve())]=hashlib.sha256(outside.read_bytes()).hexdigest()
    receipt.write_text(json.dumps(value),encoding='utf8')
    with pytest.raises((ValueError,OSError)):
        deployment.verify_build_receipt(library,tmp_path)


@pytest.mark.parametrize('fault',['missing_receipt','source_during_load','receipt_publish'])
def test_rejected_candidate_or_pair_publication_restores_existing_pair(tmp_path,monkeypatch,fault):
    target=tmp_path/'build/libperfsage_vnext.so';target.parent.mkdir()
    target.write_bytes(b'old library')
    old_receipt=target.with_suffix(target.suffix+'.build.json');old_receipt.write_bytes(b'old receipt')
    stage=tmp_path/'stage';stage.mkdir()
    replace=deployment.os.replace
    def replace_pair(source,destination):
        if fault=='receipt_publish' and Path(destination)==old_receipt:raise OSError('receipt replace failed')
        replace(source,destination)
    monkeypatch.setattr(deployment.os,'replace',replace_pair)
    def runner(args,env):
        if 'perfsage.vnext.build_native' in args:
            native_candidate(tmp_path,args[-1],b'new library')
            if fault=='missing_receipt':Path(str(args[-1])+'.build.json').unlink()
        elif fault=='source_during_load':(tmp_path/'native/core.cpp').write_bytes(b'changed during load')
    with pytest.raises((ValueError,OSError)):
        deployment.build_native(tmp_path,stage,Path(sys.executable),{},runner)
    assert target.read_bytes()==b'old library'
    assert old_receipt.read_bytes()==b'old receipt'


@pytest.mark.parametrize('fault',[None,'python_source','library_override'])
def test_service_environment_preflight_uses_actual_source_and_selected_library(tmp_path,fault):
    from perfsage.native_library import discover_native_library
    root=Path(__file__).resolve().parents[1];library=discover_native_library()
    assert library is not None
    env=dict(os.environ,PYTHONPATH=str(root/'src'),PYTHONDONTWRITEBYTECODE='1')
    env.update(PERFSAGE_NATIVE_LIBRARY=str(library),PERFSAGE_INTERVAL_LIBRARY=str(library))
    if fault=='python_source':
        package=tmp_path/'perfsage';package.mkdir();(package/'__init__.py').write_text('# unrelated package\n')
        env['PYTHONPATH']=str(tmp_path)
    elif fault=='library_override':env['PERFSAGE_NATIVE_LIBRARY']=str(tmp_path/'wrong.so')
    run=subprocess.run([sys.executable,'-B',str(root/'deploy/workbench-linux/native_deployment.py'),
        '--runtime',str(library),str(root)],env=env,cwd=tmp_path,stdout=subprocess.PIPE,stderr=subprocess.PIPE,text=True)
    if fault is None:assert run.returncode==0,run.stderr
    else:
        assert run.returncode!=0
        assert ('source mismatch' if fault=='python_source' else 'library mismatch') in run.stderr


def test_pinned_release_environment_reaches_real_stream64_worker(tmp_path):
    import shlex
    import shutil
    import release_runtime as release
    from perfsage.native_library import discover_native_library
    from test_native_result_stream import execution_request
    root=tmp_path/'release with spaces';package=root/'src/perfsage'
    package.mkdir(parents=True);(package/'__init__.py').write_text('')
    source=Path(__file__).resolve().parents[1]/'src/perfsage'
    for name in ('native_library.py','interval_ops.py','native_unit.py','memory_observation.py','trace_clock.py'):
        shutil.copy2(source/name,package/name)
    library=root/'build/libperfsage_vnext.so';library.parent.mkdir()
    shutil.copy2(discover_native_library(),library)
    # Exercise the exact serialized EnvironmentFile used by systemd, rather
    # than merely applying the dictionary that generated it.
    release.seal(root,Path(sys.executable),{},lambda *args:None)
    env=dict(os.environ,PYTHONPATH='/stale/src',PERFSAGE_NATIVE_LIBRARY='/stale/old.so',
        PERFSAGE_INTERVAL_LIBRARY='/stale/old.so',PERFSAGE_DISABLE_NATIVE='1')
    for line in (root/'native-runtime.env').read_text().splitlines():
        key,value=line.split('=',1);env[key]=shlex.split(value)[0]
    request=tmp_path/'request.json';request.write_text(json.dumps(execution_request(tmp_path)),encoding='utf8')
    worker='''import hashlib,json,sys
from pathlib import Path
from perfsage import native_unit
from perfsage.native_library import discover_native_library
assert Path(discover_native_library()).resolve()==Path(sys.argv[2]).resolve()
chunks=[]
header=native_unit.execute_checkpoint(json.loads(Path(sys.argv[1]).read_text(encoding='utf8')),chunks.append)
assert header['streamed_bytes']==sum(map(len,chunks))>0
assert native_unit.implementation_identity()['artifact_sha256']==hashlib.sha256(Path(sys.argv[2]).read_bytes()).hexdigest()
'''
    # Like the service, the parent starts a fresh worker using its inherited env.
    parent='import subprocess,sys; subprocess.run([sys.executable,"-c",sys.argv[1],*sys.argv[2:]],check=True)'
    run=subprocess.run([sys.executable,'-c',parent,worker,str(request),str(library)],
        env=env,cwd=tmp_path,stdout=subprocess.PIPE,stderr=subprocess.PIPE,text=True)
    assert run.returncode==0,run.stderr
