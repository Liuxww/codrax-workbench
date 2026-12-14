"""Read-only statistics from registered results; never model-generated numbers."""
import json
import math
import re
from collections import defaultdict
from io import BytesIO

from .artifact_reads import verified_file
from .contracts import WorkbenchError

GROUPS = {'application': '应用', 'case': '用例', 'operation': '操作', 'cause': '主要根因'}
METRICS = {'count': '已分析丢帧记录数', 'duration_ms': '记录区间总时长', 'impact_ms': '主要根因影响时长'}
STARTUP_GROUP = 'startup_cohort'
STARTUP_METRICS = {'count': '启动次数', 'response_ms': '响应阶段中位数',
    'present_ms': '首帧阶段中位数', 'content_ms': '完成阶段中位数',
    'first_frame_ms': '自启动开始至首帧中位数', 'complete_ms': '自启动开始至完成中位数'}
STARTUP_IDENTITY_LABELS = {'application_name': '应用', 'test_case_name': '用例',
    'operation_name': '操作', 'operation_ordinal': '操作序号', 'startup_type': '启动类型',
    'metric_definition_id': '指标定义', 'definition_revision': '定义修订'}


def statistics_intent(message):
    if not isinstance(message, str) or len(message) > 4096:
        return None
    if not any(x in message for x in ('统计', '柱状图', '柱形图', '条形图', '饼图', '饼状图', '折线图', '数据表', '表格', '绘图', '图表')):
        return None
    # Do not turn an analysis submission or cancellation into a read-only query.
    if any(x in message for x in ('提交分析', '取消任务', '重新分析')):
        return None
    if any(x in message.lower() for x in ('cpu', '内存', '帧率', 'fps', '频率', '磁盘', '网络', '按线程', '每秒', '时间趋势')):
        return dict(unsupported=True)
    side = 'all' if ('目标' in message and '基线' in message or '两侧' in message) else 'baseline' if '基线' in message else 'target'
    if '启动' in message:
        if any(x in message for x in ('根因', '影响时长', '区间总时长', '平均', '百分位',
                '最大', '最小', '最长', '最短', '总耗时', '总时长')) or re.search(r'(?<![a-z0-9])p\d{1,3}(?![a-z0-9])', message, re.I):
            return dict(unsupported=True)
        metric = next((key for key, word in (('response_ms', '响应阶段'), ('present_ms', '首帧阶段'),
            ('content_ms', '完成阶段'), ('first_frame_ms', '首帧'), ('complete_ms', '完成')) if word in message), None)
        if metric is None and any(word in message for word in ('耗时', '时长')):
            return dict(unsupported=True)
        return dict(group=STARTUP_GROUP, metric=metric or 'count', chart='auto', side=side)
    group = next((key for key, words in (
        ('cause', ('根因', '原因')), ('operation', ('操作',)),
        ('case', ('用例',)), ('application', ('应用',))) if any(x in message for x in words)), 'application')
    metric = 'impact_ms' if '影响时长' in message else 'duration_ms' if any(x in message for x in ('区间时长', '帧时长')) else 'count'
    return dict(group=group, metric=metric, chart='auto', side=side)


def validate_query(group='application', metric='count', side='target', chart='auto'):
    if (not all(isinstance(value,str) for value in (group,metric,side,chart))
            or group not in (*GROUPS, STARTUP_GROUP)
            or metric not in (STARTUP_METRICS if group == STARTUP_GROUP else METRICS)
            or side not in ('target', 'baseline', 'all') or chart not in ('auto', 'bar', 'pie', 'line', 'table')):
        raise WorkbenchError('invalid_statistics', 400, message='不支持的统计维度或图表类型。')
    # Old saved references remain readable, but presentation is now automatic.
    return dict(group=group, metric=metric, side=side, chart='auto')


