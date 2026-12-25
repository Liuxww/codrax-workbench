"""Source runtime assembly; installs third-party dependencies for running workbench from source."""
import ast
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys


def source_root(here):
    here=Path(here).resolve()
    for root in (here.parents[1],here):
        if (root/'src/perfsage/workbench/cli.py').is_file() and (root/'pyproject.toml').is_file():
            return root
    raise ValueError('Source deployment requires pyproject.toml and src/perfsage; use the full source archive.')


def source_environment(project, env=None):
    project=Path(project).resolve()
    if not (project/'src/perfsage/workbench/cli.py').is_file():
        raise ValueError('Workbench source missing from project: '+str(project))
    values=dict(os.environ if env is None else env)
    for key in ('PYTHONHOME','PYTHONUSERBASE','PYTHONPYCACHEPREFIX','VIRTUAL_ENV',
                'PIP_TARGET','PIP_PREFIX','PIP_USER','PIP_REQUIREMENT','PIP_CONSTRAINT'):
        values.pop(key,None)
    return dict(values,PYTHONPATH=str(project/'src'),PYTHONNOUSERSITE='1',
                PYTHONDONTWRITEBYTECODE='1',PYTHONUTF8='1',PYTHONUNBUFFERED='1')


def command(venv, *args):
    return [str(Path(venv)/'bin/python'),'-m','perfsage.workbench.cli',*map(str,args)]


def retired_targets(project):
    """Identify exact retired source paths left by an overlaid source ZIP."""
    project = Path(project).resolve()
    manifest = project/'deploy/workbench-linux/retired-source.json'
    if not manifest.is_file():
        return []
    value = json.loads(manifest.read_text(encoding='utf-8'))
    if value.get('schema') != 'codrax-retired-source/1' or not isinstance(value.get('paths'), list):
        raise ValueError('Invalid retired source manifest')
    targets = []
    for relative in value['paths']:
        if not isinstance(relative, str) or '\\' in relative:
            raise ValueError('Invalid retired source path')
        path = Path(relative)
        # Only these exact retired native/build files may be removed; a
        # manifest cannot authorize arbitrary kernel or object deletion.
        retired_build_file = relative in ('native/CMakeLists.txt', 'clang_wrapper.obj')
        retired_native_file = relative in (
            'native/operation_target_fault.h',
            'native/unit_cross_frame_opportunities.cpp',
            'native/unit_cross_frame_opportunities.h',
            'native/unit_oh_frame_dependencies.cpp',
            'native/unit_oh_frame_dependencies.h',
            'native/unit_oh_rs_frames.cpp',
            'native/unit_oh_rs_frames.h',
            'native/unit_work_evidence.cpp',
            'native/unit_work_evidence_budget.h',
        )
        retired_report_asset = relative in (
            'static/frame_timeline.js', 'static/scope_comparison.css',
            'static/operation_evidence.js', 'static/root_cause_evidence.js',
            'templates/pages/application.html', 'templates/pages/operation.html',
            'templates/pages/root_cause.html', 'templates/partials/root_saved_evidence.html',
            'templates/pages/test_case.html',
        )
        exact_retired_file = retired_build_file or retired_native_file or retired_report_asset
        allowed = relative.startswith(('src/perfsage/', 'scripts/', 'docs/', 'contracts/', 'examples/')) or relative == 'run.py'
        if (not (allowed or exact_retired_file) or path.is_absolute() or '..' in path.parts or
                (not exact_retired_file and path.suffix not in ('.py', '.md', '.sh', '.html', '.json', '.java'))):
            raise ValueError('Retired source path outside code roots: '+relative)
        source = project/path
        if any(parent.is_symlink() for parent in (source, *source.parents) if parent != project):
            raise ValueError('Retired source path contains a link: '+relative)
        source.resolve().relative_to(project)
        if source.exists():
            if not source.is_file():
                raise ValueError('Retired source is not a file: '+relative)
            targets.append((relative, source))
    return targets


def retire_sources(project, stage):
    targets = retired_targets(project)
    saved = []
    archive = Path(stage)/'retired-source'
    for relative, source in targets:
        content = source.read_bytes()
        target = archive/relative
        target.parent.mkdir(parents=True, exist_ok=True)
        with target.open('xb') as stream:
            stream.write(content)
        if target.read_bytes() != content or source.read_bytes() != content:
            raise ValueError('Retired source changed while archiving: '+relative)
        source.unlink()
        saved.append(dict(path=relative, sha256=hashlib.sha256(content).hexdigest()))
    if saved:
        (archive/'manifest.json').write_text(json.dumps(saved, indent=2), encoding='utf-8')
    print('Retired source files archived: '+str(len(saved)), flush=True)
    return saved


