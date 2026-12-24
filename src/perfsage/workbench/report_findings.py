"""Bounded views of published conclusions, without opening the source Trace."""
import re

from ..vnext.result_store import ResultReader, ResultReadBudgetExceeded
from ..vnext.finding_evidence import count_summary, operation_counts, with_supplemental_operations
from .agent_queries import MAX_REPORT_BYTES
from .artifact_reads import verified_file
from .report_answers import ReportExcerpts


def compact_overview(reader,check):
    """Save only the fields consumed by report Q&A and the operation ranking."""
    fields=['version_comparison.'+k for k in ('target_frame_count','baseline_frame_count','frame_count_delta')]
    fields+=['problem_aggregation_basis','agent_version_summary.html','analysis_focus.html','operation_comparison.status','operation_comparison.count_comparison_available']
    fields+=['agent_version_summary.investigation_coverage.'+key for key in (
        'with_descriptive_deltas','with_measured_paired_deltas','with_roots','with_target_measurement')]
    fields+=['root_cause_distribution.item.'+k for k in ('root_cause','affected_frames','baseline_count')]
    fields+=[section+'.item.'+k for section in ('core_issues','issue_list') for k in (
        'root_cause','affected_frames','summary','evidence_summary','measured_impact_ms',
        'unknown_impact_frames','representative_frame_keys.item')]
    row='operation_comparison.rows.item.'
    fields+=['analysis_focus.gap',row+'operation_evidence.operation_summary.overview.text',
             row+'operation_evidence.operation_summary.items.item.text',
             row+'operation_evidence.resource_review.text',row+'operation_evidence.resource_review.details.item']
    fields+=['analysis_focus.review.continuation.item.'+k for k in ('question_id','topic','status','gaps.item','next_action')]
    fields+=[row+k for k in ('app_name','test_scene_name','atom_scene_operation','target_count','baseline_count',
        'frame_count_delta','operation_evidence.summary_html','operation_evidence.focus_html','agent_analysis.summary','agent_analysis.conclusion')]
    fields+=[row+source+'.comparison_coverage.'+k for source in ('agent_analysis','operation_statistics')
             for k in ('comparable_frame_count_delta','common_executions','excluded_test_execution_frames')]
    fields+=['supplemental_operations.item.'+key[len(row):] for key in fields if key.startswith(row)]
    fields.append('supplemental_operations.item.operation_id')
    paths=[prefix+'overview.'+key for prefix in ('','platform_reports.harmony.','platform_reports.guest.',
                                                'platform_reports.aosp.') for key in fields]
    return reader.read_projection(['report_layout.has_baseline',*paths],check=check)


def read_overview(store,report,reader):
    if reader.size>MAX_REPORT_BYTES:
        from .report_index import query_published
        job=dict(id=report['job_id'],project_id=report['project_id'])
        indexed=query_published(store,job,report,'',compact=True)
        if indexed and 'overview_data' in indexed:return indexed['overview_data']
        if reader.index_start is None:
            raise ResultReadBudgetExceeded('已发布结果超过报告问答读取预算。')
    return reader.read(('report_layout','overview','platform_reports'))


def continuation(store,job):
    """Freeze public questions from the authorized publication, never the parent's private prompt."""
    from .contracts import WorkbenchError
    with store.db() as db:
        records={a['name']:a for a in db.execute("SELECT * FROM artifacts WHERE job_id=? AND state='published' "
            "AND name IN ('analysis.json','report.html')",(job['id'],))}
    if len(records)!=2:
        raise WorkbenchError('action_unavailable',409,'请先发布完整的双版本报告。')
    report=records['report.html']
    path,stamp=verified_file(store,records['analysis.json'])
    def read():
        try:
            saved=read_overview(store,report,ResultReader(path,max_indexed_bytes=MAX_REPORT_BYTES))
        except ResultReadBudgetExceeded as exc:
            raise WorkbenchError('action_unavailable',409,'原报告超过读取预算，需先补建查询索引。') from exc
        goals={}
        for platform,view in (saved.get('platform_reports') or {'':saved}).items():
            focus=(view.get('overview') or {}).get('analysis_focus') or {}
            entries=(focus.get('review') or {}).get('continuation') or []
            if not entries:
                entries=[dict(topic=q['topic'],status=a['status']) for q,a in
                         zip(focus.get('questions',()),focus.get('answers',())) if q.get('explicit')]
            goals[platform]=[{k:v for k,v in entry.items() if k!='observation'} for entry in entries]
        return goals
    return dict(job_id=job['id'],report_sha256=report['sha256'],analysis_sha256=records['analysis.json']['sha256'],
                goals=store.artifact_reads.get(('goal-context',*stamp),read))


def paragraphs(html):
    lines=[]
    parser=ReportExcerpts('',collector=lambda _,text,anchor:lines.append(text))
    parser.feed(html or '')
    parser.close()
    return lines


