"""The release includes only systemd deployment, never standalone launchers."""
import importlib.util
from pathlib import Path
import zipfile


def test_systemd_bundle_has_single_deployment_model(tmp_path):
    root=Path(__file__).resolve().parents[1]
    spec=importlib.util.spec_from_file_location('systemd_bundle',root/'scripts/build_workbench_linux_bundle.py')
    module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
    output=tmp_path/'systemd.zip';module.build(None,output)
    with zipfile.ZipFile(output) as archive:
        names=set(archive.namelist())
        assert {'start.py','update.py','deploy/workbench-linux/install.sh','deploy/workbench-linux/perfsage.service','deploy/workbench-linux/nginx.conf.in'}<=names
        assert 'deploy/workbench-linux/native_deployment.py' in names
        assert 'tests/native_analysis_unit_query_smoke.cpp' in names
        assert 'tests/fixtures/native_parallel/population_groups.json' in names
        assert 'tests/fixtures/native_parallel/4/population_history.json' in names
        removed={'console.py','console_runtime.py','legacy_entry.py','start_user.py','stop.py'}
        assert not any(Path(name).name in removed for name in names)
        assert not any(name.startswith(('runtime/','local_tools/','.codrax/')) for name in names)
        assert b'console_runtime' not in archive.read('start.py')
        assert b'console_runtime' not in archive.read('update.py')
