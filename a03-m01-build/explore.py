"""Scratch exploration for M01: dump the current frame-matching document.

Not a product artifact. It drives the production engine (jank detection ->
native unit -> persistence) and bypasses only the HTML report rendering that
this environment cannot import (jinja2 2.11 lacks pass_eval_context).
Output is UTF-8 JSON so the audit can quote real reason strings.
"""
import json
import sys
from pathlib import Path

sys.path.insert(0, 'tests')
sys.path.insert(0, 'src')

from test_native_frame_matching_parity import _trace  # noqa: E402

_COUNTER = {'n': 0}
RESULTS = []


def _scratch_root():
    import os
    base = Path('a03-m01-build/scratch')
    base.mkdir(parents=True, exist_ok=True)
    _COUNTER['n'] += 1
    root = base / ('case-%d-%03d' % (os.getpid(), _COUNTER['n']))
    root.mkdir(exist_ok=True)
    return root


def _patch_render():
    import perfsage.vnext.engine as engine_module
    import perfsage.vnext.run_publication as publication
    if getattr(publication, '_m01_patched', False):
        return
    publication.render_run = lambda run: None
    engine_module.render_run = lambda run: None
    publication._m01_patched = True


def _patch_tempdir():
    """Create temporary directories with inherited permissions (sandbox workaround)."""
    import os
    import tempfile
    if getattr(tempfile, '_m01_patched', False):
        return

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
        raise FileExistsError('no usable temporary directory name found')

    tempfile.mkdtemp = mkdtemp
    tempfile._m01_patched = True


def _summary(label, analysis):
    contract = analysis.get('comparison_contract') or {}
    matching = contract.get('frame_matching') or {}
    findings = []
    for finding in analysis.get('findings') or []:
        comparison = finding.get('comparison') or {}
        findings.append(dict(observation_id=finding.get('observation_id'),
                             side=finding.get('side'), metric_kind=finding.get('metric_kind'),
                             status=comparison.get('status'),
                             frame_match_status=(comparison.get('frame_match') or {}).get('status'),
                             measurement_status=comparison.get('measurement_status'),
                             baseline_observation_ids=comparison.get('baseline_observation_ids'),
                             has_frame_match=bool(comparison.get('frame_match'))))
    inventory = analysis.get('operation_frame_inventory') or {}
    observations = analysis.get('operation_frame_observations') or {}
    return dict(label=label, status=analysis.get('status'),
                document_keys=sorted(matching),
                counts=matching.get('counts'),
                target_jank_frames=matching.get('target_jank_frames'),
                aligned_groups=matching.get('aligned_groups'),
                algorithm=matching.get('algorithm'),
                limitations=matching.get('limitations'),
                rows=[dict(sorted(row.items())) for row in matching.get('rows') or []],
                frame_matches=len(contract.get('frame_matches') or []),
                baseline_references=[{key: value for key, value in row.items()
                                      if key in ('observation_id', 'match_status', 'count',
                                                 'is_anomalous', 'analysis_depth', 'metric_kind')}
                                     for row in matching.get('baseline_references') or []],
                marker_profiles=[(row.get('app'), row.get('role'), len(row.get('frames') or []))
                                 for row in matching.get('marker_profiles') or []],
                operation_inventory={key: value for key, value in inventory.items()
                                     if not isinstance(value, (list, dict))},
                operation_observations=dict(unscoped=observations.get('unscoped'),
                                            rows=len(observations.get('rows') or [])),
                findings=findings,
                frame_inventory={key: value for key, value in (analysis.get('frame_inventory') or {}).items()
                                 if not isinstance(value, (list, dict))})


