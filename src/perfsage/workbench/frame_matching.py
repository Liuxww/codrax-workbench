"""Read-only, bounded projections of published frame correspondence and counts.

No Trace IO, frame selection, matching, root decisions or new counting rules.
The backend entry point delegates execution to the existing analysis scheduler.
"""
import json
from html import escape
from urllib.parse import urlencode

from .artifact_reads import verified_file
from .contracts import API_PREFIX, WorkbenchError


def validate_query(params):
    if set(params)-{'limit','cursor','format','observation_id'}:
        raise WorkbenchError('invalid_frame_matching_query')
    try:
        limit=int(params.get('limit','100'));cursor=int(params.get('cursor','0'))
        if not 1<=limit<=1000 or cursor<0:raise ValueError()
    except (ValueError,TypeError):
        raise WorkbenchError('invalid_frame_matching_query') from None
    format=params.get('format','json')
    if format not in ('json','html'):raise WorkbenchError('invalid_frame_matching_query')
    observation_id=params.get('observation_id')
    if observation_id is not None and (not 1<=len(observation_id)<=256 or 'cursor' in params):
        raise WorkbenchError('invalid_frame_matching_query')
    return dict(limit=limit,cursor=cursor,format=format,observation_id=observation_id)


def _frame(value):
    if not isinstance(value,dict):return None
    return {key:value[key] for key in ('vsync_id','frame_display_name','function_name',
        'frame_duration_ms','frame_status','match_reason','matching_route',
        'correspondence_use','reference_scope') if key in value}


def published_matching(store,job,*,limit=100,cursor=0,observation_id=None):
    if job['kind']!='analysis' or json.loads(job['request']).get('kind','trace')!='trace':
        raise WorkbenchError('frame_matching_not_applicable',409)
    with store.db() as db:
        artifact=db.execute("SELECT * FROM artifacts WHERE job_id=? AND name='analysis.json' AND state='published'",
                            (job['id'],)).fetchone()
    if not artifact:
        raise WorkbenchError('frame_matching_unavailable',409,
            '匹配结果需要已发布的本地分析结果；请等待任务完成，归档结果请先加载。')
    try:
        path, stamp = verified_file(store, artifact)
        key = ('frame-matching', *stamp, limit, cursor, observation_id)
        result = store.artifact_reads.get(key, lambda: _read_page(path, limit, cursor, observation_id))
    except FileNotFoundError as exc:
        raise WorkbenchError('frame_matching_unavailable',409,'本地结果文件不可用；归档结果请先加载。') from exc
    except WorkbenchError as exc:
        if exc.code=='input_unavailable' and isinstance(exc.__cause__,FileNotFoundError):
            raise WorkbenchError('frame_matching_unavailable',409,'本地结果文件不可用；归档结果请先加载。') from exc
        raise
    return dict(result, job_id=job['id'], job_status=job['status'], result_sha256=artifact['sha256'])


def _read_page(path, limit, cursor, observation_id=None):
    from ..vnext.result_store import ResultReader
    reader=ResultReader(path)
    metadata=reader.read(keys=('frame_card_schema','status','frame_page_overview','overview'))
    from ..vnext.frame_card_records import SCHEMA
    if metadata.get('frame_card_schema')!=SCHEMA or not isinstance(metadata.get('frame_page_overview'),dict):
        raise WorkbenchError('frame_matching_schema_unsupported',409,
            '该历史结果没有已保存的帧匹配投影，请使用当前版本重新分析。')
    items=[];position=0;next_cursor=None
    for finding in reader.iter_findings(observation_ids=[observation_id] if observation_id is not None else None,
                                        result_fields=()):
        card=finding.get('frame_card')
        if finding.get('side')!='target' or not isinstance(card,dict):continue
        if position<cursor:
            position+=1;continue
        if len(items)==limit:
            next_cursor=position;break
        items.append(dict(target_observation_id=finding['observation_id'],
            source_id=finding.get('source_id'),thread_id=finding.get('thread_id'),
            start_ns=finding.get('start_ns'),end_ns=finding.get('end_ns'),
            scope=finding.get('scope') or {},target=_frame(card.get('target')),
            baseline=_frame(card.get('baseline')),
            match={key:value for key,value in (card.get('baseline_match') or {}).items()
                   if key in ('matched','reference_only','not_applicable','comparison_exclusion','reason','score',
                              'target_thread_identity','baseline_thread_identity')}))
        position+=1
    overview=metadata.get('overview') or {}
    if observation_id is not None and not items:
        raise WorkbenchError('frame_observation_not_found',404)
    return dict(schema='codrax-frame-matching/1',
        result_status=metadata.get('status'),summary=metadata['frame_page_overview'],
        version_comparison=overview.get('version_comparison') or {},
        operation_comparison=overview.get('operation_comparison') or {},
        items=items,limit=limit,cursor=cursor,next_cursor=next_cursor,
        accounting=('匹配比例只统计可比帧。数据缺口和不适用的帧保留明细，未计入匹配比例。匹配评分不是准确率。'
                    if metadata['frame_page_overview'].get('excluded_frame_count') else
                    '所有选定基线的目标帧统一计入匹配。未匹配目标帧按新增问题记账。匹配评分不是准确率。'))


