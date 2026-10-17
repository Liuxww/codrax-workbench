"""Public tasks must not enter any retired Python solver or parser stage."""
import json
from pathlib import Path

import pytest

from perfsage import native_unit
from perfsage.vnext import engine, tasks
from test_workbench_execution import explicit_configuration, synthetic_trace




