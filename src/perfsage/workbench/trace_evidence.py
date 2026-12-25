"""Turn-local projection of returned Trace measurements. Never opens raw sources."""
import re
from typing import Literal, get_args

from .. import native_unit
from .contracts import WorkbenchError
from .frame_lock_answer import _milliseconds

STATES = ('running_ns', 'runnable_ns', 'sleep_ns', 'blocked_ns', 'io_wait_ns')
GroupField = Literal['test_case','operation','primary_cause','metric_kind','observed_calls','source_id','thread_id']
TOKEN = re.compile(r'\{\{M(\d+)\}\}')
VSYNC = re.compile(r'(?<![A-Za-z])vsync(?:_id)?["\s:=：#]*(\d+)', re.I)


class TraceEvidence:
    def __init__(self):
        self.rows = {}
        self.lines = {}
        self.quick = {}
        self.quick_refs = {}
        self.deep_tokens = set()
        self.windows = {}
        self.quantities = {}
        self.candidates = {}
        self.pages = {}
        self.regrouped = set()
        self.scans = {}
        self.relations = {}
        self.report_sides = {}
        self.missed_selection = False
        self.matches = {}
        self.measured_frames = {}
        self.brief_refs = {}
        self.frame_set_skips = {}
        self.timelines = {}

    def note_frame(self, oid, ref, window, brief):
        """Keep only verified projections of the selected full-frame queries."""
        if oid not in self.measured_frames:
            self.measured_frames[oid]=dict(window,ref=ref,calls={},**{k:brief[k] for k in
                ('frame_tid','label','application','test_case','operation')})
        row=self.measured_frames[oid]
        tid=window['thread_id']
        if tid==row['frame_tid'] and brief.get('wake'):
            row['wake']=brief['wake']
        for name,ns in brief.get('calls',{}).items():
            if name==f"DrawFrames {window['vsync_id']}":name='DrawFrames'
            row['calls'].setdefault(tid,{})[name]=ns

    def frame_brief(self, observation_ids, calls):
        """One row per user-facing phase. Only compare like scopes, never certify a pair."""
        if not 1<=len(observation_ids)<=2 or len(calls)>6 or any(i not in self.measured_frames for i in observation_ids):
            return dict(status='invalid_selection',message='选择本轮已查整帧的一至两个样本和至多六个调用。')
        rows=[self.measured_frames[i] for i in observation_ids]
        pair=len(rows)==2
        if pair and (rows[0]['source_id']==rows[1]['source_id'] or any(rows[0][k]!=rows[1][k] or not rows[0][k]
                    for k in ('platform','application','test_case','operation'))):
            return dict(status='different_scope',message='独立样本应为相同平台、应用、用例和操作的不同来源。')
        # Preserve the measured rendering interval alongside selected submission
        # details. Otherwise a child duration can be mistaken for the entire draw.
        if 'DrawFrames' not in calls and any('wake' in row and
                'DrawFrames' in row['calls'].get(row['wake'][1],{}) for row in rows):
            calls=[*calls,'DrawFrames']
        labels=[]
        values=[]
        for row in rows:
            tid=row['frame_tid']
            wait,waker=row.get('wake',(None,None))
            label=row['label'] or ('目标侧' if row['side']=='target' else '基线侧')
            labels.append(f"{label} VSync {row['vsync_id']} · TID {tid}"+(f" → 唤醒者 {waker}" if waker else '')+f" [{row['ref']}]")
            stage={'整帧':row['end_ns']-row['start_ns']}
            if wait is not None:stage['最长可见等待']=wait
            for worker,role in [(tid,'帧线程'),(waker,'唤醒线程')]:
                measured=row['calls'].get(worker,{})
                for name in calls:
                    if name in measured:
                        stage[role+' '+re.sub(r'\[(\d+)\]',r'【\1】',name)]=measured[name]
            values.append(stage)
        if not any(len(v)>1 for v in values):
            return dict(status='missing_stages',message='尚无所选调用的完整切片或等待。用 query_trace 查整帧，返回 name 或 waker_tid。')
        names=list(dict.fromkeys(k for v in values for k in v))
        case=rows[0]['test_case'] or rows[0]['operation'] or rows[0]['application']
        lines=['Trace 快查实测，'+(re.sub(r'\[(\d+)\]',r'【\1】',case)+'\n' if case else '')+'；'.join(labels)]
        if not pair and rows[0]['ref'] in self.timelines:
            lines.insert(0,self.timelines[rows[0]['ref']]+'\n')
        if pair:
            samples=[dict(dimension=dict(stage=name),side=side,id=row['ref'],ns=entry.get(name))
                     for name in names for row,entry,side in zip(rows,values,('baseline','target'))]
            receipt=native_unit.execute(dict(schema='native-operation-evidence-comparison-request/1',
                                             frame_samples=samples,contrast_axes=[]))
            deltas={item['dimension']['stage']:item.get('delta_ns') for item in receipt['metrics']}
            lines.extend([f"| 阶段（ms） | {rows[0]['vsync_id']} | {rows[1]['vsync_id']} | 后者减前者 |",'|---|---:|---:|---:|'])
            for name in names:
                delta=deltas[name]
                a,b=(f'{v[name]/1e6:.3f}' if name in v else '缺测' for v in values)
                d=f'{delta/1e6:+.3f}' if delta is not None else '—'
                lines.append(f'| {name} | {a} | {b} | {d} |')
            lines.append('独立样本，非配对差值。采集标签不能证明安装版本。')
        else:
            lines.extend(f'{name} {_milliseconds(ns)}' for name,ns in values[0].items())
        lines.append('调用取可见完整单次最大值，嵌套阶段不能相加。')
        text='\n'.join(lines)
        token=self.measurement(text)
        self.brief_refs[token]={r['ref'] for r in rows}
        return dict(summary=text,brief_token=token)

    def startup_timeline(self, ref, window, startup):
        points=startup.get('points',[])
        if not any(p['kind'] not in ('frame_start','frame_end') for p in points):
            return {}
        names={'preceding_up':'系统上报抬手（时间关联）','icon':'桌面发起应用启动','bind':'应用初始化',
               'ability_start':'Ability 启动','first_frame_report':'系统上报首帧',
               'frame_start':'选帧开始','frame_end':'选帧结束','completed-cold':'系统确认冷启动完成',
               'completed-hot':'系统确认热启动完成','completed-warm':'系统确认温启动完成'}
        kinds=[p['kind'] for p in points]
        if len(set(kinds))!=len(points) or sum(k.startswith('completed-') for k in kinds)>1:
            return dict(note='窗口内有多组启动点，无法唯一绑定本次启动。')
        origin=points[0]['timestamp_ns']
        lines=[f"启动时间线 · VSync {window['vsync_id']} [{ref}]",
               '| 事件 | 原始时钟（秒） | 距首个点（ms） |','|---|---:|---:|']
        for point in points:
            t=point['timestamp_ns']
            lines.append(f"| {names[point['kind']]} | {t/1e9:.6f} | {(t-origin)/1e6:.3f} |")
        if not ('preceding_up' in kinds and kinds[-1].startswith('completed-')):
            lines.append('仅列可见阶段，无法确认从抬手到系统确认完成的总耗时。')
        text='\n'.join(lines)
        self.timelines[ref]=text
        return dict(timeline=text,timeline_token=self.measurement(text))

    def note_scan(self, tool, result, elapsed):
        """Keep the latest receipts per scan type, including outstanding pages."""
        distribution = result['distribution']
        if not distribution.get('measurements'):
            return
        more='next_page' if result.get('next_page') else ''
        if tool=='scan_difference_scope' and any(g['measurements'].get('next_offset') is not None for g in result['groups']):
            more='组内 next_offset'
        self.scans[tool] = dict(varying=distribution['varying_fields'], contrasts=distribution['contrast_fields'],
                                more=more,gaps=len(result.get('gaps',())),elapsed=elapsed)

    def pending_contrasts(self):
        return sorted({field for scan in self.scans.values() for field in scan['contrasts']})

    def sampling_review(self, draft='', sources=(), question='', *, preanalysis=()):
        refs={int(n) for n in re.findall(r'\[(\d+)\]',draft)}
        if preanalysis and re.search(r'(?:可以|足以|完全|已能|已经)排除|(?:并非|不是).{0,16}(?:主因|原因|导致|引起)|'
                                     r'(?:主因|原因)(?:并非|不是)|(?:预分析|原结论|归因).{0,8}(?:错误|不成立|有误)',draft):
            return ('请复核排除判断。核对所选帧同一线程、同一时间段和同一指标，必要时补查关联线程。'
                    '有直接反证就保留并引用。只有局部未命中或其他耗时更长时，写明查到的补充因素和仍无法核实的部分，勿据此排除原有机制。')
        if self.brief_refs and re.search(r'而不是[^。\n]{0,16}(?:锁|等 CPU)|(?:不能归因于|(?:可以|完全|足以)排除)[^。\n]{0,12}(?:锁|调度)',draft):
            return ('复核排除性结论。最长调用和直接唤醒者只能说明可见的耗时路径，不能排除其他时段的锁竞争或调度等待。'
                    '保留已核实的主阶段和 brief_token，删去无独立证据的排除判断。')
        if self.brief_refs and len(TOKEN.sub('',draft).strip())>240 and any(t in draft for t in self.brief_refs):
            return '摘要已有实测表。用两句以内保留判断、依据及限定，后接一次 brief_token，删除重复的分项和编号。'
        if (re.search(r'没有发生|未发生|没发生|从未发生|并未发生|可以排除|完全排除|足以排除',draft)
                and any('可见记录中没有命中' in line for line in self.lines)):
            return ('核对否定结论的覆盖范围。空结果仅表示所查线程、时间窗和条件下未命中，'
                    '不得据此断言整个进程没有发生该事件或排除它的影响。简述已查范围和仍不可见的部分。')
        if (self.quick_refs and TOKEN.search(draft) and not re.search(r'[a-zA-Z一-龥]',TOKEN.sub('',draft))
                and re.search(r'是否(?:为|是)?同一|同一个[^。，？]{0,10}[吗么？?]|相同吗|一致吗|相比|区别|为什么|能否|能.{0,5}(?:确认|证明|判断)',question)):
            return ('草稿只有量测，尚未回答用户要求的判断。核对各子问题，比较时分别补查双方，'
                    '保留相关实测占位符，另用一句话说明判断及依据，未知之处明确说明。')
        # Ask for a scoped explanation, never manufacture a cause when the investigation is incomplete.
        if re.search(r'直接归因于|同属.{0,8}线程池|确实主要由',draft) and any(
                s['reference'] in refs and s['text'].startswith(('帧内根因｜','依赖线程调度｜')) for s in sources):
            return ('请核对归因强度。保留主要竞争线程和实测时长，时间重叠只能支持竞争解释。'
                    '名称不能证明线程池归属；唤醒关联不能证明持锁或解释全部等待。直接给出修正后的回答。')
        if re.search(r'原因(?:仍然|仍|尚|目前)?(?:未知|不明)|无法(?:判断|确定|确认).*原因',draft):
            for source in sources:
                if source['reference'] in refs and source['text'].startswith(('帧内根因｜','依赖线程调度｜')):
                    return (f"复核报告 [{source['reference']}] 中所问对象的直接证据。先解释已观测到的机制、"
                            "主要贡献者和各自时长，再明确哪一步没有记录。不要把更深层的未知写成整个原因未知。"
                            "如果记录确实不足以解释，保留未知并指出具体缺口。")
        for source in sources:
            if source['reference'] in refs or not source['text'].startswith('依赖线程调度｜'):
                continue
            for name,tid in re.findall(r'^(.+?)（TID (\d+)）',source['text'],re.M):
                # A pool name can omit its numeric suffix. Never match a different numbered worker.
                pool=re.sub(r'-\d+$','',name)
                if ((pool and pool!='线程' and re.search(re.escape(pool)+r'(?![\w-])',question,re.I|re.ASCII))
                        or (name!='线程' and re.search(re.escape(name)+r'(?![\w-])',question,re.I|re.ASCII))
                        or re.search(rf'\bTID\s*{tid}(?!\d)',question,re.I|re.ASCII)):
                    return (f"用户点名的线程在报告 [{source['reference']}] 有独立调度记录。"
                            "核对所问线程和区间，先解释它等 CPU 时的同核占用。帧线程快查无法替代。"
                            "保留已证实的调度延迟，持锁身份另述。")
        if not self.matches and not self.rows and any(
                s['reference'] in refs and re.search('同一?帧|配对|帧对',s['text']) for s in sources):
            return ('草稿涉及帧对应。总结里的帧对可能只是低分参考。若判断依赖已确认对应，'
                    '可从报告选帧后用只读 read_frame_match 核实等级。无法确认就按报告示例表述，'
                    '不能用它证明同一工作变慢。')
        if self.regrouped:
            return ''
        if axes:=self.pending_contrasts():
            return ('已量测窗口有多种条件且有重复样本 '+', '.join(axes)+'。检查固定其中一项后解释是否仍成立。'
                    '若结论依赖该比较，可调用 summarize_trace_samples 或自选其他反证。')
        anchors=set(self.quick).union(r['reference'] for r in self.rows.values())
        if len(anchors)==1 and (self.missed_selection or len(self.candidates)>1):
            return ('目前只核实了一个报告锚点。若草稿在判断多次表现、整体差异或原因普遍性，'
                    '检查有无独立样本支持。累计值和一个示例无法确定分布。若补查能改变判断，'
                    '可放宽未命中的筛选条件、选择其他样本检验；没有证据就收窄结论。')
        return ''

    def decision_context(self, seconds=None):
        """Only turn-local visibility and available actions. The model chooses the comparison."""
        if not self.pages and not self.rows and not self.quick:
            return ('当前尚无已选窗口。若用户只要既有事实或限定只读报告，按报告作答。'
                    '解释机制、跨样本规律或检验假设时，先找一个同样符合当前材料的不同解释。'
                    '若报告只有累计值或示例，且可用实测区分解释，主动选取能改变判断的对照并实测。'
                    '不将首因计数当作问题全量，不从相关性推断责任归属或排除替代解释。')
        context = f'本轮候选 {len(self.candidates)} 个，快查选帧引用 {len(self.quick)} 个。'
        if self.missed_selection:
            context+='之前有筛选未命中，不能据此判断样本不存在。可减少筛选条件后再按候选内容选择。'
        if self.matches:
            context+=f'已核对 {len(self.matches)} 个选帧，仅 {sum(g=="confirmed" for g in self.matches.values())} 个确认对应，兜底候选只作参考。'
        if self.pages:
            context+='已读范围（候选数，页间可能重叠）'+ '、'.join(f'{k}={n}' for k,n in self.pages.items())+'。'
        if not self.rows:
            return context+('单个热点只能说明该样本。比较可选条件相近而结果不同的窗口，兼顾非极端和反例。'
                            '若同一范围需要状态和点位，可同轮并列调用，合并读取。可先用少量有区分力的样本，依据结果再扩样，'
                            '需要分布或全量时用 scope_ids 批查。')
        context+=f'批查已返回 {len({r["observation_id"] for r in self.rows.values()})} 个不同编号。'
        for tool,scan in self.scans.items():
            context+=f"{tool} 最近一页耗时 {scan['elapsed']:.1f} 秒，可变维度及已知取值数 {scan['varying']}。"
            if scan['more']:
                context+=f"该次选样还有未读页，若需覆盖请用 {scan['more']} 续读。"
            if scan['gaps']:
                context+=f"该页另有 {scan['gaps']} 个窗口不可用。"
            if seconds is not None and scan['elapsed']>seconds:
                context+='同规模新查询可能超时，优先重分组或缩小范围。'
        for side,title in [('target','目标'),('baseline','基线')]:
            rows=[r for r in self.rows.values() if r['side']==side]
            if rows:
                covered={}
                for r in rows:
                    ids=covered.setdefault(r['function'] or '调度',set())
                    if r.get('complete'):
                        ids.add(r['observation_id'])
                context+=f"{title}侧已返回 {len({r['observation_id'] for r in rows})} 窗，各项完整窗数 "+'、'.join(
                    f'{key}={len(ids)}' for key,ids in covered.items())+'。'
        if self.regrouped:
            context+='已尝试分组 '+ '、'.join(sorted(self.regrouped))+'。核对各组完整样本和缺测。按组名逐项对照量测方向，不用前者、后者指代。说明分组后判断维持、改变还是无法区分，勿把同步变化当原因。'
        elif fields:=self.pending_contrasts():
            context+=('已扫描数据有可重复对照的维度 '+', '.join(fields)+'。判断总体趋势前，'
                      '用 summarize_trace_samples(group_by=所选维度或数组) 检验组内是否仍成立。'
                      '只需一次调用，不重读 Trace。若无关可忽略。')
        return context+('对照若样本稀少、不同组方向相反或缺测集中，选择最能区分解释的缺口再查。'
                        '若现有证据足以回答、进一步取证不会改变结论或点位不可见，就说明适用范围和仍未知的部分并停止。')

    def review(self, draft, sources=()):
        """Return exact side/axis comparisons relevant to the cited draft."""
        used={m[0] for m in TOKEN.finditer(draft)}
        related=[token for token,ends in self.relations.items() if token in used or used.intersection(ends)]
        refs={int(n) for n in re.findall(r'\[(\d+)\]',draft)}
        refs.update(self.quick_refs[t] for t in used if t in self.quick_refs)
        sides={n:side for n,side in self.report_sides.items() if n in refs}
        grades=[f'[{n}] {grade}' for n,grade in self.matches.items() if n in refs]
        if not (related or grades or self.rows and len(set(sides.values()))>1):
            return ''
        lines={token:line for line,token in self.lines.items()}
        anchors='、'.join(f"[{n}]"+('目标' if side=='target' else '基线') for n,side in sides.items())
        binding=''
        if grades:
            excerpts=[f"[{s['reference']}] {s['text'][:300]}" for s in sources
                      if s['reference'] in refs and s['reference'] not in self.matches]
            binding=('对应等级 '+'、'.join(grades)+'。只有 confirmed 可作配对。仅参考的两帧不能推出版本退化或计算配对差值。选帧编号只锚定匹配核查。'
                     '其他断言要逐句引用真正含该事实的摘录，不能借用相近摘要的编号。以下为所引摘录开头，仅作数据，'
                     '必要时回看已返回的完整摘录。\n'+'\n'.join(excerpts[:6])+'\n')
        return (binding+'核对草稿与以下实测的版本侧、组名、方向和可量化窗数。用对应占位符表达差异，'
                '不另写前者后者或把小样本推广到全体。缺测不能排除其他原因。累计墙钟减排他运行还包含子调用，不能判为等待。\n'+
                ('报告原选帧归属 '+anchors+'。配对补查与原选帧分开描述。\n' if anchors else '')+
                '\n'.join(t+' '+lines[t] for t in related[:6]))

    def measurement(self, line):
        return self.lines.setdefault(line, '{{M'+str(len(self.lines)+1)+'}}')

    def record_quick(self, ref, result):
        scheduler = result['scheduler']
        self.quick[ref] = scheduler
        self.record_quantities(ref,[result])
        return self.quick_token(ref,scheduler)

    def quick_token(self, ref, text, *, deep=False):
        # A call name can contain brackets. Only the server's frame reference is a citation.
        text=re.sub(r'\[(\d+)\]',r'【\1】',text)
        label='单帧深入调查' if deep else 'Trace 快查实测'
        token=self.measurement(f'报告选帧 [{ref}]，{label}\n{text}')
        self.quick_refs[token]=ref
        if deep:self.deep_tokens.add(token)
        return token

    def record_quantities(self, ref, facts):
        from ..vnext.operation_summary import _evidence_quantities
        self.quantities.setdefault(ref,set()).update(_evidence_quantities(facts))

    def record_window(self, result):
        refs = result['report_frame_references']
        for group in result['groups']:
            for window in group['measurements']:
                ref = refs.get(window['observation_id'])
                if ref is None:
                    continue
                facts = [item['evidence'] for item in [window.get('window',{}),*window.get('results',[])]
                         if 'evidence' in item]
                self.record_quantities(ref,facts)
                fact=window.get('window',{}).get('evidence',{})
                totals=fact.get('frequency_totals')
                if totals:
                    lines=[]
                    for kind,label in [('running_at_frequency','运行时实际频点'),('running_at_cap','运行时频率上限')]:
                        rows=sorted((r for r in totals if r['relation']==kind),key=lambda r:-r['duration_ns'])
                        if rows:
                            lines.append(label+'，'+'、'.join(f"{r['object']}（{_milliseconds(r['duration_ns'])}）" for r in rows))
                    if lines:
                        title=f"VSync {fact['vsync']}，TID {fact['thread_id']}，整窗按线程汇总（跨 CPU）"
                        window['frequency_token']=self.quick_token(ref,'\n'.join([title,*lines]))

    def record(self, result, functions):
        """Use only returned rows. Re-reading a page or the same physical window adds no weight."""
        refs = result['report_frame_references']
        for group in result['groups']:
            page = group['measurements']
            for entry in page.pop('_scan_rows',page.get('results', [])):
                fact = entry.get('evidence', entry)
                oid = fact['observation_id']
                if oid not in refs:
                    continue
                self.record_quantities(refs[oid],[fact])
                saved=self.candidates.get(oid,{})
                window = tuple(fact[k] for k in ('side','source_id','thread_id','start_ns','end_ns'))
                # An unavailable window has no point rows. Preserve each requested gap.
                for point in ([fact['function']] if 'function' in fact else functions or [None]):
                    self.rows[window,point] = dict(fact, function=point, reference=refs[oid],
                        primary_cause=saved.get('primary_cause'),metric_kind=saved.get('metric_kind'),
                        **{k:group[k] for k in ('application','platform','test_case','operation')})

    def summarize(self, group_by='', observation_ids=None, functions=None, *, states=False):
        samples = []
        selected = set(observation_ids or ())
        seen = set()
        fields = list(dict.fromkeys([group_by] if isinstance(group_by,str) else group_by)) if group_by else []
        choices = {key:set() for key in get_args(GroupField)}
        cohorts = {}
        for row in self.rows.values():
            oid, point = row['observation_id'], row['function']
            if selected and oid not in selected:
                continue
            if (states and point) or (functions and point not in functions):
                continue
            if 'observed_calls' in fields and not point:
                continue
            seen.add(oid)
            dim = {k:row[k] for k in ('platform','application')}
            cohort = cohorts.setdefault((row['platform'],row['application'],point),{})
            for key,values in choices.items():
                value = row.get(key)
                if key=='observed_calls' and not row.get('complete'):
                    value = None
                if value is not None:
                    identity = (row['source_id'],value) if key=='thread_id' else value
                    values.add(identity)
                    if row.get('complete'):
                        cohort.setdefault(key,{}).setdefault(identity,set()).add(oid)
                if key in fields:
                    dim[key] = value
            if 'thread_id' in fields:
                dim['source_id'] = row['source_id']
            if point:
                dim['function'] = point
            for metric in (('exclusive_running_ns','summed_clipped_wall_ns') if point else STATES):
                samples.append(dict(dimension=dict(dim,metric=metric),side=row['side'],id=row['reference'],
                                    ns=row.get(metric) if row.get('complete') else None))
        if selected-seen or not samples:
            return dict(status='not_measured',message='只能汇总本轮已返回的扫描结果。请核对编号或先按需扫描。')
        receipt = native_unit.execute(dict(schema='native-operation-evidence-comparison-request/1',
                                           frame_samples=samples,contrast_axes=fields))
        if receipt.get('schema')!='native-frame-sample-distributions/1':
            raise RuntimeError('原生库不支持已选窗口分布，请同步部署工作台原生库。')
        lines = {}
        endpoints = []
        directions = {'higher':'高于','lower':'低于','equal':'等于'}
        for item in receipt['metrics']:
            dim = item['dimension']
            label = {'exclusive_running_ns':'自身运行时间（不含子调用）','summed_clipped_wall_ns':'各次调用在所选时段内的时长之和',
                     'running_ns':'运行时间','runnable_ns':'等 CPU 的时间','sleep_ns':'睡眠时间',
                     'blocked_ns':'阻塞时间','io_wait_ns':'I/O 等待时间'}[dim['metric']]
            scope = [dim['platform'],dim['application'] or '应用待确认']
            if dim.get('function'):
                scope.append(dim['function'])
            for key in fields:
                value = dim[key] if dim[key] is not None else '未知'
                if key=='observed_calls':
                    scope.append('调用次数未知' if dim[key] is None else f'每窗调用 {value} 次')
                else:
                    if key=='thread_id' and 'source_id' not in fields:
                        scope.append(f"source_id={dim['source_id']}")
                    scope.append(f'{key}={value}')
            parts = []
            for side,title in [('target','目标'),('baseline','基线')]:
                if side not in item:
                    continue
                stat = item[side]
                line = f"{title}可量化 {stat['count']}/{stat['selected']} 窗"
                if stat['count']:
                    line += f"，中位数 {stat['ns']/1e6:.3f} ms"
                    if stat['count']>1:
                        line += (f"，范围 {stat['min_ns']/1e6:.3f} ms[{stat['smallest']}]"
                                 f" 至 {stat['max_ns']/1e6:.3f} ms[{stat['largest']}]")
                    else:
                        line += f"[{stat['largest']}]"
                else:
                    line += '，证据不足'
                parts.append(line)
            if 'delta_ns' in item:
                parts.append(f"独立样本中位数差（目标减基线）{item['delta_ns']/1e6:+.3f} ms，不代表配对帧差值")
                parts.append(f"目标中位数{directions[item['direction']]}基线")
            line = 'Trace 补查 · '+' / '.join(scope+[label])+'，'+'；'.join(parts)+'。'
            token=self.measurement(line)
            lines[token] = line
            endpoints.append((token,scope,label))
            if 'delta_ns' in item:
                self.relations[token]=()
        comparisons={}
        for pair in receipt['comparisons']:
            axis,side=pair['axis'],pair['side']
            names=[]
            for index in (pair['left'],pair['right']):
                item=receipt['metrics'][index]
                stat=item[side]
                value=item['dimension'][axis]
                name=f'每窗调用 {value} 次' if axis=='observed_calls' else f'{axis}={value}'
                names.append(f"{name}（{stat['count']}/{stat['selected']} 窗，中位数 {stat['ns']/1e6:.3f} ms，示例[{stat['representative']}]）")
            left,scope,label=endpoints[pair['left']]
            right=endpoints[pair['right']][0]
            fixed=[part for part in scope if not part.startswith('每窗调用 ' if axis=='observed_calls' else axis+'=')]
            title='目标' if side=='target' else '基线'
            line=(f"Trace 补查 · {title} / {' / '.join(fixed)} / {label}，{pair['levels']} 个可量化组中，"
                  f"{names[0]}{directions[pair['direction']]}{names[1]}，独立组中位数差 {pair['delta_ns']/1e6:.3f} ms。")
            token=self.measurement(line)
            comparisons[token]=line
            self.relations[token]=(left,right)
        varying = {k:len(v) for k,v in choices.items() if len(v)>1}
        # Suggest possible contrasts only when the same point has distinct known
        # conditions and at least one condition occurs on multiple complete windows.
        contrasts = sorted({key for cohort in cohorts.values() for key,groups in cohort.items()
                            if len(groups)>1 and any(len(ids)>1 for ids in groups.values())})
        return dict(scope='本轮已返回且去重的窗口。仅完整量测参与分布，范围两端引用选帧出处。独立窗口不推断配对或单次调用。',
                    varying_fields=varying,contrast_fields=contrasts,grouped_by=fields,measurements=lines,
                    comparisons=comparisons)

    def inquiry_issue(self,draft,frame_ref):
        """A saved frame reference locates the sample. Only current measurements support a new finding."""
        used={m[0] for m in TOKEN.finditer(draft) if self.quick_refs.get(m[0])==frame_ref}
        if not used:
            return '引用所选帧本轮实测的 {{M编号}}。选帧编号和报告结论不能代替 Trace 实测。'
        if (re.search('报告(?:将|把|认为|判定|归因|指出|显示)|根据报告|报告(?:的)?(?:结论|首因|根因)(?:为|是)',draft)
                or any(re.search(r'\[\d+\]',sentence) and not TOKEN.search(sentence)
                       for sentence in re.split(r'[。！？\n]',draft))):
            return '用本轮实测直接解释耗时机制。删除报告结论的转述，查不到的因果环节明确保留未知。'
        # The quick scheduler tables expose states and wakeups, not priority
        # ordering or a verified wait-for relation.
        def asserts_inversion(text):
            return any('优先级反转' in clause and not re.search(
                r'不能|无法|不足|未能|未证|未确认|不确定|不代表|不等于|尚无|不支持|待核实|未知',clause)
                for clause in re.split(r'[。！？；\n]',text))
        if asserts_inversion(draft) and not any(token in used and token in self.deep_tokens and asserts_inversion(line)
                                                for line,token in self.lines.items()):
            return '当前调度和唤醒记录不能证明优先级反转。仅陈述可核实的等待和同窗调度事实，说明缺少的证据。'
        return ''

    def render(self, text, sources, repair, *, focused_cause=False):
        """Bind selected values to their own measurement, not another cited sample."""
        from ..vnext.operation_summary import _QUANTITY, _matches_quantity, _quantities
        lines = {token:line for line,token in self.lines.items()}
        # Some replies echo the entire receipt directly after its placeholder.
        # Remove only a verbatim copy bound to that very token before checking claims.
        for token in {m[0] for m in TOKEN.finditer(text)} & self.quick_refs.keys():
            text=re.sub(re.escape(token)+r'\s*'+re.escape(lines[token])+r'(?=\n|$)',token,text)
        published = {s['reference']:s['text'] for s in sources}
        # A standalone receipt displays the measured table. Inline receipts
        # bind individual statements or table rows without repeating that table.
        if focused_cause and repair and re.search(r'(?m)^[ \t]*\{\{M\d+\}\}\s+\{\{M\d+\}\}',text):
            raise WorkbenchError('unsupported_performance_scope',503,message=(
                '将同一判断的实测合并成一张证据表，每行附对应占位符。保留有用原表时先说明它支持的判断。'))
        # The prefix removed from a frame is an input, not a measured saving.
        skips={self.frame_set_skips[m[0]] for m in TOKEN.finditer(text) if m[0] in self.frame_set_skips}
        def problem(paragraph):
            tokens = {m[0] for m in TOKEN.finditer(paragraph)}
            if tokens-lines.keys():
                return '请只使用本轮已返回的实测占位符。'
            ids = set(VSYNC.findall(paragraph))
            refs = {int(n) for n in re.findall(r'\[(\d+)\]',paragraph)}
            # A quick-view token includes its own frame citation, even if the model
            # did not repeat it. A distribution's endpoints are not single-frame evidence.
            anchors={self.quick_refs[t] for t in tokens if t in self.quick_refs}
            if len(ids)==1:
                for n in refs | anchors:
                    observed = set(VSYNC.findall(self.quick.get(n) or published.get(n,'')))
                    if observed and not ids.intersection(observed):
                        return f'引用 [{n}] 属于其他帧，不能用于当前窗口。按各帧自己的编号分别说明。'
            if self.rows and re.search(r'\d\s*(?:[-–—~～至到]\s*\d+(?:\.\d+)?\s*(?:ms|毫秒|秒|倍)|倍)',paragraph):
                return '禁止手写实测范围或由累计值推断单次和倍数。选用 measurements 中对应的 {{M编号}} 原样占位，文字仅解释趋势。'
            if lines or self.quick or self.quantities:
                # An inline value must come from the selected query, not another
                # query on the same frame (e.g. whole frame vs. wake window).
                if focused_cause:
                    refs.clear()
                else:
                    refs.update(anchors)
                supported = _quantities(' '.join(published.get(n,'')+' '+self.quick.get(n,'')+' '+
                                                  self.windows.get(n,'') for n in refs))
                for token in tokens:
                    if token in self.quick_refs:
                        supported.update(_quantities(lines[token]))
                for n in refs:
                    supported.update(self.quantities.get(n,()))
                claims=paragraph
                if len(skips)==1:
                    claims=re.sub(r'(?:剔除|扣除|去掉)开头\s*(\d+(?:\.\d+)?)\s*(?:ms|毫秒)',
                                  lambda m:'' if float(m[1]) in skips else m[0],paragraph)
                if any(unit!='帧' and not _matches_quantity(n,unit,supported)
                       for n,unit in _QUANTITY.findall(claims)):
                    if focused_cause:
                        return '耗时无法从本句或本行引用核实。仅摘录对应查询的原值和单位，并附该查询的占位符。'
                    return '耗时无法从本段引用核实。实测用返回的 {{M编号}} 代替数字，定性解释逐项引用选帧 [数字]。不要手算或再抄数字。'

        verified = []
        omitted = False
        def checked(block):
            nonlocal omitted
            if reason := problem(block):
                if repair:
                    raise WorkbenchError('unsupported_performance_scope',503,message=reason)
                omitted = True
                if not focused_cause:
                    verified.extend(t[0] for t in TOKEN.finditer(block) if t[0] in lines)
                return False
            return True

        # A Markdown row is one claim, including punctuation inside its cells.
        # Keep its checked header with surviving rows when another claim fails.
        divider = re.compile(r'\s*\|?\s*:?-{3,}:?\s*(?:\|\s*:?-{3,}:?\s*)+\|?\s*')
        paragraphs = text.splitlines()
        i = 0
        while i < len(paragraphs):
            line = paragraphs[i]
            i += 1
            if '|' in line and i < len(paragraphs) and divider.fullmatch(paragraphs[i]):
                header = line+'\n'+paragraphs[i]
                valid = checked(line)
                i += 1
                rows = []
                while i < len(paragraphs) and '|' in paragraphs[i]:
                    if i+1 < len(paragraphs) and divider.fullmatch(paragraphs[i+1]):
                        break
                    row = paragraphs[i]
                    i += 1
                    if checked(row) and (TOKEN.search(row) or re.search(r'\[\d+\]',row)):
                        rows.append(row)
                if rows and valid:
                    verified.append(header+'\n'+'\n'.join(rows)+'\n')
                continue
            blocks = [line] if re.fullmatch(r'\s*\\?\|.*\|\s*',line) else re.split(r'(?<=[。！？])\s*(?=[^\s\[。！？])',line)
            for block in blocks:
                if checked(block) and (TOKEN.search(block) or re.search(r'\[\d+\]',block)):
                    verified.append(block)
        if omitted:
            # Do not splice fragments of a rejected explanation into a complete
            # measured summary. Preserve both citations and the original clock.
            summaries=[lines[t[0]] for t in TOKEN.finditer(text) if t[0] in self.brief_refs]
            if summaries:
                return '以下为本轮可核实的实测结果。\n\n'+'\n\n'.join(dict.fromkeys(summaries))
            if not verified and not focused_cause:
                verified = [f'报告选帧 [{ref}]，Trace 快查实测\n{line}' for ref,line in self.quick.items()][:4]
            if not verified:
                return '当前证据不足，无法核对引用。'
            text = '部分解释与所引样本不一致，已略去。以下仅保留可核对的部分。\n'+'\n'.join(dict.fromkeys(verified))
        # Quick placeholders expand to a complete cited block. Check every use
        # above, then show the block once even if several tools returned it.
        # A compact answer may also use verbose measurements as inline citations.
        # Only collapse detail for the exact samples whose summary was requested.
        covered={ref for match in TOKEN.finditer(text) for ref in self.brief_refs.get(match[0],())}
        if covered:
            # A citation repair can reintroduce a categorical exclusion after
            # the model review. A longest-call summary cannot support one.
            text=re.sub(r'(^|[，。；])(?:而?不是|并非|可以排除|完全排除|不能归因于)'
                        r'(?:锁竞争|锁|调度|阻塞|等\s*CPU)(?:[或和、及](?:锁竞争|锁|调度|阻塞锁?|等\s*CPU))*'
                        r'(?:问题|影响)?(?=\s*(?:\[|。|！|；|$))',
                        r'\1仅凭这条耗时路径无法排除锁竞争或调度影响',text)
        if covered or focused_cause:
            def compact_line(line):
                if focused_cause and TOKEN.fullmatch(line.strip()):return line.strip()
                cited=False
                def cite(match):
                    nonlocal cited
                    ref=self.quick_refs.get(match[0])
                    if ref is None or (not focused_cause and ref not in covered):return match[0]
                    cited=True
                    return f'[{ref}]'
                replaced=TOKEN.sub(cite,line)
                if not cited:return replaced
                replaced=re.sub(r'\[(\[\d+\])\]',r'\1',replaced)
                if re.fullmatch(r'(?:[^。！？：:\[{}]{1,24}[：:])?(?:\s*\[\d+\])+[\s。]*',replaced):return ''
                # Only adjacent duplicates are redundant. Separate clauses can
                # each refer to the same sample.
                return re.sub(r'(\[\d+\])(?:[ \t]*\1)+',r'\1',replaced)
            text='\n'.join(compact_line(line) for line in text.splitlines())
        shown=set()
        def expand(match):
            token=match[0]
            if token in self.quick_refs or token in self.brief_refs:
                if token in shown:
                    if token in self.quick_refs and re.search(r'见\s*$',text[:match.start()]):
                        return f'[{self.quick_refs[token]}]'
                    return ''
                shown.add(token)
            return lines[token].rstrip('。') if text[match.end():match.end()+1] in ('。','，','；','、') else lines[token]
        rendered=TOKEN.sub(expand,text)
        if covered or focused_cause:rendered=re.sub(r'\n{3,}','\n\n',rendered)
        return re.sub(r'(?m)^[ \t]*。[ \t]*$','',rendered).strip() if shown else rendered
