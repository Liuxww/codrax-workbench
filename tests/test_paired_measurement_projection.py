"""Raw measured differences stay exact and ordered without Python ranking."""
from copy import deepcopy
import ctypes
import random
import numpy as np
import pytest
from perfsage.analysis.decision_kernel import supports,_bound


@pytest.fixture(autouse=True)
def require_native():
    if not supports('perfsage_pair_measurement_deltas'):pytest.skip('native paired projection unavailable')












