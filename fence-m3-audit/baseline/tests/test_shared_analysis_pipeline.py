"""Guard against restoring separate rules in input/report adapters."""
import ast
from copy import deepcopy
from pathlib import Path
import runpy

import pytest

from perfsage.analysis import rules, mechanisms, results
from perfsage.vnext import engine
from perfsage.vnext import legacy_report_adapter
from perfsage import startup_flow
from perfsage.analysis import explanations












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
    migrated={'analyze_observation','frame_mechanism_hypotheses','interval_image_work_hypotheses',
              '_image_codec_candidate','_wait_explanation','analyze_dependency_states','collect_evidence'}
    for name,paths in definitions.items():
        if name in migrated:
            assert paths==[], (name,paths)
        elif name=='mechanism_label':
            # Hypothesis and canonical-ID labels are distinct display adapters.
            assert set(paths)=={'analysis/labels.py','analysis/mechanisms.py'}
        else:assert len(paths)==1 and paths[0].startswith('analysis/'),(name,paths)
