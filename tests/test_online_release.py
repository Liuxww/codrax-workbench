import json
import os
from pathlib import Path
import sqlite3
import sys

import pytest

from perfsage.workbench.online_release import launch, selection, worker_release

sys.path.insert(0, str(Path(__file__).resolve().parents[1]/'deploy/workbench-linux'))
from online_update import incompatible, publish_online, retire_online
sys.path.pop(0)


@pytest.fixture
def releases(tmp_path):
    (tmp_path/'config').mkdir()
    roots = [tmp_path/'releases'/('update-'+name) for name in 'abcd']
    for root in roots:
        root.mkdir(parents=True)
        (root/'release.json').write_text(json.dumps({'files': {}}))
        (root/'interpreter.json').write_text(json.dumps(dict(ui_release='ui', base_sha256='abc',
                                                              packages=[], version='3.10')))
        (root/'native-runtime.env').write_text(f'PYTHONPATH="{root.as_posix()}/src"\n'
                                                f'PERFSAGE_NATIVE_LIBRARY="{root.as_posix()}/lib.so"\n')
    return roots


@pytest.mark.parametrize('name,online', [
    ('src/perfsage/workbench/web/report.js', True), ('native/analysis.cpp', True),
    ('src/perfsage/workbench/__pycache__/storage.cpython-310.pyc', True),
    ('src/perfsage/workbench/app.py', True), ('src/perfsage/workbench/storage.py', False),
    ('src/perfsage/workbench/scheduler.py', False), ('src/perfsage/workbench/worker.py', False),
    ('src/perfsage/workbench/version_trace_budget.py', False), ('deployment.sha256', False),
    ('pyproject.toml', False), ('src/new.py', False)])
def test_release_boundary(releases, name, online):
    a,b,*_ = releases
    (b/'release.json').write_text(json.dumps({'files': {name:'new'}}))
    assert (incompatible(a,b) is None) == online


@pytest.mark.parametrize('name,removable', [
    ('deploy/workbench-linux/README.md', True),
    ('src/perfsage/README.md', True),
    ('src/perfsage/vnext/guides/single-frame-request.md', False),
])
def test_markdown_addition_and_removal(releases, name, removable):
    a,b,*_ = releases
    (b/'release.json').write_text(json.dumps({'files': {name:'new'}}))
    assert incompatible(a,b) is None
    assert incompatible(b,a) == (None if removable else name)


@pytest.mark.parametrize('filename', [
    'release_probe.py', 'release_probe_service.py', 'acceptance-sys.json', 'native_deployment.py',
])
def test_candidate_checks_can_change_but_must_remain_present(releases, filename):
    a, b, empty, _ = releases
    name = 'deploy/workbench-linux/' + filename
    for root in (a, b):
        (root/'release.json').write_text(json.dumps({'files': {name: root.name}}))
    assert incompatible(a, b) is None
    assert incompatible(a, empty) == incompatible(empty, b) == name


def test_worker_identity_and_resume(releases):
    a,b,*_ = releases
    state = a.parent.parent/'config'/('online-'+a.name)
    state.write_text(json.dumps(dict(active=b.name)))
    assert worker_release(a, {}) == b
    assert worker_release(a, dict(worker_release=a.name)) == a
    python, env = launch(b)
    assert Path(python) == b/'venv/bin/python'
    assert Path(env['PERFSAGE_NATIVE_LIBRARY']) == b/'lib.so'
    assert Path(env['PYTHONPATH']) == b/'src'
    with pytest.raises(ValueError, match='missing recovery'):
        worker_release(a, dict(worker_release='update-missing'))


def test_retire_only_unreferenced_history(releases, tmp_path):
    a,b,c,d = releases
    state = tmp_path/'config'/('online-'+a.name)
    state.write_text(json.dumps(dict(active=d.name,previous=a.name,history=[b.name,c.name,d.name])))
    db = tmp_path/'service.sqlite'
    with sqlite3.connect(db) as conn:
        conn.execute('CREATE TABLE jobs(projection TEXT)')
        conn.execute('INSERT INTO jobs VALUES (?)',(json.dumps(dict(worker_release=b.name)),))
    conn.close()
    retire_online(a, db)
    assert a.exists() and b.exists() and d.exists() and not c.exists()


@pytest.mark.skipif(os.name=='nt', reason='Linux flock publication')
@pytest.mark.parametrize('fail',[False,True])
def test_trial_never_admits_new_workers_before_health(releases, tmp_path, fail):
    a,b,*_ = releases
    seen = []
    def ready(_,expected_release,expected_runtime,preparing_from=None):
        assert preparing_from==(a.name if expected_runtime==b.name else None)
        assert selection(a)==a
        assert selection(a,web=True).name==expected_runtime
        seen.append(expected_runtime)
        if fail and expected_runtime==b.name:
            raise ValueError('health failed')
    if fail:
        with pytest.raises(ValueError,match='health failed'):
            publish_online(a,b,tmp_path,ready)
        assert seen==[a.name,b.name,a.name]
        assert selection(a,web=True)==a
    else:
        publish_online(a,b,tmp_path,ready)
        assert selection(a)==b
    (tmp_path/'config'/('online-'+a.name+'.trial')).write_text('aborted')
    assert selection(a,web=True)==selection(a)
