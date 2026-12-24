"""Compose report prose from checked evidence references."""
import asyncio
from html import escape, unescape
import logging
import re
from urllib.parse import urlsplit

from perfsage import native_unit

POLICY = 'evidence-paragraphs/6'
LOG = logging.getLogger(__name__)
_SECTION = re.compile(r'<!-- compose:(frames|roots|version) -->(.*?)<!-- /compose -->', re.S)
_FACT = re.compile(r'<!-- fact:([\w-]+):(-?\d*):(-?\d*) -->(.*?)<!-- /fact -->', re.S)
_POINTS = ('layout', 'draw-VRI[SplashActivity]', 'measure', 'traversal', 'postAndWait',
           'RenderThread', 'Record View#draw()', 'IWindowSession:5', 'InternTable', 'Texture upload')
_TOPICS = {
    'draw': ('绘帧相关工作变重', '视图工作负载增加'),
    'ipc': ('调用侧等待变长', '服务调用等待增加'),
    'render': ('主线程等 RenderThread 更久', '渲染线程工作拉长主线程等待'),
    'sleep': ('长休眠已追到阻塞线程', '主线程在等谁，阻塞方为什么慢'),
    'reference': ('局部对照也看到了绘帧工作增加', '候选帧或共有点位的补充证据'),
    'io': ('I/O 阻塞的变化', 'I/O 阻塞记录变重'),
    'supply': ('CPU 供给不足的记录增加', '调度与 CPU 供给差异'),
    'art-lock': ('ART 运行时锁竞争', 'ART 锁等待的变化'),
    'java-lock': ('Java 锁竞争', 'Java 锁等待的变化'),
    'cpu-work': ('点位级 CPU 工作增加', '函数负载的耗时差异'),
    'dependency': ('等待变长的具体点位', '线程依赖与等待的对照'),
    'lock': ('锁点位的等待差异', '锁与同步的耗时变化'),
    'scheduler': ('等 CPU 的时长和次数变化', '线程调度的差异'),
    'thermal': ('频点、温度与限频差异',),
    'memory': ('内存与回收的对照',),
    'interrupts': ('中断与软中断的对照',),
    'display': ('系统合成与呈现的差异',),
    'vsync': ('绘帧与 VSync 的对照',),
    'other': ('其他有证据的耗时变化',),
    'operation-behavior': ('',),
    'operation-coverage': ('',),
}
_BRIDGES = ('', '另外，', '进一步看，', '换一个对照口径看，', '补充证据是，')
_TIERS = {
    'frames': {
        'milestone-difference':0,'paired-ipc':0,'frame-cpu-unique-point':0,
        'shared-render-wait':1,'saved-sleep-root':1,'frame-cpu-candidate-group':2,'frame-cpu-shared-point':3,
        'radar-sleep':1,'radar-wakeup':4,
        'frame-resource':6,'stage-resource-context':7,
    },
    'roots': {'root-increase':0,'root-duration':1},
    'version': {'phase-elapsed':0,'root-repeated':1,'verified-impact':1,'paired-ipc':2,
                'shared-render-wait':2,'saved-sleep-root':2,'root-occurrence':3,
                'cpu-running':4},
}
_PROMPT = """根据证据写面向性能工程师的正文。每个 topic 写成一个连贯的结论段，把同一 topic 的多条
证据合到同一段，每条证据保留自己的时间范围、帧数和确定程度。先讲跨操作共同的阶段变化，
再写具体的等待或负载机制。Sleep 要用完整的已核实阻塞链，保留等待对象、对方为什么慢和实际时间。
保留证据中的采集缺口、覆盖内未观测到事件和实测零值。仅同窗出现的 GC 或 GPU 活动作为背景，
只有证据支持其与关键线程或帧的依赖关系时才用于归因。
按证据分别描述线程执行、可运行排队与阻塞。Binder 只查到单侧事务或唤醒时，保留同步等待链的缺口。
已核实的数字、点位、线程和限制会在本地替换引用，不要手写这些信息，也不要自行加因果。
段落正文使用证据占位符 {{f1}}，占位符之间选用 bridges 里的衔接词。
每个事实恰好引用一次，禁止跨 topic 或跨节组合。同段按 priority 从小到大排列，段落也按最小 priority 排列。
只返回 JSON，例如 {"sections":[{"section":"version","paragraphs":[{"topic":"draw","title":"绘帧相关工作变重","text":"{{f1}}进一步看，{{f2}}"}]}]}。
title 从每个 topic 给定的 titles 中逐字复制。每个 topic 必须出现一次，不得把示例中的 ID 当成真实 ID。
可以直接采用 draft，或调整其中的证据顺序和衔接词。若 titles 仅含空字符串，让证据自带标题。"""