def project(reader,saved):
    platforms=saved.get('platform_reports') or {}
    views=[(label,platforms[key]['overview']) for key,label in (
        ('harmony','鸿蒙'),('guest','卓易通'),('aosp','安卓')) if key in platforms]
    if not platforms:views=[('',saved.get('overview') or {})]
    # Resolve featured examples first, then use the remaining byte budget for other saved keys.
    examples={}
    sources={}
    groups=[item['representative_frame_keys'] for _,view in views
            for item in (view.get('core_issues') or []) if item.get('representative_frame_keys')]
    if groups and reader.index_start is not None:
        from itertools import chain
        featured={keys[0] for keys in groups[:4]}
        remaining=set(chain.from_iterable(keys[:3] for keys in groups))-featured
        try:
            for row in chain(reader.iter_findings(featured,result_fields=()),reader.iter_findings(remaining,result_fields=())):
                card=row.get('frame_card') or {}
                target=card.get('target') or {}
                if row.get('side')=='target' and target.get('vsync_id') is not None:
                    source=row.get('source_id')
                    label=f"来源{sources.setdefault(source,len(sources)+1)}" if source else '来源未知'
                    example=f"目标{label} VSync {target['vsync_id']}"
                    if card.get('atom_scene_operation'):example+='，'+card['atom_scene_operation']
                    if target.get('frame_duration_ms') is not None:
                        example+=f"，帧时长 {target['frame_duration_ms']} ms"
                    examples[row['observation_id']]=example
        except ResultReadBudgetExceeded:
            pass  # Keep published summaries and unresolved keys for exact lookups.
    records=[]
    operation_id=0
    for label,overview in views:
        overview=with_supplemental_operations(overview)
        def add(section,text,featured=False,operation=0):
            clean=re.sub(r'https?://\S+|[A-Za-z]:[\\/]\S+|(?:/[^\s/]+){2,}', '[路径省略]',text)
            records.append((section,operation,featured,(label+' '+clean).strip()[:1600]))

        version=overview.get('agent_version_summary') or {}
        if gap:=(overview.get('analysis_focus') or {}).get('gap'):
            add('version','版本总结｜'+gap,True)
        for entry in ((overview.get('analysis_focus') or {}).get('review') or {}).get('continuation',()):
            state={'answered':'所问指标已核实','partial':'仅能部分回答','deferred':'暂缓调查',
                   'pending':'待调查','insufficient':'证据不足'}[entry['status']]
            gaps='，'.join(entry.get('gaps') or ())
            followup='。建议'+entry['next_action'] if entry.get('next_action') else ''
            add('version',f"验证目标｜{entry['topic']} {state}。{gaps}{followup}",True)
        for i,line in enumerate(paragraphs((overview.get('analysis_focus') or {}).get('html') or version.get('html'))):
            add('version','版本总结｜'+line,i<4)
        coverage=version.get('investigation_coverage')
        if coverage:
            add('version',f"调查区间覆盖｜目标有量测 {coverage['with_target_measurement']}，"
                f"有根因记录 {coverage['with_roots']}，仅描述差异 {coverage['with_descriptive_deltas']}，"
                f"有已核实配对量测 {coverage['with_measured_paired_deltas']}。"
                "各类可重叠，不能相加或作为丢帧数。参考差异不能用于版本归因。",True)
        comparison=overview.get('version_comparison') or {}
        if 'target_frame_count' in comparison:
            add('causes',f"原始丢帧数目标 {comparison['target_frame_count']}，基线 {comparison.get('baseline_frame_count','未知')}",True)
        distribution=overview.get('root_cause_distribution') or []
        basis=overview.get('problem_aggregation_basis')
        title={'displayed_first_conclusion':'首条结论分布',
               'frame_primary_conclusion':'旧报告问题分布，与帧卡首因统计口径不同，禁止相加或拆分'}.get(basis,'报告问题分布')
        for start in range(0,len(distribution),8):
            add('causes',title+'（目标/基线，帧）｜'+'，'.join(
                f"{row['root_cause']} {row['affected_frames']}/{row['baseline_count'] if row.get('baseline_count') is not None else '未知'}"
                for row in distribution[start:start+8]),start==0)
        core=overview.get('core_issues') or []
        for section,items in [('issues',core),('list',overview.get('issue_list') or [])]:
            for i,item in enumerate(items):
                keys=item.get('representative_frame_keys') or []
                evidence=next((item[k] for k in ('summary','evidence_summary') if isinstance(item.get(k),str) and item[k]),'')
                text=f"{'核心问题' if section=='issues' else '问题清单'}｜{item['root_cause']}，目标 {item['affected_frames']} 帧"
                if item.get('measured_impact_ms') is not None:
                    text+=f"。组内累计已记录影响 {item['measured_impact_ms']} ms，未量化 {item.get('unknown_impact_frames','未知')} 帧"
                if evidence:text+='。问题摘要（不可当作组内合计）｜'+evidence.rstrip('。')
                if keys:
                    known=[examples[k] for k in keys[:3] if k in examples]
                    text+='。代表帧 '+('、'.join(known) if known else 'observation_id '+keys[0])
                add(section,text,section=='issues' and i<4)
        for i,row in enumerate((overview.get('operation_comparison') or {}).get('rows') or []):
            operation_id+=1
            name=f"操作 {operation_id}｜{row.get('app_name','')} {row.get('atom_scene_operation','')}"
            if row.get('supplemental_analysis'):name+='（补充分析）'
            text=name+f" 原始帧数目标 {row.get('target_count','未知')}，基线 {row.get('baseline_count','未知')}"
            counts=operation_counts(row)
            if counts['comparable_delta'] is not None:
                text=name+' '+count_summary(row,counts)+'仅说明该指标变化。'
            elif counts['common_executions']==0:
                text+='。无同执行对照。'
            add('operations',text,i<5,operation_id)
            evidence=row.get('operation_evidence') or {}
            revision=evidence.get('operation_summary') or {}
            summary=[entry['text'] for entry in (revision.get('overview') or {},*revision.get('items',()))
                     if entry.get('text')]
            if not summary:
                summary=paragraphs(evidence.get('summary_html'))
            if evidence.get('focus_html'):
                scope=name+' · '+str(row.get('test_scene_name',''))
                for line in paragraphs(evidence['focus_html']):
                    add('operation',scope+' 关注点｜'+line,operation=operation_id)
            agent=row.get('agent_analysis') or {}
            fallback=agent.get('summary') or agent.get('conclusion')
            if not summary and isinstance(fallback,str) and fallback:summary=[fallback]
            for line in summary:add('operation',name+' 小结｜'+line,operation=operation_id)
            if resources:=evidence.get('resource_review'):
                scope=name+' · '+str(row.get('test_scene_name',''))+' 系统资源与运行背景｜'
                for line in (resources['text'],*resources.get('details',())):
                    add('operation',scope+line,operation=operation_id)
    return records


