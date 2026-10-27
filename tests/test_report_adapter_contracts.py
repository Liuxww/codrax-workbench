"""Complete report payloads frozen before the presentation refactor."""
from copy import deepcopy
import ast
import hashlib
import json
from pathlib import Path
import runpy

from perfsage.vnext.legacy_report_adapter import adapt
from perfsage.vnext import legacy_report_adapter as adapter
from report_compatibility_contract import assert_original_cause


def saved_explanation_fixture():
    """Immutable results exported only after the original 11-hash gate passed."""
    path=Path(__file__).with_name('fixtures')/'report_saved_explanations_4539b29.json'
    return json.loads(path.read_text(encoding='utf-8'))


def saved_frame_projector(case):
    """Read the historically persisted card projection; never recompute it."""
    items=saved_explanation_fixture()['cases'][case]['frame_items']
    def project(*args,**kwargs):
        return deepcopy(items)
    return project


def input_cases():
    fixtures = runpy.run_path(str(Path(__file__).with_name('test_vnext_single_dataset_report.py')))
    single = fixtures['_result']()
    cases = {'empty': {}, 'single': single}
    grouped = deepcopy(single)
    grouped['groups'] = [dict(id='supported', status='supported', members=['observation-0'],
                             affected_metric_count=20, independent_sources=2),
                         dict(id='pending', status='candidate', members=['observation-1'])]
    cases['provisional'] = grouped
    formal = deepcopy(grouped)
    formal['formal_groups'] = [formal['groups'][0]]
    formal['optimizations'] = [dict(observation_id='observation-0',
        recommendation_status='ready_for_review', change='reduce work',
        source_evidence=dict(path='demo.py', line=42))]
    formal['impact_attribution']['problems'] = [dict(title='load', hypothesis_id='h',
        target_affected_frames=1, median_impact_ns=0)]
    formal['hypothesis_validation']['matrix'] = [dict(hypothesis_id='h', status='supported',
                                                    impact_duration_ns=2_000_000)]
    cases['formal'] = formal
    comparison = deepcopy(formal)
    comparison['analysis_mode'] = 'comparison'
    baseline = deepcopy(comparison['findings'][0])
    baseline.update(observation_id='baseline', side='baseline', count=0)
    comparison['findings'].append(baseline)
    comparison['findings'][0]['comparison'] = dict(baseline_observation_id='baseline',
        frame_match_status='baseline_normal', frame_match_reasons=['matched'], frame_match_score=.9)
    comparison['comparison_contract'] = dict(frame_matching=dict(rows=[dict(status='unmatched',
        target_observation_id='observation-1', reason='baseline_capture_not_covered')]))
    cases['comparison'] = comparison
    startup = deepcopy(formal)
    for row in startup['findings'] + startup['metrics']:
        row['metric_kind'] = 'startup'
        row['startup_phase'] = 'cold'
    startup['ledgers']['by_metric_kind'] = {'startup': dict(target=123.5, baseline=42.5, target_samples=2)}
    cases['startup'] = startup
    mixed = deepcopy(formal)
    mixed['findings'][1]['metric_kind'] = 'startup'
    mixed['metrics'][1]['metric_kind'] = 'startup'
    mixed['groups'][0]['members'].append('observation-1')
    cases['mixed'] = mixed
    inferred = deepcopy(single)
    inferred['metrics'] = []
    inferred['findings'].append(deepcopy(inferred['findings'][0]))
    cases['inferred_and_duplicate'] = inferred
    patterns = deepcopy(single)
    patterns['cross_frame_patterns'].extend([
        deepcopy(patterns['cross_frame_patterns'][0]),
        dict(id='hidden', kind='repeated_root_cause', reportable=True)])
    cases['pattern_deduplication'] = patterns
    mechanisms = runpy.run_path(str(Path(__file__).with_name('test_vnext_frame_mechanisms.py')))
    for platform in ('aosp', 'openharmony'):
        finding = mechanisms['_finding'](platform, [mechanisms['_function'](
            'decodeImage foo.jpg', 1_000_000, 20_000_000)])
        finding['thread_id'] = 10
        cases['chart/' + platform] = mechanisms['_result'](finding)
    # Reports consume persisted decisions. These are verified historical
    # outputs, not an executable oracle or freshly generated expectations.
    saved=saved_explanation_fixture()['cases']
    assert cases.keys()==saved.keys()
    for name,result in cases.items():
        for finding in result.get('findings',[]):
            identity=finding['observation_id']
            if identity in saved[name]['causes']:
                finding['native_frame_explanations']=deepcopy(saved[name]['causes'][identity])
                finding['native_frame_explanation_audit']=deepcopy(saved[name]['audit'].get(identity,[]))
    return cases