class InvalidComposition(ValueError):
    pass


def fact_html(html, kind, frames=None, delta_ns=None):
    return f'<!-- fact:{kind}:{"" if frames is None else frames}:{"" if delta_ns is None else round(delta_ns)} -->{html}<!-- /fact -->'


def section_html(kind, items):
    return f'<!-- compose:{kind} --><ol class="summary-problems">{"".join(items)}</ol><!-- /compose -->'


def _inputs(html):
    sections = {}
    for section in _SECTION.finditer(html):
        name, body = section.groups()
        chunks = list(_FACT.finditer(body))
        if chunks:
            sections[name] = (section, {f'f{i}': item for i,item in enumerate(chunks,1)})
    return sections


def _topic(kind, text, ref):
    if kind == 'application-mismatch':
        return 'operation-behavior'
    if kind in ('operation-behavior', 'operation-coverage'):
        return kind
    if kind.startswith('measured-'):
        return kind.removeprefix('measured-')
    if kind in ('milestone-difference','phase-elapsed','frame-cpu-unique-point','cpu-running'):
        return 'draw'
    if kind in ('frame-cpu-candidate-group','frame-cpu-shared-point'):
        return 'reference'
    if kind=='paired-ipc':
        return 'ipc'
    if kind=='shared-render-wait':
        return 'render'
    if kind=='saved-sleep-root':
        return 'sleep'
    if kind.startswith('root-'):
        title=text.partition('</strong>')[0]
        if '遍历' in title or 'traversal' in title or '测量高负载' in title:
            return 'draw'
        if 'IO阻塞' in title or 'I/O' in title:
            return 'io'
        if '供给不足' in title:
            return 'supply'
        if 'ART' in title and '锁竞争' in title:
            return 'art-lock'
        if 'DexFile' in title and '锁竞争' in title:
            return 'java-lock'
    return ref


_REFERENCE = re.compile(r'\{\{(f\d+)\}\}')
_LIST_ITEM = re.compile(r'<li(?:\s[^>]*)?>(.*)</li>',re.S)


def fact_content(html):
    return _LIST_ITEM.fullmatch(html)[1]


def _group_facts(facts):
    groups={}
    for ref,fact in facts.items():
        groups.setdefault(_topic(fact[1],fact[4],ref),{})[ref]=fact
    return groups


def _units(sections):
    if 'frames' in sections and 'roots' in sections:
        indexed = [(name,fact) for name in ('frames','roots') for fact in sections[name][1].values()]
        return {'operation': {f'f{i}':entry for i,entry in enumerate(indexed,1)}}
    return {name:{ref:(name,fact) for ref,fact in group.items()} for name,(_,group) in sections.items()}


def _priority(section, kind):
    if kind in ('application-mismatch', 'operation-behavior', 'operation-coverage'):
        return 21 if kind == 'operation-coverage' else 20
    if kind.startswith('codrax-investigation-conclusion-'):
        return int(kind.removeprefix('codrax-investigation-conclusion-'))
    if kind.startswith('single-problem-'):
        return int(kind.removeprefix('single-problem-'))
    if kind in ('problem-before-drawing','problem-drawing'):
        return -1
    return _TIERS[section].get(kind,5)+(6 if section=='roots' else 0)


def _titles(topic, facts):
    titles=_TOPICS.get(topic,('',))
    if topic=='draw':
        kinds={fact[1] for fact in facts.values()}
        labels=[fact[4].partition('</strong>')[0] for fact in facts.values()]
        if (kinds & {'milestone-difference','phase-elapsed'}
                and any('遍历' in label for label in labels) and any('测量高负载' in label for label in labels)):
            return ('布局完成到开画变慢，遍历和测量负载也有增量',*titles)
    return titles


