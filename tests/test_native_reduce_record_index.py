"""Preserve the existing merge validation order through the production ABI."""
import hashlib
import json
from pathlib import Path

import pytest

from perfsage import native_unit
from test_native_version_memory import request


def replace_analysis_field(reference, field, value, *, remove=False):
    path = Path(reference['path'])
    outcome = json.loads(path.read_text(encoding='utf-8'))
    if remove:
        outcome['analysis'].pop(field, None)
    else:
        outcome['analysis'][field] = value
    raw = json.dumps(outcome, ensure_ascii=False, separators=(',', ':')).encode('utf-8')
    path.write_bytes(raw)
    reference.update(bytes=len(raw), sha256=hashlib.sha256(raw).hexdigest())


@pytest.mark.parametrize('remove', [True, False])
def test_non_array_incoming_does_not_validate_existing_destination(tmp_path, remove):
    data = request(tmp_path, 2, 1)
    replace_analysis_field(data['receipts'][0], 'metrics', 42)
    replace_analysis_field(data['receipts'][1], 'metrics', 'not-an-array', remove=remove)
    assert native_unit.reduce(data)['metrics'] == 42


def test_array_incoming_preserves_existing_non_array_error(tmp_path):
    data = request(tmp_path, 2, 1)
    replace_analysis_field(data['receipts'][0], 'metrics', 42)
    replace_analysis_field(data['receipts'][1], 'metrics', [])
    with pytest.raises(native_unit.NativeUnitRejected, match='unit business field is not an array: metrics'):
        native_unit.reduce(data)


def test_generic_array_merge_keeps_initial_duplicates_and_full_evidence(tmp_path):
    data = request(tmp_path, 4, 1)
    initial = [{'id': 'same', 'evidence': 'A'}, {'id': 'same', 'evidence': 'A'}]
    incoming = [initial, [initial[0], {'id': 'same', 'evidence': 'B'}],
                [{'id': 'same', 'evidence': 'B'}, {'id': 'other', 'evidence': 'C'}], []]
    for ref, rows in zip(data['receipts'], incoming):
        replace_analysis_field(ref, 'fixture_array', rows)
    result = native_unit.reduce(data)
    assert result['fixture_array'] == initial + [incoming[1][1], incoming[2][1]]


def test_generic_array_merge_preserves_canonical_number_spellings(tmp_path):
    data = request(tmp_path, 3, 1)
    for ref, rows in zip(data['receipts'], [[1, 1.0], [1, -0.0], [0, 0.0, 1.0]]):
        replace_analysis_field(ref, 'fixture_numbers', rows)
    rows = native_unit.reduce(data)['fixture_numbers']
    assert len(rows) == 5
    assert [type(value) for value in rows] == [int, float, float, int, float]
    assert json.dumps(rows, separators=(',', ':')) == '[1,1.0,-0.0,0,0.0]'


def test_generic_dictionary_keeps_distinct_unit_contributions(tmp_path):
    data = request(tmp_path, 4, 1)
    for index, ref in enumerate(data['receipts']):
        replace_analysis_field(ref, 'fixture_object', {'evidence': str(index % 2)})
    result = native_unit.reduce(data)
    assert result['fixture_object'] == {'evidence': '0'}
    assert [row for row in result['unit_business_contributions']
            if row['field'] == 'fixture_object'] == [
        {'field': 'fixture_object', 'unit_index': 1, 'value': {'evidence': '1'}},
        {'field': 'fixture_object', 'unit_index': 3, 'value': {'evidence': '1'}},
    ]


def test_profile_frames_merge_keeps_distinct_calls_and_initial_duplicates(tmp_path):
    data = request(tmp_path, 3, 1)
    first = {'trace_path_id': 'source-0', 'thread_id': 100, '_vnext_start_ns': 10,
             'kernel_time': .01, 'names': ['Paint']}
    second = dict(first, trace_path_id='source-1')
    for ref, rows in zip(data['receipts'], [[first, first], [first, second], [second]]):
        replace_analysis_field(ref, 'comparison_contract', dict(frame_matching=dict(
            schema='frame-correspondence/1', algorithm='fixture', rows=[],
            aligned_groups=0, all_target_janks_attempted=True, baseline_references=[],
            limitations=[], marker_profiles=[dict(app='demo', role='render', frames=rows)])))
    result = native_unit.reduce(data)
    profile, = result['comparison_contract']['frame_matching']['marker_profiles']
    assert profile['frames'] == [first, first, second]
