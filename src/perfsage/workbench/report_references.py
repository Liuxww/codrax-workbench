"""References originate in authorized local query results, never model-supplied URLs."""
from .identifiers import JOB_ID
from decimal import Decimal
import hashlib
import re

from .contracts import WorkbenchError
from .agent_limits import WINDOW_TOOL_LIMIT


def startup_endpoint_differences(excerpts):
    """Subtract displayed endpoints only when both rows belong to one startup block."""
    pairs={}
    for excerpt in excerpts:
        for queued,submitted in re.findall(
                r'\| 启动过程 \| [^|\n]+ → QueuedBuffer \| [\d.]+～(\d+(?:\.\d+)?) ms \|[^\n]*\n'
                r'\| 启动过程 \| 启动区间整体取证（未按阶段分摊） \| 0～(\d+(?:\.\d+)?) ms \|',
                excerpt['text']):
            pairs.setdefault((Decimal(queued),Decimal(submitted)),excerpt['reference'])
    if len(pairs)!=2:
        return ''
    (a,b),(c,d)=pairs
    return (f'按所示终点计算，[{pairs[c,d]}] 减 [{pairs[a,b]}]，入队差 {c-a} ms，'
            f'提交差 {d-b} ms，尾段差 {(d-c)-(b-a)} ms。此处未量测上屏或可交互。')


def _comparison_issue(reply, evidence):
    """Keep the published sample population attached to a version comparison."""
    unknown={n for n,text in evidence.items() if '无法确认应用或进程归属' in text}
    if unknown:
        for sentence in re.split(r'[。！？\n]',reply):
            refs={int(n) for n in re.findall(r'\[(\d+)\]',sentence)}
            if refs and not refs & unknown:
                continue
            for clause in re.split(r'[，；]',sentence):
                if re.search(r'不能|无法|不确定|未确认|未知|未核实|缺少|不代表|是否',clause):
                    continue
                if re.search(r'(?:均|都|全部|全)(?:属于|归|来自|是)|(?:线程|记录|标签).{0,12}(?:属于|归属|来自|隶属)|(?:线程|Thread\w*)应用',clause):
                    return '原始标签缺少所属进程证据，不能据此推断应用归属。',unknown
    # A capture-only aggregate split across several owners cannot be assigned
    # to a single application, including when paraphrasing a previous answer.
    for ref, text in evidence.items():
        split = re.search(r'多出的\s*(\d+)\s*帧全部来自仅目标侧采集[：:]([^。；]+)',text)
        if not split or len(re.findall(r'\d+\s*帧',split[2])) < 2:
            continue
        amount = rf'(?<!\d){split[1]}\s*(?:次|帧|条)'
        for clause in re.split(r'[，。；！？\n]',reply):
            if re.search(r'不能|无法|分别|其中|仅目标侧采集|不同线程',clause):
                continue
            if re.search(amount + r'.{0,10}(?:都|全|均|集中|归于|来自)|(?:应用|场景|线程|进程).{0,12}(?:多|增加|新增).{0,6}' + amount,clause):
                return '仅目标侧采集的记录分属多个线程，请按原文分别列出。缺同场景基线，不能归因到单个对象或版本变化。', {ref}
    comparable = {n for n, text in evidence.items() if '同次操作丢帧差值' in text or ('可比' in text and '净差' in text)}
    issues = {n for n, text in evidence.items() if '核心问题｜' in text or '首条结论分布' in text}
    samples = {n for n, text in evidence.items() if '样本' in text and '累计' in text}
    raw = {n for n, text in evidence.items() if '原始差值' in text or '原始帧数' in text}
    if not (comparable or samples and raw):
        return
    for sentence in re.split(r'[。！？\n]', reply):
        refs = {int(n) for n in re.findall(r'\[(\d+)\]', sentence)}
        if (comparable and refs & issues and re.search(r'(?:可比|匹配)(?:较)?(?:的)?(?:范围|样本|帧|数据|场景).{0,8}[中内里]',sentence)
                and not re.search(r'全报告|另[外一]|原始|不同范围|不属于',sentence)):
            return '不能把全报告的问题帧数归给一次操作。只保留有证据支持的发现。', comparable
        if comparable and (not refs or refs & comparable):
            for clause in re.split(r'[，；]', sentence):
                if re.search(r'不能|无法|不足以|不代表|不等于|尚不能',clause):
                    continue
                if ('同次操作' not in clause and '可比' not in clause and '匹配' not in clause and
                        re.search(r'丢帧总(?:数|量).{0,12}(?:持平|一样|未变|不变|没(?:有)?(?:增加|变多))',clause)):
                    return '只说该操作多了或少了几帧，不能推广到全量。', comparable
                if re.search(r'(?:并)?不是更卡|没(?:有)?(?:更卡|变卡)|体验(?:没变|不变|持平)',clause):
                    return '丢帧净差不能证明实际体验是否变卡。', comparable
                if re.search(r'没(?:有)?证据.{0,18}(?:变慢|变差|更差|更慢|劣化|变坏|退化)|(?:启动|操作|版本|局部|性能).{0,6}(?:没(?:有)?|未)(?:变慢|变差|劣化|退化)|(?:可以|足以|能够|已经|已)排除.{0,6}(?:变慢|耗时增加|劣化|退化)',clause):
                    return '只说明该操作的丢帧变化，不能排除局部耗时增加。', comparable
        if (refs & samples and refs & raw and re.search(r'\d\s*(?:毫秒|ms)',sentence)
                and not re.search(r'原始|另[一外]|不同口径|不能|无法',sentence)):
            return '样本累计耗时和操作原始帧数没有直接对应关系。只讲一项，或分句标注各自范围和引用。', refs & samples


