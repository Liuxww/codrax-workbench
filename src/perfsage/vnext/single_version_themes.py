"""Evidence references and safe rendering for model-organized single-version themes."""
from html import escape
import json
import re

from .contracts import stable_id
from .summary_statistics import ms


TOPIC_LABELS = {
    'ui_work': '界面执行热点',
    'io': 'I/O 等待',
    'locks': '锁等待',
    'scheduling': '调度与线程等待',
    'cpu_supply': 'CPU 供给估算',
    'application_work': '应用执行负载',
    'other': '其他已记录问题',
}

EVIDENCE_NAVIGATION = """<style>
.single-version-evidence [data-active-evidence]{outline:2px solid #2563eb;outline-offset:3px}
.single-version-evidence>summary{cursor:pointer}
.single-version-evidence-return{display:block;margin:0 0 .5em;cursor:pointer}
</style><script>
(()=>{
    const back=document.createElement('button');
    back.type='button';
    back.className='single-version-evidence-return';
    back.textContent='返回引用处';
    let visit;
    function reveal(element, details){
        element.focus({preventScroll:true});
        if(details.hasAttribute('data-version-evidence')){
            parent.postMessage({type:'codrax-scroll-version-evidence',
                offset:element.getBoundingClientRect().top+scrollY,
                height:document.documentElement.scrollHeight},'*');
        }else{
            element.scrollIntoView({block:'start'});
        }
    }
    document.addEventListener('click',event=>{
        const link=event.target.closest('a[href^="#summary-"]');
        const target=link&&document.getElementById(link.getAttribute('href').slice(1));
        if(!target)return;
        event.preventDefault();
        if(visit){
            visit.target.removeAttribute('data-active-evidence');
            visit.details.open=visit.wasOpen;
        }
        const details=target.closest('.single-version-evidence');
        visit={link,target,details,wasOpen:details.open};
        details.open=true;
        target.setAttribute('data-active-evidence','');
        target.prepend(back);
        reveal(target, details);
    });
    back.addEventListener('click',()=>{
        const {link,target,details,wasOpen}=visit;
        visit=null;
        target.removeAttribute('data-active-evidence');
        back.remove();
        details.open=wasOpen;
        reveal(link, details);
    });
})();
</script>"""


def _physical_frame(sample):
    identity = tuple(sample.get(key) for key in ('source_id', 'thread_id', 'start_ns', 'end_ns'))
    if not all(value is not None for value in identity) or identity[2] >= identity[3]:
        return None
    return stable_id('summary-physical-frame', identity)


def evidence_catalog(packet):
    from .single_version_summary import _observed_io, _stage_evidence, _WORK_STAGES

    evidence = {}
    resources = {}
    resource_frames = {}
    for index, item in enumerate(packet['findings'], 1):
        sample = item['sample']
        resource = sample.get('resource_observations')
        frame_ref = _physical_frame(sample)
        kind = sample['kind']
        if kind == 'io_blocking':
            topic = 'io'
        elif kind in ('art_runtime_lock', 'java_monitor'):
            topic = 'locks'
        elif kind == 'function_load':
            function = sample['function']
            ui = function and (function in _WORK_STAGES or function.startswith(('draw-VRI[', 'animation#action:')))
            topic = 'ui_work' if ui and sample['state'] == 'running' else 'application_work'
        elif kind == 'cpu_supply':
            topic = 'cpu_supply'
        elif sample['blocker'] or kind in ('sleep_dependency', 'cpu_scheduling_delay'):
            topic = 'scheduling'
        else:
            topic = 'other'
        stage = _stage_evidence(sample)
        unconfirmed = []
        wake = (sample.get('trace_observations') or {}).get('wake')
        if kind in ('art_runtime_lock', 'java_monitor'):
            unconfirmed.append('实际持锁线程及其工作待核实')
            if not stage['bound_stage']:
                unconfirmed.append('锁等待所在的应用阶段待定位')
        if sample['blocker']:
            unconfirmed.append('具体同步依赖待确认')
        if item['estimated']:
            unconfirmed.append('实际帧耗时收益待核实')
        evidence[f'A{index}'] = dict(kind='aggregate', topic=topic, title=item['title'], frames=item['frames'],
            known_ns=item['impact_ns'], measured_frames=item['measured_frames'], caliber=item['caliber'],
            estimated=item['estimated'], operations=item.get('operations'), frame_ref=frame_ref,
            representative=dict(vsync=sample['frame_id'], bound_stage=stage['bound_stage'], point=sample['point'],
                scope='representative_only', known_ns=sample['impact_ns'],
                function=sample['function'], calls=sample['function_calls'],
                linked_thread=sample['blocker'], wait_context=sample['state'] == 'sleep',
                closing_waker=wake['waker_name'] if wake else None),
            unconfirmed=unconfirmed)
        if resource and resource['status'] == 'observed' and frame_ref:
            resource_frames[resource['id']] = frame_ref
        if resource and resource['status'] == 'observed' and frame_ref and frame_ref not in resources:
            episode = resource['runnable_episode']
            occupied = (episode['wait_ns'] if episode and episode['wait_ns'] > 0
                        and episode.get('all_busy_ns') == episode['wait_ns'] else None)
            resources[frame_ref] = dict(kind='same_frame_observation', frame_ref=frame_ref,
                vsync=sample['frame_id'], resource_id=resource['id'],
                fully_occupied_runnable_ns=occupied,
                boundary='同帧资源观测，不能推定丢帧归因')

    if 'operation_count' in packet:
        io = packet.get('io_observations', ())
    else:
        observed = _observed_io(packet)
        io = [observed] if observed else []
    for index, row in enumerate(io, 1):
        evidence[f'T{index}'] = dict(kind='trace_wait', topic='io', frame_ref=resource_frames.get(row.get('frame_ref')),
            point=row['point'], operation=row['operation'], queried_count=row['queried_count'],
            matching_count=row['matching_count'], vsync=row['frame_id'], wait_ns=row['io_wait_ns'],
            known_ns=row['duration_ns'], bound_stage=row['bound_stage'],
            unconfirmed=['具体文件和设备请求'], scope='queried_representatives_only')
    evidence.update((f'R{index}', value) for index, value in enumerate(resources.values(), 1))
    return evidence


