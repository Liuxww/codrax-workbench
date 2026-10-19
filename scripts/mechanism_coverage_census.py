"""机制覆盖度点算：把登记表变成可打印的分布数字。

只读 ``src/perfsage/knowledge/mechanism_registry.json`` 与原生事件白名单，
不参与分析判定，不写任何产物。

用法::

    python scripts/mechanism_coverage_census.py
"""
import collections
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
NATIVE = ROOT / 'native'
REGISTRY = ROOT / 'src' / 'perfsage' / 'knowledge' / 'mechanism_registry.json'

PLATFORM_BY_PREFIX = (
    ('aosp_', 'AOSP'),
    ('oh_', 'OH'),
    ('art_', 'AOSP'),
    ('jit_', 'AOSP'),
)


def registered_events():
    text = (NATIVE / 'event_decode_registry.h').read_text(encoding='utf-8-sig')
    start = text.index('analysis_events[]={')
    open_at = text.index('{', start)
    depth = 0
    for index in range(open_at, len(text)):
        if text[index] == '{':
            depth += 1
        elif text[index] == '}':
            depth -= 1
            if depth == 0:
                body = text[open_at + 1:index]
                break
    return set(re.findall(r'\{"([a-z0-9_]+)",\s*[a-z_|]+\}', body))


def platform_of(row):
    for prefix, platform in PLATFORM_BY_PREFIX:
        if row['id'].startswith(prefix):
            return platform
    if row['family'] == 'network':
        return 'AOSP-Java shaped'
    return 'neutral'


def main():
    registry = json.loads(REGISTRY.read_text(encoding='utf-8'))
    rows = registry['mechanisms']
    events = registered_events()

    print('mechanism registry %s' % registry['version'])
    print('registered events: %d' % len(events))
    print('mechanisms: %d' % len(rows))
    print()

    by_stage = collections.Counter(row['stage'] for row in rows)
    print('-- by stage --')
    for stage, count in sorted(by_stage.items(), key=lambda kv: -kv[1]):
        print('  %-14s %3d' % (stage, count))

    by_object = collections.Counter(row['object_status'] for row in rows)
    print()
    print('-- specific object status --')
    for status in ('available', 'partial', 'unavailable'):
        count = by_object.get(status, 0)
        print('  %-12s %3d  (%4.1f%%)' % (status, count, 100.0 * count / len(rows)))
    for status in ('available', 'partial', 'unavailable'):
        names = sorted(row['id'] for row in rows if row['object_status'] == status)
        print('    %s: %s' % (status, ', '.join(names)))

    gaps = [row for row in rows if row.get('missing_events')]
    print()
    print('-- declared observability gaps: %d mechanisms --' % len(gaps))
    for row in gaps:
        print('  %-24s needs %s' % (row['id'], ', '.join(row['missing_events'])))

    print()
    print('-- platform attribution --')
    by_platform = collections.Counter(platform_of(row) for row in rows)
    for platform, count in sorted(by_platform.items(), key=lambda kv: -kv[1]):
        print('  %-18s %3d' % (platform, count))

    print()
    print('-- event fan-in (how many mechanisms depend on each event) --')
    fan_in = collections.Counter()
    for row in rows:
        for event in row['required_events']:
            fan_in[event] += 1
    for event, count in fan_in.most_common():
        print('  %-30s %3d' % (event, count))
    unused = sorted(events - set(fan_in))
    global_events = set()
    for group in (registry.get('global_prerequisites') or {}).values():
        if isinstance(group, list):
            global_events.update(group)
    unclaimed = [event for event in unused if event not in global_events]
    print('  satisfied by global prerequisites: %s'
          % (', '.join(sorted(global_events & set(unused))) or 'none'))
    print('  truly unclaimed: %s' % (', '.join(unclaimed) if unclaimed else 'none'))

    states = collections.Counter()
    for row in rows:
        for state in row['states']:
            states[state] += 1
    print()
    print('-- state branch load --')
    for state, count in sorted(states.items(), key=lambda kv: -kv[1]):
        print('  %-10s %3d mechanisms' % (state, count))
    uncovered = sorted(set(registry['states']) - set(states))
    if uncovered:
        print('  states with no mechanism: %s' % ', '.join(uncovered))

    return 0


if __name__ == '__main__':
    sys.exit(main())
