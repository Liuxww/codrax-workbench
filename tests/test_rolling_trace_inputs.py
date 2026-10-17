from pathlib import Path
import pytest

from perfsage.vnext import engine
from perfsage.vnext.case_working_set import staged_trace
from perfsage.vnext.run_pipeline import AnalysisContext,ParsedSources
from perfsage.trace_pipeline_vnext import file_digest






def test_window_copy_context_cleans_on_consumer_error(tmp_path):
    path=tmp_path/'external.ftrace'
    path.write_text(' app-10 ( 10) [000] .... 1.000001: print: B|10|doFrame 1\n'
                    ' app-10 ( 10) [000] .... 1.010001: print: E|10\n')
    run=tmp_path/'run';run.mkdir()
    config=dict(budgets=dict(max_trace_bytes=1024))
    with pytest.raises(RuntimeError):
        with staged_trace(run,str(path),config,lambda:False) as source:
            assert Path(source['path']).read_bytes()==path.read_bytes()
            raise RuntimeError('consumer stopped')
    assert path.is_file() and not list((run/'case-inputs').rglob('*.ftrace'))