def _wait_and_work_pairs(evidence):
    work = [(ref, row) for ref, row in evidence.items() if row.get('topic') == 'application_work'
            and row.get('representative', {}).get('wait_context') and not row.get('estimated')
            and row['representative']['known_ns'] is not None and row['frame_ref']]
    return [[a, b] for a, row in work for b, lock in evidence.items() if lock.get('topic') == 'locks'
            and lock['frame_ref'] == row['frame_ref'] and not lock.get('estimated')
            and lock['representative']['known_ns'] is not None]


def deterministic_themes(evidence, focus_refs, *, version):
    groups = {}
    pairs = _wait_and_work_pairs(evidence) if not version else []
    pair = pairs[0] if pairs else []
    for ref in focus_refs:
        topic = 'parallel' if ref in pair else evidence[ref]['topic']
        if topic == 'parallel':
            groups[topic] = pair
        else:
            groups.setdefault(topic, []).append(ref)
    waits = [ref for ref, row in evidence.items() if row['kind'] == 'trace_wait']
    if waits:
        best = max(waits, key=lambda ref: evidence[ref]['known_ns'])
        peer_refs = [ref for ref in waits if evidence[ref]['point'] == evidence[best]['point']][:3]
        selected = groups.setdefault('io', [])
        selected[:] = peer_refs + selected[:4-len(peer_refs)]
    if pair:
        groups.setdefault('parallel', pair)

    result = []
    for topic, refs in groups.items():
        relation = 'single_topic'
        if topic == 'parallel':
            relation = 'parallel_frame'
        elif version:
            primary = [evidence[ref] for ref in refs]
            if len({row['operation'] for row in primary if row['kind'] == 'trace_wait'}) > 1:
                relation = 'same_blocking_point'
            elif all(row['kind'] == 'aggregate' for row in primary):
                shared = set.intersection(*({name for name, _ in (row['operations'] or ())} for row in primary))
                if len(shared) > 1:
                    relation = 'across_operations'
        result.append(dict(topic=topic, relation=relation, evidence=refs, context=[]))
    return result


