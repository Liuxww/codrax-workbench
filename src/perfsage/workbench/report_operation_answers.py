"""Answer operation count questions from a published report's saved projection."""
import re

from ..vnext.result_store import ResultReadBudgetExceeded, ResultReader
from ..vnext.finding_evidence import operation_counts
from .agent_queries import MAX_REPORT_BYTES
from .artifact_reads import verified_file
from .report_answers import PLATFORM_LABELS


def asks_for_regressed_operations(focus):
    return bool(re.fullmatch(
        r'(?:请问|请列出|说一下|列一下)?\s*(?:(?:这份|当前|该)?报告(?:中|里|内)?的?\s*)?'
        r'(?:主要)?(?:劣化|退化|丢帧(?:增加|变多))的?操作(?:主要)?(?:(?:有|是)?哪些|是什么)?[？?。！!\s]*',
        focus.strip()))


def _comparison_text(overview):
    comparison = overview.get('operation_comparison') or {}
    if comparison.get('status') != 'available':
        return '该报告未提供可用的操作丢帧数量对比。'
    rows = comparison['rows']
    ranked = sorted(
        (row for row in rows if (row.get('frame_count_delta') or 0) > 0),
        key=lambda row: (-row['frame_count_delta'], row['baseline_count']))
    partial = not comparison.get('count_comparison_available') or any(
        row.get('frame_count_delta') is None for row in rows)
    if not ranked:
        if partial:
            return '已保存的可核对记录中，没有操作显示丢帧数增加。统计覆盖不完整。'
        return '按报告中的操作丢帧数量对比，没有操作的目标丢帧数高于基线。'

    intro = f'按报告中的丢帧数增量排序，有 {len(ranked)} 项操作的丢帧数增加'
    lines = [intro + ('，以下为前 5 项。' if len(ranked) > 5 else '。')]
    if partial:
        lines.append('统计仅覆盖报告中可核对的记录。')
    lines.append('')
    for number, row in enumerate(ranked[:5], 1):
        scope = f'{row["app_name"]} / {row["test_scene_name"]}'
        line = (f'{number}. {row["atom_scene_operation"]}（{scope}），'
                f'基线 {row["baseline_count"]} 帧 → 目标 {row["target_count"]} 帧'
                f'（{row["frame_count_delta"]:+d} 帧）')
        counts = operation_counts(row)
        comparable = counts['comparable_delta']
        if counts['common_executions'] == 0:
            line += '。无同执行对照'
        elif comparable is not None and (counts['excluded_frames'] or 0) > 0:
            line += f'，同次操作 {comparable:+d} 帧'
        lines.append(line + '。')
    return '\n'.join(lines)


def published_regressed_operations(store, job):
    """Read the same saved counts as the report, with no raw Trace access."""
    with store.db() as db:
        artifact = db.execute(
            "SELECT a.* FROM artifacts a JOIN artifacts h ON h.job_id=a.job_id "
            "AND h.name='report.html' AND h.state='published' "
            "WHERE a.job_id=? AND a.name IN ('analysis.json','result.json') AND a.state='published' "
            "ORDER BY a.name LIMIT 1", (job['id'],)).fetchone()
    if artifact is None:
        return None

    path, stamp = verified_file(store, artifact)

    def read():
        from .report_findings import read_overview
        reader = ResultReader(path, max_indexed_bytes=MAX_REPORT_BYTES)
        with store.db() as db:
            report=db.execute("SELECT * FROM artifacts WHERE job_id=? AND name='report.html' AND state='published'",
                              (job['id'],)).fetchone()
        if report is None:return None
        saved = read_overview(store,report,reader)
        overview = saved.get('overview') or {}
        has_baseline = (saved.get('report_layout') or {}).get('has_baseline')
        if has_baseline is None:
            has_baseline = (overview.get('version_comparison') or {}).get('frame_count_delta') is not None
        if not has_baseline:
            return '该报告未提供目标与基线的操作对比，无法判断哪些操作发生了劣化。'
        platforms = saved.get('platform_reports') or {}
        if platforms:
            return '\n\n'.join(f'**{label}**\n\n' + _comparison_text(platforms[key]['overview'])
                               for key, label in PLATFORM_LABELS.items()
                               if key in platforms)
        return _comparison_text(overview)

    try:
        return store.artifact_reads.get(('regressed-operations', *stamp), read)
    except ResultReadBudgetExceeded:
        return '已发布结果超过报告问答读取预算。可在报告的「操作丢帧数量对比」中查看排序。'
