"""The compatibility CLI delegates the supported native vNext commands."""
import json
from perfsage.cli import main
from test_workbench_execution import synthetic_trace


def test_cli_creates_output_parent(tmp_path):
    trace=tmp_path/'input.ftrace'
    trace.write_bytes(synthetic_trace('trace'))
    output=tmp_path/'nested'/'probe.json'
    assert main(['probe',str(trace),'--output',str(output)])==0
    result=json.loads(output.read_text(encoding='utf-8'))
    assert result['sources']
