from copy import deepcopy
from perfsage.vnext.application_function_projection import project


def test_exclusive_running_medians_use_exact_app_identity_not_inclusive_time():
    findings=[];measurements=[]
    for side,values in [('target',[0,4000000,100000000]),('baseline',[2000000])]:
        for index,value in enumerate(values):
            obs=f'{side}-{index}'
            findings.append(dict(side=side,source_id=side,observation_id=obs,scope=dict(application='app')))
            measurements.append(dict(status='complete',frame_ref=dict(side=side,source_id=side,observation_id=obs),
                work=[dict(name='function',thread_role='main',exclusive_running_ns=value,inclusive_running_ns=999999999)]))
    measurements.append(deepcopy(measurements[0]))
    report=dict(comparison_work_measurements=dict(measurements=measurements))
    before=deepcopy(report)
    rows=project(report,dict(findings=findings))['app']['rows']
    assert rows==[dict(name='function',thread_role='main',target_ns=4000000,baseline_ns=2000000,
                      delta_ns=2000000,target_samples=3,baseline_samples=1)]
    assert report==before


def test_ambiguous_source_and_missing_exclusive_time_are_not_inferred():
    result=dict(findings=[dict(side='target',source_id=source,observation_id='same',scope=dict(application=source)) for source in ('app1','app2')])
    report=dict(comparison_work_measurements=dict(measurements=[dict(status='complete',frame_ref=dict(side='target',observation_id='same'),work=[dict(name='fn',thread_role='main',exclusive_running_ns=1)])]))
    assert project(report,result)=={}
    report['comparison_work_measurements']['measurements'][0]['frame_ref']['source_id']='app1'
    work=report['comparison_work_measurements']['measurements'][0]['work'][0]
    work.pop('exclusive_running_ns');work['inclusive_running_ns']=99
    assert project(report,result)=={}


def test_saved_function_measurements_do_not_require_a_supported_function_cause():
    scope=dict(application='app',test_case_name='case',operation_index=1,operation_name='tap')
    finding=dict(side='target',source_id='s',observation_id='o',scope=scope,
        result=dict(unknown_ns=0,functions=[
            dict(name='work',measurement_complete=True,exclusive_running_ns=7),
            dict(name='partial',measurement_complete=False,exclusive_running_ns=99),
            dict(name='inclusive-only',measurement_complete=True,inclusive_running_ns=88)]))
    before=deepcopy(finding)
    rows=project({},dict(findings=[finding]),by_operation=True)[('app','case',1,'tap')]['rows']
    assert len(rows)==1 and rows[0]['name']=='work' and rows[0]['target_ns']==7
    assert finding==before
    finding['result']['unknown_ns']=1
    rows=project({},dict(findings=[finding]))['app']['rows']
    assert len(rows)==1 and rows[0]['name']=='work' and rows[0]['target_ns']==7
    finding['result']['functions'][0]['measurement_complete']=False
    assert project({},dict(findings=[finding]))=={}
