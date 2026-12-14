"""机制登记表的双向引用闭合检查。

三个闭合关系（任一断开都说明登记表与内核已经分叉）：

1. 登记表 -> 事件白名单：每个 ``required_events`` 必须已在
   ``native/event_decode_registry.h`` 的 ``analysis_events`` 注册。
2. 内核 -> 登记表：C++ 各处机制名表里的每个 id 都必须出现在登记表中。
   这条同时防止"代码里有、表里没有"的第 N 个未登记机制。
3. 登记表 -> 内核：每个 id 必须在 ``native/`` 里以字面量出现过。
   防止登记表里出现只写过文档、内核并不存在的机制。

另有两条棘轮（只能收窄，不能拓宽）：

4. ``missing_events`` 声明的缺口一旦被注册，测试要求把它提升为
   ``required_events``；缺口机制数量不得超过 ``MAX_GAP_MECHANISMS``。
5. 同一份 17 项机制词表在 C++ 里有 4 个副本，必须逐项一致。

本测试只读文件，不参与分析判定，也不改变任何缓存身份。
"""
import json
import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
NATIVE = ROOT / 'native'
REGISTRY = ROOT / 'src' / 'perfsage' / 'knowledge' / 'mechanism_registry.json'

# 状态优先词表在 C++ 里的 4 个副本；任何一处改动都必须四处一致。
PRIMARY_TABLE_COPIES = [
    ('unit_verdict_projection.cpp', 'kMechanisms{{'),
    ('unit_investigation.cpp', 'kMechanismNames{{'),
    ('unit_investigation.cpp', 'static const std::array<const char*,17> names{{'),
    ('analysis_session.cpp', 'const char* mechanism_names[]={'),
]

# 其余按用途分组的机制名表。数字是该表的元素个数，用于确认解析没跑偏。
SECONDARY_TABLES = [
    ('unit_verdict_projection.cpp', 'values[]={"unknown"', 5, 'fallback'),
    ('analysis_evidence.cpp', 'network_names[]={', 7, 'network'),
    ('analysis_evidence.cpp', 'supplementary_names[]={', 13, 'supplementary'),
    ('analysis_evidence.cpp', 'names[]={"aosp_render_sync_wait"', 10, 'public'),
    ('unit_verdict_projection.cpp', 'ids[]={"","media_codec"', 6, 'media'),
]

# 允许存在的可观测性缺口个数。只允许减少：每补上一个事件就下调一次。
MAX_GAP_MECHANISMS = 3

ALLOWED_STAGES = {'primary', 'fallback', 'supplementary', 'public', 'media', 'special'}
ALLOWED_OBJECT_STATUS = {'available', 'partial', 'unavailable'}


def _read(name):
    return (NATIVE / name).read_text(encoding='utf-8-sig')


def _array_body(text, anchor):
    """返回 anchor 之后第一个大括号块的内部文本（按括号配对，不靠正则贪婪）。"""
    start = text.index(anchor)
    open_at = text.index('{', start)
    depth = 0
    for index in range(open_at, len(text)):
        char = text[index]
        if char == '{':
            depth += 1
        elif char == '}':
            depth -= 1
            if depth == 0:
                return text[open_at + 1:index]
    raise AssertionError('unbalanced braces after anchor %r' % anchor)


def _names(text, anchor):
    body = _array_body(text, anchor)
    return [name for name in re.findall(r'"([a-z][a-z0-9_]*)"', body)]


@pytest.fixture(scope='module')
def registry():
    return json.loads(REGISTRY.read_text(encoding='utf-8'))


@pytest.fixture(scope='module')
def registry_ids(registry):
    return [row['id'] for row in registry['mechanisms']]


@pytest.fixture(scope='module')
def registered_events():
    text = _read('event_decode_registry.h')
    body = _array_body(text, 'analysis_events[]={')
    return set(re.findall(r'\{"([a-z0-9_]+)",\s*[a-z_|]+\}', body))


@pytest.fixture(scope='module')
def native_ids():
    """从 C++ 各名表实时提取的机制 id 全集。"""
    found = {}
    for name, anchor in PRIMARY_TABLE_COPIES:
        found[(name, anchor)] = _names(_read(name), anchor)
    for name, anchor, expected, label in SECONDARY_TABLES:
        names = _names(_read(name), anchor)
        assert len(names) == expected, '%s: expected %d ids from %r, got %r' % (
            label, expected, anchor, names)
        if label == 'public':
            # ART (rule 7) and Ark (rule 9) publish the same JIT mechanism.
            assert names[7] == names[9] == 'jit_compile'
            assert len(set(names)) == 9
        found[(name, anchor)] = names
    return found


