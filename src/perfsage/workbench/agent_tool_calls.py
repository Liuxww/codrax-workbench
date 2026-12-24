"""Bounded display metadata; never persist tool arguments or returned data."""
import math

from .contracts import WorkbenchError
from .agent_limits import WINDOW_TOOL_LIMIT


STATUSES = ('running', 'succeeded', 'failed', 'interrupted')
TRACE_FAILURES = {
    'trace_selection_failed':'选帧数据库查询失败，未打开 Trace',
    'trace_access_failed':'来源授权数据库查询失败',
    'not_admitted':'未选中本轮可查的帧',
    'missing_saved_frames':'报告缺少原帧记录',
    'ambiguous_observation':'原帧匹配不唯一',
    'index_required':'报告缺少查询索引',
    'index_unavailable':'报告索引不可用',
    'report_index_unavailable':'报告索引查询失败',
    'report_index_invalid':'报告索引格式错误',
    'query_budget_exceeded':'报告索引查询超时',
    'insufficient':'无法核验帧或原始 Trace',
    'missing_source_identity':'报告缺少可核验的 Trace 来源身份',
    'missing_frame_window':'报告缺少有效的帧线程或时间窗',
    'no_trace_dataset':'报告未关联原始数据集',
    'version_content_changed':'取回的版本 Trace 与报告记录不一致',
    'object_unavailable':'版本源找不到对应 Trace',
    'provider_unavailable':'版本 Trace 下载服务不可用',
    'snapshot_expired':'版本来源配置或快照已变化',
    'authentication_failed':'版本源认证失败',
    'rate_limited':'版本源请求受限',
    'capacity_exceeded':'Trace 下载空间或配额不足',
    'empty_upload':'取回的版本 Trace 为空',
    'upload_too_large':'版本 Trace 超出下载限制',
    'source_unavailable':'原始 Trace 不可用',
    'source_changed':'原始 Trace 已变化',
    'input_changed':'输入文件已变化',
    'codrax_trace_export_failed':'Trace 容器解码或导出失败',
    'invalid_window':'线程编号或时间窗无效',
    'invalid_arguments':'查询参数无效',
    'invalid_query':'已读取 Trace，窗口 SQL 无效',
    'native_unavailable':'原生库缺失或版本不匹配',
    'native_rejected':'原生解析器未能读取窗口',
    'timeout':'Trace 查询超时',
    'sample_limit':'已达到本轮查询上限',
    'unknown':'未取得 Trace 量测',
}


def validate_tool_calls(value, *, limit=WINDOW_TOOL_LIMIT):
    if not isinstance(value, list) or len(value) > limit:
        raise WorkbenchError('invalid_agent_tool_calls')
    seen = set()
    for row in value:
        if not isinstance(row, dict):
            raise WorkbenchError('invalid_agent_tool_calls')
        fields={'id', 'kind', 'server', 'tool', 'status', 'elapsed_seconds'}
        if ('failure' in row and row.get('kind')=='builtin' and row.get('tool') in ('query_trace','query_frame_set')
                and row.get('status')=='failed' and row['failure'] in TRACE_FAILURES.values()):
            fields.add('failure')
        if (set(row) != fields
                or type(row['id']) is not int or not 1 <= row['id'] <= limit or row['id'] in seen
                or row['kind'] not in ('builtin', 'mcp') or row['status'] not in STATUSES
                or any(not isinstance(row[key], str) or len(row[key]) > limit
                       or any(ord(c) < 32 for c in row[key])
                       for key, limit in (('server', 40), ('tool', 128)))
                or not row['tool'] or (row['kind'] == 'mcp' and not row['server'])
                or type(row['elapsed_seconds']) not in (int, float)
                or not math.isfinite(row['elapsed_seconds']) or not 0 <= row['elapsed_seconds'] <= 3600):
            raise WorkbenchError('invalid_agent_tool_calls')
        seen.add(row['id'])
    return value
