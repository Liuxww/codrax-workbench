from perfsage.vnext.root_distribution_projection import distributions


def test_root_distributions_deduplicate_members_and_keep_app_case_step_identity():
    def member(source,obs,app='app',case='case',step=1):
        return dict(source_id=source,observation_id=obs,scope=dict(application=app,
                    test_case_name=case,operation_index=step,operation_name='scroll'))
    a=member('s1','f1')
    result=distributions([a,a,member('s1','f2'),member('s2','f1'),
                          member('s3','f3','other'),member('s1','f4',step=2)])
    assert result['application_distribution'][0]==dict(app_name='app',observation_count=4,source_count=2)
    rows=result['operation_distribution']
    assert len(rows)==3
    assert rows[0]['observation_count']==3 and rows[0]['source_count']==2
    assert rows[0]['operation_index']=='1'


def test_unknown_operations_are_not_reconstructed_from_other_frames():
    result=distributions([dict(source_id='s',observation_id='f',scope=dict(application='app'))])
    assert result['operation_distribution']==[]
    assert result['application_distribution'][0]['observation_count']==1
