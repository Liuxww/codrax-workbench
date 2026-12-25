"""Version investigation over saved operation evidence, within one model admission."""
import json
import re
from typing import TypedDict

from langchain_core.messages import HumanMessage, SystemMessage
from langgraph.graph import END, START, StateGraph

from .summary_llm import INPUT_BYTES, InvalidSummaryResponse, transient_model_error
from .finding_evidence import version_index_entry, version_overview_gap
from .version_pages import byte_size, decision_pages, decision_scope, planning_pages, scoped_catalog


class Review(TypedDict, total=False):
    groups: list
    requested: list
    pending: list
    inspected: list
    rounds: list
    draft: dict
    answer: dict


OPERATION_PRIORITY = """版本级先核对同类问题在各操作去重后的双侧涉及帧数。使用 priority_basis，缺失的基线不能按零计算。
不能因为累计耗时大就把只净增一帧的问题放在净增更多帧的问题前。配对帧数、仅正差样本数不代表净增帧数。
版本级还要比较操作间的劣化差距。先按相同统计范围比较各操作目标相对自身基线的丢帧净增，
净增越大的操作越优先查证和输出其中已核实的问题。同一问题在多个操作都有量测时，对比各自的正向增量，
同口径增时也相同时操作间差距越大越优先。问题内把劣化最大的操作和具体差值放在前面。保留持平、改善的对照。
同一问题只在同单位、同范围间比大小。独立累计影响、代表帧差、仅累计正差、配对净差分开。范围不同时分别陈述，不能据此比较严重程度。
锁与依赖优先用 representative_wait 的同锁点或同对端代表帧差，基线未确认不要报增量。仅正差和估算在标题注明。
common_execution_jank.comparable_delta 记录同次操作的丢帧差值。只说明实际测试差异，应用事件不改变计数。
缺少对应执行记录时只比较同口径问题增量，不用操作总时长、原始样本量或跨操作相减替代问题归因。"""


PLAN = """你负责版本级性能调查。先看执行对账、全部用例的操作判断和量测索引，形成待核验的问题组。
按共同工作、阻塞对象、业务阶段和相同口径跨用例归并。不同现象可以同因，同名函数也可能不同因。
不要逐个操作做摘要。局部优先级不代表版本优先级。找出能改变版本判断的反例、相反方向和缺口。
不同范围的量测分别核验，不能从操作级别的耗时同向变化推断某一阶段的原因。
从 catalog.execution_account.comparable_cases 找净增集中的用例，按 operation_id 核对 comparable_operations。
同时查主要候选在其他净增用例中的同口径配对和反例，保留净增持平用例作对照。缺对账时只按量测调查。
不能只查覆盖最多用例的问题。区分回调前、帧内阶段、线程工作与依赖等待，寻找变化方向相反的样本。
每个候选需选取能区分解释的原始事实编号，覆盖涉及的不同用例。prior 是操作发现，不是最终答案。
返回 JSON {"groups":[{"question":"要核实的共同机制或局部风险","refs":["F1","F9"]}]}。
最多六组，可以只调查一个问题。只列真实存在的 F 编号，不写报告。"""

SINGLE_PLAN = """你负责单版本性能调查。没有基线。检查全部操作判断和量测索引，找出值得优先核验的瓶颈与反例。
按相同工作、业务阶段或阻塞对象跨操作归并候选。同名函数可能是不同工作，不能仅按名称归因。
选取能核对代表帧、涉及范围和调查缺口的原始事实。prior 只是线索，重点查可能改变排序的证据。
返回 JSON {"groups":[{"question":"待核实的瓶颈或局部风险","refs":["F1","F9"]}]}。
一至六组，只列索引中真实存在的 F 编号，不写报告。"""

SINGLE_PRIORITY = """
这是单版本，无版本差值。比较帧内瓶颈的实际影响范围、同口径耗时、复现与反例。
操作小结提供调查结论。版本正文、标题和限制说明中的每个数值都须能在本项 refs 对应的 facts 中逐一查到。
同一问题涉及多个操作时，逐个核对操作和数值的归属。引用不足时只写定性结论，不从其他条目借用数字。
代表帧写成“VSync 编号的……”或“在 VSync 编号中……”，编号后面不加“帧”。只有影响范围才写“涉及 N 帧”。
不能按累计时长或出现次数直接排序。跨操作结论逐个引用相应证据；局部问题可独立成项。
代表帧归因只适用于该帧。逐帧函数核验不能代替完整归因。区分实测、估算、关联观察和未覆盖样本。
每项 reason 说明为何值得优先排查，limit 说明该判断的实际边界。"""

PAGE_PLAN = """
这是分批调查。previous 是上一页保留的候选和依据索引。结合本页与 previous，保留最有力的跨页问题、
{support}与反例，可替换或合并候选。每组最多五个代表编号，问题限六十字。
本页操作是局部样本，不能当作版本总量。D 编号只表示操作发现，不可当 F 证据引用。"""

