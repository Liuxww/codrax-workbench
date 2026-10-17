"""Native computation boundaries and deterministic projection of complete outputs."""
from copy import deepcopy
import pickle
import random
import pytest
from perfsage.analysis import rules, decision_kernel, running_clues
from perfsage.analysis.decision_kernel import supports


@pytest.fixture(autouse=True)
def require_frame():
    if not supports('perfsage_analyze_frames'):pytest.skip('whole-frame kernel unavailable')


def run(observation,result,**kwargs):
    return rules.analyze_observation(observation,dict(result=result),**kwargs)


















