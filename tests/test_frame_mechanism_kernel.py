import random
from copy import deepcopy
import pickle
import pytest
from perfsage.analysis import network
from perfsage.analysis.decision_kernel import supports


@pytest.fixture(autouse=True)
def require_kernel():
    if not supports('perfsage_analyze_frame_mechanisms'):pytest.skip('mechanism kernel unavailable')














