import json

from perfsage.vnext.summary_frame_comparisons import write_catalog, read_results, OUTPUT_SCHEMA


def catalog(tmp_path):
    sources = [dict(source_id=s, side=s, test_case_execution_id='execution') for s in ('target', 'baseline')]
    baseline = dict(observation_id='b', source_id='baseline', thread_id=2, start_ns=30, end_ns=50)
    target = dict(observation_id='t', source_id='target', operation_id='op', thread_id=1,
                  start_ns=10, end_ns=20, baseline=baseline, comparison=dict(matched=False, score=.1))
    index = [dict(source_id=s, facts_path=str(tmp_path/(s+'.jsonl'))) for s in ('target', 'baseline')]
    path = write_catalog(tmp_path, [dict(operation_id='op')], sources, [target], index, lambda: None)
    return path


def test_catalog_preserves_embedded_identity_and_low_confidence_candidate(tmp_path):
    packet = json.loads(catalog(tmp_path).read_text('utf8'))
    target, baseline = packet['frames']
    assert target['facts_line'] == baseline['facts_line'] == 2
    assert baseline['fact_pointer'] == '/baseline'
    assert target['facts_path'] == baseline['facts_path']
    assert baseline['source_id'] == 'baseline'
    assert packet['candidate_pairs'][0]['score'] == .1


def test_results_keep_original_and_reject_wrong_identity_without_losing_valid_answers(tmp_path):
    source = catalog(tmp_path)
    original = '## 差异\r\n目标多等待 8 ms。<script>example()</script>\n'
    good = dict(operation_id='op', target_observation_id='t', candidate_observation_ids=['b'],
                status='partial', answer_markdown=original)
    output = tmp_path/'result.json'
    output.write_text(json.dumps(dict(schema=OUTPUT_SCHEMA, task_id=tmp_path.name,
        comparisons=[dict(good, operation_id='other'), good, dict(good, candidate_observation_ids=['unknown'])])), 'utf8')
    rows, errors = read_results(output, source, lambda: None)
    assert len(rows) == 1 and len(errors) == 2
    assert rows[0]['answer_markdown'] == original
    assert rows[0]['target_frame']['observation_id'] == 't'
    assert rows[0]['baseline_frames'][0]['observation_id'] == 'b'


def test_missing_or_corrupt_sidecar_does_not_block_summary(tmp_path):
    source = catalog(tmp_path)
    output = tmp_path/'result.json'
    assert read_results(output, source, lambda: None) == ([], [])
    output.write_text('{', 'utf8')
    assert read_results(output, source, lambda: None)[1]


def test_paired_reference_links_to_same_physical_saved_baseline_only(tmp_path):
    source = catalog(tmp_path)
    packet = json.loads(source.read_text('utf8'))
    baseline = packet['frames'][1]
    packet['frames'].extend([dict(baseline, observation_id='independent'),
                             dict(baseline, observation_id='adjacent', start_ns=31)])
    source.write_text(json.dumps(packet), 'utf8')
    output = tmp_path/'result.json'
    output.write_text(json.dumps(dict(schema=OUTPUT_SCHEMA, task_id=tmp_path.name, comparisons=[dict(
        operation_id='op', target_observation_id='t', candidate_observation_ids=['b'],
        status='compared', answer_markdown='原文')])), 'utf8')
    rows, errors = read_results(output, source, lambda: None)
    assert not errors
    assert rows[0]['baseline_frames'][0]['report_frame_keys'] == ['b', 'independent']


def test_cli_attaches_catalog_and_original_fact_files(tmp_path):
    from perfsage.vnext.summary_codrax import _arguments
    source = catalog(tmp_path)
    packet = dict(frame_comparison_input_path=str(source), frame_comparison_output_path=str(tmp_path/'out.json'),
                  traces=[], navigation_path='navigation', evidence_path='facts', question='why', investigation_id='task')
    args = _arguments(dict(args=['--request', '{request_prompt}']), packet,
                      tmp_path/'report.html', tmp_path/'report.md', tmp_path/'request.json')
    assert args[args.index('--operation-frame-comparisons-input')+1] == str(source)
    assert args[args.index('--operation-frame-comparisons-out')+1] == str(tmp_path/'out.json')
    assert str(tmp_path/'target.jsonl') in args
    assert 'emit_operation_frame_comparison' in args[1]


def test_operation_projection_preserves_saved_answers_even_when_agent_partial(tmp_path):
    from perfsage.vnext.operation_agent_summary import _analysis
    path = tmp_path/'report.html'
    path.write_text('<p>原生统计和操作结论</p>', 'utf8')
    records = [dict(answer_markdown='逐帧原文\r\n', status='partial')]
    projected = _analysis(dict(transport='codrax-original-summary/1', html_path=str(path),
        agent_status='partial', frame_comparisons=records), tmp_path)
    assert projected['frame_comparisons'] == records
    assert projected['agent_status'] == 'partial'
