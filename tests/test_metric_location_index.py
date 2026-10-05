"""Source alias, ordering and identity contracts for batch metric lookup."""
from copy import deepcopy
from pathlib import Path

from perfsage.vnext.metric_locations import MetricLocationIndex


def reference_locations(records, source):
    names = {source['source_id'], Path(source['path']).name, Path(source['path']).stem}
    return [(record, location, index) for record in records
            if record.get('side') == source.get('side')
            for index, location in enumerate(record.get('locations', []))
            if str(location.get('trace_id')) in names]


def test_alias_collisions_multiple_locations_and_sides_preserve_order_and_identity():
    records = [
        {'side': 'target', 'metric_id': 'm1', 'locations': [
            {'trace_id': 'source-a'}, {'trace_id': 'same.sys'}, {'trace_id': 'same'}]},
        {'side': 'baseline', 'metric_id': 'm2', 'locations': [{'trace_id': 'same.sys'}]},
        {'side': 'target', 'metric_id': 'm1', 'locations': [{'trace_id': 'same'}]},
        {'side': 'target', 'locations': [{'trace_id': 'same'}]},
        {'side': 'target', 'locations': []},
        {'locations': [{'trace_id': 123}, {}]},
    ]
    before = deepcopy(records)
    sources = [
        {'source_id': 'source-a', 'path': 'one/same.sys', 'side': 'target'},
        {'source_id': 'same', 'path': 'two/same.sys', 'side': 'target'},
        {'source_id': 'source-b', 'path': 'same.sys', 'side': 'baseline'},
        {'source_id': '123', 'path': 'None'},
        {'source_id': 'missing', 'path': 'absent.sys', 'side': 'target'},
    ]
    lookup = MetricLocationIndex(records)
    for source in sources:
        expected = reference_locations(records, source)
        actual = lookup.locations_for(source)
        assert actual == expected
        assert all(a[0] is b[0] and a[1] is b[1] for a, b in zip(actual, expected))
        seen = set()
        relevant = []
        for record, _, _ in expected:
            identity = record.get('metric_id') or id(record)
            if identity not in seen:
                seen.add(identity)
                relevant.append(record)
        assert lookup.records_for(source) == relevant
    assert records == before
