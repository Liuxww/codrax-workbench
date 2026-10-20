"""共享 MetricLocationIndex 的等价性与"只构建一次"约束。

生产路径曾在每个 batch / 每个 source 上重建一次指标位置索引
（``batch_metrics(..., index=None)``），成本随 source 数平方增长。
这里固定住两件事：

1. 传入共享索引与独立重建的结果必须逐条相同（改的是开销，不是语义）。
2. 传入索引时不得再次构建（防止后续调用点又退回避不开的重建）。
"""
from pathlib import Path

import pytest

from perfsage.vnext import case_batches, metric_locations
from perfsage.vnext.case_batches import batch_metrics
from perfsage.vnext.metric_locations import MetricLocationIndex


def _source(source_id, case, execution, side='target'):
    return dict(source_id=source_id, side=side,
                path=str(Path('/work') / ('%s_%s' % (case, execution)) / 'hitrace' / 't.ftrace'))


def _record(metric_id, case, execution, source_id, side='target'):
    return dict(metric_id=metric_id, side=side,
                scope=dict(test_case_name=case, test_case_execution_id=execution),
                locations=[dict(trace_id=source_id, start_ns=0, end_ns=10)])


@pytest.fixture
def catalog():
    records = [
        _record('m1', 'caseA', '1', 's1'),
        _record('m2', 'caseA', '1', 's1'),
        _record('m3', 'caseB', '2', 's2'),
        _record('m4', 'caseA', '9', 's1'),          # 同 source、同用例、不同执行：不得串入
    ]
    sources = [_source('s1', 'caseA', '1'), _source('s2', 'caseB', '2')]
    return records, sources


def test_shared_index_matches_fresh_build(catalog):
    records, sources = catalog
    shared = MetricLocationIndex(records)
    for source in sources:
        assert (batch_metrics(records, [source], index=shared)
                == batch_metrics(records, [source]))
    assert batch_metrics(records, sources, index=shared) == batch_metrics(records, sources)


def test_shared_index_is_not_rebuilt(catalog, monkeypatch):
    records, sources = catalog
    shared = MetricLocationIndex(records)
    builds = []
    real = metric_locations.MetricLocationIndex

    def counting(rows):
        builds.append(len(rows))
        return real(rows)

    monkeypatch.setattr(metric_locations, 'MetricLocationIndex', counting)
    for _ in range(25):
        for source in sources:
            batch_metrics(records, [source], index=shared)
    assert builds == [], 'shared index was rebuilt %d times' % len(builds)


def test_missing_index_still_builds(catalog, monkeypatch):
    """不给索引时行为保持不变——兼容既有调用点。"""
    records, sources = catalog
    builds = []
    real = metric_locations.MetricLocationIndex

    def counting(rows):
        builds.append(len(rows))
        return real(rows)

    monkeypatch.setattr(metric_locations, 'MetricLocationIndex', counting)
    batch_metrics(records, sources, index=None)
    assert len(builds) == 1


def test_index_has_no_observable_mutation(catalog):
    """索引在构造后是只读的：重复查询结果稳定，可安全跨 batch 复用。"""
    records, sources = catalog
    shared = MetricLocationIndex(records)
    first = [batch_metrics(records, [source], index=shared) for source in sources]
    second = [batch_metrics(records, [source], index=shared) for source in sources]
    assert first == second


def test_metric_identity_is_not_shared_across_executions(catalog):
    """共享索引不得让不同执行 ID 的记录互相串入。"""
    records, sources = catalog
    shared = MetricLocationIndex(records)
    selected = {row['metric_id'] for row in batch_metrics(records, [sources[0]], index=shared)}
    assert selected == {'m1', 'm2'}