def test_registry_is_well_formed(registry):
    assert registry['schema'] == 'codrax-mechanism-registry/1'
    ids = [row['id'] for row in registry['mechanisms']]
    assert len(ids) == len(set(ids)), 'duplicate mechanism id in registry'
    for row in registry['mechanisms']:
        assert row['stage'] in ALLOWED_STAGES, row['id']
        assert row['object_status'] in ALLOWED_OBJECT_STATUS, row['id']
        assert set(row['states']) <= set(registry['states']), row['id']
        if row['object_status'] == 'unavailable':
            # 明确"不猜"的机制必须写清边界，否则无法在报告里解释为何缺失。
            assert row.get('boundary'), '%s: unavailable object requires a boundary' % row['id']
        for path in row['sources']:
            assert (ROOT / path.split(':')[0]).is_file(), '%s: missing source %s' % (row['id'], path)


def test_required_events_are_whitelisted(registry, registered_events):
    """闭合 1：登记表引用的每个事件都必须已在原生事件白名单里注册。"""
    unknown = []
    for row in registry['mechanisms']:
        for event in row['required_events']:
            if event not in registered_events:
                unknown.append((row['id'], event))
    assert unknown == [], 'required_events not registered in event_decode_registry.h: %r' % (unknown,)


def test_native_ids_are_all_registered(native_ids, registry_ids):
    """闭合 2：C++ 名表里的每个 id 都必须在登记表中。"""
    missing = []
    for (name, anchor), names in native_ids.items():
        for name_id in names:
            if name_id not in registry_ids:
                missing.append((name, anchor, name_id))
    assert missing == [], 'native mechanism ids missing from registry: %r' % (missing,)


def test_registry_ids_exist_in_native(registry_ids):
    """闭合 3：登记表里的每个 id 都必须在 native/ 里以字面量出现。"""
    corpus = []
    for path in sorted(NATIVE.glob('*.cpp')) + sorted(NATIVE.glob('*.h')):
        corpus.append(path.read_text(encoding='utf-8', errors='replace'))
    blob = '\n'.join(corpus)
    absent = [name for name in registry_ids if ('"%s"' % name) not in blob]
    assert absent == [], 'registry ids with no literal in native/: %r' % (absent,)


def test_primary_vocabulary_copies_agree(native_ids):
    """棘轮 5：同一份 17 项词表的 4 个副本必须逐项一致。"""
    copies = [native_ids[(name, anchor)] for name, anchor in PRIMARY_TABLE_COPIES]
    for name, anchor in PRIMARY_TABLE_COPIES:
        assert len(native_ids[(name, anchor)]) == 17, '%s %r has %d ids' % (
            name, anchor, len(native_ids[(name, anchor)]))
    first = copies[0]
    for (name, anchor), other in zip(PRIMARY_TABLE_COPIES, copies):
        assert other == first, 'primary vocabulary diverged at %s %r' % (name, anchor)


def test_declared_event_gaps_are_still_gaps(registry, registered_events):
    """棘轮 4a：声明为缺口的事件一旦注册，就必须提升为 required_events。"""
    promoted = []
    for row in registry['mechanisms']:
        for event in row.get('missing_events', []):
            if event in registered_events:
                promoted.append((row['id'], event))
    assert promoted == [], (
        'these events are now registered; move them from missing_events to '
        'required_events and re-baseline: %r' % (promoted,))


def test_observability_gap_ledger_does_not_grow(registry):
    """棘轮 4b：可观测性缺口只能收窄；新增缺口必须显式下调本常量。"""
    gaps = [row['id'] for row in registry['mechanisms'] if row.get('missing_events')]
    assert len(gaps) <= MAX_GAP_MECHANISMS, (
        'observability gaps grew to %d (baseline %d): %r'
        % (len(gaps), MAX_GAP_MECHANISMS, gaps))


def test_object_status_census(registry):
    """把"具体对象"的覆盖情况固化成一个可断言的分布，防止静默退化。"""
    census = {}
    for row in registry['mechanisms']:
        census.setdefault(row['object_status'], set()).add(row['id'])
    available = len(census.get('available', set()))
    partial = len(census.get('partial', set()))
    unavailable = len(census.get('unavailable', set()))
    total = len(registry['mechanisms'])
    assert available + partial + unavailable == total
    # 具体对象完全可用的机制不得少于总数的四分之一。
    assert available >= total // 4, (
        'only %d/%d mechanisms can name a concrete object: %r'
        % (available, total, sorted(census.get('available', set()))))