def validate_themes(response, evidence, *, version):
    if not isinstance(response, dict) or set(response) != {'themes'}:
        raise ValueError('single-version synthesis expected only themes')
    themes = response['themes']
    if not isinstance(themes, list) or not 1 <= len(themes) <= 3:
        raise ValueError('single-version synthesis returned invalid theme count')
    used = set()
    for theme in themes:
        if not isinstance(theme, dict) or set(theme) != {'topic', 'relation', 'evidence', 'context'}:
            raise ValueError('single-version synthesis cannot supply factual prose')
        topic, relation, refs, context = (theme[key] for key in ('topic', 'relation', 'evidence', 'context'))
        if (topic not in (*TOPIC_LABELS, 'parallel') or not isinstance(refs, list) or not 1 <= len(refs) <= 4
                or not isinstance(context, list) or len(context) > 2
                or any(not isinstance(ref, str) or ref not in evidence for ref in (*refs, *context))):
            raise ValueError('single-version synthesis returned invalid evidence references')
        if len(set(refs)) != len(refs) or used.intersection(refs) or len(set(context)) != len(context):
            raise ValueError('single-version synthesis repeated evidence')
        primary = [evidence[ref] for ref in refs]
        points = {row['point'] for row in primary if row['kind'] == 'trace_wait'}
        if len(points) > 1:
            raise ValueError('single-version synthesis combined different blocking points')
        frames = {row['frame_ref'] for row in primary if row['frame_ref']}
        if relation == 'parallel_frame':
            if (topic != 'parallel' or len(refs) < 2 or len(frames) != 1
                    or len({row.get('topic') for row in primary}) < 2
                    or any(row['kind'] != 'aggregate' or not row['frame_ref'] or row['estimated']
                           or row['representative']['known_ns'] is None for row in primary)):
                raise ValueError('single-version synthesis lacks measured parallel evidence on the same frame')
        else:
            if topic == 'parallel' or any(row.get('topic') != topic for row in primary):
                raise ValueError('single-version synthesis combined unrelated subjects')
            if relation == 'across_operations':
                common = [set(op for op, _ in (row.get('operations') or ())) for row in primary]
                if not version or len(set.intersection(*common)) < 2:
                    raise ValueError('single-version synthesis lacks common operation coverage')
            elif relation == 'same_blocking_point':
                operations = {row['operation'] for row in primary if row['kind'] == 'trace_wait'}
                if not version or len(operations) < 2:
                    raise ValueError('single-version synthesis lacks the blocking point across operations')
            elif relation != 'single_topic':
                raise ValueError('single-version synthesis returned an unknown evidence relation')
        if any(evidence[ref]['kind'] != 'same_frame_observation' or evidence[ref]['frame_ref'] not in frames
               for ref in context):
            raise ValueError('single-version synthesis attached resources across frame boundaries')
        if context and (topic != 'scheduling' or any(
                evidence[ref].get('fully_occupied_runnable_ns') is None for ref in context)):
            raise ValueError('single-version lead resource evidence does not change the troubleshooting judgement')
        used.update(refs)
    has_wait = any(row['kind'] == 'trace_wait' for row in evidence.values())
    if has_wait and not any(evidence[ref]['kind'] == 'trace_wait' for ref in used):
        raise ValueError('single-version synthesis omitted verified representative waits')
    if (version and any(evidence[ref].get('estimated') for ref in used)
            and any(ref not in used and row.get('topic') == 'locks' and row['kind'] == 'aggregate'
                    and not row['estimated'] and row['frames'] > 1 for ref, row in evidence.items())):
        raise ValueError('single-version synthesis prioritized an estimate over measured lock waits')
    pairs = _wait_and_work_pairs(evidence) if not version else []
    if pairs and not any(theme['relation'] == 'parallel_frame' and any(set(pair) <= set(theme['evidence'])
                        for pair in pairs) for theme in themes):
        raise ValueError('single-version synthesis split verified parallel work and wait evidence')
    return themes


def _point_label(point):
    if not point:
        return None
    call = re.search(r' at [^(]*\b([\w$]+\.[\w$]+)\(', point)
    return call[1] if call else point.removeprefix('Lock contention on ').split(' (owner tid:', 1)[0]


def _aggregate_text(row, *, complete, sample_supplies_duration):
    scope = '' if complete else '在已保存范围内'
    title = 'I/O 阻塞' if row['topic'] == 'io' else row['title']
    text = f'{title}{scope}涉及 {row["frames"]} 帧'
    if row['known_ns'] is not None and not sample_supplies_duration:
        text += f'，{row["caliber"]} 累计 {ms(row["known_ns"])}'
        if row['measured_frames'] < row['frames']:
            text += f'（{row["measured_frames"]} 帧有时长）'
    operations = row['operations']
    if operations and operations[0][1] * 2 > row['frames']:
        name, frames = operations[0]
        text += f'，其中 {frames} 帧见于{name}' if len(operations) > 1 else f'，均见于{name}'
    return text