def finding_problem(row):
    """Use the report's visible first conclusion for compact published frame cards."""
    if isinstance(row.get('frame_card'),dict):
        from ..vnext.problem_overview import displayed_frame_problem
        problem=displayed_frame_problem(row['frame_card'])
        return (problem['label'],problem['impact_ns']) if problem else ('原因待确认',None)
    from ..analysis.results import _display_hypothesis, _hypothesis_title, wait_impact_ns
    hypothesis=_display_hypothesis(row)
    amount=wait_impact_ns(hypothesis) if hypothesis.get('status')=='supported' else 0
    return _hypothesis_title(hypothesis),amount if amount>0 else None


def aggregate_result(value, *, group='application', metric='count', side='target', chart='auto'):
    """One observation per side; only its shared primary cause is counted."""
    query = validate_query(group, metric, side, chart)
    if group == STARTUP_GROUP:
        raise WorkbenchError('statistics_schema_unsupported', 400, message='启动分组统计需要已保存的原生启动结果。')
    from ..report_cause_identity import cause_cluster_key
    labels={}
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
        card=row.get('frame_card')
        if card and row.get('count',1)==0:continue
        seen.add(identity)
        scope = card or _scope(row)
        cause,impact=finding_problem(row)
        if card and group=='cause':
            cause=labels.setdefault(cause_cluster_key(cause),cause)
        name = cause if group == 'cause' else scope.get({
            'application': 'app_name', 'case': 'test_scene_name', 'operation': 'atom_scene_operation'}[group])
        name = name or '未提供' + GROUPS[group]
        bucket = buckets[(row['side'], name)]
        bucket['count'] += 1
        start, end = row.get('start_ns'), row.get('end_ns')
        if isinstance(start, (int, float)) and isinstance(end, (int, float)) and end > start:
            bucket['duration_ms'] += (end-start)/1e6
        if impact is not None:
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


def project_startup_statistics(value, *, group=STARTUP_GROUP, metric='count', side='target', chart='auto'):
    """Display native cohort statistics verbatim; never combine cohort medians."""
    query = validate_query(group, metric, side, chart)
    if group != STARTUP_GROUP or value.get('native_startup_schema') != 'native-startup-calculations/1':
        raise WorkbenchError('statistics_schema_unsupported', 400,
            message='启动统计使用 startup_cohort 完整业务分组；需要已保存的原生启动统计。')
    cohorts = value.get('applications')
    if not isinstance(cohorts, list):
        raise WorkbenchError('statistics_schema_unsupported', 400)
    rows, seen = [], set()
    for cohort in cohorts:
        identity = cohort.get('business_identity') if isinstance(cohort, dict) else None
        if not isinstance(identity, dict) or not identity:
            raise WorkbenchError('statistics_schema_unsupported', 400)
        key = json.dumps(identity, ensure_ascii=False, sort_keys=True, separators=(',', ':'), allow_nan=False)
        if key in seen:
            raise WorkbenchError('statistics_schema_unsupported', 400, message='保存的启动分组身份重复，不能重复累计。')
        seen.add(key)
        name = ' · '.join(STARTUP_IDENTITY_LABELS.get(field, field)+'：'+str(identity[field])
            for field in (*STARTUP_IDENTITY_LABELS, *sorted(set(identity)-set(STARTUP_IDENTITY_LABELS)))
            if field in identity)
        measurements = cohort.get('report_metrics') or {}
        if not isinstance(measurements, dict):raise WorkbenchError('statistics_schema_unsupported', 400)
        for current_side in ('target', 'baseline'):
            if side != 'all' and current_side != side:continue
            count = cohort.get(current_side+'_startup_count')
            if type(count) is not int or count < 0:raise WorkbenchError('statistics_schema_unsupported', 400)
            row = dict(side=current_side, name=name, business_identity=dict(identity), count=count)
            for metric_name in STARTUP_METRICS:
                if metric_name == 'count':continue
                measurement = measurements.get(metric_name[:-3])
                sample = measurement.get(current_side) if isinstance(measurement, dict) else None
                median = sample.get('median') if isinstance(sample, dict) else None
                if median is not None and (type(median) not in (int, float) or not math.isfinite(median) or median < 0):
                    raise WorkbenchError('statistics_schema_unsupported', 400)
                row[metric_name] = median
            rows.append(row)
            if len(rows) > 1000:
                raise WorkbenchError('statistics_too_many_groups', 413, message='统计分组超过1000项，请选择更小的数据范围。')
    rows.sort(key=lambda row: (row[metric] is None, -(row[metric] or 0), row['side'], row['name']))
    return dict(query=query, chart='table' if len(rows)<2 else 'bar',
        group_label='启动分组（完整业务身份）', metric_label=STARTUP_METRICS[metric],
        metrics=dict(STARTUP_METRICS), unit='次' if metric=='count' else 'ms', rows=rows,
        total=sum(row['count'] for row in rows) if metric=='count' else None,
        observation_count=sum(row['count'] for row in rows),
        scope='已发布原生启动结果；按完整业务身份分别展示应用、用例、操作、启动类型及指标定义。不同分组不合并。',
        accounting='启动次数沿用原生已保存计数；耗时为各分组已观测样本的中位数，不跨组求和或平均。缺失边界保持未观测，不补0；阶段中位数也不能相加为整体启动耗时。目标与基线并列展示，不表示逐次启动已匹配。')


