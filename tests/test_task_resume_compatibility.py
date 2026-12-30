"""Reviewed hosting changes may resume; unknown code/kernel changes fail closed."""
import hashlib
import json
from pathlib import Path

import pytest

from perfsage.vnext import window_tasks as tasks
from perfsage.vnext.contracts import stable_id
from test_workbench_app import service


def policy():
    return json.loads(Path(tasks.__file__).with_name('resume_compatibility.json').read_text())


def legacy_revision(lock_version, *, before_pins=None):
    """The exact pre-policy revision algorithm, with reviewed historical bytes."""
    root=Path(tasks.__file__).resolve().parents[1]
    manifest=policy();reviewed=manifest['sources'];versions=[]
    for path in sorted(root.rglob('*.py')):
        relative=path.relative_to(root)
        if relative.parts[0]=='workbench':continue
        value=tasks.digest(path)
        value=manifest.get('canonical_sources',{}).get(relative.as_posix(),{}).get(value,value)
        if before_pins and relative.as_posix() in before_pins:
            value=before_pins[relative.as_posix()]
        elif relative.as_posix() in reviewed:
            group=next((group for group in reviewed[relative.as_posix()] if value in group),[value])
            value=group[lock_version if path.name=='task_publication.py' else 0]
        versions.append((str(relative),value))
    from perfsage.evolution.runtime import analysis_identity
    governed=analysis_identity()
    if governed is not None:versions.append(('capability_snapshot',governed))
    from perfsage.native_unit import implementation_identity
    versions.append(('native_unit_implementation',implementation_identity()))
    return stable_id('window-engine',versions)


def test_policy_pins_current_reviewed_sources():
    root=Path(tasks.__file__).resolve().parents[1]
    manifest=policy()
    sources=manifest['sources']
    aliases=manifest['canonical_sources']
    for relative in sources.keys() | aliases.keys():
        lf=(root/relative).read_bytes().replace(b'\r\n',b'\n')
        for raw in (lf,lf.replace(b'\n',b'\r\n')):
            digest=hashlib.sha256(raw).hexdigest()
            mapped=aliases.get(relative,{}).get(digest)
            if relative in sources:
                assert sum((mapped or digest) in group for group in sources[relative])==1,relative
            else:
                assert mapped,relative


def test_publication_only_aliases_use_prior_identity_without_expansion(monkeypatch):
    root=Path(tasks.__file__).resolve().parents[1]
    original=tasks.digest
    # A newer implementation may have its own group while the old aliases remain valid.
    aliases=policy()['canonical_sources']
    published={};reviewed={}
    for name,values in aliases.items():
        path=root/name
        actual=original(path)
        published[path]=actual if actual in values else next(iter(values))
        reviewed[path]=values[published[path]]
    monkeypatch.setattr(tasks,'digest',lambda path:published[path] if path in published else original(path))
    current=tasks._engine_revision()

    monkeypatch.setattr(tasks,'digest',lambda path:reviewed[path] if path in reviewed else original(path))
    assert tasks._engine_revision()==current

    changed=root/'vnext/report.py'
    monkeypatch.setattr(tasks,'digest',lambda path:'unknown-content' if path==changed else
                        reviewed[path] if path in reviewed else original(path))
    assert tasks._engine_revision()!=current


def test_pre_pin_revisions_allow_only_recorded_newline_combinations(monkeypatch):
    manifest=policy()
    profiles=manifest['historical_profiles']
    root=Path(tasks.__file__).resolve().parents[1]
    # The December 14 profiles belong to the source groups reviewed then.
    # Later scheduler and report code must not inherit their identities.
    original=tasks.digest
    frozen={}
    for relative,digest in profiles['pre-pin-20261214-crlf'].items():
        (pair,)=[group for group in manifest['sources'][relative] if digest in group]
        assert len(pair)==2 and pair[1]==digest
        frozen[root/relative]=pair[0]
    for name in ('pre-pin-20261214-crlf','pre-pin-20261214-workspace'):
        assert not tasks._engine_revisions(expected=legacy_revision(0,before_pins=profiles[name]))
    monkeypatch.setattr(tasks,'digest',lambda path:frozen[path] if path in frozen else original(path))
    current=tasks._engine_revision()
    for name in ('pre-pin-20261214-crlf','pre-pin-20261214-workspace'):
        profile=profiles[name]
        for relative,digest in profile.items():
            assert [frozen[root/relative],digest] in manifest['sources'][relative]
        # Reconstruct exactly the identity computed before these pairs were pinned.
        expected=legacy_revision(0,before_pins=profile)
        assert expected!=current
        assert tasks._engine_revisions(expected=expected)
    partial=dict(profiles['pre-pin-20261214-workspace'])
    partial.pop(next(iter(partial)))
    assert not tasks._engine_revisions(expected=legacy_revision(0,before_pins=partial))


