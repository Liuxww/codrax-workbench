"""Fixed source/native/dependency generations using the existing deployment gates."""
import hashlib
import json
import os
from pathlib import Path
import re
import runpy
import shutil
import sys

from native_deployment import build_native
from source_runtime import ensure_dependencies,requirements,source_environment,source_unit,retire_sources
from contextlib import contextmanager


TREES=('src','native','templates','static','deploy/workbench-linux')
# Match the runtime documentation in pyproject.toml, rather than copying the
# evolving architecture/research tree into every service generation.
FILES=('pyproject.toml','docs/workbench-reservations.md','docs/workbench-statistics.md',
       'docs/workbench-result-archives.md','docs/codrax-console-user-guide.md','docs/workbench-common-commands.md',
       'docs/codrax-public-overview.md')
IDENTITY='''import hashlib,importlib.metadata,json,sys
from pathlib import Path
root=Path(sys.prefix).resolve()
if root!=Path(sys.argv[2]).resolve():raise RuntimeError('candidate interpreter prefix mismatch')
packages=[]
for dist in importlib.metadata.distributions():
    Path(dist.locate_file('')).resolve().relative_to(root)
    packages.append([dist.metadata['Name'],dist.version])
base=Path(sys._base_executable).resolve()
from perfsage.workbench.ui_assets import load_ui
Path(sys.argv[1]).write_text(json.dumps(dict(version=sys.version,base=str(base),
    base_sha256=hashlib.sha256(base.read_bytes()).hexdigest(),packages=sorted(packages),ui_release=load_ui()[0],
    workbench_build=json.loads(sys.argv[3]),runtime_release=root.parent.name)),encoding='utf8')
'''
DEPENDENCY_LOCK='''import subprocess,sys
from pathlib import Path
value=subprocess.check_output([sys.executable,'-m','pip','freeze','--all','--exclude','perfsage'],text=True)
Path(sys.argv[1]).write_text(value,encoding='utf8')
'''


def _digest(path):
    result=hashlib.sha256()
    with path.open('rb') as stream:
        for block in iter(lambda:stream.read(1024*1024),b''):result.update(block)
    return result.hexdigest()


def native_environment(root):
    """One source/library selection for acceptance, service and child workers."""
    root=Path(root).resolve()
    library=(root/'build/libperfsage_vnext.so').as_posix()
    return dict(PYTHONPATH=(root/'src').as_posix(),PERFSAGE_NATIVE_LIBRARY=library,
        PERFSAGE_INTERVAL_LIBRARY=library,PERFSAGE_DISABLE_NATIVE='0',PYTHONDONTWRITEBYTECODE='1',
        PYTHONHOME='',PYTHONNOUSERSITE='1',PYTHONUTF8='1',PYTHONUNBUFFERED='1')


def inventory(root,*,ignore=None):
    """Hash complete resources, including dependencies; no mutable runtime state."""
    root=Path(root).resolve();result={}
    for directory,dirs,files in os.walk(root,followlinks=False):
        parent=Path(directory)
        ignored=set(ignore(directory,dirs+files)) if ignore else set()
        dirs[:]=sorted(name for name in dirs if name not in ignored)
        for name in dirs:
            path=parent/name
            if path.is_symlink():
                if root/'venv' not in path.parents or root/'venv' not in path.resolve().parents:
                    raise ValueError('release directory link: '+str(path))
                result[path.relative_to(root).as_posix()]='link:'+path.resolve().relative_to(root).as_posix()
        for name in sorted(files):
            if name in ignored:continue
            path=parent/name;relative=path.relative_to(root).as_posix()
            if relative=='release.json':continue
            if path.is_symlink():
                # venv's interpreter links are pinned separately and by hash.
                identity=root/'interpreter.json'
                base=json.loads(identity.read_text(encoding='utf8'))['base'] if identity.is_file() else sys._base_executable
                if (path.parent!=root/'venv/bin' or not name.startswith('python') or
                        path.resolve()!=Path(base).resolve()):
                    raise ValueError('release file link: '+str(path))
            result[relative]=_digest(path)
    return result


def source_ignore(project):
    bytecode=shutil.ignore_patterns('__pycache__','*.pyc','*.pyo')
    def ignore(directory,names):
        ignored=set(bytecode(directory,names))
        # Older installers left a private runtime/venv beside these scripts.
        # Prune before inspecting links or hashing files; never copy its data.
        directory=Path(directory)
        if directory==project/'deploy/workbench-linux':
            ignored.update(('runtime','venv','.venv','build','dist','.pytest_cache'))
        if directory==project/'src':
            ignored.update(name for name in names if name.endswith(('.egg-info','.dist-info')))
        if directory==project/'native':
            ignored.update(('build','CMakeFiles','.cache'))
            ignored.update(name for name in names if name.endswith(
                ('.o','.obj','.so','.dll','.lib','.a','.pdb','.exp','.ilk','.build.json')) or '.so.' in name)
        return ignored
    return ignore


