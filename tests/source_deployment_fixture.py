from pathlib import Path
import hashlib
import json
import sys


def source_project(project):
    project=Path(project)
    cli=project/'src/perfsage/workbench/cli.py'
    cli.parent.mkdir(parents=True,exist_ok=True)
    cli.write_text('# synthetic source\n')
    (project/'pyproject.toml').write_bytes((Path(__file__).resolve().parents[1]/'pyproject.toml').read_bytes())
    for name in ('templates','static','docs','native','deploy/workbench-linux'):
        (project/name).mkdir(parents=True,exist_ok=True)
    (project/'native/core.cpp').write_bytes(b'controlled native source')
    (project/'templates/report.html').write_text('<html>synthetic</html>')
    (project/'static/report.css').write_text('body{}')
    from release_runtime import FILES
    for name in FILES:
        if name.startswith('docs/'):
            path=project/name;path.parent.mkdir(parents=True,exist_ok=True)
            path.write_text('# synthetic runtime documentation\n')
    for name in ('native_deployment.py','release_runtime.py','release_probe.py','release_probe_service.py','source_runtime.py'):
        (project/'deploy/workbench-linux'/name).write_bytes((Path(__file__).resolve().parents[1]/'deploy/workbench-linux'/name).read_bytes())
    return project


def service_unit(project,venv,workspace):
    unit=project/'runtime/config/perfsage.service'
    unit.parent.mkdir(parents=True,exist_ok=True)
    unit.write_text('[Service]\nExecStart="%s/bin/perfsage-workbench" --workspace "%s" serve --port 8765\n' %
                    (venv.as_posix(),workspace.as_posix()))
    return unit


def native_candidate(project,library,payload):
    """Synthetic compiler output with the same receipt contract as production."""
    project=Path(project);library=Path(library)
    native=project/'native';native.mkdir(exist_ok=True)
    (native/'core.cpp').write_bytes(b'controlled native source')
    sources={str(p.resolve()):hashlib.sha256(p.read_bytes()).hexdigest() for p in native.iterdir() if p.suffix in ('.cpp','.h')}
    library.write_bytes(payload)
    library.with_suffix(library.suffix+'.build.json').write_text(json.dumps(dict(
        artifact_sha256=hashlib.sha256(payload).hexdigest(),sources=sources)),encoding='utf8')
    helper=project/'deploy/workbench-linux/native_deployment.py';helper.parent.mkdir(parents=True,exist_ok=True)
    helper.write_bytes((Path(__file__).resolve().parents[1]/'deploy/workbench-linux/native_deployment.py').read_bytes())


def runtime_command(args,env):
    """Emulate successful OS commands only for orchestration contract tests."""
    values=list(map(str,args))
    if '-c' in values and "'freeze','--all','--exclude','perfsage'" in values[values.index('-c')+1]:
        Path(values[-1]).write_text('jsonschema==4.17.3\n',encoding='utf8')
    if '-m' in values and 'venv' in values:
        python=Path(values[-1])/'bin/python';python.parent.mkdir(parents=True);python.write_text('synthetic')
    if '-c' in values and 'importlib.metadata' in values[values.index('-c')+1]:
        base=Path(sys._base_executable).resolve()
        Path(values[-3]).write_text(json.dumps(dict(version=sys.version,base=str(base),
            base_sha256=hashlib.sha256(base.read_bytes()).hexdigest(),packages=[],ui_release='synthetic',
            workbench_build=json.loads(values[-1]),runtime_release=Path(values[-2]).parent.name)))
    if any(value.endswith('/release_probe.py') or value.endswith('\\release_probe.py') for value in values):
        from release_probe import REQUIRED_SCENARIOS
        probe=next(Path(value) for value in values if value.endswith('release_probe.py'))
        root=probe.parents[2];library=root/'build/libperfsage_vnext.so'
        (Path(values[-1])/'acceptance.json').write_text(json.dumps(dict(status='passed',source=str(root),
            workbench_build=json.loads((root/'interpreter.json').read_text())['workbench_build'],
            schema='codrax-release-acceptance/2',scenarios=[dict(name=name,status='passed') for name in REQUIRED_SCENARIOS],
            python=str(root/'venv/bin/python'),native=str(library),implementation={'artifact_sha256':hashlib.sha256(library.read_bytes()).hexdigest()})))
