import json
from pathlib import Path
import subprocess
import sys
import pytest
from source_runtime import (requirements,ensure_dependencies,source_environment,
                            source_unit,command)
from source_deployment_fixture import source_project,service_unit


def test_dependency_change_installs_only_third_party_packages(tmp_path):
    project=source_project(tmp_path/'source');venv=tmp_path/'venv'
    (venv/'bin').mkdir(parents=True);(venv/'bin/python').touch()
    calls=[]
    runner=lambda args,env:calls.append(list(map(str,args)))
    env=source_environment(project,{'HOME':'personal','PYTHONPATH':'wrong'})
    assert env['HOME']=='personal' and env['PYTHONPATH']==str(project/'src')
    assert ensure_dependencies(project,venv,env,runner)
    assert calls[0][3]=='install' and calls[0][4:]==requirements(project)
    assert not any('wheel' in row or 'perfsage' in row[4:] for row in calls)
    calls.clear()
    assert not ensure_dependencies(project,venv,env,runner)
    assert calls==[]
    path=project/'pyproject.toml'
    path.write_text(path.read_text().replace('jsonschema>=4','jsonschema>=4.1'))
    assert ensure_dependencies(project,venv,env,runner)
    assert 'jsonschema>=4.1' in calls[0]


def test_failed_dependencies_do_not_write_success_marker(tmp_path):
    project=source_project(tmp_path/'source');venv=tmp_path/'venv'
    (venv/'bin').mkdir(parents=True);(venv/'bin/python').touch()
    def fail(*args):raise subprocess.CalledProcessError(1,['synthetic'])
    with pytest.raises(subprocess.CalledProcessError):
        ensure_dependencies(project,venv,source_environment(project),fail)
    assert not (venv/'perfsage-source-dependencies.sha256').exists()


def test_agent_dependencies_are_optional_and_follow_private_configuration(tmp_path):
    project=source_project(tmp_path/'source')
    metadata=project/'pyproject.toml'
    text=metadata.read_text(encoding='utf-8')
    if '\nagent =' not in text:
        text=text.replace('[project.optional-dependencies]', '[project.optional-dependencies]\nagent = ["langchain==1.4.7"]')
        metadata.write_text(text,encoding='utf-8')
    assert not any(item.startswith('langchain') for item in requirements(project))
    config=project/'runtime/config/deployment.json';config.parent.mkdir(parents=True,exist_ok=True)
    config.write_text(json.dumps({'agent_chat':{'enabled':True}}))
    assert 'langchain==1.4.7' in requirements(project)
    config.write_text(json.dumps({'agent_chat':{'enabled':False}}))
    assert not any(item.startswith('langchain') for item in requirements(project))


def test_service_conversion_preserves_flags_and_is_idempotent(tmp_path):
    project=source_project(tmp_path);venv=project/'runtime/venv';workspace=project/'runtime/data'
    unit=service_unit(project,venv,workspace)
    old=unit.read_text().replace('--port 8765','--port 8765 --deployment "/custom/config.json"')+'TimeoutStopSec=90s\nExecStartPre=/operator/check\n'
    converted=source_unit(old,project,venv,workspace)
    assert 'TimeoutStopSec=90s' in converted and '--deployment "/custom/config.json"' in converted
    assert ' -m perfsage.workbench.cli ' in converted and 'PYTHONPATH=' in converted
    assert converted.count('native_deployment.py" --runtime ')==1
    assert 'ExecStartPre=/operator/check' in converted
    assert source_unit(converted,project,venv,workspace)==converted
    with pytest.raises(ValueError):source_unit(old.replace('/bin/perfsage-workbench','/bin/other'),project,venv,workspace)


def test_actual_source_import_wins_over_installed_package_and_inherits_to_child(tmp_path):
    root=Path(__file__).resolve().parents[1]
    env=source_environment(root)
    code='import perfsage,subprocess,sys; print(perfsage.__file__); subprocess.run([sys.executable,"-c","import perfsage; print(perfsage.__file__)"],check=True)'
    result=subprocess.run([sys.executable,'-c',code],cwd=str(tmp_path),env=env,
                          stdout=subprocess.PIPE,stderr=subprocess.PIPE,text=True,check=True)
    assert len(result.stdout.splitlines())==2
    assert all(Path(line).resolve()==root/'src/perfsage/__init__.py' for line in result.stdout.splitlines())