def source_inventory(project):
    """The exact inputs to snapshot, excluding runtime and compiler output."""
    ignore=source_ignore(project)
    for relative in (*TREES,*FILES):
        if not (project/relative).exists():raise ValueError('release source missing: '+str(project/relative))
        if (project/relative).is_symlink():raise ValueError('release source link: '+str(project/relative))
    result={}
    for relative in TREES:
        for name,digest in inventory(project/relative,ignore=ignore).items():
            result[relative+'/'+name]=digest
    for relative in FILES:result[relative]=_digest(project/relative)
    return result


def snapshot(project,destination):
    project=Path(project).resolve();destination=Path(destination)
    before=source_inventory(project)
    ignore=source_ignore(project)
    destination.mkdir(parents=True,exist_ok=False,mode=0o755)
    for relative in (*TREES,*FILES):
        source=project/relative
        if not source.exists():raise ValueError('release source missing: '+str(source))
        if source.is_symlink():raise ValueError('release source link: '+str(source))
        if source.is_dir():
            # Copy links as links, then reject them; never follow an unreviewed
            # source link into private config or runtime data.
            shutil.copytree(source,destination/relative,symlinks=True,
                ignore=ignore)
        else:
            (destination/relative).parent.mkdir(parents=True,exist_ok=True)
            shutil.copy2(source,destination/relative)
    if source_inventory(project)!=before or inventory(destination)!=before:
        raise ValueError('release source changed during snapshot: '+str(project))
    return destination


@contextmanager
def deployment_lock(project):
    """OS-owned lock, released automatically if the updater exits."""
    path=Path(project)/'runtime/build/deployment.lock';path.parent.mkdir(parents=True,exist_ok=True)
    with path.open('a+b') as stream:
        if os.name=='nt':
            import msvcrt
            if not path.stat().st_size:stream.write(b'0');stream.flush()
            stream.seek(0)
            msvcrt.locking(stream.fileno(),msvcrt.LK_NBLCK,1)
        else:
            import fcntl
            fcntl.flock(stream.fileno(),fcntl.LOCK_EX|fcntl.LOCK_NB)
        try:yield
        finally:
            if os.name=='nt':
                stream.seek(0);msvcrt.locking(stream.fileno(),msvcrt.LK_UNLCK,1)
            else:fcntl.flock(stream.fileno(),fcntl.LOCK_UN)


def seal(root,python,env,runner,*,workbench_build=None):
    root=Path(root).resolve()
    # A final EnvironmentFile takes precedence over both Environment= and the
    # private model.env. Include it in the immutable release inventory.
    (root/'native-runtime.env').write_text(''.join(
        key+'="'+value.replace('\\','\\\\').replace('"','\\"')+'"\n'
        for key,value in native_environment(root).items()),encoding='utf8')
    runner([python,'-c',IDENTITY,root/'interpreter.json',root/'venv',json.dumps(workbench_build)],env)
    value=dict(schema='codrax-source-release/1',root=str(root),files=inventory(root))
    (root/'release.json').write_text(json.dumps(value,sort_keys=True,indent=2),encoding='utf8')
    # root-owned release files are readable, never writable by the service.
    for directory,dirs,files in os.walk(root):
        Path(directory).chmod(0o755)
        for name in files:
            path=Path(directory)/name
            if not path.is_symlink():path.chmod(0o555 if os.access(path,os.X_OK) else 0o444)
    return value


def verify_release(root):
    root=Path(root).resolve();value=json.loads((root/'release.json').read_text(encoding='utf8'))
    if value.get('schema')!='codrax-source-release/1' or value.get('root')!=str(root):
        raise ValueError('release identity mismatch: '+str(root))
    current=inventory(root)
    if value.get('files')!=current:
        expected=value.get('files') or {}
        changed=sorted(key for key in set(expected)|set(current) if expected.get(key)!=current.get(key))
        raise ValueError('release files differ: '+str(root)+' paths='+repr(changed[:16]))
    identity=json.loads((root/'interpreter.json').read_text(encoding='utf8'))
    if _digest(Path(identity['base']))!=identity['base_sha256']:
        raise ValueError('release Python interpreter changed: '+identity['base'])
    return value


