from copy import deepcopy
import random
import pytest
from perfsage.analysis import explanations, rules
from perfsage.analysis.decision_kernel import supports


@pytest.fixture(autouse=True)
def require_kernel():
    if not supports('perfsage_supplementary_work_abi'):pytest.skip('sparse supplementary work kernel not installed')






















