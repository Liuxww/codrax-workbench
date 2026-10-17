"""Saved reports never restart investigation or reopen their original Trace."""
import ast
from copy import deepcopy
from pathlib import Path

import pytest

from perfsage.vnext import frame_explanation_assets,legacy_report_adapter
from perfsage.vnext.result_store import ResultReader,write_result
from test_report_adapter_contracts import input_cases












def test_report_projection_modules_do_not_import_retired_solver():
    for module in (frame_explanation_assets,legacy_report_adapter):
        tree=ast.parse(Path(module.__file__).read_text(encoding='utf8'))
        imports=[node for node in ast.walk(tree) if isinstance(node,ast.ImportFrom)]
        assert not any(node.module and node.module.endswith(('analysis.pipeline','analysis.phase_work','frame_marker_statistics'))
                       for node in imports)