def launch_identity(text,project,legacy_venv):
    """Accept this installation's original launch or a verified fixed release."""
    commands=re.findall(r'^ExecStart=(.*)$',text,re.M)
    if len(commands)!=1:raise ValueError('Expected one service ExecStart.')
    import shlex
    args=shlex.split(commands[0]);executable=Path(args[0])
    legacy_venv=Path(legacy_venv).resolve();project=Path(project).resolve()
    if executable in (legacy_venv/'bin/python',legacy_venv/'bin/perfsage-workbench'):
        return project,legacy_venv
    release=executable.parent.parent.parent.resolve()
    if release.parent!=project/'runtime/releases' or executable!=release/'venv/bin/python':
        raise ValueError('Service launch is not owned by this installation.')
    verify_release(release)
    return release,release/'venv'


def release_unit(text,project,legacy_venv,workspace,release):
    old,venv=launch_identity(text,project,legacy_venv)
    import shlex
    args=shlex.split(re.search(r'^ExecStart=(.*)$',text,re.M).group(1))
    if (args.count('--workspace')!=1 or args.index('--workspace')+1>=len(args) or
            Path(args[args.index('--workspace')+1]).resolve()!=Path(workspace).resolve()):
        raise ValueError('Service workspace differs from the installation being updated.')
    converted=source_unit(text,old,venv,workspace)
    release=Path(release).resolve();newvenv=release/'venv'
    lines=[]
    model=(Path(project).resolve()/'runtime/config/model.env').as_posix()
    previous_env=(old/'native-runtime.env').as_posix()
    data=Path(workspace).resolve().as_posix()
    for line in converted.splitlines(keepends=True):
        # systemd 249 takes these single-path directives literally, including quotes.
        if line.strip()==f'WorkingDirectory="{data}"':
            line=f'WorkingDirectory={data}\n'
        if line.strip()==f'EnvironmentFile=-"{model}"':
            line=f'EnvironmentFile=-{model}\n'
        if line.strip() in (f'EnvironmentFile="{previous_env}"',f'EnvironmentFile={previous_env}'):
            continue
        if line.startswith(('ExecStart=','Environment="PYTHONPATH=')):
            line=line.replace(venv.as_posix(),newvenv.as_posix()).replace(old.as_posix()+'/src',release.as_posix()+'/src')
        elif line.startswith('ExecStartPre=') and '"'+old.as_posix()+'/deploy/workbench-linux/native_deployment.py" --runtime ' in line:
            line='ExecStartPre="%s/bin/python" "%s/deploy/workbench-linux/native_deployment.py" --runtime "%s/build/libperfsage_vnext.so" "%s"\n' % (
                newvenv.as_posix(),release.as_posix(),release.as_posix(),release.as_posix())
        lines.append(line)
    # Append after all operator EnvironmentFile entries in [Service]. Merely
    # appending Environment= cannot override values read from those files.
    text=''.join(lines)
    sections=list(re.finditer(r'^\[Service\]\s*\n',text,re.M))
    if not sections:raise ValueError('Service section missing.')
    section=sections[-1]
    following=re.search(r'^\[',text[section.end():],re.M)
    end=section.end()+following.start() if following else len(text)
    return text[:end].rstrip()+'\nEnvironmentFile='+(release/'native-runtime.env').as_posix()+'\n\n'+text[end:]


def verify_probe_coverage(accepted):
    from release_probe import REQUIRED_SCENARIOS
    rows=accepted.get('scenarios')
    if (accepted.get('schema')!='codrax-release-acceptance/2' or not isinstance(rows,list) or
            len(rows)!=len(REQUIRED_SCENARIOS) or
            any(not isinstance(row,dict) or row.get('name')!=name or row.get('status')!='passed'
                for row,name in zip(rows,REQUIRED_SCENARIOS))):
        raise ValueError('candidate acceptance scenario coverage incomplete or failed')