def test_completed_frame_upgrade_preserves_exact_prior_revisions():
    manifest=policy()
    profiles=manifest['historical_profiles']
    root=Path(tasks.__file__).resolve().parents[1]
    # These four files were LF in the mixed checkout, CRLF in the archive.
    mixed_lf={'json_stream.py','vnext/native_checkpoints.py','vnext/legacy_report_adapter.py','vnext/run_pipeline.py'}
    crlf=profiles['4cbfb68a-crlf-canonical']
    assert len(crlf)==28
    for relative,digest in crlf.items():
        raw=(root/relative).read_bytes().replace(b'\r\n',b'\n')
        aliases=manifest['canonical_sources'].get(relative,{})
        pair=[]
        for data in (raw,raw.replace(b'\n',b'\r\n')):
            value=hashlib.sha256(data).hexdigest()
            pair.append(aliases.get(value,value))
        assert pair in manifest['sources'][relative]
        assert digest==pair[1]
    accepted=set(tasks._engine_revisions())
    for layout,prior in [('crlf',crlf),('workspace',{k:v for k,v in crlf.items() if k not in mixed_lf})]:
        assert profiles[f'4cbfb68a-{layout}-canonical']==prior
        for lock in (0,1):
            assert legacy_revision(lock,before_pins=prior) in accepted
        for previous in ('workspace','crlf'):
            earlier={**prior,**profiles[f'before-completed-frame-resume-{previous}']}
            assert legacy_revision(0,before_pins=earlier) in accepted
        partial=prior.copy()
        partial.pop('vnext/case_scheduler.py')
        assert legacy_revision(0,before_pins=partial) not in accepted
    before_resume={**crlf,**profiles['before-completed-frame-resume-crlf']}
    assert profiles['f2f04ae3-crlf-canonical']==before_resume
    assert legacy_revision(1,before_pins=before_resume) in accepted


@pytest.mark.parametrize('lock_version',[0,1])
def test_pre_policy_tasks_have_same_compatible_revision(lock_version):
    assert legacy_revision(lock_version) in tasks._engine_revisions()
    assert tasks._engine_revision()==legacy_revision(0)


@pytest.mark.parametrize('filename',['engine.py','task_publication.py','window_tasks.py','completed_frames.py','codrax_capacity.py'])
def test_unreviewed_python_change_invalidates_old_revisions(monkeypatch,filename):
    before=set(tasks._engine_revisions());original=tasks.digest
    monkeypatch.setattr(tasks,'digest',lambda path:'unknown-content' if path.name==filename else original(path))
    assert before.isdisjoint(tasks._engine_revisions())


def test_native_kernel_change_invalidates_old_revisions(monkeypatch):
    from perfsage import native_unit
    before=set(tasks._engine_revisions())
    monkeypatch.setattr(native_unit,'implementation_identity',lambda:dict(abi=1,artifact_sha256='changed-kernel'))
    assert before.isdisjoint(tasks._engine_revisions())


