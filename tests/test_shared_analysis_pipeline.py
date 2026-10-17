"""Guard against restoring separate rules in input/report adapters."""
import ast
from copy import deepcopy
from pathlib import Path
import runpy

import pytest

from perfsage.analysis import pipeline, rules, mechanisms, results
from perfsage.analysis.priority import (lower_priority, runnable_dependency_cause,
                                       legacy_priority_inputs, HIGHER_PRIORITY)
from perfsage.vnext import engine, window_analysis, investigation, frame_mechanisms
from perfsage.vnext import legacy_report_adapter
from perfsage import startup_flow, startup_wait_analysis
from perfsage import wait_change
from perfsage.analysis import provider_wait
from perfsage.analysis import explanations, startup_explanations


def test_input_and_compatibility_entries_share_the_same_implementation():
    # Production engine dispatches complete native units, not this old solver.
    assert not hasattr(engine,'analyze_observation')
    assert window_analysis.analyze_observation is pipeline.analyze_observation
    assert pipeline._analyze_observation is rules.analyze_observation
    assert investigation.analyze_observation is pipeline.analyze_observation
    assert frame_mechanisms.frame_mechanism_hypotheses is mechanisms.frame_mechanism_hypotheses
    assert window_analysis.interval_image_work_hypotheses is mechanisms.interval_image_work_hypotheses
    assert startup_flow._title is mechanisms.startup_cost_title
    assert legacy_report_adapter._hypothesis_title is results._hypothesis_title
    assert startup_wait_analysis.wait_impact_ns is results.wait_impact_ns
    assert wait_change._wait_explanation is provider_wait._wait_explanation
    assert wait_change.analyze_dependency_states is provider_wait.analyze_dependency_states
    assert pipeline.investigate is startup_explanations.investigate is explanations.investigate


def test_startup_calls_the_shared_analysis_entry(monkeypatch):
    fixture=runpy.run_path(str(Path(__file__).with_name('test_startup_wait_analysis.py')))['fixture']
    row,facts=fixture()
    original=pipeline.analyze_observation
    calls=[]
    def tracked(*args,**kwargs):
        calls.append(kwargs['policy'])
        return original(*args,**kwargs)
    monkeypatch.setattr(pipeline,'analyze_observation',tracked)
    startup_wait_analysis.explain_startup_waits(row,facts)
    assert calls==[facts['_startup_wait_config']['thresholds']]
    assert row['flow_analysis']['stages'][0]['causes'][0]['conclusion_supported']


def test_policy_compatibility_is_explicit_and_does_not_mutate_config():
    config={'analysis_policy':{'extra':7,'supply_threshold_ms':20},
            'thresholds':{'supply_threshold_ms':None,'function_load_min_duration_ms':3}}
    before=deepcopy(config)
    assert pipeline.analysis_policy(config)==config['analysis_policy']
    assert pipeline.analysis_policy(config,'window')==dict(config['analysis_policy'],function_load_min_duration_ms=3)
    assert pipeline.analysis_policy(config,'startup_wait')==pipeline.analysis_policy(config,'window')
    assert config==before
    with pytest.raises(ValueError):pipeline.analysis_policy(config,'typo')


@pytest.mark.parametrize('semantics,waiting,blocker,expected',[
    ('linux_sched_lower_number_is_higher',110,120,True),
    ('linux_sched_lower_number_is_higher',120,110,False),
    ('higher_number_is_higher',80,60,True),
    ('higher_number_is_higher',60,80,False),
    ('higher_number_is_higher',80,80,False),
    (None,80,60,False),('unknown',80,60,False),
    ('higher_number_is_higher',None,60,False)])
def test_shared_priority_ordering(semantics,waiting,blocker,expected):
    assert lower_priority(blocker,waiting,semantics)==expected
    assert runnable_dependency_cause(blocker,waiting,semantics)==(
        'priority_inversion' if expected else 'cpu_scheduling_delay')
    assert runnable_dependency_cause(blocker,waiting,semantics,priority_duration=0)=='cpu_scheduling_delay'
    assert runnable_dependency_cause(blocker,waiting,semantics,runnable_dominant=False)=='cpu_scheduling_delay'
    assert not lower_priority(blocker,waiting,semantics,blocker_semantics=None)


def test_legacy_priority_adapter_preserves_all_existing_bounds():
    for waiting in (-1,0,20,60,100,110,139):
        for blocker in (-1,0,20,60,100,110,139):
            adapted=legacy_priority_inputs(blocker,waiting)
            assert (runnable_dependency_cause(*adapted,HIGHER_PRIORITY)=='priority_inversion')==(
                0<=blocker<waiting<=100)


def test_rule_bodies_are_only_defined_in_shared_analysis_modules():
    root=Path(rules.__file__).parents[1]
    guarded={'analyze_observation','frame_mechanism_hypotheses','interval_image_work_hypotheses',
             '_image_codec_candidate','_hypothesis_title','wait_impact_ns','wait_evidence_text',
             '_wait_explanation','analyze_dependency_states','mechanism_label',
             'collect_evidence','append_explanations','mark_explanations'}
    definitions={name:[] for name in guarded}
    for path in root.rglob('*.py'):
        for node in ast.walk(ast.parse(path.read_text(encoding='utf-8-sig'))):
            if isinstance(node,(ast.FunctionDef,ast.AsyncFunctionDef)) and node.name in guarded:
                definitions[node.name].append(path.relative_to(root).as_posix())
    for name,paths in definitions.items():
        if name=='analyze_observation':
            assert set(paths)=={'analysis/rules.py','analysis/pipeline.py'}
        elif name=='mechanism_label':
            # Hypothesis and canonical-ID labels are distinct display adapters.
            assert set(paths)=={'analysis/labels.py','analysis/mechanisms.py'}
        else:assert len(paths)==1 and paths[0].startswith('analysis/'),(name,paths)
