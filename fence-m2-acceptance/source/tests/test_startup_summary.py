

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