def published_statistics(store, job, **query):
    kind = json.loads(job['request']).get('kind', 'trace')
    if kind == 'startup':query.setdefault('group', STARTUP_GROUP)
    query = validate_query(**query)
    artifact_name = 'result.json' if kind == 'startup' else 'analysis.json'
    with store.db() as db:
        row = db.execute('SELECT * FROM artifacts WHERE job_id=? AND name=?', (job['id'], artifact_name)).fetchone()
    if not row or row['state'] != 'published':
        raise WorkbenchError('statistics_unavailable', 409, message='统计需要已发布的本地分析结果；归档结果请先加载。')
    path, stamp = verified_file(store, row)
    key = ('statistics', *stamp, kind, *query.values())

    def project():
        from ..vnext.result_store import ResultReader
        reader = ResultReader(path)
        if kind == 'startup':
            result = project_startup_statistics(reader.read(keys=('native_startup_schema', 'applications')), **query)
        else:
            if not reader.has_field('findings'):
                raise WorkbenchError('statistics_schema_unsupported', 400, message='当前结果缺少可用的丢帧／窗口统计记录。')
            result = aggregate_result({'findings': reader.iter_findings()}, **query)
        return dict(result, job_id=job['id'])

    return store.artifact_reads.get(key, project)


def excel_bytes(result):
    from openpyxl import Workbook
    book = Workbook(); sheet = book.active; sheet.title = '统计数据'
    book.properties.creator='Codrax';book.properties.title='codrax workbench 统计数据'
    startup = result['query']['group'] == STARTUP_GROUP
    metrics = STARTUP_METRICS if startup else {'count':'已分析记录数', 'duration_ms':'区间总时长',
        'impact_ms':'主要根因影响时长', 'impact_known_count':'已知影响记录数'}
    sheet.append(['版本侧', result['group_label'],
        *[label+('(ms)' if key.endswith('_ms') else '') for key,label in metrics.items()], '生成工具'])
    for row in result['rows']:
        sheet.append([row['side'], row['name'], *[row[key] for key in metrics], 'Codrax'])
        # Labels are untrusted report text, never spreadsheet formulas.
        sheet.cell(sheet.max_row, 2).data_type = 's'
    sheet.freeze_panes = 'A2'; sheet.auto_filter.ref = sheet.dimensions
    sheet.column_dimensions['B'].width = 48
    notes = book.create_sheet('统计口径')
    for line in (result['scope'], result['accounting']): notes.append([line])
    notes.append(['由 codrax workbench 生成'])
    for page in book:
        page.oddFooter.right.text='workbench';page.evenFooter.right.text='workbench'
    out = BytesIO(); book.save(out); return out.getvalue()
