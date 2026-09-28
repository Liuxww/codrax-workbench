"""Make the src-layout package importable in repository test runs.

This keeps ``python -m pytest`` usable on the Python 3.8 deployment image,
whose bundled pytest predates ``[tool.pytest.ini_options].pythonpath``.
Installed executions still import the packaged module normally.
"""
from pathlib import Path
import sys


SRC = str(Path(__file__).resolve().parent / "src")
if SRC not in sys.path:
    sys.path.insert(0, SRC)
