"""Source runtime assembly; installs third-party dependencies, never PerfSage."""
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
    return dict(os.environ if env is None else env,PYTHONPATH=str(project/'src'),
                PYTHONUTF8='1',PYTHONUNBUFFERED='1')


def command(venv, *args):
    return [str(Path(venv)/'bin/python'),'-m','perfsage.workbench.cli',*map(str,args)]


def requirements(project):
    # The project supports Python 3.10, whose stdlib has no tomllib. Read only
    # literal dependency arrays, rejecting unsupported metadata explicitly.
    text=(Path(project)/'pyproject.toml').read_text(encoding='utf8')
    def array(section,key):
        header=re.search(r'^\['+re.escape(section)+r'\]\s*$',text,re.M)
        if not header:raise ValueError('Missing dependency section: '+section)
        body=text[header.end():].split('\n[',1)[0]
        match=re.search(r'^'+re.escape(key)+r'\s*=\s*(\[[\s\S]*?\])',body,re.M)
        if not match:raise ValueError('Missing dependency array: '+key)
        try:values=ast.literal_eval(match.group(1))
        except (ValueError,SyntaxError) as error:
            raise ValueError('Unsupported literal dependency metadata: '+key) from error
        if not isinstance(values,list) or not all(isinstance(v,str) for v in values):
            raise ValueError('Dependency metadata must contain literal strings.')
        return values
    return list(dict.fromkeys(array('project','dependencies')+
                             array('project.optional-dependencies','workbench')))


def ensure_dependencies(project,venv,env,runner,wheelhouse=None):
    venv=Path(venv);python=venv/'bin/python'
    values=requirements(project)
    identity=hashlib.sha256(json.dumps(values,separators=(',',':')).encode()).hexdigest()
    marker=venv/'perfsage-source-dependencies.sha256'
    created=not python.is_file()
    if created:runner([sys.executable,'-m','venv',venv],env)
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
    text=re.sub(r'^Environment=.*PYTHONPATH=.*\n?', '',text,flags=re.M)
    if len(re.findall(r'^ExecStart=',text,re.M))!=1:raise ValueError('Expected one service ExecStart.')
    old=re.search(r'^ExecStart=(.*)$',text,re.M).group(1)
    prefixes=('"'+venv.as_posix()+'/bin/perfsage-workbench"',
              venv.as_posix()+'/bin/perfsage-workbench',
              '"'+venv.as_posix()+'/bin/python" -m perfsage.workbench.cli')
    prefix=next((value for value in prefixes if old.startswith(value+' ')),None)
    if prefix is None:raise ValueError('Service command is not owned by this project virtual environment.')
    launch='ExecStart="%s/bin/python" -m perfsage.workbench.cli%s' % (venv.as_posix(),old[len(prefix):])
    return re.sub(r'^ExecStart=.*$',lambda _: 'Environment="PYTHONPATH=%s/src"\n%s' % (project.as_posix(),launch),text,flags=re.M)


if __name__=='__main__':
    # Used by the initial shell installer, with explicit absolute project paths.
    project=Path(sys.argv[1]).resolve();venv=Path(sys.argv[2]).resolve()
    env=source_environment(project)
    ensure_dependencies(project,venv,env,
        lambda args,environment:subprocess.run(list(map(str,args)),env=environment,check=True),
        sys.argv[3] if len(sys.argv)>3 else None)
