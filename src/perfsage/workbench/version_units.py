"""Plan comparable execution directories from frozen metadata, without reading Trace.

Units identify observations for this submission, not historical issues or frames.
Capacity and download scheduling are deliberately separate from correspondence.
"""
from collections import OrderedDict
from pathlib import PurePosixPath

from .version_path_downloads import logical_path


def execution_directory(item):
    """Return the first directory below the selection's capture root.

    Layout is root/case_id/.../trace.sys. Keep case_id opaque and exact;
    deeper directories locate files and must not split an execution unit.

    A root-level file, missing metadata, or a path outside that root cannot
    establish a case/execution identity. Display names and labels are not keys.
    """
    if not item.get('file_path') or not item.get('path_prefix'):
        return None
    path = PurePosixPath(logical_path(item['file_path']))
    root = PurePosixPath(logical_path(item['path_prefix']))
    try:
        relative = path.relative_to(root)
    except ValueError:
        return None
    return relative.parts[0] if len(relative.parts) >= 2 else None


def plan_execution_units(groups):
    """Keep each exact case/execution folder together across all four groups.

    Presence on both sides establishes a directory correspondence only. It
    proves neither operation/frame alignment nor comparable evidence coverage.
    Unknown files each retain their own source identity; they never match each
    other through a shared null key. Linear work, stable input ordering.
    """
    units = OrderedDict()
    for group in groups:
        for item in group['items']:
            if item['kind'] != 'trace':
                continue
            directory = execution_directory(item)
            source = dict(selection_id=group['selection_id'], side=group['side'],
                          candidate_id=item['id'])
            key = ('directory', directory) if directory else ('unknown', group['selection_id'], item['id'])
            if key not in units:
                units[key] = dict(execution_directory=directory, members=[], known_bytes=0,
                                  unknown_size_count=0)
            unit = units[key]
            unit['members'].append(source)
            unit['known_bytes'] += item['size']
            unit['unknown_size_count'] += int(item['size'] == 0)
    result = []
    for unit in units.values():
        sides = {member['side'] for member in unit['members']}
        unit['correspondence'] = ('unknown' if unit['execution_directory'] is None else
                                  'directory_matched' if len(sides) == 2 else 'unmatched')
        unit['evidence_comparability'] = 'unchecked'
        result.append(unit)
    return dict(schema='perfsage-execution-units/2', units=result)
