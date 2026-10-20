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
