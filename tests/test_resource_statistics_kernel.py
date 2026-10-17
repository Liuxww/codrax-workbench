"""Raw pair resource statistics preserve scalar and weighted-half semantics."""
from copy import deepcopy
import ctypes
import math
import random
import pytest
from perfsage.analysis.decision_kernel import supports


@pytest.fixture(autouse=True)
def require_native():
    if not supports('perfsage_measure_analysis_scopes'):pytest.skip('unified frequency summary kernel unavailable')












