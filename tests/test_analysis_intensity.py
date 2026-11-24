import pytest
from perfsage.analysis_intensity import apply_intensity, validate_intensity
from perfsage.vnext import codrax_runner as runner
from test_codrax_proportional_budget import execute_batch


@pytest.mark.parametrize('level,ratio',[('low',0),('medium',1),('high',1)])
def test_task_policy_is_owned_and_keeps_profile_unchanged(level,ratio):
    profile={'codrax':{'enabled':True},'workers':4}
    config=apply_intensity(profile,level)
    assert config['analysis_intensity']==level
    assert config['codrax']['max_delegation_ratio']==ratio
    assert config['codrax']['enabled']==(level!='low')
    assert profile=={'codrax':{'enabled':True},'workers':4}


def test_default_and_unconfigured_service():
    assert validate_intensity()=='medium'
    assert apply_intensity({})['analysis_intensity']=='medium'
    from perfsage.analysis_execution_policy import deterministic_configuration
    assert deterministic_configuration({})['analysis_intensity']=='medium'
    assert deterministic_configuration({})['summary_architecture']=='langchain-framewise-codrax/1'
    assert not runner.validate_config(apply_intensity({})['codrax'])['enabled']


@pytest.mark.parametrize('kind',['trace','startup','fence-gap'])
@pytest.mark.parametrize('level',['low','medium','high'])
def test_admission_enables_agent_for_high_frames_and_all_startups(kind,level):
    from perfsage.analysis_execution_policy import deterministic_configuration,execution_policy
    profile=dict(codrax=dict(enabled=False),llm=dict(enabled=True),window_llm=dict(enabled=True))
    frozen=deterministic_configuration(profile,kind=kind,analysis_intensity=level)
    assert frozen['codrax']['enabled']==(kind=='startup' and level in ('medium','high'))
    assert frozen['analysis_intensity']==level
    assert not frozen['llm']['enabled'] and not frozen['window_llm']['enabled']
    assert profile['codrax']['enabled'] is False
    assert (execution_policy(kind,level)=='all-regressed-operations-codrax/1')==(kind=='trace' and level=='high')


@pytest.mark.parametrize('value',['urgent',None,1,True])
def test_invalid_intensity(value):
    with pytest.raises(ValueError):validate_intensity(value)


def test_low_never_stages_trace(tmp_path,monkeypatch):
    def forbidden(*args,**kwargs):raise AssertionError('low must not stage')
    monkeypatch.setattr(runner,'_stage_codrax_text_source',forbidden)
    summary,decisions=runner.delegate(tmp_path,[],[],apply_intensity({'codrax':{'enabled':True}},'low')['codrax'])
    assert summary['submitted']==0 and not decisions


@pytest.mark.parametrize('level,total,quota',[('low',111,0),('medium',111,50),('high',111,50)])
def test_execution_limits(tmp_path,monkeypatch,level,total,quota):
    summary,calls=execute_batch(tmp_path,monkeypatch,total,overrides=apply_intensity({},level)['codrax'])
    assert len(calls)==quota


def test_rounding_is_task_wide_across_batches(tmp_path,monkeypatch):
    summary,calls=execute_batch(tmp_path,monkeypatch,1,overrides={'_prior_delegation':{'population':1,'admitted':1}})
    assert summary['delegation_limit']==0 and not calls


@pytest.mark.parametrize('level,ratio',[('low',0),('medium',1),('high',1),(None,1)])
def test_frozen_task_override_reaches_worker(monkeypatch,tmp_path,level,ratio):
    from perfsage.workbench import worker
    from perfsage.workbench.storage import Store
    store=Store(tmp_path/'store').initialize()
    monkeypatch.setattr(worker,'execution_workspace',lambda *args:tmp_path)
    monkeypatch.setattr(worker,'frozen_inputs',lambda *args:[])
    monkeypatch.setattr(worker,'save_projection',lambda *args,**kwargs:None)
    monkeypatch.setattr(worker,'cancellation_requested',lambda *args:False)
    monkeypatch.setattr(worker.tasks,'submit_trace_task',lambda *args,**kwargs:kwargs['configuration'])
    profile={'workers':2,'codrax':{'enabled':True}}
    request=dict(dataset_ids=[],configuration=profile,kind='trace')
    if level is not None:request['analysis_intensity']=level
    config=worker.submit_analysis(store,{'id':'job-test','project_id':'p','attempt':1,'engine_request_id':'test','projection':'{}'},request)
    assert config['codrax']['max_delegation_ratio']==ratio
    assert profile=={'workers':2,'codrax':{'enabled':True}}


def test_result_reuse_separates_intensities(tmp_path):
    import json,sqlite3
    from perfsage.workbench.analysis_reuse import analysis_identity
    trace=tmp_path/'sample.ftrace';trace.write_text('sample')
    stat=trace.stat();fingerprint=[stat.st_dev,stat.st_ino,stat.st_size,stat.st_mtime_ns,stat.st_ctime_ns]
    with sqlite3.connect(':memory:') as db:
        db.row_factory=sqlite3.Row
        db.execute('CREATE TABLE datasets(id TEXT,project_id TEXT,status TEXT,manifest TEXT)')
        db.execute('INSERT INTO datasets VALUES(?,?,?,?)',('d','p','ready',json.dumps({
            'complete':True,'entries':[{'asset_id':'a','path':str(trace),'kind':'trace','side':'target','size':6,'fingerprint':fingerprint,'sha256':'a'*64}]})))
        request={'dataset_ids':['d'],'kind':'trace','configuration':{}}
        default=analysis_identity(db,'p',request,'engine')
        assert default==analysis_identity(db,'p',dict(request,analysis_intensity='medium'),'engine')
        assert len({analysis_identity(db,'p',dict(request,analysis_intensity=level),'engine') for level in ('low','medium','high')})==3
