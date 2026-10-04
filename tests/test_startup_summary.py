from perfsage.startup_summary import summarize_startups


def record(side,sid,lock,layout=2,kind='cold',observed=True):
    return dict(side=side,startup_id=sid,trace_id=sid,application_name='app',platform='aosp',
        startup_type=kind,start_us=0,first_frame_us=(lock+layout)*1000,evidence_end_us=(lock+layout)*1000,
        has_function_evidence=observed,regression_causes=[],
        flow_analysis=dict(stages=[dict(stage='初始化',group='首帧',duration_ms=lock),
                                  dict(stage='布局',group='首帧',duration_ms=layout)]),
        time_budget=[dict(start_us=0,end_us=lock*1000,phase='present',thread_name='主线程',
            function_name='monitor contention with owner Worker (1)',path=['init','monitor contention with owner Worker (1)'],state='Sleep'),
            dict(start_us=lock*1000,end_us=(lock+layout)*1000,phase='present',thread_name='主线程',
                 function_name='layout.xml',path=['layout.xml'],state='Running')])


def test_repeated_regression_is_not_limited_to_top_three_local_causes():
    rows=[record('baseline','b1',20),record('baseline','b2',22),
          record('target','t1',60),record('target','t2',70),record('target','t3',80,30),record('target','t4',10)]
    group=summarize_startups(rows)[0]
    problem=group['repeated_problems'][0]
    assert problem['affected_count']==3 and problem['target_samples']==4
    assert problem['baseline_occurrences']==2 and problem['target_occurrences']==4
    assert problem['delta_ms']==49 and problem['minimum_ms']==39 and problem['maximum_ms']==59
    assert group['individual_problems'][0]['affected_count']==1


def test_independent_stage_medians_are_not_a_real_total_timeline():
    group=summarize_startups([record('target','t1',1,10),record('target','t2',10,1),
                              record('target','t3',9,9)])[0]
    assert sum(s['target_ms'] for s in group['stages'])==18
    assert group['representative_target']['startup_id'] in ('t1','t2')
    assert all(s['baseline_ms'] is None and s['delta_ms'] is None for s in group['stages'])


def test_startup_types_and_paths_are_not_pooled():
    warm=record('target','w',50,kind='warm')
    route=record('target','r',80)
    route['flow_analysis']['stages'][0]['stage']='另一条启动路径'
    groups=summarize_startups([record('baseline','b',20),record('target','t',60),warm,route])
    assert len(groups)==3
    assert [g['baseline_count'] for g in groups]==[1,0,0]


def test_missing_facts_are_not_zero_samples():
    group=summarize_startups([record('baseline','b1',20),record('baseline','b2',0,observed=False),
                              record('target','t1',60),record('target','t2',0,observed=False)])[0]
    p=group['individual_problems'][0]
    assert p['baseline_ms']==20 and p['baseline_samples']==1 and p['target_samples']==1


def test_report_problem_identity_and_counts_come_from_population():
    from perfsage.startup_report import population_problems
    groups=summarize_startups([record('baseline','b',20),record('target','t1',60),record('target','t2',70)])
    problems=population_problems(dict(population_summaries=groups))
    assert len(problems)==1 and problems[0]['affected_count']==2
    assert problems[0]['id']==population_problems(dict(population_summaries=groups))[0]['id']


def test_report_labels_are_per_app_and_side_and_source_is_explicit():
    from perfsage.startup_report import startup_labels,source_label
    rows=[dict(record('target','t1',20),trace_path='target.sys'),record('baseline','b1',20),
          dict(record('target','t2',20),application_name='another')]
    labels=startup_labels(rows)
    assert labels[('t1','t1')]=='目标第 1 次'
    assert labels[('t2','t2')]=='目标第 1 次'
    assert labels[('b1','b1')]=='基线第 1 次'
    assert '原始时序截取' in source_label(dict(rows[0],sample_provenance=dict(timestamp_modified=False)),True)
    assert '真实启动' not in source_label(rows[0],True)
