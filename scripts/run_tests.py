"""Run PerfSage's fast acceptance suite or the complete regression suite.

The quick suite intentionally excludes filesystem/code-index integration tests
and exhaustive solution-mining fallbacks.  Those tests remain available in the
full suite and are not duplicated in daily internal adaptation loops.
"""

from __future__ import annotations

import argparse
import sys
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"
TESTS = ROOT / "tests"
sys.path.insert(0, str(SRC))


QUICK_TEST_FILES = (
    "test_contract_v21.py",
    "test_expert_playbooks.py",
    "test_frame_data.py",
    "test_internal_acceptance.py",
    "test_knowledge_registry.py",
    "test_model.py",
    "test_public_sleep_shader_evaluation.py",
    "test_report_integration.py",
    "test_reporting.py",
    "test_trace_query_planner.py",
    "test_workflow.py",
)


def build_suite(full: bool) -> unittest.TestSuite:
    loader = unittest.TestLoader()
    if full:
        return loader.discover(str(TESTS), pattern="test_*.py")
    suite = unittest.TestSuite()
    for pattern in QUICK_TEST_FILES:
        suite.addTests(loader.discover(str(TESTS), pattern=pattern))
    return suite


def main() -> int:
    parser = argparse.ArgumentParser(description="Run PerfSage tests")
    parser.add_argument(
        "--full",
        action="store_true",
        help="include slow code-index and exhaustive integration regressions",
    )
    parser.add_argument("-v", "--verbose", action="store_true")
    args = parser.parse_args()
    suite = build_suite(args.full)
    mode = "FULL" if args.full else "QUICK"
    print(f"PerfSage {mode} suite: {suite.countTestCases()} tests", flush=True)
    result = unittest.TextTestRunner(verbosity=2 if args.verbose else 1).run(suite)
    return 0 if result.wasSuccessful() else 1


if __name__ == "__main__":
    raise SystemExit(main())
