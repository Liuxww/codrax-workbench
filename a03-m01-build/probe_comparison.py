"""Print the paired comparison envelope for the simple matching scenario."""
import json
import sys
from pathlib import Path

sys.path.insert(0, 'tests')
sys.path.insert(0, 'src')

from test_native_frame_matching_parity import _trace  # noqa: E402

import perfsage.vnext.engine as engine_module
import perfsage.vnext.run_publication as publication

publication.render_run = lambda run: None
engine_module.render_run = lambda run: None

import os
import tempfile

_real = tempfile.mkdtemp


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

root = Path('a03-m01-build/scratch/comparison-envelope')
root.mkdir(parents=True, exist_ok=True)
target, baseline = root / 'target.ftrace', root / 'baseline.ftrace'
_trace(target, [(41, 1., .08, ('BusinessPaint',))])
_trace(baseline, [(901, 1., .01, ('BusinessPaint',))])
run = create_run([target], root / 'work', run_id='envelope', baseline=[baseline],
                 jank_mode='frame_duration', backend='cpp', workers=1, tool_dir=root / 'no-tools')
analyze_run(run, workers=1)
analysis = json.loads((run / 'analysis.json').read_text(encoding='utf-8'))
for finding in analysis.get('findings') or []:
    comparison = finding.get('comparison') or {}
    print('side', finding.get('side'), 'metric', finding.get('metric_kind'))
    print('  comparison keys:', sorted(comparison))
    print('  status', comparison.get('status'), 'basis', comparison.get('basis'),
          'measurement', comparison.get('measurement_status'))
    print('  paired_frames', comparison.get('paired_frames'),
          'baseline_ids', comparison.get('baseline_observation_ids'))
    print('  state_delta_ns', comparison.get('state_delta_ns'))
    print('  function_deltas rows', len(comparison.get('function_deltas') or []))
    print('  resource_delta_status', comparison.get('resource_delta_status'),
          'coverage', comparison.get('resource_delta_coverage'))
    print('  frame_match', json.dumps(comparison.get('frame_match'), ensure_ascii=False)[:260])