@pytest.mark.parametrize('lock_version',[0,1])
@pytest.mark.parametrize('changed_input',[False,True])
def test_legacy_failed_task_reaches_engine_with_resume_enabled(tmp_path,monkeypatch,lock_version,changed_input):
    from perfsage.vnext import engine
    from perfsage.vnext.catalog import Catalog
    trace=tmp_path/'capture.ftrace';trace.write_text('synthetic capture')
    workspace=tmp_path/'tasks'
    task=tasks.submit_trace_task(workspace,'legacy',[str(trace)],configuration={})
    with Catalog(workspace/'window-tasks.sqlite').db() as db:
        frozen=json.loads(db.execute('SELECT payload FROM window_task WHERE run_id=?',(task['run_id'],)).fetchone()[0])
        frozen['engine_revision']=legacy_revision(lock_version)
        db.execute("UPDATE window_task SET payload=?,status='failed' WHERE run_id=?",(json.dumps(frozen),task['run_id']))
    seen=[];registered=[]
    def create(inputs,root,**options):
        assert options['run_id']==task['run_id']
        registered.append(options['registered_digests'])
        (root/options['run_id']/'import.json').write_text('{}')
    def analyze(run,**options):
        seen.append(options['resume'])
        return dict(status='succeeded')
    monkeypatch.setattr(engine,'create_run',create)
    monkeypatch.setattr(engine,'analyze_run',analyze)
    if changed_input:trace.write_text('different input')
    # Registered inputs are immutable by contract: forward the frozen digest,
    # rather than rehashing or silently replacing identity on explicit resume.
    resumed=tasks.execute_window_task(workspace,task['run_id'],resume=True)
    assert resumed['status']=='completed' and resumed['run_id']==task['run_id']
    assert seen==[True] and registered==[frozen['sources']]


@pytest.mark.parametrize('compatible',[True,False])
def test_previously_engine_changed_job_requires_proven_frozen_run(service,compatible):
    from perfsage.workbench.worker import execution_workspace
    from perfsage.vnext.catalog import Catalog
    app,client,headers,project,_=service
    base='/api/workbench/v1/projects/'+project['id']
    uploaded=client.post(base+'/uploads?name=input.ftrace',content=b'synthetic',headers=headers).json()
    job_id=uploaded['job']['id'];store=app.state.store
    with store.db() as db:
        job=dict(db.execute('SELECT * FROM jobs WHERE id=?',(job_id,)).fetchone())
    workspace=execution_workspace(store,job)
    source=store.root/'input.ftrace';source.write_bytes(b'synthetic')
    task=tasks.submit_trace_task(workspace,'legacy',[str(source)],configuration={})
    with Catalog(workspace/'window-tasks.sqlite').db() as db:
        frozen=json.loads(db.execute('SELECT payload FROM window_task WHERE run_id=?',(task['run_id'],)).fetchone()[0])
        frozen['engine_revision']=legacy_revision(1) if compatible else 'unreviewed-engine'
        db.execute('UPDATE window_task SET payload=? WHERE run_id=?',(json.dumps(frozen),task['run_id']))
    with store.db(write=True) as db:
        db.execute("UPDATE jobs SET kind='analysis',request=?,status='failed',error_code='analysis_engine_changed',engine_run_id=? WHERE id=?",
                   (json.dumps(dict(dataset_ids=[uploaded['id']],kind='trace')),task['run_id'],job_id))
    endpoint='/api/workbench/v1/jobs/'+job_id
    assert ('resume' in client.get(endpoint).json()['allowed_actions']) is compatible
    assert client.post(endpoint+'/resume',headers=headers).status_code==(202 if compatible else 409)
    with store.db() as db:
        current=db.execute('SELECT * FROM jobs WHERE id=?',(job_id,)).fetchone()
    assert current['status']==('queued' if compatible else 'failed')
    assert current['explicit_resume']==int(compatible)
    assert current['engine_run_id']==task['run_id']


def test_current_revision_does_not_enumerate_historical_combinations(monkeypatch):
    expected=legacy_revision(0)
    def forbidden(*args,**kwargs):raise AssertionError('canonical lookup evaluated historical profiles')
    monkeypatch.setattr(tasks,'_reviewed_engine_revisions',forbidden)
    assert tasks._engine_revision()==expected


def test_repeated_engine_checks_reuse_source_digests(monkeypatch):
    digest=tasks.digest;reads=[]
    def counted(path):
        reads.append(path)
        return digest(path)
    monkeypatch.setattr(tasks,'digest',counted)
    current=tasks._engine_revision()
    assert reads
    first=len(reads)
    assert tasks._engine_revisions(expected=current)
    assert not tasks._engine_revisions(expected='window-engine-'+'0'*16)
    assert len(reads)==first