def digest(value):
    return hashlib.sha256(json.dumps(value, ensure_ascii=False, sort_keys=True,
        separators=(',', ':')).encode('utf-8')).hexdigest()


def test_archived_full_report_baseline_is_unchanged():
    expected = json.loads(Path(__file__).with_name('fixtures').joinpath(
        'report_adapter_refactor_golden.json').read_text(encoding='utf-8'))
    saved = saved_explanation_fixture()
    assert saved['provenance']['verified_report_hashes'] == expected
    assert saved['provenance']['source'] == 'git-4539b291f6f0d2344a8589b9d86b1337cb37cbf9'
    assert saved['provenance']['native_disabled'] is True
    assert input_cases().keys() == expected.keys()


def test_current_report_contract_contains_only_core_pages():
    retired = {'progressive_diagnosis', 'root_cause_categories',
               'application_resource_lenses', 'work_evidence_summary'}
    for name, result in input_cases().items():
        current = adapt(result, frame_projector=saved_frame_projector(name))
        assert not retired.intersection(current), name
        assert set(current['report_layout']['pages']) <= {'overview', 'frame'}, name
        assert 'overview' in current and 'frame' in current, name


def test_default_saved_projector_preserves_original_causes_and_separates_new_audits():
    saved=saved_explanation_fixture()['cases']
    for name,result in input_cases().items():
        current=adapt(result)['frame']['items']
        historical=saved[name]['frame_items']
        assert len(current)==len(historical),name
        for frame_index,(before,after) in enumerate(zip(historical,current)):
            # Compare every original cause field, including rank, evidence,
            # impact and append order, while allowing new scope audit fields.
            prior=before['target'].get('analysis_results',[])
            actual=after['target'].get('analysis_results',[])
            assert len(actual)==len(prior),name
            for cause_index,(old,new) in enumerate(zip(prior,actual)):
                assert_original_cause(name,frame_index,cause_index,old,new)
            assert after['target']['root_cause']==before['target']['root_cause'],name
            assert after['conclusion_mode']=='target',name
            assert after['difference_investigation']=={},name
            assert after['difference_results']==[],name
            assert all(row.get('causal_claim') is False for row in after['comparison_measurements']),name
            assert after['target']['frame_display_name'],name
            if actual:
                assert actual[0]['root_cause_scope'] in ('unresolved','frame_thread'),name


def test_adapter_does_not_mutate_analysis():
    for name, result in input_cases().items():
        before = deepcopy(result)
        adapt(result)
        assert result == before, name


def test_falsey_explanation_source_preserves_the_complete_report_contract():
    result = input_cases()['formal']
    expected = adapt(deepcopy(result))
    calls = []

    class Source:
        def __bool__(self):
            return False

        def __call__(self, findings, *, eligible_ids, audit_out):
            calls.append((findings, eligible_ids))
            return adapter._saved_frame_explanations(findings, eligible_ids=eligible_ids,
                                                     audit_out=audit_out)

    assert adapt(result, explanation_source=Source()) == expected
    assert len(calls) == 1
    assert calls[0][0] is result['findings']
    assert calls[0][1] == {'observation-0', 'observation-1'}


def test_projection_stages_do_not_query_or_decide_roots():
    tree = ast.parse(Path(adapter.__file__).read_text(encoding='utf-8'))
    forbidden = {'analyze_observation', 'frame_mechanism_results', 'investigate',
                 'query_snapshot', '_parse_source', 'snapshot'}
    stages = [node for node in tree.body if isinstance(node, ast.FunctionDef)
              and node.name.startswith(('_project_', '_aggregate_', '_assemble_', '_count_'))]
    assert stages
    for stage in stages:
        calls = {node.func.id for node in ast.walk(stage)
                 if isinstance(node, ast.Call) and isinstance(node.func, ast.Name)}
        assert not calls.intersection(forbidden), stage.name


def test_report_models_have_no_analysis_or_backend_dependencies():
    from perfsage.vnext import report_models
    tree = ast.parse(Path(report_models.__file__).read_text(encoding='utf-8'))
    modules = [node.module for node in ast.walk(tree) if isinstance(node, ast.ImportFrom)]
    assert set(modules) <= {'dataclasses', 'typing'}