def _paragraphs(entries, paragraphs, topic_aliases=None):
    facts={ref:fact for ref,(_,fact) in entries.items()}
    groups=_group_facts(facts)
    remaining=set(groups)
    result=[]
    tiers={ref:_priority(name,fact[1]) for ref,(name,fact) in entries.items()}
    for paragraph in paragraphs:
        if not isinstance(paragraph,dict) or set(paragraph)!={'topic','title','text'}:
            raise InvalidComposition('paragraph_fields')
        topic,title,text=(paragraph[key] for key in ('topic','title','text'))
        if not all(isinstance(value,str) for value in (topic,title,text)):
            raise InvalidComposition('paragraph_fields')
        if topic_aliases:
            topic = topic_aliases.get(topic, topic)
        if topic not in remaining:
            raise InvalidComposition('unknown_or_duplicate_topic')
        expected=groups[topic]
        if title not in _titles(topic,expected):
            raise InvalidComposition('lead_not_in_titles')
        slots=list(_REFERENCE.finditer(text))
        refs=[slot[1] for slot in slots]
        if (len(refs)!=len(expected) or set(refs)!=set(expected)
                or text[:slots[0].start()].strip() or text[slots[-1].end():].strip()):
            raise InvalidComposition('unbound_or_missing_evidence')
        bridges=[text[left.end():right.start()].strip() for left,right in zip(slots,slots[1:])]
        if any(bridge not in _BRIDGES for bridge in bridges):
            raise InvalidComposition('bridge_not_in_list')
        order=[tiers[ref] for ref in refs]
        if order!=sorted(order):
            refs=sorted(refs,key=tiers.__getitem__)
        content=''.join(f'<div data-summary-evidence="{ref}" data-conclusion-kind="{facts[ref][1]}">'
                        f'{escape(bridge)}{fact_content(facts[ref][4])}</div>'
                        for bridge,ref in zip(['',*bridges],refs,strict=True))
        locations={entries[ref][0] for ref in refs}
        has_own_lead = len(refs)==1 and fact_content(facts[refs[0]][4]).startswith('<strong>')
        lead=f'<strong class="operation-summary-lead">{escape(title)}。</strong>' if title and not has_own_lead else ''
        location='frames' if 'frames' in locations else locations.pop()
        result.append((min(order),location,
                       f'<li class="summary-synthesis" data-summary-topic="{escape(topic)}">{lead}{content}</li>'))
        remaining.remove(topic)
    if remaining:
        raise InvalidComposition('missing_topic')
    return [(location,html) for _,location,html in sorted(result,key=lambda item:item[0])]


def _apply(html, sections, units, answer, topic_aliases=None):
    if not isinstance(answer, dict) or set(answer) != {'sections'} or not isinstance(answer['sections'], list):
        raise InvalidComposition('response_fields')
    remaining = set(units)
    prose = {section:[] for section in sections}
    for edit in answer['sections']:
        if not isinstance(edit, dict) or set(edit) != {'section','paragraphs'} or not isinstance(edit['paragraphs'],list):
            raise InvalidComposition('section_fields')
        section = edit['section']
        if not isinstance(section, str) or section not in remaining:
            raise InvalidComposition('unknown_or_duplicate_section')
        remaining.remove(section)
        for location,paragraph in _paragraphs(units[section],edit['paragraphs'],(topic_aliases or {}).get(section)):
            prose[location].append(paragraph)
    if remaining:
        raise InvalidComposition('missing_section')
    replacements = []
    for section,(match,facts) in sections.items():
        body = match[2]
        start = next(iter(facts.values())).start()
        end = next(reversed(facts.values())).end()
        # Keep execution notes, uncovered-frame statements and other host copy.
        if ''.join(fact[0] for fact in facts.values()) != body[start:end]:
            raise ValueError('non-contiguous editable facts')
        replacement=body[:start]+''.join(prose[section])+body[end:]
        if section=='roots' and replacement=='<ol class="summary-problems"></ol>':
            heading='<h3>同类根因的变化</h3>'
            left=match.start()-len(heading)
            if html[left:match.start()]==heading:
                replacements.append((left,match.end(),''))
                continue
        replacements.append((match.start(),match.end(),replacement))
    for start,end,replacement in sorted(replacements,reverse=True):
        html=html[:start]+replacement+html[end:]
    return html


