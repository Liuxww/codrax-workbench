from perfsage.report_service import compare_fact_tables


def test_diff_missing_and_ambiguous_are_not_zero():
    target = {'io_file': [{'path':'a', 'count':5}, {'path':'b', 'count':2}]}
    baseline = {'io_file': [{'path':'a', 'count':3}]}
    rows = compare_fact_tables(target, baseline)[0]['rows']
    assert rows[0]['delta'] == 2
    assert rows[1]['baseline'] is None and rows[1]['delta'] is None
    baseline['io_file'].append({'path':'a', 'count':1})
    assert compare_fact_tables(target, baseline)[0]['rows'][0]['delta'] is None


def test_raw_trace_example_consistent_wait_difference():
    from examples.service_generate_e2e_fixture import build_service_generate_inputs
    from perfsage.report_service import build_report_data
    report = build_report_data(build_service_generate_inputs()['frame_df'], portfolio={'solutions':[]})
    frame = next(f for f in report['frame']['items'] if 'ResourceWorker' in f['target']['root_cause'])
    rows = frame['key_evidence'][0]['comparison_tables'][0]['rows']
    wait = next(r for r in rows if r['metric']=='total_time')
    assert (wait['target'], wait['baseline'], wait['delta']) == (21,6,15)