def run_engine(label, target_frames, baseline_frames, *, local_scopes=None):
    _patch_tempdir()
    _patch_render()
    from perfsage.vnext.engine import create_run, analyze_run
    root = _scratch_root()
    target, baseline = root / 'target.ftrace', root / 'baseline.ftrace'
    _trace(target, target_frames)
    _trace(baseline, baseline_frames)
    run = create_run([target], root / 'work', run_id='m01',
                     baseline=[baseline], jank_mode='frame_duration', backend='cpp',
                     workers=1, tool_dir=root / 'no-tools')
    if local_scopes is not None:
        path = run / 'import.json'
        manifest = json.loads(path.read_text(encoding='utf-8'))
        manifest['local_scopes'] = local_scopes(manifest)
        path.write_text(json.dumps(manifest), encoding='utf-8')
    analyze_run(run, workers=1)
    analysis = json.loads((run / 'analysis.json').read_text(encoding='utf-8'))
    summary = _summary(label, analysis)
    summary['run_dir'] = str(run)
    RESULTS.append(summary)
    return summary


def operation_scopes(*, target=None, baseline=None):
    def build(manifest):
        rows = []
        for row in manifest['sources']:
            bounds = (target or (1000000, 1200000)) if row['side'] == 'target' else (baseline or (1000000, 1200000))
            rows.append(dict(side=row['side'], source_id=row['source_id'],
                             application_name='com.demo.app', test_case_name='case',
                             test_case_execution_id='A', operation_name='open', operation_index=1,
                             start_us=bounds[0], end_us=bounds[1], time_domain='trace'))
        return rows
    return build


def operation_scopes_name(target_name, baseline_name):
    def build(manifest):
        rows = []
        for row in manifest['sources']:
            rows.append(dict(side=row['side'], source_id=row['source_id'],
                             application_name='com.demo.app', test_case_name='case',
                             test_case_execution_id='A',
                             operation_name=target_name if row['side'] == 'target' else baseline_name,
                             operation_index=1, start_us=1000000, end_us=1200000, time_domain='trace'))
        return rows
    return build


SCENARIOS = {
    'simple': dict(target=[(41, 1., .08, ('BusinessPaint',))],
                   baseline=[(901, 1., .01, ('BusinessPaint',))]),
    'inserted': dict(target=[(40, 0.98, .006, ('ShortWork',)), (41, 1.1, .08, ('BusinessPaint',))],
                     baseline=[(901, 1., .01, ('BusinessPaint',))]),
    'ambiguous': dict(target=[(41, 1., .08, ('BusinessPaint',))],
                      baseline=[(901, 1., .01, ('BusinessPaint',)), (902, 1.5, .01, ('BusinessPaint',))]),
    'noanchor': dict(target=[(41, 1., .08, ('TargetOnly',))],
                     baseline=[(901, 1., .01, ('BaselineOnly',))]),
    'operation': dict(target=[(41, 1., .06, ('BusinessPaint',))],
                      baseline=[(901, 1., .05, ('BusinessPaint',))],
                      local_scopes=operation_scopes()),
    'operation_mismatch': dict(target=[(41, 1., .06, ('BusinessPaint',))],
                               baseline=[(901, 1., .05, ('BusinessPaint',))],
                               local_scopes=operation_scopes_name('open', 'close')),
    'normal_target': dict(target=[(41, 1., .01, ('BusinessPaint',))],
                          baseline=[(901, 1., .08, ('BusinessPaint',)), (902, 1.4, .01, ('BusinessPaint',))],
                          local_scopes=operation_scopes()),
    'missing_baseline_frame': dict(target=[(41, 1., .08, ('BusinessPaint',)), (42, 1.4, .08, ('BusinessPaint',))],
                                   baseline=[(901, 1., .01, ('BusinessPaint',))]),
}

if __name__ == '__main__':
    which = sys.argv[1:] or ['simple']
    for name in which:
        scenario = SCENARIOS[name]
        run_engine(name, scenario['target'], scenario['baseline'],
                   local_scopes=scenario.get('local_scopes'))
    Path('a03-m01-build/observed.json').write_text(
        json.dumps(RESULTS, ensure_ascii=False, indent=1), encoding='utf-8')
    print('wrote a03-m01-build/observed.json', len(RESULTS))
