"""Batch-local metric location lookup without changing source alias semantics."""
from collections import defaultdict
from pathlib import Path


class MetricLocationIndex:
    """Keep original record/location order and references, including alias collisions."""

    def __init__(self, records):
        self._locations = defaultdict(list)
        for position, record in enumerate(records):
            for index, location in enumerate(record.get('locations', [])):
                key = (record.get('side'), str(location.get('trace_id')))
                self._locations[key].append((position, index, record, location))

    def locations_for(self, source):
        path = Path(source['path'])
        names = {source['source_id'], path.name, path.stem}
        rows = [row for name in names
                for row in self._locations.get((source.get('side'), name), ())]
        rows.sort(key=lambda row: (row[0], row[1]))
        return [(record, location, index) for _, index, record, location in rows]

    def records_for(self, source):
        records = []
        seen = set()
        for record, _, _ in self.locations_for(source):
            identity = record.get('metric_id') or id(record)
            if identity not in seen:
                seen.add(identity)
                records.append(record)
        return records