def prepare_release(project,stage,runner,wheelhouse=None,*,baseline_python=None,backup_enabled=False,online_anchor=None):
    project=Path(project).resolve();release=project/'runtime/releases'/stage.name
    if (project/'runtime').is_symlink() or release.parent.is_symlink():
        raise ValueError('runtime/releases must remain inside this installation, without directory links')
    release.parent.mkdir(parents=True,exist_ok=True)
    release.parent.chmod(0o755) # root's restrictive umask must not hide releases from the service.
    # Read Git from the source checkout before snapshotting. The immutable
    # generation and the service account need neither Git nor the checkout.
    version=runpy.run_path(str(Path(__file__).resolve().parents[2]/'src/perfsage/workbench/ui_assets.py'))['workbench_version']
    workbench_build=version(project,building=True)
    snapshot(project,release)
    retire_sources(release,stage)
    dispatcher_checks=[]
    if online_anchor:
        from online_update import incompatible_file
        previous=json.loads((online_anchor/'release.json').read_text(encoding='utf8'))['files']
        trees=tuple(tree+'/' for tree in TREES)
        sources={k:v for k,v in previous.items() if k.startswith(trees) or k in FILES}
        reason=incompatible_file(sources,inventory(release),online_anchor,release,dispatcher_checks=dispatcher_checks)
        if reason:raise ValueError(f'{reason} 不兼容，请使用 --full 完整更新。')
    env=source_environment(release,dict(os.environ,PYTHONDONTWRITEBYTECODE='1',
        TMPDIR=str(stage/'tmp'),TMP=str(stage/'tmp'),TEMP=str(stage/'tmp'),PIP_CACHE_DIR=str(project/'runtime/build/pip-cache')))
    # Never let a deployment shell redirect the candidate to an unrelated DLL.
    env.update(native_environment(release))
    venv=release/'venv';python=venv/'bin/python'
    baseline_python=Path(baseline_python or sys.executable)
    # Code metadata belongs to the copied generation; only the private feature
    # selection remains at the installation's existing configuration location.
    values=requirements(release,deployment=project/'runtime/config/deployment.json')
    if online_anchor:
        # A hot update must keep the dispatcher's interpreter and package
        # versions. Resolve against that sealed lock, even with a wheelhouse.
        baseline_python=Path(json.loads((online_anchor/'interpreter.json').read_text(encoding='utf8'))['base'])
        values=[*values,'--constraint',str(online_anchor/'requirements.lock')]
    ensure_dependencies(release,venv,env,runner,wheelhouse,values=values,creator=baseline_python)
    runner([python,'-m','pip','check'],env)
    # Full installations can still resolve and freeze upgraded dependencies.
    runner([python,'-c',DEPENDENCY_LOCK,release/'requirements.lock'],env)
    if online_anchor and (release/'requirements.lock').read_bytes()!=(online_anchor/'requirements.lock').read_bytes():
        raise ValueError('requirements.lock 不兼容，请使用 --full 完整更新。')
    build_native(release,stage,python,env,runner,cache_dir=project/'runtime/build/native-cache')
    # Compile before sealing so a read-only service need not parse all modules
    # while the old Web listener is down. The inventory covers these files too.
    runner([python,'-m','compileall','-q',release/'src/perfsage'],env)
    from online_update import config_digest
    (release/'deployment.sha256').write_text(config_digest(project/'runtime'))
    seal(release,python,env,runner,workbench_build=workbench_build)
    # Run as the actual service account. Config/data remain outside the release.
    scratch=project/'runtime/data/tmp'/(stage.name+'-acceptance')
    if scratch.parent.is_symlink():raise ValueError('Service temporary directory must not be a link: '+str(scratch.parent))
    scratch.parent.mkdir(parents=True,exist_ok=True,mode=0o700);scratch.mkdir(mode=0o700)
    runner(['chown','perfsage:perfsage',scratch.parent,scratch],env)
    def service_command(root):
        return ['sudo','-u','perfsage','env',*[key+'='+value for key,value in native_environment(root).items()],
                'TMPDIR='+str(scratch),'TMP='+str(scratch),'TEMP='+str(scratch)]
    service=service_command(release)
    if (project/'runtime/data/service.sqlite').is_file():
        runner([*service,python,'-m','perfsage.workbench.cli','--workspace',project/'runtime/data',
                'check-deployment','--warn-stale-registrations',*(['--check-full-backup'] if backup_enabled else []),
                '--deployment',project/'runtime/config/deployment.json'],env)
    else:
        runner([*service,python,'-c',
            'import sys; from perfsage.workbench.deployment import load_deployment; load_deployment(sys.argv[1],8765)',
            project/'runtime/config/deployment.json'],env)
    runner([*service,python,release/'deploy/workbench-linux/release_probe.py',scratch],env)
    accepted=json.loads((scratch/'acceptance.json').read_text(encoding='utf8'))
    verify_probe_coverage(accepted)
    if accepted.get('workbench_build')!=workbench_build:
        raise ValueError(f"workbench version mismatch: expected {workbench_build}, got {accepted.get('workbench_build')}")
    library=release/'build/libperfsage_vnext.so'
    if (accepted.get('status')!='passed' or accepted.get('source')!=str(release) or
            accepted.get('python')!=str(python) or accepted.get('native')!=str(library) or
            accepted.get('implementation',{}).get('artifact_sha256')!=_digest(library)):
        raise ValueError('candidate acceptance receipt mismatch: '+str(scratch))
    if dispatcher_checks:
        print('Checking retained dispatcher against candidate jobs: '+', '.join(dispatcher_checks),flush=True)
        runner([*service_command(online_anchor),
                online_anchor/'venv/bin/python',release/'deploy/workbench-linux/release_probe_service.py',
                online_anchor,scratch,*dispatcher_checks],env)
    verify_release(release)
    return release,env