class ReportReferences:
    def __init__(self):
        self.sources={}
        self.tables={}
        self.jobs=[]
        self.question=''
        self.findings=False

    def register(self,result,question,*,findings=False,previous_number=None):
        if result.get('status')!='ready':return result
        self.findings |= findings
        job=result['job_id']
        if job not in self.jobs:self.jobs.append(job)
        if not self.tables:
            self.question=result.get('question',question)[:2048]
        excerpts=[]
        for row in result.get('excerpts',[]):
            identity=row.get('excerpt_id') or hashlib.sha256(row['text'].encode()).hexdigest()
            key=(job,identity)
            if key not in self.sources:
                self.sources[key]=dict(reference=previous_number or len(self.sources)+1,job_id=job,excerpt_id=identity,
                    sha256=result.get('sha256',''),text=row['text'],anchor=row.get('anchor',''))
            excerpts.append(dict(row,reference=self.sources[key]['reference']))
        if 'frame_page' in result and excerpts:
            page=result['frame_page']
            token='{{F%d}}' % (len(self.tables)+1)
            self.tables[token]=page
            page['table_token']=token
            query=page['query']
            for row,item in zip(page['rows'],excerpts,strict=True):
                row['reference']=item['reference']
                row['evidence']=item['text']
            scope='，'.join(f'{k}={v}' for k,v in query.items() if v and k!='offset')
            first=page['rows'][0]
            page['scope']=(f"调查范围 {scope}，本页首行 {first['platform']} {first['operation']} "
                           f"VSync {first['vsync']}，首因 {first['cause']}。")
            page['extra']=[key for key in page['available'] if key!=page['metric'] and
                           re.search(r'(?<![a-zA-Z])'+re.escape(key)+r'(?![a-zA-Z])',question,re.I)]
            if len(self.tables)==1 or (query.get('cause') and not next(iter(self.tables.values()))['query'].get('cause')):
                self.question=(page['scope']+question)[:2048]
            return dict(result,excerpts=[])
        return dict(result,excerpts=excerpts)

    def _render_table(self, match):
        page=self.tables.get('{{F'+match[1]+'}}')
        if not page or not re.fullmatch(r'[1-9]|1\d|20',match[2] or '20'):
            raise WorkbenchError('invalid_report_citation',503,message='请原样使用本轮返回的表格标记。')
        rows=page['rows'][:int(match[2] or 20)]
        if page['metric']=='count':
            groups=page['groups'][:len(rows)]
            lines=[f"共 {page['total']} 帧，以下为 {page['group_count']} 组中的 {len(groups)} 组。",
                   '', '| 平台 | 分组 | 帧数 | 示例帧 |','|---|---|---|---|']
            lines.extend(f"| {p} | {k.replace('|','｜')} | {n} | [{r['reference']}] |"
                         for (p,k,n),r in zip(groups,rows,strict=True))
            return '\n\n'+'\n'.join(lines)+'\n\n'
        target=page['query']['side']=='target'
        header=('目标帧 | 目标值 | 确认基线帧 | 基线值 | 差值' if target else '基线帧 | 基线值')
        extra=list(page['extra'])
        for other in self.tables.values():
            key=other['metric']
            if key!=page['metric'] and key not in extra and any(
                    r['reference']==s['reference'] and key in r['metrics'] for r in rows for s in other['rows']):
                extra.append(key)
        title={'impact_ms':'首因影响时长','duration_ms':'整帧时长'}.get(page['metric'],page['metric'])
        lines=[f"列出 {len(rows)} 帧，共命中 {page['total']} 帧。{title}及附加指标均用 ms，— 表示缺少确认配对或量测。"]
        if page['query'].get('group_by','operation')=='operation' and 1<len(page['groups'])<=5:
            lines.append('操作分布（帧）'+ '、'.join(f'{op} {count}' for _,op,count in page['groups']))
        header+=''.join(' | '+key for key in extra)
        lines.extend(['',f'| {header} | 操作 | 证据 |','|'+'---|'*((7 if target else 4)+len(extra))])
        def display(value):
            return '—' if value is None else f'{float(value):.3f}'.rstrip('0').rstrip('.')
        for row in rows:
            frame=str(row['vsync'] if row['vsync'] is not None else '未知')
            if sum(r['vsync']==row['vsync'] for r in rows)>1:
                frame+=f"（{row['platform']} {row['source']}）"
            cells=[frame,display(row['value'])]
            if target:
                cells.extend([str(row['baseline_vsync']) if row['baseline_vsync'] is not None else '—',
                              display(row['baseline']),display(row['delta'])])
            cells.extend(display(row['metrics'].get(k)) for k in extra)
            cells.append(row['operation'].replace('|','｜').replace('\n',' '))
            lines.append('| '+' | '.join(cells)+f" | [{row['reference']}] |")
        return '\n\n'+'\n'.join(lines)+'\n\n'

    def finish(self,reply,*,require_report=False,workspace_read=False,repair_scope=False):
        # Normalize explicit citation syntax only; the number must still resolve
        # to an excerpt actually retrieved in this turn. Never guess a replacement.
        reply=re.sub(r'\[\s*(?:n\s*=|ref(?:erence)?\s*[:=])\s*(\d+)\s*\]',
                     lambda match:'[%d]'%int(match.group(1)),reply,flags=re.I)
        tokens=r'\{\{F(\d+)(?::(\d+))?\}\}'
        if self.tables and not re.search(tokens,reply):
            # Keep grouped citations attached to their actual rows even if the
            # model summarized several measurements without naming the frames.
            refs={int(n) for n in re.findall(r'\[(\d+)\]',reply)}
            for token,page in self.tables.items():
                rows=page['rows']
                if len(rows)>1 and all(row['reference'] in refs for row in rows):
                    reply+=token
                    break
        reply=re.sub(tokens,self._render_table,reply)
        cited={int(ref) for ref in re.findall(r'\[(\d+)\]',reply)}
        allowed={source['reference'] for source in self.sources.values()}
        if workspace_read and not self.jobs and cited:
            raise WorkbenchError('invalid_report_citation',503,message='任务状态和统计结果没有报告引用编号。')
        if (self.jobs or (require_report and not workspace_read)) and (cited-allowed or not cited and not re.search(r'未提供|没有提供|无法|不足|未记录|未知|请.*(?:明确|确认|指定)',reply)):
            raise WorkbenchError('invalid_report_citation',503,message='部分引用无法对应本轮已核验的报告证据，暂不能发布该结论。')
        if len(cited)>24:
            raise WorkbenchError('invalid_report_citation' if repair_scope else 'agent_budget_exceeded',
                                 429,message=f'回答引用了 {len(cited)} 条摘录，最多 24 条。请合并重复事实，只引用关键证据。')
        if self.findings:
            # Never promote a later suggestion to first place when a rank is missing.
            ordinal = re.compile(r'第([一二三四五六七八九1-9])优先(级)?(?=关注|解决|处理|排查|优化|核查|检查|[：:、，\s*])')
            order = [int(m[1]) if m[1].isdigit() else '一二三四五六七八九'.index(m[1])+1
                     for m in ordinal.finditer(reply)]
            if order and order != list(range(1, len(order)+1)):
                if repair_scope:
                    raise WorkbenchError('unsupported_report_rank',503,message='排查建议的优先级缺项或顺序冲突。')
                reply = ordinal.sub(lambda m: '排查建议' if m[2] else '建议', reply)
                reply = re.sub(r'排序([，：]\**建议)', r'列出排查项\1', reply)
                reply = re.sub(r'(?:其次|再次)(?=关注|解决|处理|排查|优化|核查|检查)', '也可', reply)
                reply = '优先级顺序未能核实，以下建议不分先后。\n\n' + reply
            # A citation number authenticates an excerpt, not a global ranking.
            evidence={s['reference']:s['text'] for s in self.sources.values()}
            # A missing operation cannot become an observed user action during paraphrase.
            if any('未提供操作' in evidence[n] for n in cited):
                for action in ('启动','滑动','切换页面'):
                    if any(action in evidence[n] for n in cited):
                        continue
                    if not any(not re.search('无法|不能|未确认|不确定|未知|是否|不代表|不是|不等于',clause)
                               and re.search(action+r'(?:时|过程|速度)?(?:偏慢|变慢|卡顿|较慢|会卡)',clause)
                               for clause in re.split(r'[，。；！？\n]',reply)):
                        continue
                    if repair_scope:
                        raise WorkbenchError('unsupported_performance_scope',503,message='报告没有提供具体操作。不能猜是启动、滑动或切页，只能说画面可能短暂停顿，体感和频率未知。')
                    reply='报告没有记录具体操作，目前还不能确认实际影响。'+''.join(f'[{n}]' for n in sorted(cited))
                    break
            issue=_comparison_issue(reply,{n:evidence[n] for n in cited})
            if issue:
                reason, numbers=issue
                if repair_scope:
                    raise WorkbenchError('unsupported_performance_scope',503,message=reason)
                # At the call limit quote the relevant scoped finding instead of guessing a new association.
                cited=numbers
                reply='\n'.join(evidence[n].removeprefix('版本总结｜')+f'[{n}]' for n in sorted(cited))
            if (cited and all(evidence[n].startswith('原始丢帧数') for n in cited)
                    and re.search(r'\d\s*(?:ms|毫秒)',reply)):
                if repair_scope:
                    raise WorkbenchError('invalid_report_citation',503,message='原始丢帧数不含耗时，请改用对应问题的摘录。')
                reply='现有引用只说明原始丢帧数，无法核实具体耗时。'+''.join(f'[{n}]' for n in sorted(cited))
            kept=[]
            softened=False
            negated = re.compile(r'(?:无法|不能|未能|不足以|并非|不是|未确认|不(?:把|将|应|宜|可|代表|表示|认为|等于|视为|认定|意味着))[^，。；]{0,18}$')
            line_refs=set()
            for sentence in re.split(r'(?<=[。！？\n])',reply):
                claim=re.sub(r'\[\d+\]','',sentence).strip(' \t\r\n-*。')
                refs={int(n) for n in re.findall(r'\[(\d+)\]',sentence)}
                # A list item can cite its subject before explaining the measurement.
                line_refs.update(refs)
                measurement_refs=refs or (line_refs if len(line_refs)==1 else set())
                if sentence.endswith('\n'):
                    line_refs=set()
                # A recorded impact is neither a per-call time nor a difference from a nonzero baseline.
                measurement = (r'(?:(?:单次|每次|一次)(?:调用|[^，。；、\d\[\]]{1,16}?(?=耗时|用时|花了|用了|花费))?(?:耗时|用时|花了|用了|花费)?'
                               r'|((?:累计)?多(?:花|用|耗时|耗费)了?))约?\s*(\d+(?:\.\d+)?)\s*(?:ms|毫秒)')
                for match in reversed(list(re.finditer(measurement, sentence))):
                    delta, amount = match.groups()
                    digits = len(amount.partition('.')[2])
                    context = r'基线 [1-9]\d*(?:\.\d+)? ms' if delta else r'(?<!\d)(?:[2-9]|\d{2,})\s*次'
                    impacts = {m[1] for n in measurement_refs if re.search(context, evidence[n])
                               for m in re.finditer(r'已记录影响 (\d+(?:\.\d+)?) ms', evidence[n])
                               if round(float(m[1]), digits) == float(amount)}
                    if len(impacts) != 1:
                        continue
                    if negated.search(sentence[:match.start()]) or any(match[0] in evidence[n] for n in measurement_refs):
                        continue
                    if repair_scope:
                        if delta:
                            raise WorkbenchError('unsupported_performance_scope',503,message='把目标侧已记录影响误写成了相对基线的增量。只说目标侧记录值，不推算差额。')
                        raise WorkbenchError('unsupported_per_call',503,message='累计影响不能当作单次调用耗时。')
                    sentence = sentence[:match.start()] + f'已记录影响 {impacts.pop()} ms' + sentence[match.end():]
                scope = r'(?:(?:并)?不是整体(?:性能|启动)?|整体(?:性能|启动)?(?:没有|没|未|无)(?:发生)?)(?:退化|劣化|变慢)'
                for match in reversed(list(re.finditer(scope,sentence))):
                    if negated.search(sentence[:match.start()]) or any(match[0] in evidence[n] for n in refs):
                        continue
                    if repair_scope:
                        raise WorkbenchError('unsupported_performance_scope',503,message='局部指标不能证明整体表现不变。')
                    sentence=sentence[:match.start()]+'整体表现仍需核实'+sentence[match.end():]
                supported_rank=any(not page['query'].get('offset') and page['measured']==page['total']
                    and page['rows'][0]['reference'] in refs and page['query']['sort']=='value'
                    and re.search(r'VSync\s*'+re.escape(str(page['rows'][0]['vsync']))+r'(?!\d)',sentence,re.I)
                    for page in self.tables.values())
                if not any(claim in evidence[n] for n in refs):
                    # At the model limit keep measurements, recommendations and citations intact.
                    ranks=list(re.finditer(r'唯一|独有|仅次于|最(?:重(?!要)|严重|大|高|长|慢|广|集中|突出|差)|排名第一',sentence))
                    for rank in reversed(ranks):
                        if supported_rank and rank.group() in ('最大','最高','最严重','最长','排名第一'):
                            continue
                        if negated.search(sentence[:rank.start()]):
                            continue
                        if repair_scope:
                            raise WorkbenchError('unsupported_report_rank',503,message='引用未证实排他性或全局排名。')
                        word=rank.group()
                        replacement={'唯一':'可能','独有':'已记录','排名第一':'值得关注','仅次于':'无法确认是否仅次于'}.get(word,'较'+word[1:])
                        sentence=sentence[:rank.start()]+replacement+sentence[rank.end():]
                        softened=True
                kept.append(sentence)
            reply=''.join(kept)
            if softened:
                reply=reply.strip()+'\n\n以上优先级仅供排查，现有证据不足以确认排他性或全局排名。'
        result=dict(provider='langchain',reply=reply)
        if self.jobs:
            sources=[row for row in self.sources.values() if row['reference'] in cited]
            result.update(sources=sources,inquiry_context=dict(job_ids=self.jobs,question=self.question,
                references=[{key:row[key] for key in ('reference','job_id','excerpt_id')} for row in sources]))
            if len(self.jobs)==1:result['report_job_id']=self.jobs[0]
        return result