PRIORITY = """
正文每项首引用的 topic 必须唯一。同一 topic 在各操作复现时合在一项，列出各自的 refs，优先写正差最大的操作和代表量值。
不要把同一问题拆成多个操作条目。不同等待对象在同一类下分别说明，不能合算或判为同一原因。
版本排序使用已读事实和 priority_basis，保留相反方向与缺口。负载和调用次数用 frame_mean，不把累计差写入结论。
已核实的新增丢帧归因可以支撑判断。操作净增、帧对数、覆盖范围或相关性本身不能当作归因。
逐个净增操作核对主要问题能否解释增量，不能用一个操作的增长抵扣另一个操作的缺口。多种问题可涉及同一帧，不相加。
若主要变化已充分说明净增，重复且幅度小的变化可暂缓，仍逐条记录处置。局部补充列 P3，不在总述重复。
独立的大幅变慢、关键反例和用户指定的问题要保留。最终由工作台按双侧物理帧去重核对覆盖，不能把统计覆盖写成因果证明。
同口径下核验跨执行与跨用例复现，不同操作、样本量不同的累计值不要直接加总。不得用跨操作覆盖替代实际差值。
多项竞争时，每项 reason 说明决定先后的丢帧影响差异，点明支持场景或缺口，不复述标题或笼统写证据充分。
总述先写首要变化。排序依据只写本项引用能支持的事实，跨场景判断要引用相应用例。"""


DECISIONS = """
checklist 每个 D 是一条独立的操作发现，使用相同证据也要分别处置。只能用该项 refs 所指的事实。
decision_scopes 或本项的 primary 和 sides 给出首证据口径及分侧编号。先核对函数、阶段和两侧记录。
有两侧观测不等于逐帧配对。若缺配对须指明缺什么，不能写成单侧缺测。不同机制的旁证不能代替该项。
按最终 items 的位置从 1 开始编号（不是 P 等级）。归入具体版本问题写对应位置，暂缓写 0。
每条说明具体机制、场景或证据限制。即使正文已引用相关事实也须单独作答。不得按整个操作统一处置。
decisions 格式为 [["D1",1,"相同阶段的直接证据"],["D2",0,"仅目标侧"]]。每个 D 恰好一次。"""