def render_themes(packet, themes, evidence):
    from .single_version_resources import render_resource_leads
    from .summary_editor import fact_html, section_html

    version = 'operation_count' in packet
    heading = '<h4>重点结论</h4>' if version else '<h3>主要问题</h3>'
    out = [f'<div class="single-version-themes">{heading}']
    items = []
    pending_leads = list(packet.get('operation_resource_leads', ()))
    resource_topics = {'app_io_wait_ns': 'io', 'runnable_ns': 'scheduling'}
    for index, theme in enumerate(themes):
        primary = [(ref, evidence[ref]) for ref in theme['evidence']]
        relation = theme['relation']
        topic = theme['topic']
        aggregates = [(ref, row) for ref, row in primary if row['kind'] == 'aggregate']
        waits = [(ref, row) for ref, row in primary if row['kind'] == 'trace_wait']
        title = TOPIC_LABELS.get(topic)
        if topic == 'ui_work' and {'measure', 'traversal'} <= {
                row['representative']['function'] for _, row in aggregates}:
            title = '界面测量和视图树遍历'
        facts = []
        breakpoint = ''
        if relation == 'parallel_frame':
            ordered = sorted(aggregates, key=lambda entry: entry[1]['topic'] == 'locks')
            vsync = ordered[0][1]['representative']['vsync']
            prefix = '测量和遍历之后，' if index and themes[index - 1]['topic'] == 'ui_work' else ''
            judgement = f'Vsync {vsync} 同帧记录到多项等待相关证据' if version else f'{prefix}继续追 Vsync {vsync} 的等待链'
            for ref, row in ordered:
                sample = row['representative']
                point = _point_label(sample['point'])
                if row['topic'] == 'application_work' and sample['linked_thread'] and sample['wait_context']:
                    fact = (f'帧线程等待期间，{sample["linked_thread"]} 上的 {point or row["title"]} '
                            f'有 {ms(sample["known_ns"])} Running')
                elif row['topic'] == 'locks':
                    location = f'{point} 附近的 ' if point else ''
                    fact = f'同帧还记录到 {location}{row["title"]}，实测阻塞 {ms(sample["known_ns"])}'
                else:
                    location = f'，点位 {point}' if point else ''
                    fact = f'同帧记录到{row["title"]}，{row["caliber"]} {ms(sample["known_ns"])}{location}'
                facts.append(f'{escape(fact)}。 <a href="#summary-{ref}">[{ref}]</a>')
            quantity = '两条' if len(ordered) == 2 else '这些'
            target = '实际持锁线程及具体同步对象' if any(row['topic'] == 'locks' for _, row in ordered) else '各项观测之间的具体同步对象'
            breakpoint = f'{quantity}证据只确认同帧，仍需核实{target}'
        elif relation == 'same_blocking_point':
            operations = len({row['operation'] for _, row in waits})
            judgement = f'{operations} 项操作的代表帧均定位到 {waits[0][1]["point"]} 的 I/O 等待'
        elif relation == 'across_operations':
            covered = set.intersection(*({name for name, _ in row['operations']} for _, row in aggregates))
            judgement = f'{len(covered)} 项操作均记录到{title}'
        elif version:
            if waits:
                judgement = f'代表帧记录到 {waits[0][1]["point"]} 的 I/O 等待'
            elif len(aggregates) == 1:
                judgement = aggregates[0][1]['title']
            else:
                judgement = title
        else:
            if waits:
                action = '优先查' if index == 0 else '继续核查'
                judgement = f'{action} I/O 等待'
            elif topic == 'cpu_supply':
                judgement = title + '留作待验证线索'
            else:
                judgement = ('优先查' if index == 0 else '继续查') + title
        if relation != 'parallel_frame':
            representative = max(aggregates, key=lambda entry: entry[1]['representative']['known_ns'] or 0) if aggregates else None
            for ref, row in aggregates:
                sample = row['representative']
                sample_supplies_duration = (
                    not waits and (ref, row) == representative and row['frames'] == 1 and not row['estimated']
                    and row['known_ns'] == sample['known_ns']
                    and (sample['point'] or sample['bound_stage'] or sample['function']))
                fact = escape(_aggregate_text(row, complete=packet['complete'],
                                              sample_supplies_duration=sample_supplies_duration))
                facts.append(f'{fact}。 <a href="#summary-{ref}">[{ref}]</a>')
            if waits:
                best_ref, best = max(waits, key=lambda entry: entry[1]['known_ns'])
                for ref, row in waits:
                    scope = row['operation'] + '的 ' if version else ''
                    fact = (f'{scope}{row["queried_count"]} 个已查代表帧中有 {row["matching_count"]} 个'
                            f'记录到 {row["point"]} 的 I/O 等待')
                    if ref == best_ref:
                        fact += f'。其中 Vsync {best["vsync"]} 有 {ms(best["known_ns"])} 等待绑定到该点'
                        if best['bound_stage']:
                            fact += '。' + best['bound_stage']
                    facts.append(f'{escape(fact)}。 <a href="#summary-{ref}">[{ref}]</a>')
                breakpoint = f'确认 {best["point"]} 对应的具体文件和设备请求'
                if not best['bound_stage']:
                    breakpoint += '，并定位这段等待落在哪个应用阶段'
            else:
                ref, row = representative
                sample = row['representative']
                point = _point_label(sample['point']) or sample['function']
                stage = sample['bound_stage']
                if topic == 'locks':
                    breakpoint = f'确认 {point or row["title"]} 的实际持锁线程及其持锁期间的工作'
                    if not stage:
                        breakpoint += '，并定位等待所在的应用阶段'
                elif topic in {'ui_work', 'application_work'} and point:
                    breakpoint = f'定位 {point} 内耗时最高的子调用或执行区间'
                elif topic == 'cpu_supply':
                    breakpoint = '在帧线程的 Running 区间核对频点变化及对应的实际执行耗时'
                elif topic == 'scheduling':
                    breakpoint = f'核对 {sample["linked_thread"] or point or "帧线程"} 等待期间的 CPU 争用方或同步对象'
                else:
                    breakpoint = f'在 Vsync {sample["vsync"]} 定位{row["title"]}对应的具体线程或调用点'
                if sample['known_ns'] is not None and not row['estimated'] and (point or stage):
                    fact = f'以 Vsync {sample["vsync"]} 为例，'
                    if topic in {'ui_work', 'application_work'} and sample['calls'] and sample['function']:
                        calls = '两次' if sample['calls'] == 2 else f'{sample["calls"]} 次'
                        if stage and sample['function'] in stage:
                            fact += f'{stage}内{calls}调用'
                        else:
                            fact += f'{calls} {sample["function"]} 调用'
                        fact += f'，{row["caliber"]} 共 {ms(sample["known_ns"])}'
                    else:
                        detail = '，'.join(dict.fromkeys(part for part in (stage, point) if part))
                        fact += f'{detail}，{row["caliber"]} {ms(sample["known_ns"])}'
                    if topic == 'locks' and sample['closing_waker']:
                        fact += f'。等待结束时观察到 {sample["closing_waker"]} 唤醒'
                    facts.append(f'{escape(fact)}。 <a href="#summary-{ref}">[{ref}]</a>')
        for ref in theme['context']:
            resource = evidence[ref]
            duration = ms(resource['fully_occupied_runnable_ns'])
            fact = f'Vsync {resource["vsync"]} 的这段 Runnable 等待持续 {duration}，当时可运行核均忙'
            facts.append(f'{escape(fact)}。 <a href="#summary-{ref}">[{ref}]</a>')
        if theme['context']:
            breakpoint = '定位上述 Runnable 区间内各可运行核上的 CPU 占用线程'
        body = '<li><strong>' + escape(judgement) + '</strong><p>' + ' '.join(facts)
        linked_leads = [lead for lead in pending_leads if resource_topics.get(lead['metric']) == topic]
        if linked_leads:
            body += ' ' + render_resource_leads(linked_leads)
        pending_leads = [lead for lead in pending_leads if lead not in linked_leads]
        if linked_leads and waits:
            breakpoint = '核实整段执行里哪些等待可归到上述阻塞点，并' + breakpoint
        if version:
            if waits:
                body += ' 现有证据尚未确认具体文件和设备请求。'
            elif relation == 'parallel_frame':
                body += ' 现有证据只确认这些观测发生在同一帧，具体同步关系尚未确认。'
            elif topic == 'locks':
                body += ' 现有证据尚未确认实际持锁线程及其工作。'
        else:
            transition = ' ' if relation == 'parallel_frame' else ' 接下来需要'
            body += transition + escape(breakpoint) + '。'
        body += '</p></li>'
        frames = max((row['frames'] for _, row in aggregates), default=None)
        items.append(fact_html(body, f'single-problem-{index}', frames))
    out.append(section_html('version' if version else 'frames', items))
    if pending_leads:
        out.append('<p>' + render_resource_leads(pending_leads) + '</p>')
    return ''.join(out) + '</div>'
