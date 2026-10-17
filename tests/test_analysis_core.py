"""Whole-scope C++ execution is a substitute for the shared domain pipeline."""
import random
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict, replace

import pytest
from perfsage.analysis import rules
from perfsage.analysis.decision_kernel import supports


def require_core():
    if not supports('perfsage_analyze_function_scope'):
        pytest.skip('whole-scope core not installed')