def render_summary(result):
    """Static HTML of the exact saved summary and this page of matches."""
    def text(value):
        return escape(json.dumps(value,ensure_ascii=False) if isinstance(value,(dict,list)) else
                      '未提供' if value is None else str(value))
    def table(headers,rows):
        return '<table><tr>'+''.join('<th>'+text(label)+'</th>' for label in headers)+'</tr>'+''.join(
            '<tr>'+''.join('<td>'+text(value)+'</td>' for value in row)+'</tr>' for row in rows)+'</table>'
    def frame_label(frame):
        if frame is None:return '未提供'
        fields=(('vsync_id','Vsync ID'),('frame_display_name','帧'),('function_name','线程入口'),
                ('frame_duration_ms','耗时（ms）'),('frame_status','帧状态'))
        return '；'.join(label+'：'+str(frame[key]) for key,label in fields if key in frame) or '未提供'
    def match_label(match):
        status=('不参与匹配' if match.get('comparison_exclusion') else '不适用' if match.get('not_applicable') else
                '已匹配' if match.get('matched') or match.get('reference_only') else
                '未匹配' if 'matched' in match else '未提供')
        return status+'；'+str(match.get('reason') or '')+('；评分：'+str(match['score'])
                                                       if match.get('score') is not None else '')
    summary=dict(result['summary'])
    if 'reference_frame_count' in summary:
        summary['matched_frame_count']+=summary.pop('reference_frame_count')
        comparable=summary.get('comparable_frame_count',summary['target_frame_count'])
        if comparable:summary['match_ratio']=round(100*summary['matched_frame_count']/comparable,1)
    labels={'comparison_enabled':'启用基线对比','target_frame_count':'目标帧记录数',
        **({'comparable_frame_count':'可比帧数','excluded_frame_count':'不参与匹配的帧数'} if summary.get('excluded_frame_count') else {}),
        'matched_frame_count':'已匹配帧数',
        'unmatched_frame_count':'未匹配帧数','match_ratio':'匹配比例（%）'}
    if summary.get('comparable_frame_count')==0:summary['match_ratio']='无可比帧'
    metrics=''.join('<tr><th>'+text(label)+'</th><td>'+text(summary.get(key))+'</td></tr>'
                    for key,label in labels.items())
    matches=table(['目标身份','应用／用例／操作','目标帧','基线帧','匹配结果'],(
        (row['target_observation_id'],' / '.join(str(row['scope'][key]) for key in
            ('application','test_case_name','operation_name') if row['scope'].get(key)),
         frame_label(row['target']),frame_label(row['baseline']),match_label(row['match']))
        for row in result['items']))
    version=result['version_comparison']
    version_table=table(['目标丢帧数','基线丢帧数','丢帧变化','变化比例（%）'],[[version.get(key) for key in
        ('target_frame_count','baseline_frame_count','frame_count_delta','frame_count_delta_ratio')]])
    version_coverage=('<p>版本对比覆盖不完整，已保存的数量不能代表完整版本差异。</p>'
                      if version.get('count_comparison_available') is False else '')
    operations=result['operation_comparison']
    operation_table=table(['应用','用例','操作','目标丢帧数','基线丢帧数','丢帧变化'],(
        [row.get(key) for key in ('app_name','test_scene_name','atom_scene_operation',
            'target_count','baseline_count','frame_count_delta')] for row in operations.get('rows',[])))
    coverage=('<p>操作汇总覆盖不完整，请结合任务状态查看已保存结果。</p>'
              if operations.get('count_comparison_available') is False else '')
    next_link=''
    if result['next_cursor'] is not None:
        url=API_PREFIX+'/jobs/'+result['job_id']+'/frame-matching?'+urlencode(dict(
            format='html',limit=result['limit'],cursor=result['next_cursor']))
        next_link='<p><a href="'+escape(url,quote=True)+'">下一页匹配明细</a></p>'
    return ('<!doctype html><html lang="zh-CN"><meta charset="utf-8">'
        '<title>codrax 帧匹配汇总报告</title><style>body{font:16px system-ui;margin:32px;line-height:1.6}'
        'table{border-collapse:collapse;width:100%;margin:16px 0}td,th{border:1px solid #ccd;padding:8px;'
        'text-align:left;overflow-wrap:anywhere}th{background:#f3f5f8}pre{white-space:pre-wrap}</style>'
        '<h1>codrax 帧匹配汇总报告</h1><p>任务：'+text(result['job_id'])+
        ' · 任务状态：'+text(result['job_status'])+' · 结果状态：'+text(result['result_status'])+'</p><p>'+text(result['accounting'])+'</p>'
        '<table>'+metrics+'</table><h2>版本汇总</h2>'+version_coverage+version_table+
        '<h2>操作汇总</h2>'+coverage+operation_table+
        '<h2>匹配明细（分页）</h2>'+matches+next_link+'</html>')