def published_findings(store,job_id,report,query,excerpt_id,base):
    with store.db() as db:
        artifact=db.execute("SELECT * FROM artifacts WHERE job_id=? AND name IN ('analysis.json','result.json') "
                            "AND state='published' ORDER BY name LIMIT 1",(job_id,)).fetchone()
    if not artifact:return dict(status='unavailable',job_id=job_id,excerpts=[])
    path,stamp=verified_file(store,artifact)

    supply_base=-3_000_000_000
    supply=(int(excerpt_id.split(':')[1])<=supply_base if excerpt_id else query.get('section')=='supply')
    if supply:
        base=supply_base
    def read():
        reader=ResultReader(path,max_indexed_bytes=MAX_REPORT_BYTES)
        if supply:
            from .report_index import query_published
            indexed=query_published(store,dict(id=job_id,project_id=report['project_id']),report,'',compact='supply')
            if indexed is None:
                from ..vnext.supply_breakdown import collect_frame,report_lines
                groups={}
                for row in reader.iter_findings(result_fields=(),include_frame_trace=False):
                    collect_frame(groups,row)
                lines=list(report_lines(groups))
            elif indexed.get('status')=='ready':
                lines=indexed['lines']
            else:
                return []
            return [('supply',0,False,re.sub(r'https?://\S+|[A-Za-z]:[\\/]\S+|(?:/[^\s/]+){2,}','[路径省略]',line)[:1600])
                    for line in lines]
        return project(reader,read_overview(store,report,reader))

    try:
        records=store.artifact_reads.get(('report-supply' if supply else 'report-findings',*stamp),read)
    except ResultReadBudgetExceeded:
        return dict(status='budget_exceeded',job_id=job_id,excerpts=[],message='已发布结果超出读取预算，可离线补建报告查询索引，无需重跑分析。')
    section=query.get('section','overview')
    offset=query.get('offset',0)
    matches=[]
    for i,(kind,operation,featured,text) in enumerate(records):
        key=f"{report['sha256']}:{base-i}"
        if excerpt_id:
            if key!=excerpt_id:continue
        elif section=='overview':
            if not featured:continue
        elif section!=kind or kind=='operation' and operation!=query.get('operation_index'):continue
        matches.append(dict(text=text,excerpt_id=key))
    page=[]
    size=0
    for row in matches[offset:offset+18]:
        size+=len(row['text'].encode('utf-8'))+200
        if size>40000:break
        page.append(row)
    return dict(status='ready' if page else 'unavailable',job_id=job_id,sha256=report['sha256'],excerpts=page,
                scope='来源编号仅在本报告代表帧内有效。不同来源的同号帧不能合并。某侧首因计数为零仅指该分类未命中，不排除作为其他帧的次要问题出现。',
                next_offset=offset+len(page) if len(matches)>offset+len(page) else None)
