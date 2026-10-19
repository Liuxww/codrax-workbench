"""Print one full baseline reference row from the production document."""
import json
import os
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, 'tests')
sys.path.insert(0, 'src')

from test_native_frame_matching_parity import _trace  # noqa: E402

import perfsage.vnext.engine as engine_module  # noqa: E402
import perfsage.vnext.run_publication as publication  # noqa: E402

publication.render_run = lambda run: None
engine_module.render_run = lambda run: None


def mkdtemp(suffix=None, prefix=None, dir=None):
    suffix = suffix or ''
    prefix = prefix or 'tmp'
    directory = dir or tempfile.gettempdir()
    for _ in range(200):
        path = os.path.join(directory, prefix + next(tempfile._get_candidate_names()) + suffix)
        try:
            os.mkdir(path)
        except FileExistsError:
            continue
        return path
    raise FileExistsError


tempfile.mkdtemp = mkdtemp

from perfsage.vnext.engine import create_run, analyze_run  # noqa: E402

root = Path('a03-m01-build/scratch/reference-fields')
root.mkdir(parents=True, exist_ok=True)
target, baseline = root / 'target.ftrace', root / 'baseline.ftrace'
_trace(target, [(41, 1., .08, ('BusinessPaint',))])
_trace(baseline, [(901, 1., .01, ('BusinessPaint',))])
run = create_run([target], root / 'work', run_id='reference-fields', baseline=[baseline],
                 jank_mode='frame_duration', backend='cpp', workers=1, tool_dir=root / 'no-tools')
analyze_run(run, workers=1)
analysis = json.loads((run / 'analysis.json').read_text(encoding='utf-8'))
reference = analysis['comparison_contract']['frame_matching']['baseline_references'][0]
print('reference keys:', sorted(reference))
print(json.dumps(reference, ensure_ascii=False, indent=1)[:1600])
print('sample request:', json.dumps(
    [row for row in ((analysis.get('receipt') or {}).get('payload') or {}).get('query_request_ledger', [])
     if row.get('observation_id') == reference['observation_id']][:1], ensure_ascii=False)[:400])
