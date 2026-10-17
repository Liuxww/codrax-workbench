

SIG = ['call', 'main', ['root', 'work']]


class Reader:
    def __init__(self):
        self.calls, self._events = [], []
    def _trace(self, *args, **kwargs):
        pass
    def _measure(self, key, kind, data):
        self.calls.append((key, kind))
        return ({('call','main',('root','work')):3000}, True) if key in {'a','b'} else ({}, key=='c')


def inputs():
    rows = {key: dict(app_name='app',test_scene_name='case',operation_ordinal=1,
        atom_scene_operation='scroll', operation_type='swipe',test_scene_trial_id=trial)
        for key,trial in [('a','1'),('b','2'),('c','2'),('d','2'),('e','3'),('normal','2'),('other','1')]}
    rows['other']['atom_scene_operation']='open'
    data=dict(target_by_key=rows,target_jank_keys=set(rows)-{'normal'},
              matches={k:{'baseline_frame_key':'base-'+k} for k in rows if k!='e'})
    problem=dict(problem_id='p',scope={'test_scene_trial_id':'1'},location={'interaction':{'ordinal':1}},
                 evidence=[dict(frame_key='a',signature=SIG,value_us=3000)],result_type='phenomenon')
    return [problem], data


















