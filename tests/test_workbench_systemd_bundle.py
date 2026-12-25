"""The release includes only systemd deployment, never standalone launchers."""
import importlib.util
from pathlib import Path
import zipfile
import ast
import json
import subprocess
import sys


def test_systemd_bundle_has_single_deployment_model(tmp_path):
    root=Path(__file__).resolve().parents[1]
    spec=importlib.util.spec_from_file_location('systemd_bundle',root/'scripts/build_workbench_linux_bundle.py')
    module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
    output=tmp_path/'systemd.zip';module.build(None,output)
    with zipfile.ZipFile(output) as archive:
        names=set(archive.namelist())
        from perfsage.workbench.ui_assets import guide_files
        web='src/perfsage/workbench/web/'
        for name in guide_files(archive.read(web+'user-guide.html')):
            assert archive.read(web+'guide/'+name)==(root/web/'guide'/name).read_bytes()
        assert {'start.py','update.py','deploy/workbench-linux/install.sh','deploy/workbench-linux/perfsage.service','deploy/workbench-linux/nginx.conf.in'}<=names
        assert 'deploy/workbench-linux/native_deployment.py' in names
        service=archive.read('deploy/workbench-linux/perfsage-update@.service')
        assert b'WorkingDirectory=%f' in service and b'ExecStart=@PYTHON@ -B update.py --auto' in service
        assert b'OnUnitInactiveSec=5min' in archive.read('deploy/workbench-linux/perfsage-update@.timer')
        assert 'tests/native_analysis_unit_query_smoke.cpp' in names
        assert 'tests/fixtures/native_parallel/population_groups.json' in names
        assert 'tests/fixtures/native_parallel/4/population_history.json' in names
        removed={'console.py','console_runtime.py','legacy_entry.py','start_user.py','stop.py'}
        assert not any(Path(name).name in removed for name in names)
        assert not any(name.startswith(('runtime/','local_tools/','.codrax/')) for name in names)
        assert b'console_runtime' not in archive.read('start.py')
        assert b'console_runtime' not in archive.read('update.py')
        # Every deployment-local import must be shipped, including imports in
        # functions executed only after building and before switching units.
        directory=root/'deploy/workbench-linux'
        local={path.stem for path in directory.glob('*.py')}
        for name in names:
            if not name.startswith('deploy/workbench-linux/') or not name.endswith('.py'):continue
            model=ast.parse(archive.read(name).decode('utf8'))
            for node in ast.walk(model):
                modules=([node.module] if isinstance(node,ast.ImportFrom) else
                         [item.name for item in node.names] if isinstance(node,ast.Import) else [])
                for module_name in modules:
                    if module_name and module_name.split('.')[0] in local:
                        assert 'deploy/workbench-linux/'+module_name.split('.')[0]+'.py' in names,(name,module_name)
        import release_runtime
        assert set(release_runtime.FILES)<=names
        for guide in (root/'src/perfsage/vnext/guides').glob('*.md'):
            assert archive.read(guide.relative_to(root).as_posix())==guide.read_bytes()
        vendor=[path for path in (root/'native/boost').rglob('*') if path.is_file()]
        assert vendor
        for path in vendor:
            assert archive.read(path.relative_to(root).as_posix())==path.read_bytes()
        receipt=json.loads(archive.read('release.json'))
        native={path.relative_to(root).as_posix() for path in (root/'native').rglob('*')
                if path.is_file() and (path.suffix in ('.cpp','.h') or
                                      'boost' in path.relative_to(root/'native').parts)}
        assert {name for name in names if name.startswith('native/')}==native
        retired=json.loads(archive.read('deploy/workbench-linux/retired-source.json'))['paths']
        assert not set(retired)&names
        import hashlib
        assert all(hashlib.sha256(archive.read(name)).hexdigest()==digest
                   for name,digest in receipt['files_sha256'].items())
        extracted=tmp_path/'extracted';archive.extractall(extracted)
    from perfsage.workbench.ui_assets import workbench_version
    assert receipt['workbench_build']['workbench_date_source']=='build'
    assert workbench_version(extracted,building=True)==receipt['workbench_build']
    if (root/'.git').exists():
        assert receipt['workbench_build']['workbench_revision']==subprocess.check_output(
            ['git','-C',str(root),'rev-parse','HEAD'],text=True).strip()
    help_text=subprocess.check_output([sys.executable,'-I','-B','update.py','--help'],cwd=extracted,text=True)
    for option in ('--enable-auto','--auto','--auto-status','--auto-logs','--disable-auto'):
        assert option in help_text
    # A real bundle must be snapshot-compatible, without rebuilding an ad hoc
    # test tree that accidentally supplies the missing deployment resources.
    import release_runtime
    # Overlay extraction cannot remove retired files from an older installation.
    # Exercise the shipped cleanup on a snapshot containing those exact leftovers.
    obsolete=[name for name in retired if name.startswith('native/') and name.endswith(('.cpp','.h'))]
    for name in obsolete:
        path=extracted/name;path.parent.mkdir(parents=True,exist_ok=True)
        path.write_bytes(b'old locally modified native source')
    candidate=release_runtime.snapshot(extracted,tmp_path/'candidate')
    stage=tmp_path/'stage'
    from source_runtime import retire_sources
    assert {row['path'] for row in retire_sources(candidate,stage)}==set(obsolete)
    assert {path.relative_to(candidate).as_posix() for path in (candidate/'native').rglob('*')
            if path.is_file()}==native
    for name in obsolete:
        assert (extracted/name).read_bytes()==b'old locally modified native source'
        assert (stage/'retired-source'/name).read_bytes()==b'old locally modified native source'
