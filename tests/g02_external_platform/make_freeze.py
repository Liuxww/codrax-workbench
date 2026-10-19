"""Bind generated inputs and existing frozen baselines once.

This is an authoring tool, not a runtime update path: the acceptance runner has
no regenerate/update switch.  Run it only when the synthetic corpus is changed
deliberately, then commit ``freeze.json`` with the inputs.
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path

import generate_inputs

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
INPUTS = HERE / "inputs"

BASELINES = (
    "tests/conftest.py",
    "tests/g02_acceptance/freeze.json",
    "tests/fixtures/report_saved_explanations_4539b29.json",
    "tests/fixtures/native_parallel/1/fact-scope-complete.ftrace",
)


def digest(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def main():
    generate_inputs.build(INPUTS)
    files = {}
    for path in sorted(INPUTS.iterdir()):
        if path.is_file():
            files[path.name] = digest(path)
    baselines = {name: digest(ROOT / name) for name in BASELINES}
    value = dict(
        schema="g02-platform-freeze/1",
        identity="A16-G02-PLATFORM-CASES-independent-20261018-v1",
        generator="tests/g02_external_platform/generate_inputs.py",
        note=("SHA256 of every generated input plus the existing read-only baselines. "
              "No product source, default DLL or frozen report output is rewritten."),
        files=files,
        existing_baselines=baselines,
    )
    (HERE / "freeze.json").write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n",
                                      encoding="utf-8")
    print(json.dumps({"files": len(files), "baselines": len(baselines),
                      "freeze": str(HERE / "freeze.json")}, ensure_ascii=False))


if __name__ == "__main__":
    main()
