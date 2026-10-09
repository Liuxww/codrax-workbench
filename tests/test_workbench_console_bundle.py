"""The distributed console has exactly one deployment model, no private runtime."""
import importlib.util
from pathlib import Path
import zipfile


def test_bundle_contains_unified_entry_and_not_old_installers(tmp_path):
    root=Path(__file__).resolve().parents[1]
    spec=importlib.util.spec_from_file_location('console_bundle_builder',root/'scripts/build_workbench_linux_bundle.py')
    module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
    destination=tmp_path/'console.zip'
    module.build(None,destination)
    with zipfile.ZipFile(destination) as archive:
        names=set(archive.namelist())
        assert {'console.py','start.py','update.py','stop.py','deploy/workbench-linux/console_runtime.py'}<=names
        assert not any(Path(name).name in ('install.sh','migrate.py','start_user.py','perfsage.service','nginx.conf.in') for name in names)
        assert not any(name.startswith(('runtime/','local_tools/','.codrax/')) for name in names)
        assert archive.read('console.py')==(root/'console.py').read_bytes()
        assert archive.read('deploy/workbench-linux/console_runtime.py')==(root/'deploy/workbench-linux/console_runtime.py').read_bytes()