# Card references persist the section number across report and chat sessions.
CARD_SECTIONS = ('report','harmony','guest','unassigned')
EXCERPT_ID = re.compile(r'[a-f0-9]{64}:(?:-?\d{1,10}|(?P<document>-4\d{24})|(?P<card>-5[01][0123]\d{10}))')
MAX_REFERENCE = 24 * WINDOW_TOOL_LIMIT


def validate_context(value):
    if (not isinstance(value,dict) or not {'job_ids','question'}<=set(value) or set(value)-{'job_ids','question','references','method_id'}
            or 'method_id' in value and (not isinstance(value['method_id'],str) or not re.fullmatch(r'method-[a-f0-9]{32}',value['method_id']))
            or not isinstance(value['job_ids'],list) or not 1<=len(value['job_ids'])<=2
            or any(not isinstance(job,str) or not re.fullmatch(JOB_ID,job) for job in value['job_ids'])
            or len(set(value['job_ids']))!=len(value['job_ids'])
            or not isinstance(value['question'],str) or not 1<=len(value['question'])<=2048):
        raise WorkbenchError('invalid_assistant_context')
    refs=value.get('references',[])
    if not isinstance(refs,list) or len(refs)>24:raise WorkbenchError('invalid_assistant_context')
    seen=set()
    for row in refs:
        if (not isinstance(row,dict) or set(row)!={'reference','job_id','excerpt_id'}
                or type(row['reference']) is not int or not 1<=row['reference']<=MAX_REFERENCE or row['reference'] in seen
                or row['job_id'] not in value['job_ids']
                or not isinstance(row['excerpt_id'],str) or not EXCERPT_ID.fullmatch(row['excerpt_id'])):
            raise WorkbenchError('invalid_assistant_context')
        seen.add(row['reference'])
    return value


def validate_sources(value):
    if not isinstance(value,list) or len(value)>24:raise WorkbenchError('invalid_conversation')
    seen=set()
    for row in value:
        if (not isinstance(row,dict) or set(row)!={'reference','job_id','excerpt_id','sha256','text','anchor'}
                or type(row['reference']) is not int or not 1<=row['reference']<=MAX_REFERENCE or row['reference'] in seen
                or not isinstance(row['job_id'],str) or not re.fullmatch(JOB_ID,row['job_id'])
                or not isinstance(row['sha256'],str) or not re.fullmatch(r'[a-f0-9]{64}',row['sha256'])
                or not isinstance(row['excerpt_id'],str) or not re.fullmatch(re.escape(row['sha256'])+r':-?\d+',row['excerpt_id'])
                or not isinstance(row['text'],str) or not 1<=len(row['text'])<=1600
                or not isinstance(row['anchor'],str) or len(row['anchor'])>256):
            raise WorkbenchError('invalid_conversation')
        seen.add(row['reference'])
    return value
