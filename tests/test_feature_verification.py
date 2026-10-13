from perfsage.feature_verification import verify_features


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


def test_expands_trials_counts_exact_members_and_unknown():
    problems,data=inputs()
    reader=Reader()
    result=verify_features(problems,data,reader,'difference')[0]
    v=result['verification']
    assert v['hit_frame_keys']==['a','b']
    assert v['negative_frame_keys']==['c']
    assert v['unknown_frame_keys']==['d','e']
    assert v['candidate_frame_count']==5
    assert len(v['hit_frame_keys'])+len(v['negative_frame_keys'])+len(v['unknown_frame_keys'])==5
    assert v['light_only_frame_count']==1
    assert {k for k,_ in reader.calls}=={'a','b','c','d'}
    assert result['impact']['affected_frames']==2
    assert result['impact']['expected_benefit_frames'] is None
    assert 'test_scene_trial_id' not in result['scope']
    assert v['by_trial']['2']=={'hit':1,'negative':1,'unknown':1}


def test_same_feature_discovered_twice_verified_once():
    problems,data=inputs()
    problems.append(dict(problems[0],problem_id='p2'))
    reader=Reader()
    output=verify_features(problems,data,reader,'difference')
    assert len(output)==1 and len(reader.calls)==4
    assert len(output[0]['discovery_locations'])==2


def test_no_discovery_no_extraction():
    problems,data=inputs()
    problems[0]['evidence']=[]
    reader=Reader()
    assert verify_features(problems,data,reader,'difference')==problems
    assert not reader.calls


def test_operation_type_not_mixed():
    problems,data=inputs()
    data['target_by_key']['b']['operation_type']='click'
    result=verify_features(problems,data,Reader(),'difference')[0]
    assert result['verification']['hit_frame_keys']==['a']


def test_verification_not_truncated_by_old_exploration_budget():
    problems,data=inputs()
    origin=data['target_by_key']['a']
    for i in range(180):
        key='extra-'+str(i)
        data['target_by_key'][key]=dict(origin)
        data['target_jank_keys'].add(key)
        data['matches'][key]={'baseline_frame_key':'base-'+key}
    reader=Reader()
    result=verify_features(problems,data,reader,'difference')[0]
    assert result['verification']['candidate_frame_count']==185
    assert len(reader.calls)==184


def test_unknown_operation_does_not_expand():
    problems,data=inputs()
    data['target_by_key']['a']['atom_scene_operation']='unknown'
    reader=Reader()
    assert verify_features(problems,data,reader,'difference')==problems
    assert not reader.calls


def test_verification_batches_existing_population_without_changing_results():
    class BatchReader(Reader):
        def __init__(self):
            super().__init__()
            self.batches = []

        def _measure_many(self, keys, kind, data):
            self.batches.append((list(keys), kind))
            return {key: super(BatchReader, self)._measure(key, kind, data) for key in keys}

    problems, data = inputs()
    # A second feature uses the same frames; only one batch is required.
    problems.append(dict(problems[0], problem_id='other-feature', evidence=[
        dict(frame_key='a', signature=['call', 'main', ['root', 'another']], value_us=1000)]))
    expected = verify_features(problems, data, Reader(), 'difference')
    reader = BatchReader()
    actual = verify_features(problems, data, reader, 'difference')
    assert actual == expected
    assert reader.batches == [(['a', 'b', 'c', 'd'], 'frame_call_tree')]
    assert len(reader.calls) == 4
    # No unmatched baseline, normal frame or differently named operation queried.
    assert {'e', 'normal', 'other'}.isdisjoint(key for key, _ in reader.calls)


def test_verification_batches_each_fact_kind_and_keeps_incomplete_unknown():
    class BatchReader(Reader):
        def __init__(self):
            super().__init__()
            self.batches = []

        def _measure_many(self, keys, kind, data):
            self.batches.append((list(keys), kind))
            return {key: ({}, False) for key in keys}

    problems, data = inputs()
    problems.append(dict(problems[0], problem_id='wait-feature', evidence=[
        dict(frame_key='a', signature=['wait', 'main', 'worker'], value_us=1000)]))
    reader = BatchReader()
    output = verify_features(problems, data, reader, 'difference')
    assert reader.batches == [(['a', 'b', 'c', 'd'], 'frame_call_tree'),
                              (['a', 'b', 'c', 'd'], 'frame_wakeup_tree')]
    assert not reader.calls
    assert all(p['verification']['unknown_frame_keys'] == ['a', 'b', 'c', 'd', 'e'] for p in output)
    assert all(not p['verification']['negative_frame_keys'] for p in output)


