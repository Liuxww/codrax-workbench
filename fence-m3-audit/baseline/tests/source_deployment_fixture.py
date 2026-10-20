from pathlib import Path


def source_project(project):
    project=Path(project)
    cli=project/'src/perfsage/workbench/cli.py'
    cli.parent.mkdir(parents=True,exist_ok=True)
    cli.write_text('# synthetic source\n')
    (project/'pyproject.toml').write_bytes((Path(__file__).resolve().parents[1]/'pyproject.toml').read_bytes())
    return project


def service_unit(project,venv,workspace):
    unit=project/'runtime/config/perfsage.service'
    unit.parent.mkdir(parents=True,exist_ok=True)
    unit.write_text('[Service]\nExecStart="%s/bin/perfsage-workbench" --workspace "%s" serve --port 8765\n' %
                    (venv.as_posix(),workspace.as_posix()))
    return unit