def requirements(project,*,deployment=None):
    # The project supports Python 3.10, whose stdlib has no tomllib. Read only
    # literal dependency arrays, rejecting unsupported metadata explicitly.
    text=(Path(project)/'pyproject.toml').read_text(encoding='utf8')
    def array(section,key):
        header=re.search(r'^\['+re.escape(section)+r'\]\s*$',text,re.M)
        if not header:raise ValueError('Missing dependency section: '+section)
        body=text[header.end():].split('\n[',1)[0]
        match=re.search(r'^'+re.escape(key)+r'\s*=\s*(\[[\s\S]*?\])[ \t\r]*(?:#.*)?$',body,re.M)
        if not match:raise ValueError('Missing dependency array: '+key)
        try:values=ast.literal_eval(match.group(1))
        except (ValueError,SyntaxError) as error:
            raise ValueError('Unsupported literal dependency metadata: '+key) from error
        if not isinstance(values,list) or not all(isinstance(v,str) for v in values):
            raise ValueError('Dependency metadata must contain literal strings.')
        return values
    values=array('project','dependencies')+array('project.optional-dependencies','workbench')
    deployment=Path(deployment) if deployment is not None else Path(project)/'runtime/config/deployment.json'
    if deployment.is_file() and json.loads(deployment.read_text(encoding='utf-8-sig')).get('agent_chat',{}).get('enabled'):
        values+=array('project.optional-dependencies','agent')
    return list(dict.fromkeys(values))


def ensure_dependencies(project,venv,env,runner,wheelhouse=None,*,values=None,creator=None):
    venv=Path(venv);python=venv/'bin/python'
    values=requirements(project) if values is None else values
    identity=hashlib.sha256(json.dumps(values,separators=(',',':')).encode()).hexdigest()
    marker=venv/'perfsage-source-dependencies.sha256'
    created=not python.is_file()
    if created:runner([creator or sys.executable,'-m','venv',venv],env)
    if not created and marker.is_file() and marker.read_text().strip()==identity:return False
    options=[]
    if wheelhouse:
        wheelhouse=Path(wheelhouse).resolve()
        if not wheelhouse.is_dir():raise ValueError('Offline wheelhouse does not exist.')
        options=['--no-index','--find-links',str(wheelhouse)]
    runner([python,'-m','pip','install',*options,*values],env)
    marker.write_text(identity+'\n',encoding='ascii')
    return True


def source_unit(text,project,venv,workspace):
    """Change only the launch and source path, preserving operator unit options."""
    values=(Path(project).resolve(),Path(venv).resolve(),Path(workspace).resolve())
    if any(any(c in str(p) for c in ('"','%','\n','\r')) for p in values):
        raise ValueError('Unsupported service path characters.')
    project,venv,workspace=values
    owned_environment='Environment="PYTHONPATH=%s/src"' % project.as_posix()
    text=''.join(line for line in text.splitlines(keepends=True)
                 if line.rstrip('\r\n')!=owned_environment)
    if len(re.findall(r'^ExecStart=',text,re.M))!=1:raise ValueError('Expected one service ExecStart.')
    old=re.search(r'^ExecStart=(.*)$',text,re.M).group(1)
    prefixes=('"'+venv.as_posix()+'/bin/perfsage-workbench"',
              venv.as_posix()+'/bin/perfsage-workbench',
              '"'+venv.as_posix()+'/bin/python" -m perfsage.workbench.cli',
              venv.as_posix()+'/bin/python -m perfsage.workbench.cli')
    prefix=next((value for value in prefixes if old.startswith(value+' ')),None)
    if prefix is None:raise ValueError('Service command is not owned by this project virtual environment.')
    launch='ExecStart="%s/bin/python" -m perfsage.workbench.cli%s' % (venv.as_posix(),old[len(prefix):])
    # Keep operator pre-start hooks. Replace only our exact owned gate so
    # repeated source-unit conversion never duplicates it.
    gate='ExecStartPre="%s/bin/python" "%s/deploy/workbench-linux/native_deployment.py" --runtime "%s/build/libperfsage_vnext.so" "%s"' % (
        venv.as_posix(),project.as_posix(),project.as_posix(),project.as_posix())
    text=''.join(line for line in text.splitlines(keepends=True) if line.rstrip('\r\n')!=gate)
    return re.sub(r'^ExecStart=.*$',lambda _: 'Environment="PYTHONPATH=%s/src"\n%s\n%s' % (project.as_posix(),gate,launch),text,flags=re.M)


if __name__=='__main__':
    # Used by the initial shell installer, with explicit absolute project paths.
    project=Path(sys.argv[1]).resolve();venv=Path(sys.argv[2]).resolve()
    env=source_environment(project)
    ensure_dependencies(project,venv,env,
        lambda args,environment:subprocess.run(list(map(str,args)),env=environment,check=True),
        sys.argv[3] if len(sys.argv)>3 else None)
