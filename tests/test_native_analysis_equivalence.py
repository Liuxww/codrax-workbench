"""旧路径与新原生单次执行路径的结论级行为对照（迁移验证，不切换生产入口）。

对照契约见 `docs/architecture-v1/contracts.md`「原生分析单元的一次执行边界（2026-10-16，迁移中）」
与 `docs/architecture-v1/migration.md` 同名章节的切换门禁：全事实逐族一致、原始结论／追加顺序／
影响统计一致、预算／取消／恢复不回到 Python 中间求解。

- 旧路径 = 迁移期 oracle：`trace_pipeline_vnext.snapshot`／`query_snapshot` 的 Python 快照与查询，
  加上 `analysis.pipeline.analyze_observation` 的结论投影。
- 新路径 = `perfsage.native_analysis.execute` 的单次调用。

本文件只新增测试，不修改生产实现，不更新冻结基线。未达成项按契约显式报告未完成，
不用宽松断言使其通过。默认库若尚未切到会话内核，测试会给出可复现的重跑命令而不是静默跳过。
"""
import ctypes
import hashlib
import os
from pathlib import Path

import pytest

from test_sys_native_facts import capture, events

ROOT = Path(__file__).resolve().parents[1]
WINDOW = dict(source=0, tid=1, start_ns=1_000_000_000, end_ns=1_036_000_000)
# Declared by the C++ session: unported branches may not masquerade as complete.
MIGRATION_GATES = ('whole_case_comparison', 'dependency_delivery', 'supplementary_investigation')
SESSION_ABI = 2


def _session_abi(path):
    """The session ABI a library reports, or None when it does not export one."""
    try:
        if b'perfsage_execute_analysis' not in Path(path).read_bytes():
            return None
        library = ctypes.CDLL(str(Path(path).resolve()))
        return int(library.perfsage_analysis_session_abi())
    except (OSError, AttributeError, ValueError):
        return None


def session_library_path():
    """A built library reporting the current session ABI, independent of the default.

    Selected by reported ABI rather than by file name: several builds coexist and
    only the newest one matches the header the binding requires.
    """
    override = os.environ.get('PERFSAGE_NATIVE_LIBRARY')
    if override and _session_abi(override) == SESSION_ABI:
        return Path(override)
    candidates = [path for path in (ROOT / 'build').glob('*.dll') if _session_abi(path) == SESSION_ABI]
    if not candidates:
        return None
    return max(candidates, key=lambda path: path.stat().st_mtime)


@pytest.fixture
def session(monkeypatch):
    """Run the single call against a session-capable library, or report 未完成."""
    path = session_library_path()
    if path is None:
        pytest.fail(
            '未完成：没有可用的单次执行内核。需要先由 C++ 交付方构建导出 '
            'perfsage_execute_analysis 的库，再按下列命令重跑：\n'
            '  PERFSAGE_NATIVE_LIBRARY=build/%s '
            'runtime/venv/Scripts/python.exe -m pytest tests/test_native_analysis_equivalence.py -q'
            % 'perfsage-integrated-session-final-20261016.dll')
    monkeypatch.setenv('PERFSAGE_NATIVE_LIBRARY', str(path))
    # The loaded library is memoised in a module global; drop it so the selected
    # session kernel is the one actually used.
    import perfsage.interval_ops as interval_ops
    monkeypatch.setattr(interval_ops, '_NATIVE_LIBRARY', None, raising=False)
    library = interval_ops.native_library()
    if not hasattr(library, 'perfsage_analysis_session_abi'):
        pytest.fail('未完成：所选库 %s 不导出单次执行 ABI' % path)
    abi = library.perfsage_analysis_session_abi()
    if abi != 2:
        pytest.fail('未完成：单次执行 ABI 版本为 %s，对照基线按 ABI 2 记录' % abi)
    return library










TIMING_KEYS = ('analysis_ms', 'parse_ms', 'elapsed_ms', 'duration_ms')


def without_timing(document):
    """Drop wall-clock instrumentation; conclusions must not depend on it."""
    def walk(value):
        if isinstance(value, dict):
            return {key: walk(item) for key, item in value.items() if key not in TIMING_KEYS}
        if isinstance(value, list):
            return [walk(item) for item in value]
        return value
    return walk(document)


def differing_fields(left, right, prefix=''):
    if isinstance(left, dict) and isinstance(right, dict):
        out = []
        for key in sorted(set(left) | set(right)):
            out += differing_fields(left.get(key), right.get(key), prefix + key + '.')
        return out
    if isinstance(left, list) and isinstance(right, list):
        if len(left) != len(right):
            return [prefix + 'len']
        return [name for index, (a, b) in enumerate(zip(left, right))
                for name in differing_fields(a, b, prefix + str(index) + '.')]
    return [] if left == right else [prefix.rstrip('.')]


def result_for(document, index=0):
    if 'results' not in document:
        pytest.fail('未完成：单次调用结果未提供 results 列表，无法逐窗口对照')
    return document['results'][index]
