async def investigate(model, prompt, evidence, invoke, check):
    facts = evidence['facts']
    writer = model.bind(response_format={'type':'json_object'})
    context = {k:v for k,v in evidence.items() if k!='facts'}
    context['index'] = {ref:version_index_entry(f) for ref,f in facts.items()}
    index=context['index']
    catalog=evidence.get('catalog',{})
    single=catalog.get('single_version',False)
    from .attribution_review import COMPARISON_PRIORITY, EDITORIAL, IMPACT_PRIORITY
    planning=SINGLE_PLAN+IMPACT_PRIORITY if single else PLAN+'\n'+COMPARISON_PRIORITY+OPERATION_PRIORITY
    if catalog.get('coverage',{}).get('problem_directory_id'):
        planning+=' 操作的 problem_groups 是确定性分组样本。用相同 ID 寻找跨操作复现和反例，关注未归组观察。groups 只提出调查问题，不能重定成员。组可重叠，不能相加、推断共同根因或直接作版本差值。'
        if catalog.get('problem_statistics'):
            planning+=' problem_statistics 按组列报告分区内各侧的逻辑帧、来源、执行和操作数。补充组的 example_operation 是示例操作 ID。P95 仅统计有量测的帧。用覆盖范围查找代表和反例，不能据此计算发生率或配对增量。'
    page_prompt=planning+PAGE_PLAN.format(support='代表量测' if single else '直接配对、主要净增场景')
    priority=(SINGLE_PRIORITY+IMPACT_PRIORITY if single else COMPARISON_PRIORITY+OPERATION_PRIORITY+PRIORITY+'\n'+EDITORIAL)
    if catalog.get('supply_refs'):
        priority+=('本轮 facts 中的 supply_breakdown 必须与其他问题一起评定优先级，并在正文引用所有已读供给量测。'
                   '同应用同机制合并，保留反例。说明选核、限频来源及提频慢，分清目标侧估算与双侧差异。'
                   '总述只概括正文中的主要问题。复核遗漏时返回完整 revised，按新顺序核对 decisions。')
    decisions_prompt=DECISIONS if not single else """
checklist 中每条 D 操作发现都要独立处置，只用该条 refs 核对工作、阶段、帧和口径。
按终稿 items 位置从 1 开始，合并填对应位置，暂缓填 0，理由说明具体证据或缺口。
decisions 为三元组数组，每个元素依次是原 D 编号字符串、终稿位置整数、非空理由字符串。
每个 D 恰好一次。一个操作发现涉及多种机制、无法整体对应单一版本问题时，填 0 并说明缺口，不得漏项或一项多投。"""
    findings={item['decision_key']:dict(item,operation=group['operation'],**decision_scope(item,facts))
              for group in evidence['prior'] for item in group['findings']}
    leads={item['refs'][0] for item in findings.values()}
    plan_receipts=[]
    calls=0
    # Shared metrics are reading hints only. Native membership is never inferred from them.
    peers={}
    for measurement in evidence['shared_measurements']:
        refs=[r for batch in measurement['operation_refs'].values() for r in batch if r in leads]
        if len(refs)>1:
            for ref in refs:
                peers[ref]=refs

    async def ask(instruction, **payload):
        nonlocal calls
        check()
        calls+=1
        # As in the operation graph, keep index selection short. Reserve the
        # reasoning budget for review and respect an explicit endpoint policy.
        runnable = writer
        if (instruction.startswith(planning) or 'draft' in payload or 'edits' in payload or 'final' in payload) and model.model_name.startswith('deepseek-') and 'thinking' not in model.extra_body:
            runnable = writer.bind(extra_body=dict(model.extra_body,thinking={'type':'disabled'}))
        if byte_size(payload)>INPUT_BYTES:
            raise InvalidSummaryResponse('version model input exceeds page budget')
        message = await invoke(runnable,[SystemMessage(content=instruction),
            HumanMessage(content=json.dumps(payload,ensure_ascii=False,separators=(',',':')))])
        if message.response_metadata.get('finish_reason')=='length':
            raise InvalidSummaryResponse('version agent output truncated')
        answer = json.loads(message.content)
        if not isinstance(answer,dict):
            raise InvalidSummaryResponse('version agent expected a JSON object')
        return answer

    def references(refs):
        if not isinstance(refs,list) or not refs or any(not isinstance(r,str) or r not in facts for r in refs):
            raise InvalidSummaryResponse('version investigation requested unknown evidence')
        return list(dict.fromkeys(refs))

    async def plan(state):
        groups,selected=[],[]
        for page in planning_pages(context):
            paged=page is not context
            if paged:
                page['previous']=dict(groups=groups,index={r:index[r] for r in selected})
            groups=(await ask(page_prompt if paged else planning,**page)).get('groups')
            if not isinstance(groups,list) or not 1<=len(groups)<=6 or not all(
                    isinstance(g,dict) and isinstance(g.get('question'),str) for g in groups):
                raise InvalidSummaryResponse('version investigation requires problem groups')
            visible=set(selected).union(page['index'])
            # A single large operation may have its findings on a later page.
            visible.update(r for group in page['prior'] for item in group['findings'] for r in item['refs'])
            selected=[r for g in groups for r in references(g.get('refs'))]
            if not visible.issuperset(selected):
                raise InvalidSummaryResponse('version plan cited evidence outside this page')
            plan_receipts.append(dict(index=list(page['index']),bytes=byte_size(page),
                findings=[i['decision_key'] for group in page['prior'] for i in group['findings']],
                selected=selected.copy()))
        # Preserve the requested operations across pages, including gains and flat counts.
        distributions=[r for r,f in facts.items() if f.get('source')=='focus_distribution']
        if distributions or catalog.get('supply_refs'):
            selected=list(dict.fromkeys([*distributions,*selected,*catalog.get('supply_refs',())]))
        if len(plan_receipts)>1:
            # Subsequent turns see the retained cross-page candidates. All D
            # records are checked independently against the resulting decision.
            context.clear()
            context.update(index={r:index[r] for r in selected},
                           catalog=scoped_catalog(catalog,[facts[r]['operation'] for r in selected]))
            # Keep the operation's judgement alongside the selected measurements.
            # Other findings still receive a full, independent decision below.
            room=INPUT_BYTES//2-byte_size(context)-byte_size(groups)-128
            candidates=[]
            for item in findings.values():
                if not context['index'].keys().isdisjoint(item['refs']):
                    size=byte_size(item)+1
                    if size<=room:
                        candidates.append(item)
                        room-=size
            context['selected_findings']=candidates
        elif paged:
            context.clear()
            context.update(index=page['index'],prior=page['prior'],catalog=page['catalog'])
        selected.extend(peer for r in list(selected) for peer in peers.get(r,()))
        return dict(groups=groups,requested=list(dict.fromkeys(selected)))

    def select(requested, inspected, budget):
        refs=[]
        for ref in dict.fromkeys(requested):
            if ref in inspected:
                continue
            size=len(json.dumps(facts[ref],ensure_ascii=False).encode('utf8'))+16
            if size<=budget:
                refs.append(ref)
                budget-=size
        return refs

    def read(state):
        check()
        room=INPUT_BYTES-byte_size(context)-byte_size(state['groups'])-64
        budget=min(INPUT_BYTES//2,room)-sum(byte_size(facts[r])+len(r)+5 for r in state['inspected'])
        refs=select(state['requested'],state['inspected'],budget)
        inspected=state['inspected']+refs
        if not inspected:
            raise InvalidSummaryResponse('version investigation requested no evidence within budget')
        pending=[r for r in dict.fromkeys(state.get('pending',[])+state['requested']) if r not in inspected]
        return dict(inspected=inspected,pending=pending,rounds=state['rounds']+[refs])

    async def review(state):
        more = bool(state['rounds'][-1]) and len(state['rounds'])<3 and bool(context['index'].keys()-set(state['inspected']))
        instruction = prompt + priority + '\nindex 和 groups 仅用于检索。计划中的编号不一定已读，所有引用须在本轮 facts 中。' + (
            '\n仍有影响判断的盲点时，自主追加调阅尚未读取的证据，'
            '仅返回 {"read_refs":["F2"]}。证据充分就直接交稿。' if more else
            '\n核验结束，按已读事实直接交稿。')
        topics = {}
        for ref in state['inspected']:
            if topic := facts[ref].get('topic'):
                topics.setdefault(topic, []).append(ref)
        if repeated := [group for group in topics.values() if len(group)>1]:
            instruction += (f'\n以下每组编号共享 topic，组内至多一个编号可作为首引用：{repeated}。'
                            '同一主题跨操作写在一项内，保留各自场景与反例，不能合计不同范围的量值。'
                            '每项最多五个引用。首引用为 preanalysis_root 时用 mechanism。')
        result = await ask(instruction,**context,groups=state['groups'],
                           facts={r:facts[r] for r in state['inspected']})
        if more and 'read_refs' in result:
            return dict(requested=references(result['read_refs']))
        return dict(draft=result)

    async def audit(state):
        read_refs = state['inspected']
        # The draft may cite measurements seen only in the index. Use the
        # space freed by removing it to show their full records to the reviewer.
        draft=state['draft']
        citations=[draft.get('overview_refs'),*(i.get('refs') for i in draft.get('items',[]) if isinstance(i,dict))]
        cited=list(dict.fromkeys(r for refs in citations if isinstance(refs,list)
                                 for r in refs if isinstance(r,str)))
        prior_refs=[r for item in findings.values() for r in item['refs']]
        requested=[r for r in cited if r in facts]
        if 'prior' in context:
            requested.extend(item['refs'][0] for item in findings.values())
            requested.extend(prior_refs)
        requested.extend(state['pending'])
        background={k:v for k,v in context.items() if k!='index'}
        checklist={k:v['refs'] for k,v in findings.items()} if 'prior' in context and len(findings)<=32 else {}
        scopes={k:dict(primary=findings[k]['primary'],sides=findings[k]['sides'])
                for k in checklist if 'sides' in findings[k]}
        room=INPUT_BYTES-byte_size(background)-byte_size(draft)-byte_size(checklist)-byte_size(cited)-128
        room-=byte_size(scopes)+20
        room-=sum(byte_size(facts[r])+len(r)+5 for r in read_refs)
        extra=select(requested,read_refs,min(INPUT_BYTES//2,room))
        inspected=read_refs+extra
        unavailable=[r for r in cited if r not in inspected]
        checklist={k:refs for k,refs in checklist.items() if set(refs).issubset(inspected)}
        if scopes:
            background['decision_scopes']={k:v for k,v in scopes.items() if k in checklist}
        instruction=prompt+priority+("""
本轮独立复核 draft，重新比较各瓶颈的丢帧影响、覆盖范围、排序和遗漏。逐项检查所有引用和量值。
只允许引用本轮 facts。删除无依据的比较、因果和外推。核对反例、代表帧和多帧累计的范围。
如有 unavailable_refs、重要遗漏、错误或排序调整，revised 写完整修订稿，否则为 null。
按终稿顺序给出取舍。只返回 {"revised":null,"decisions":[]}。""" if single else """
本轮为独立遗漏复核。draft 是候选稿，先按净增分布、操作发现和反例自行检查，再决定是否保留。
逐项核实 draft 的 overview_refs 和每个问题的 refs。只有本轮 facts 中的编号可引用，包括标题、理由和反例里的量值。
总述有多个用例可核实时，从问题中选取不同用例的引用，按其共同点或差异概括，不能只引一个用例。
总述只写已核实的问题和涉及场景，缺少配对的特定用例单独在 limit 中点名。不可把局部缺口写成整个阶段都未配对。
若有 unavailable_refs，必须用 revised 修正。按场景、指标、阶段和样本范围核对，缺少可核实的量测就删去相应断言，禁止只凭数值匹配。
faster_total 只表示该范围内变快样本的累计差，不能替代整组差值。反例也要引相应事实。
逐组检查 checklist 的操作证据，尤其是只出现在部分用例、但对应主要净增场景的配对问题。
同一行是同口径候选。直接配对的同类问题必须核实其他用例，包括净增持平的对照用例。
优先引用同一机制不同用例的事实，不能在一条问题中嵌入不同阶段独立的量值。
不要把共同出现写成因果。回调前的墙钟耗时不能表述为等待。重叠结论合并，反例用于限制结论。
不沿用草稿顺序。对前两项逐级比较，核对各自直接支持来自哪些净增用例，检查排序依据能否区分两项。
若需重排，同步修改总述、优先级和理由，按终稿位置重新填写 decisions。
若漏掉重要问题、优先级不合理或无证据，revised 给出修正后的完整版本 JSON，否则为 null。
只返回 {"revised":null,"decisions":[]}。不得因需要交代处置而把所有发现堆入正文。""")+decisions_prompt
        if any('resource_context' in op for op in catalog.get('operations',{}).values()):
            instruction += '\n只把已读事实支持的明显资源瓶颈或局部劣化写入相关问题，解释对操作的影响和反例。resource_context 仅作背景，不能单独归因。不要罗列覆盖率和指标，证据不足时不排除资源问题或宣称优化收益。'
        if not single and any('criterion' in q for op in catalog.get('operations',{}).values() for q in op.get('focus_questions',())):
            instruction+=("""
按 catalog.operations 的 focus_questions 逐项核对 criterion、预期信号与反例。核查总述有无遗漏用户明确要求的改善、持平和反向操作。
若与操作同范围量测方向相反、遗漏关键反例或把假设当成收益，在 revised 中直接修订相关总述或发现。只引用本轮已读 facts。
缺触发、归属或体验证据时，在对应结论中说清缺口。补查相邻操作只作线索，不能计入原操作的净变化。""")
        if isinstance(draft.get('items'),list):
            primaries={}
            for number,item in enumerate(draft['items'],1):
                if isinstance(item,dict) and isinstance(item.get('refs'),list) and item['refs']:
                    ref=item['refs'][0]
                    if isinstance(ref,str) and (topic:=facts.get(ref,{}).get('topic')):
                        primaries.setdefault(topic,[]).append((number,ref))
            repeated=[positions for positions in primaries.values() if len(positions)>1]
            if repeated:
                instruction+=f'草稿中这些条目首证据 topic 重复（条目序号、首引用）{repeated}。每组只能保留一条，必须在 revised 中按主题归并，核对操作差距、引用和终稿编号。'
        if single and checklist:
            instruction+=f'本轮 decisions 必须逐一覆盖 {list(checklist)}，共 {len(checklist)} 条。'
        review=await ask(instruction,**background,draft=draft,checklist=checklist,unavailable_refs=unavailable,
                         facts={r:facts[r] for r in inspected})
        result=review.get('revised') or state['draft']
        if not isinstance(result,dict) or not isinstance(result.get('items'),list):
            raise InvalidSummaryResponse('version audit requires final issues')
        decisions={}
        conflicts=[]
        def record(reply, batch):
            # Neither shared evidence nor a citation in the final answer
            # implies a decision about another finding.
            seen=set()
            for row in reply.get('decisions') or []:
                if not isinstance(row,list) or len(row)!=3:
                    continue
                key,issue,reason=row
                if not isinstance(key,str) or key not in batch:
                    continue
                if key in seen:
                    decisions.pop(key,None)
                    continue
                seen.add(key)
                if (type(issue)!=int or not 0<=issue<=len(result['items']) or
                        not isinstance(reason,str) or not reason.strip()):
                    continue
                item=findings[key]
                sides=item.get('sides',{})
                if (('baseline' in sides and re.search(r'(?<!不)(?:仅有?|只有)目标侧',reason)) or
                        ('target' in sides and re.search(r'(?<!不)(?:仅有?|只有)基线侧',reason))):
                    conflicts.append(dict(decision_key=key,reason=reason,sides=sides))
                    continue
                decisions[key]=dict(decision_key=key,review_id=item['review_id'],refs=item['refs'],
                                    decision='merged' if issue else 'deferred',issue=issue,reason=reason.strip())
        record(review,checklist)
        pending={k:v for k,v in findings.items() if k not in decisions}
        pages=[]
        decision_error=None
        final=dict(overview=result.get('overview'),items=result['items'])
        for batch,details in decision_pages(pending,facts,INPUT_BYTES-byte_size(final)-128):
            try:
                reply=await ask('只核实 checklist 中各项与 final 的关系，不重写版本结论。'
                                '返回 JSON {"decisions":[]}。'+decisions_prompt+
                                (f'单版本复核必须严格使用原编号 {list(batch)}，共 {len(batch)} 条。' if single else ''),
                                final=final,checklist=batch,facts=details)
            except Exception as error:
                if getattr(error,'status_code',None)!=402:
                    raise
                check()
                decision_error=dict(status_code=402,findings=list(batch))
                break
            record(reply,batch)
            pages.append(dict(findings=list(batch),read=list(details)))
        unresolved=[k for k in findings if k not in decisions]
        result['_version_run'] = dict(framework='langgraph',groups=state['groups'],
            planning_pages=plan_receipts,
            evidence_reads=[batch for batch in [*state['rounds'],extra] if batch],model_turns=calls,
            audit=dict(revised=bool(review.get('revised')),leads=list(findings),additional_refs=extra,
                       draft_order=[dict(priority=i.get('priority'),refs=i.get('refs'))
                                    for i in draft.get('items',[]) if isinstance(i,dict)],
                       draft_refs_read=[r for r in cited if r in extra],unavailable_draft_refs=unavailable,
                       decision_pages=pages,side_conflicts=conflicts,decision_error=decision_error,
                       unresolved=unresolved,dispositions=list(decisions.values())))
        return dict(answer=result)

    from .operation_summary import _finding_issues, _quantities, unbound_quantities, version_repair_values

    async def review_quantities(answer,seen,operations,applied):
        run=answer['_version_run']
        # A rewritten issue can drop a citation or introduce an unsupported amount
        # after the first field review. Check the actual publication text once.
        quantity_edits={}
        for i,item in enumerate(answer['items'],1):
            if f'{i}.issue' not in applied:
                continue
            refs=item['refs']
            bound=[seen[r] for r in refs]
            frames={(f['operation'],f['observation_id']) for f in bound
                    if f.get('side')=='target' and f.get('observation_id')}
            for field in ('title','text','reason','limit'):
                value=item.get(field)
                if not isinstance(value,str):
                    continue
                missing=unbound_quantities(value,bound,None if field=='text' else operations,version=True)
                if not missing:
                    continue
                # Only inspected evidence for the same operation and target observation
                # is eligible. A matching number never creates a citation by itself.
                candidates=[r for r,f in seen.items() if r not in refs and f.get('scope')=='paired_frame'
                            and (f['operation'],f.get('target_frame')) in frames
                            and not unbound_quantities(value,[*bound,f],version=True)]
                quantity_edits[f'{i}.{field}']=dict(original=value,refs=refs,candidates=candidates,
                    unsupported=sorted(missing),preserve=version_repair_values(value,bound,missing)[0])
        if not quantity_edits:
            return set()
        run['model_turns']+=1
        review=run['audit']['quantity_review']=dict(requested=list(quantity_edits),applied=[])
        try:
            fixes=await ask('只修正 quantity_edits 中的字段。依据各自 refs 核对场景、机制、统计口径与数值。'
                '仅当 candidates 中同操作同帧证据确实支持原判断时才可用 add_refs 追加编号，数值相同不够。'
                '否则删除无依据的数字和推论，保留 preserve 中的已核实量值。不得新增判断。'
                '按原字段名返回 JSON，每项格式为 {"text":"修订后的完整短句","add_refs":[]}。',
                quantity_edits=quantity_edits,
                facts={r:seen[r] for edit in quantity_edits.values() for r in edit['refs']+edit['candidates']})
        except Exception as error:
            if (not isinstance(error,(InvalidSummaryResponse,json.JSONDecodeError))
                    and not transient_model_error(error) and getattr(error,'status_code',None)!=402):
                raise
            check()
            review['error']=type(error).__name__
            fixes={}
        for key,edit in quantity_edits.items():
            position,field=key.split('.')
            item=answer['items'][int(position)-1]
            fix=fixes.get(key)
            if not isinstance(fix,dict):
                continue
            text=fix.get('text')
            extra=fix.get('add_refs',[])
            if not (isinstance(text,str) and text.strip() and len(text)<=190 and isinstance(extra,list)
                    and all(r in edit['candidates'] for r in extra)):
                continue
            refs=list(dict.fromkeys(item['refs']+extra))
            bound=[seen[r] for r in refs]
            if (len(refs)>5 or unbound_quantities(text,bound,None if field=='text' else operations,version=True)
                    or not _quantities(' '.join(edit['preserve']))<=_quantities(text)
                    or field=='text' and version_repair_values(text,bound,set())[1]):
                continue
            item[field]=text.strip()
            item['refs']=refs
            review['applied'].append(key)
        return set(quantity_edits)-set(review['applied'])

    async def reconcile(state):
        answer=state['answer']
        run=answer['_version_run']
        if run['audit']['decision_error']:
            return {}
        seen={r:facts[r] for batch in run['evidence_reads'] for r in batch}
        operations=evidence.get('catalog',{}).get('operations')
        pairing_gaps=('未配对','无配对','缺少配对','没有配对')
        edits={}
        fields={}
        # The reviewer may still split a topic by operation. Request one joint
        # correction, retaining the first (highest priority) issue's position.
        topics={}
        for i,item in enumerate(answer['items'],1):
            refs=item.get('refs')
            if isinstance(refs,list) and refs and isinstance(refs[0],str) and (topic:=seen.get(refs[0],{}).get('topic')):
                topics.setdefault(topic,[]).append(i)
        merged={}
        for group in topics.values():
            if len(group)<2:
                continue
            members=[answer['items'][i-1] for i in group]
            refs=list(dict.fromkeys(r for item in members for r in item['refs']))
            if not all(r in seen for r in refs):
                continue
            key=f'{group[0]}.issue'
            edits[key]=dict(original=members,refs=refs,scope_issue='同主题多条，归并为一条；保留每项首引用及跨操作反例。')
            fields[key]=(members[0],'issue',[seen[r] for r in refs],operations)
            merged.update(dict.fromkeys(group,group[0]))
        for i,item in enumerate([answer,*answer.get('items',[])]):
            if i in merged:
                continue
            refs=item.get('refs' if i else 'overview_refs')
            if not isinstance(refs,list) or not refs or not all(isinstance(r,str) and r in seen for r in refs):
                continue
            bound=[facts[r] for r in refs]
            issues = list(_finding_issues(item['claim'], item.get('title',''), item.get('text',''),
                                         refs, bound[0], version=True)) if i and 'claim' in item else []
            if i and len(item.get('text') or '') > 190:
                issues.append('正文超长，只保留一个有代表性的场景和一组量测。')
            if issues:
                key=f'{i}.issue'
                edits[key]=dict(original=item,refs=refs,scope_issue=issues)
                fields[key]=(item,'issue',bound,operations)
                continue
            for field in (('title','text','reason','limit') if i else ('overview',)):
                value=item.get(field)
                if not isinstance(value,str):
                    continue
                context=operations if field in ('title','reason','limit') else None
                missing=unbound_quantities(value,bound,context,version=True)
                preserve,incomplete=version_repair_values(value,bound,missing) if field=='text' else ([],False)
                scope_conflict=(field=='overview' and any(term in value for term in pairing_gaps)
                    and all(f.get('milestone_scope') in ('target_only_jank','shared_jank') or
                            f.get('scope')=='paired_frame' or
                            f.get('mechanism','').startswith('frame-cpu-unique-point:') for f in bound))
                if missing or scope_conflict or incomplete:
                    key=f'{i}.{field}'
                    edits[key]=dict(original=value,unsupported=sorted(missing),refs=refs)
                    if preserve:
                        edits[key]['preserve']=preserve
                    if incomplete:
                        edits[key]['scope_issue']='同点位 CPU 代表样本只写了一侧，按 example 补齐目标与基线。'
                    if scope_conflict:
                        edits[key]['scope_issue']='总述所引均为配对量测。只概括已证实的变化，不推断其他样本的配对情况。'
                    fields[key]=(item,field,bound,context)
        # Only the model can change the meaning of the overview and its sources.
        # Keep the source pool confined to inspected, published issue citations.
        original=answer.get('overview_refs')
        cited=[r for r in original if isinstance(r,str) and r in seen] if isinstance(original,list) else []
        overview=answer.get('overview')
        if cited and isinstance(overview,str):
            quantities=_quantities(overview)
            if any(quantities & _quantities(issue['text']) for issue in answer['items']
                   if isinstance(issue.get('text'),str)):
                edits.setdefault('0.overview',dict(original=overview,refs=cited))
                fields['0.overview']=(answer,'overview',[seen[r] for r in cited],None)
        gap=version_overview_gap(seen,cited,operations)
        if gap:
            pool={}
            for issue in answer['items']:
                if isinstance(issue,dict) and isinstance(issue.get('refs'),list):
                    for ref in issue['refs']:
                        if isinstance(ref,str) and ref in seen:
                            label=seen[ref]['operation']
                            op=(operations or {}).get(label,{})
                            pool[ref]=dict(operation=label,app=op.get('app'),case=op.get('case'))
            if not version_overview_gap(seen,pool,operations):
                edits['0.overview']=dict(original=answer.get('overview'),refs=list(pool),
                    candidates=pool,scope_issue=gap)
                fields['0.overview']=(answer,'overview',[],None)
        if '0.overview' in edits:
            edits['0.overview']['instruction']='总述只写定性结论，数值留在各项正文，保留证据范围和不确定性。'
        if not edits:
            return {}
        # Unresolved edits block publication. Keep the draft for validation only.
        run['model_turns']+=1
        receipt=run['audit']['field_review']=dict(requested=list(edits),applied=[])
        if gap and 'candidates' in edits.get('0.overview',{}):
            receipt['overview_sources']=dict(before=cited,candidates=list(pool))
        try:
            scope_rule=('单版本只写实测瓶颈，区分代表帧和累计值，不推断版本变化。' if single else
                'observed_frame_series 只能作局部观察，不能拼接成配对差。'
                '同点位 CPU 优先写 example.baseline_cpu 和 example.target_cpu，两侧同时保留，同一对的差值见 example.difference。'
                '不新增配对缺口。')
            patch=await ask('仅修订 edits 中列出的字段。每项只用自己 refs 中的 facts，按 scope_issue 修正范围，删除无引用的数值和依赖它的判断，'
                'preserve 中的量值必须逐个保留原精度、单位和对应场景。'+scope_rule+
                '总述用一句简短中文，不列数字或编号。'
                '保留原意和证据边界。不得替换成其他样本的数字或增加新结论。'
                'reason 和 limit 只写定性短句，不写数字。每个键都必须返回，不能漏掉单独的字段。'
                f'返回扁平 JSON 对象，键必须逐字使用 {list(edits)}，每个值为该字段修订后的完整短句。'
                '对于 N.issue，返回含 title、text、reason、limit、claim、refs 的完整对象。保持首引用和问题不变，'
                '若 original 为数组，按首项的优先级合成一项，保留各项首引用，不跨场景合计。'
                'N.issue 的 text 必须压缩到 90 字以内，只举一个操作的一组数据，其他操作用一句话交代趋势与反例。'
                '禁止拼接原文、逐操作列数或列多个代表帧，明细表会展示各操作数据。title、reason、limit 各不超过 35 字。'
                '只从原引用选至多五条，删去未保留引用对应的描述。root、preanalysis_root、paired_lock 用 mechanism，'
                'measurement、operation_measurement 用 measurement，正文写明首证据的 metric 原名。'
                '若 0.overview 有 candidates，该字段必须返回 {"text":"一句总述","refs":["F1","F2"]}。'
                '只从 candidates 选不同操作、不同用例的直接依据，并依此改写总述。可概括差异，不能强行归因。'
                '若无法跨用例核实，省略该键，切勿拼凑引用。',
                edits=edits,facts={r:facts[r] for edit in edits.values() for r in edit['refs']})
        except Exception as error:
            if not transient_model_error(error) and getattr(error,'status_code',None)!=402:
                raise
            check()
            receipt['error']=type(error).__name__
            if status:=getattr(error,'status_code',None):
                receipt['status_code']=status
            return dict(answer=answer)
        for key,(item,field,bound,context) in fields.items():
            text=patch.get(key)
            if field=='issue':
                if not isinstance(text,dict):
                    continue
                refs=text.get('refs')
                original=edits[key]['original']
                if not (isinstance(refs,list) and refs and refs[0]==item['refs'][0]
                        and all(ref in edits[key]['refs'] for ref in refs)
                        and (not isinstance(original,list) or all(part['refs'][0] in refs for part in original))):
                    continue
                # The final validator checks the replacement against the reduced citation set.
                item.update({k:text[k] for k in ('title','text','reason','limit','claim','refs') if k in text})
                receipt['applied'].append(key)
                continue
            if 'candidates' in edits[key]:
                if not isinstance(text,dict):
                    continue
                refs=text.get('refs')
                if (not isinstance(refs,list) or not all(isinstance(r,str) and r in pool for r in refs)
                        or len(set(refs))!=len(refs) or version_overview_gap(seen,refs,operations)):
                    continue
                bound=[seen[r] for r in refs]
                text=text.get('text')
            if (isinstance(text,str) and text.strip() and len(text)<=(145 if field=='overview' else 190)
                    and not (field=='overview' and any(term in text for term in pairing_gaps))
                    and not unbound_quantities(text,bound,context,version=True)):
                if field=='text':
                    required=_quantities(' '.join(edits[key].get('preserve',())))
                    if not required<=_quantities(text) or version_repair_values(text,bound,set())[1]:
                        receipt.setdefault('rejected',{})[key]='incomplete_measurement'
                        continue
                item[field]=text.strip()
                if 'candidates' in edits[key]:
                    item['overview_refs']=refs
                    receipt['overview_sources']['after']=refs
                receipt['applied'].append(key)
        # Never renumber a disposition onto a different finding. Unverified
        # findings stay in the audit, outside the published evidence bindings.
        failed={key for key,edit in edits.items() if edit.get('unsupported') and key not in receipt['applied']}
        failed.update(await review_quantities(answer,seen,operations,receipt['applied']))
        excluded={int(key.split('.')[0]) for key in failed}
        if merged and all(f'{i}.issue' in receipt['applied'] for i in set(merged.values())):
            receipt['merged_into']=merged
        else:
            merged={}
        if excluded and 0 not in excluded and any(merged.get(i,i) not in excluded for i in range(1,len(answer['items'])+1)):
            receipt['excluded_fields']=sorted(failed)
            run['audit']['excluded_issues']=sorted(excluded)
        else:
            excluded=set()
        if merged or excluded:
            kept={i:item for i,item in enumerate(answer['items'],1) if merged.get(i,i)==i and i not in excluded}
            positions={old:new for new,old in enumerate(kept,1)}
            retained=[]
            for decision in run['audit']['dispositions']:
                old=decision['issue']
                index=merged.get(old,old)
                if index in excluded:
                    run['audit']['unresolved'].append(decision['decision_key'])
                    continue
                if old:
                    decision['issue']=positions[index]
                retained.append(decision)
            run['audit']['dispositions']=retained
            answer['items']=list(kept.values())
        return dict(answer=answer)

    graph = StateGraph(Review)
    graph.add_node('plan',plan)
    graph.add_node('read',read)
    graph.add_node('review',review)
    graph.add_node('audit',audit)
    graph.add_node('reconcile',reconcile)
    graph.add_edge(START,'plan')
    graph.add_edge('plan','read')
    graph.add_edge('read','review')
    graph.add_conditional_edges('review',lambda s:'audit' if 'draft' in s else 'read')
    graph.add_edge('audit','reconcile')
    graph.add_edge('reconcile',END)
    state=await graph.compile().ainvoke(dict(inspected=[],rounds=[]))
    return state['answer']