def test_historical_revision_checks_only_explicit_profiles(monkeypatch):
    versions=[[(f'src\\{i}.py','a'),(f'src\\{i}.py','b')] for i in range(67)]
    versions.append([('native',{'artifact':'first'})])
    profiles=[{'src/0.py':'b','src/66.py':'b'},{'src/1.py':'unreviewed'}]
    canonical=[choices[0] for choices in versions]
    historical=canonical.copy();historical[0]=versions[0][1];historical[66]=versions[66][1]
    unregistered=canonical.copy();unregistered[0]=versions[0][1]
    expected=[stable_id('window-engine',value) for value in (canonical,historical)]
    unknown=stable_id('window-engine',unregistered)
    calls=[]
    def counted(namespace,values):
        calls.append(namespace)
        assert len(calls)<=2
        return stable_id(namespace,values)
    monkeypatch.setattr(tasks,'stable_id',counted)
    assert list(tasks._reviewed_engine_revisions(versions,profiles))==expected
    assert unknown not in expected and len(calls)==2
    calls.clear()
    versions[-1][0]=('native',{'artifact':'changed'})
    assert set(expected).isdisjoint(tasks._reviewed_engine_revisions(versions,profiles))


@pytest.mark.parametrize('relative',['vnext/case_scheduler.py','vnext/native_execution.py'])
def test_current_scheduler_newline_alias_does_not_admit_historical_code(monkeypatch,relative):
    root=Path(tasks.__file__).resolve().parents[1]
    raw=(root/relative).read_bytes().replace(b'\r\n',b'\n')
    digests=[hashlib.sha256(value).hexdigest() for value in (raw,raw.replace(b'\n',b'\r\n'))]
    manifest=policy()
    groups=manifest['sources'][relative]
    aliases=manifest['canonical_sources'][relative]
    current=[aliases.get(value,value) for value in digests]
    assert current in groups
    if relative=='vnext/case_scheduler.py':
        # The reviewed delayed-head admission repair changes no native facts,
        # budgets or ordering, so existing completed units remain reusable.
        assert [
            'fd5235b43841900e8c2cd35087476687c6ae2eb0a7da032ed969749630dd3ba2',
            '12f299c4e8c5b5abc629a04387081999126f749356f93c5121a53b12ffe82fcc',
            '499f90308a3efa325414384fee78c249314093e22282a53802014c4bacc323a8',
            'ca2d484629b5ec26bc93fda95d5f391ae0d8539fd2cd30c94f65679a917da2f7'] in groups
    expected=tasks._engine_revision();original=tasks.digest
    def use(value):
        monkeypatch.setattr(tasks,'digest',lambda path:value if path.relative_to(root).as_posix()==relative else original(path))
    for value in set(digests+current):
        use(value)
        assert tasks._engine_revision()==expected
    historical=[group[0] for group in groups if group!=current]
    for value in [*historical,hashlib.sha256(raw+b'\n# unknown\n').hexdigest()]:
        use(value)
        assert not tasks._engine_revisions(expected=expected)


@pytest.mark.parametrize('payload,run_id,allowed',[
    ({'engine_revision':'window-engine-'+'a'*16},'run',True),
    ({'engine_revision':'window-engine-'+'b'*16},'run',False),
    ({'engine_revision':'window-engine-'+'a'*16},'different-run',False),
    ({'engine_revision':'unreviewed-engine'},'run',False),
    ({},'run',False),({'engine_revision':None},'run',False),
    ({'engine_revision':[]},'run',False),([], 'run',False),
    (None,'run',False),('invalid-json','run',False),
])
def test_saved_resume_checks_only_proven_requested_revision(tmp_path,monkeypatch,payload,run_id,allowed):
    import sqlite3
    from perfsage.workbench import analysis_reuse,worker
    calls=[]
    def revisions(*,expected):
        calls.append(expected)
        return expected=='window-engine-'+'a'*16
    monkeypatch.setattr(tasks,'_engine_revisions',revisions)
    monkeypatch.setattr(worker,'execution_workspace',lambda *args:tmp_path)
    with sqlite3.connect(tmp_path/'catalog.sqlite') as db:
        db.execute('CREATE TABLE window_task(run_id TEXT,payload TEXT)')
        saved=payload if payload=='invalid-json' else json.dumps(payload)
        db.execute('INSERT INTO window_task VALUES(?,?)',('run',saved))
    actual=analysis_reuse.compatible_resume_run(None,{'engine_run_id':run_id})
    assert actual==('run' if allowed else None)
    expected_calls=[payload['engine_revision']] if isinstance(payload,dict) and isinstance(payload.get('engine_revision'),str) and payload['engine_revision'].startswith('window-engine-') and run_id=='run' else []
    assert calls==expected_calls
