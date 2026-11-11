from perfsage.startup_observations import assign_startup_causes


def test_half_open_phase_boundaries_do_not_attach_touching_cause():
    phases=[dict(stage='A',start_us=0,end_us=10),dict(stage='B',start_us=10,end_us=20)]
    cause=dict(intervals_us=[[10,20]])
    assign_startup_causes(phases,[cause])
    assert phases[0]['causes']==[]
    assert cause['affected_stages']==['B']
