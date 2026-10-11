"""Read-only statistics from registered results; never model-generated numbers."""
import hashlib
from collections import defaultdict
from io import BytesIO

from .contracts import WorkbenchError

GROUPS = {'application': '应用', 'case': '用例', 'operation': '操作', 'cause': '主要根因'}
METRICS = {'count': '已分析丢帧记录数', 'duration_ms': '记录区间总时长', 'impact_ms': '主要根因影响时长'}


def statistics_intent(message):
    if not isinstance(message, str) or len(message) > 4096:
        return None
    if not any(x in message for x in ('统计', '柱状图', '柱形图', '条形图', '饼图', '饼状图', '折线图', '数据表', '表格', '绘图', '图表')):
        return None
    # Do not turn an analysis submission or cancellation into a read-only query.
    if any(x in message for x in ('提交分析', '取消任务', '重新分析')):
        return None
    if any(x in message.lower() for x in ('cpu', '内存', '启动', '帧率', 'fps', '频率', '磁盘', '网络', '按线程', '每秒', '时间趋势')):
        return dict(unsupported=True)
    group = next((key for key, words in (
        ('cause', ('根因', '原因')), ('operation', ('操作',)),
        ('case', ('用例',)), ('application', ('应用',))) if any(x in message for x in words)), 'application')
    metric = 'impact_ms' if '影响时长' in message else 'duration_ms' if any(x in message for x in ('区间时长', '帧时长')) else 'count'
    side = 'all' if ('目标' in message and '基线' in message or '两侧' in message) else 'baseline' if '基线' in message else 'target'
    return dict(group=group, metric=metric, chart='auto', side=side)


def validate_query(group='application', metric='count', side='target', chart='auto'):
    if not all(isinstance(value,str) for value in (group,metric,side,chart)) or group not in GROUPS or metric not in METRICS or side not in ('target', 'baseline', 'all') or chart not in ('auto', 'bar', 'pie', 'line', 'table'):
        raise WorkbenchError('invalid_statistics', 400, message='不支持的统计维度或图表类型。')
    # Old saved references remain readable, but presentation is now automatic.
    return dict(group=group, metric=metric, side=side, chart='auto')


def aggregate_result(value, *, group='application', metric='count', side='target', chart='auto'):
    """One observation per side; only its shared primary cause is counted."""
    query = validate_query(group, metric, side, chart)
    from ..analysis.results import _display_hypothesis, _hypothesis_title, wait_impact_ns
    from ..vnext.legacy_report_adapter import _scope
    buckets = defaultdict(lambda: dict(count=0, duration_ms=0., impact_ms=0., impact_known_count=0))
    seen = set()
    for row in value.get('findings') or []:
        if row.get('metric_kind') != 'jank' or row.get('side') not in ('target', 'baseline'):
            continue
        if side != 'all' and row['side'] != side:
            continue
        identity = (row['side'], row.get('observation_id'))
        if not identity[1] or identity in seen:
            continue
        seen.add(identity)
        scope = _scope(row)
        hypothesis = _display_hypothesis(row)
        name = _hypothesis_title(hypothesis) if group == 'cause' else scope[{
            'application': 'app_name', 'case': 'test_scene_name', 'operation': 'atom_scene_operation'}[group]]
        name = name or '未提供' + GROUPS[group]
        bucket = buckets[(row['side'], name)]
        bucket['count'] += 1
        start, end = row.get('start_ns'), row.get('end_ns')
        if isinstance(start, (int, float)) and isinstance(end, (int, float)) and end > start:
            bucket['duration_ms'] += (end-start)/1e6
        if hypothesis.get('status') == 'supported':
            impact = wait_impact_ns(hypothesis)
            if impact > 0:
                bucket['impact_ms'] += impact/1e6
                bucket['impact_known_count'] += 1
        if len(buckets) > 1000:
            raise WorkbenchError('statistics_too_many_groups', 413, message='统计分组超过1000项，请选择更小的数据范围。')
    rows = [dict(side=key[0], name=key[1], **{k: round(v, 3) if isinstance(v, float) else v for k, v in bucket.items()})
            for key, bucket in buckets.items()]
    rows.sort(key=lambda row: (-row[metric], row['side'], row['name']))
    display = 'table' if len(rows)<2 else 'pie' if group=='cause' and metric=='count' and side!='all' and len(rows)<=5 else 'bar'
    return dict(query=query, chart=display, group_label=GROUPS[group], metric_label=METRICS[metric],
                unit='条' if metric == 'count' else 'ms', rows=rows, total=sum(row[metric] for row in rows),
                observation_count=len(seen),
                scope='已分析的丢帧／窗口记录，不包含未取证帧；每侧按 observation_id 去重。',
                accounting='每条记录仅归入一个主要根因；区间时长不是可优化时长。影响时长仅累计已有确定性证据，不明部分不记为已知影响。不同记录的时间区间可能重叠，累计值不是整机墙钟耗时。')


def published_statistics(store, job, **query):
    validate_query(**query)
    with store.db() as db:
        row = db.execute("SELECT * FROM artifacts WHERE job_id=? AND name='analysis.json'", (job['id'],)).fetchone()
    if not row or row['state'] != 'published':
        raise WorkbenchError('statistics_unavailable', 409, message='统计需要已发布的本地分析结果；归档结果请先加载。')
    from .artifacts import _controlled
    path = _controlled(store, job['project_id'], row['path'])
    # Stream one observation at a time, not a second in-memory Trace/result tree.
    import ijson
    with path.open('rb') as stream:
        digest=hashlib.sha256()
        for chunk in iter(lambda:stream.read(1024*1024),b''):digest.update(chunk)
        if digest.hexdigest()!=row['sha256']:raise WorkbenchError('artifact_changed',409)
        stream.seek(0)
        events=ijson.parse(stream,use_float=True)
        for prefix,event,value in events:
            if prefix=='findings' and event=='start_array':break
        else:
            raise WorkbenchError('statistics_schema_unsupported', 400, message='当前统计支持帧／时间窗丢帧分析结果；启动结果暂不支持此统计口径。')
        result=aggregate_result({'findings':ijson.items(events,'findings.item')},**query)
    result['job_id'] = job['id']
    return result


def excel_bytes(result):
    from openpyxl import Workbook
    book = Workbook(); sheet = book.active; sheet.title = '统计数据'
    book.properties.creator='Codrax';book.properties.title='Codrax 统计数据'
    sheet.append(['版本侧', result['group_label'], '已分析记录数', '区间总时长(ms)', '主要根因影响时长(ms)', '已知影响记录数','生成工具'])
    for row in result['rows']:
        sheet.append([row['side'], row['name'], row['count'], row['duration_ms'], row['impact_ms'], row['impact_known_count'],'Codrax'])
        # Labels are untrusted report text, never spreadsheet formulas.
        sheet.cell(sheet.max_row, 2).data_type = 's'
    sheet.freeze_panes = 'A2'; sheet.auto_filter.ref = sheet.dimensions
    sheet.column_dimensions['B'].width = 48
    notes = book.create_sheet('统计口径')
    for line in (result['scope'], result['accounting']): notes.append([line])
    notes.append(['由 Codrax 生成'])
    for page in book:
        page.oddFooter.right.text='Codrax';page.evenFooter.right.text='Codrax'
    out = BytesIO(); book.save(out); return out.getvalue()
