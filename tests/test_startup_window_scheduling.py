"""Excel scheduling shares facts and exposes distinct task progress phases."""
import json
from pathlib import Path
from threading import Barrier

from perfsage.vnext import startup_windows as windows
from perfsage.analysis_progress import AnalysisProgress




def test_progress_callback_counts_failures_as_finished():
    events=[]
    progress=AnalysisProgress('startup_analysis_progress',2,on_progress=events.append)
    progress.advance(failed=True)
    progress.advance()
    assert events==[dict(stage='startup',finished=i,total=2,unit='startups') for i in range(3)]