def edit(settings, html, check, *, guide='', prompt_prefix='', operation_comparison=False):
    """Compose checked evidence references and selected investigation excerpts."""
    sections = _inputs(html)
    if not sections or (not settings and not operation_comparison):
        receipt = dict(input_fact_count=0) if operation_comparison else {}
        return html, dict(receipt,status='deterministic')
    units=_units(sections)
    # The public endpoint composes references. The original investigation prose
    # is inserted by _paragraphs locally, after the response has been checked.
    public_deepseek = bool(settings and any(
        urlsplit(endpoint.get('url', '')).hostname == 'api.deepseek.com'
        for endpoint in settings.get('endpoints', ())
    ))
    payload = {'sections': [], 'bridges': _BRIDGES}
    for name,entries in units.items():
        items=[]
        for key,(scope,fact) in entries.items():
            kind,frames,delta,body=fact.groups()
            item=dict(id=key,priority=_priority(scope,kind),scope=scope,
                      frames=int(frames) if frames else None,
                      duration_delta_ns=int(delta) if delta else None)
            if not public_deepseek:
                item.update(kind=kind, points=[point for point in _POINTS if point in body])
                if kind.startswith('codrax-investigation-conclusion-'):
                    item['observation']=unescape(fact_content(body))
            if operation_comparison:
                if kind=='operation-coverage':
                    item['evidence_grade']='coverage_limit'
                elif kind=='mechanism-paired':
                    item['evidence_grade']='admitted_attribution'
                elif kind.startswith('root-'):
                    item['evidence_grade']='recorded_preanalysis'
                else:
                    item['evidence_grade']='bounded_trace_observation'
            items.append(item)
        facts={key:fact for key,(_,fact) in entries.items()}
        topics=[dict(topic=topic,titles=_titles(topic,group),refs=list(group),
                     draft='另外，'.join('{{'+key+'}}' for key in group))
                for topic,group in _group_facts(facts).items()]
        payload['sections'].append(dict(section=name,topics=topics,facts=items))
    counts = dict(input_fact_count=sum(len(entries) for entries in units.values())) if operation_comparison else {}
    deterministic = html
    if operation_comparison:
        draft = {'sections': [dict(section=section['section'],paragraphs=[
            dict(topic=topic['topic'],title=topic['titles'][0],text=topic['draft'])
            for topic in section['topics']]) for section in payload['sections']]}
        deterministic = _apply(html,sections,units,draft)
        if not settings:
            return deterministic, dict(counts,status='deterministic')
    from .summary_agent import request_report_json
    from .summary_llm import InvalidSummaryResponse

    # Measured topics can carry a caller-supplied name. Keep that lookup local.
    topic_aliases = {}
    if public_deepseek:
        for section in payload['sections']:
            for index, item in enumerate(section['topics'], 1):
                original = item['topic']
                if original not in _TOPICS:
                    alias = f'topic{index}'
                    topic_aliases.setdefault(section['section'], {})[alias] = original
                    item['topic'] = alias

    def validate(answer):
        try:
            return _apply(html,sections,units,answer,topic_aliases),answer
        except InvalidComposition as error:
            payload['validation_error']=str(error)
            raise

    try:
        prompt = _PROMPT if public_deepseek else '\n\n'.join(part for part in (prompt_prefix, _PROMPT, guide) if part)
        if 'version' in units:
            settings=dict(settings, _editor_role='version')
        result=asyncio.run(request_report_json(settings,prompt,payload,check,max_tokens=3200,temperature=0,
                                             validate=validate))
        if result is not None:
            rendered,answer=result
            return rendered,dict(counts,status='langchain_verified',plan=answer)
        return deterministic,dict(counts,status='deterministic_fallback',reason='model_unavailable')
    except native_unit.NativeUnitCancelled:
        raise
    except Exception as error:
        check()
        reason=str(error) if isinstance(error,InvalidSummaryResponse) else type(error).__name__
        LOG.warning('stage=summary_editor status=retained reason=%s',reason)
        return deterministic,dict(counts,status='deterministic_fallback',reason=reason)
