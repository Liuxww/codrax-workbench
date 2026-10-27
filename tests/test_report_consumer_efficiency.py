"""Report products omit unused advice without weakening roots or evidence."""
from contextlib import nullcontext
from copy import deepcopy

import pytest

from perfsage import native_unit
from test_checkpoint_subtrees import without_computation_stopwatch
from test_native_window_direct import request, reduce_request


ADVICE = {'native_optimization_proposals', 'native_optimization_audit',
          'native_optimization_portfolio'}


def business(value):
    value = without_computation_stopwatch(value)
    if value.get('schema') == 'native-analysis-unit-result/1' and isinstance(value.get('diagnostics'), dict):
        value = dict(value, diagnostics={key:child for key,child in value['diagnostics'].items()
                                       if key != 'elapsed_ms'})  # Boundary steady-clock profiler only.
    def clean(row):
        if isinstance(row, dict):
            # Each variant commits its own immutable reference. Preserve every
            # causal field, scope, order, validation and continuation value.
            reference = row.get('schema') == 'native-analysis-unit-reference/1'
            return {key:clean(child) for key, child in row.items()
                    if key not in ADVICE and not (reference and key in ('path', 'sha256', 'bytes', 'request_identity'))}
        if isinstance(row, list):return [clean(child) for child in row]
        return row
    return clean(value)


def differences(left, right, path=''):
    if type(left) is not type(right):return [(path, type(left).__name__, type(right).__name__)]
    if isinstance(left, dict):
        changed = []
        for key in sorted(left.keys() | right.keys()):
            if key not in left or key not in right:
                changed.append((path+'/'+key, key in left, key in right))
            else:
                changed.extend(differences(left[key], right[key], path+'/'+key))
        return changed
    if isinstance(left, list):
        if len(left) != len(right):return [(path+'/length', len(left), len(right))]
        return [item for n, (a,b) in enumerate(zip(left,right)) for item in differences(a,b,path+'/'+str(n))]
    return [] if left == right else [(path,left,right)]


@pytest.mark.parametrize('split', [False, True])
def test_report_profile_preserves_complete_unit_and_reduced_business(tmp_path, split):
    from perfsage.vnext.native_checkpoints import _save_outcome, _saved
    base = request(tmp_path/'inputs', baseline=True)
    base.update(kind='trace', rows=[])
    base['manifest'].pop('window_rows', None)
    requests = [base]
    if split:
        requests = []
        for source in base['manifest']['sources']:
            local = deepcopy(base)
            local['unit_identity'] = 'unit-'+source['source_id']
            local['manifest']['sources'] = [source]
            local['input_assets'] = [row for row in base['input_assets'] if row['source_id'] == source['source_id']]
            requests.append(local)
    units = []; reductions = []
    for profile in ('complete', 'report'):
        storage = tmp_path/('complete' if profile == 'complete' else 'reported')
        references = []; current = []
        for local in requests:
            data = dict(local, output_profile=profile)
            outcome = native_unit.execute(data)
            assert ('native_optimization_portfolio' in outcome['analysis']) is (profile == 'complete')
            assert all(('native_optimization_audit' in row) is (profile == 'complete')
                       for row in outcome['analysis']['findings'])
            current.append(business(outcome))
            references.append(_save_outcome(storage, data, outcome, nullcontext, lambda:False))
            if profile == 'complete':
                assert _saved(storage, dict(data, output_profile='report'), resume=True) is None
        units.append(current)
        data = reduce_request(base, references)
        data['frozen_input'].update(kind='trace', output_profile=profile)
        data['reduction_workspace'] = str(tmp_path)
        reduced = native_unit.reduce(data)
        assert ('native_optimization_portfolio' in reduced) is (profile == 'complete')
        reductions.append(business(reduced))
    assert not (changed := differences(units[0],units[1])), changed[:15]
    assert not (changed := differences(reductions[0],reductions[1])), changed[:15]


@pytest.mark.parametrize('profile', [True, 1, [], {}, '', 'unknown'])
def test_invalid_output_profile_is_rejected(tmp_path, profile):
    data = request(tmp_path)
    data.update(kind='trace', rows=[], output_profile=profile)
    with pytest.raises(native_unit.NativeUnitRejected, match='output profile'):
        native_unit.execute(data)


def test_report_request_keeps_local_explanations_for_global_categories(tmp_path):
    from perfsage.vnext.native_execution import _request
    data = request(tmp_path)
    trace = _request(data['manifest'], 'trace', 'fingerprint', data['implementation'], output_profile='report')
    assert trace['output_profile'] == 'report'
    assert trace.get('defer_frame_explanations') is not True
    assert 'output_profile' not in data  # Existing independent-window contract.
    assert 'output_profile' not in _request(data['manifest'], 'direct', 'fingerprint', data['implementation'])


def test_output_profile_does_not_silently_change_independent_window_contract(tmp_path):
    data = dict(request(tmp_path), output_profile='report')
    with pytest.raises(native_unit.NativeUnitRejected, match='only supported for trace'):
        native_unit.execute(data)
