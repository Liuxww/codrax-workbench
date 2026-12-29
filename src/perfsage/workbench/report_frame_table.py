"""Query published frame cards. Keep each observation and its saved pairing together."""
from collections import Counter
from decimal import Decimal
import mmap
import re

import ijson

from .report_document import _blocks, _PRIVATE
from .report_references import CARD_SECTIONS


def card_reference(revision, section, side, index):
    return f"{revision}:-5{int(side == 'baseline')}{CARD_SECTIONS.index(section)}{index:010d}"


def frame_platform_label(frame, section):
    # A platform tab groups comparisons, not the runtime of both observations.
    labels={'guest':'卓易通客体','harmony':'鸿蒙','aosp':'安卓','unassigned':'安卓'}
    return labels.get(frame.get('application_environment')) or labels.get(section) or frame.get('platform') or '未知'


def comparison_grade(card):
    """A ledger counterpart can be shown without establishing a paired difference."""
    match=card.get('baseline_match') or {}
    review=card.get('matching_review') or {}
    decision=review.get('original_decision') or review.get('decision')
    if match.get('reference_only') or decision in ('reference_only','no_correspondence','insufficient','target_only'):
        return 'reference_only'
    if not match.get('matched'):
        return 'unconfirmed'
    return 'fallback' if '兜底' in (match.get('reason') or '') else 'confirmed'


def validate_card(value):
    from .contracts import WorkbenchError, fields
    keys=('revision','section','side','index')
    card=fields(value,keys,keys)
    if (not isinstance(card['revision'],str) or not re.fullmatch('[a-f0-9]{64}',card['revision'])
            or card['section'] not in CARD_SECTIONS or card['side'] not in ('target','baseline')
            or type(card['index']) is not int or not 0<=card['index']<10**10):
        raise WorkbenchError('invalid_frame',message='帧定位信息不完整，请刷新报告。')
    return card_reference(**card)


def validate_related(rows):
    from .contracts import WorkbenchError, fields
    from .identifiers import JOB_ID
    if not isinstance(rows,list) or len(rows)>2:
        raise WorkbenchError('invalid_frame')
    cards={}
    for number,row in enumerate(rows,1):
        fields(row,('job_id','frame','vsync'),('job_id','frame'))
        if 'vsync' in row and type(row['vsync']) is not int:
            raise WorkbenchError('invalid_frame')
        job=row['job_id']
        if not isinstance(job,str) or not re.fullmatch(JOB_ID,job):
            raise WorkbenchError('invalid_frame')
        cards[number]=(job,validate_card(row['frame']),row.get('vsync'))
    return cards


# Locate containers in the renderer's UTF-8 payload without decoding earlier
# cards. Quoted text (including escaped quotes) cannot introduce a delimiter.
_CONTAINER = re.compile(rb'"(frame|items|baseline_items)"\s*:\s*[\[{]|"[^"\\]*(?:\\.[^"\\]*)*"|[][{}]')


def _card_span(data, start, end, collection, index, check):
    """Find only the direct child at frame.<collection>[index] in the mapped block."""
    collection = collection.encode()
    depth = 0
    in_frame = False
    row_end = None
    checkpoint = start
    for token in _CONTAINER.finditer(data, start, end):
        if token.end() >= checkpoint:
            check()
            checkpoint = token.end() + 65536
        marker = data[token.end()-1]
        if marker == ord('"'):
            continue
        if marker in b'[{':
            if depth == 1:
                in_frame = token[1] == b'frame' and marker == ord('{')
            elif depth == 2 and in_frame and token[1] == collection and marker == ord('['):
                row_end = token.end()
                separator = b''
            elif depth == 3 and row_end is not None:
                # A missing or non-object row must never renumber later cards.
                if marker != ord('{') or data[row_end:token.start()].strip() != separator:
                    raise ValueError('invalid frame row')
                first = token.start()
            depth += 1
        else:
            depth -= 1
            if depth == 3 and row_end is not None:
                if index == 0:
                    return first, token.end()
                index -= 1
                row_end = token.end()
                separator = b','
            elif depth == 2 and row_end is not None:
                return None
    if depth:
        raise ValueError('incomplete report payload')


def _cards(data, side, check, charge, section=None, position=None, span_cache=None):
    collection = 'items' if side == 'target' else 'baseline_items'
    for root, kind, start, end in _blocks(data, check):
        if kind != 'json' or root not in CARD_SECTIONS:
            continue
        if section and root != section:
            continue
        prefix = 'frame.' + collection + '.item'
        index = 0
        if position is not None:
            def locate():
                return _card_span(data, start, end, collection, position, check)
            if span_cache:
                cache, stamp = span_cache
                span = cache.get(('frame-card-span', *stamp, root, collection, position, start), locate)
            else:
                span = locate()
            if not span:
                continue
            start, end = span
            charge(end - start)
            prefix = ''
            index = position
        batch = ijson.sendable_list()
        parser = ijson.items_coro(batch, prefix)
        for pos in range(start, end, 65536):
            check()
            stop = min(pos + 65536, end)
            if position is None:
                charge(stop - pos)
            parser.send(data[pos:stop])
            for card in batch:
                yield root, index, card
                index += 1
            batch.clear()
        parser.close()


def _measurements(frame, cause):
    values = {item['name']: item['value'] for item in frame.get('metrics') or []
              if item.get('unit', '').strip() == 'ms' and item.get('value') is not None}
    if frame.get('frame_duration_ms') is not None:
        values['duration_ms'] = frame['frame_duration_ms']
    matching = [r for r in frame.get('analysis_results') or [] if r.get('root_cause') == cause]
    evidence = matching[0].get('evidence', '') if len(matching) == 1 else ''
    impacts = [r['impact_ns'] for r in frame.get('problem_causes') or []
               if r.get('label') == cause and r.get('impact_ns') is not None]
    if len(impacts) == 1:
        values['impact_ms'] = Decimal(impacts[0]) / 1000000
    # Preserve the report's own metric labels. Ambiguous or repeated labels cannot be paired.
    fields = re.findall(r'(?:^|[，；：、])\s*([^，；：、\d]{1,40}?)\s+([0-9]+(?:\.\d+)?)\s*ms\b', evidence)
    counts = Counter(key for key, _ in fields)
    for key, value in fields:
        if counts[key] == 1 and key not in values:
            values[key] = Decimal(value)
    return evidence, values


def query_cards(path, report, query, excerpt_id, check, charge, *, span_cache=None):
    from ..vnext.result_store import ResultReadBudgetExceeded
    result = dict(job_id=report['job_id'], sha256=report['sha256'], excerpts=[])
    side = query.get('side', 'target')
    section = None
    position = None
    if excerpt_id:
        locator = excerpt_id.split(':')[1]
        side = 'baseline' if locator[2] == '1' else 'target'
        section = CARD_SECTIONS[int(locator[3])]
        position = int(locator[4:])
    metric = query.get('metric', 'impact_ms')
    sort = query.get('sort', 'value')
    offset = query.get('offset', 0)
    group = query.get('group_by', 'operation')
    groups = Counter()
    examples = {}
    available = set()
    records = []
    changes = Counter()
    try:
        with path.open('rb') as stream, mmap.mmap(stream.fileno(), 0, access=mmap.ACCESS_READ) as data:
            for root, index, card in _cards(data, side, check, charge, section, position, span_cache):
                key = card_reference(report['sha256'], root, side, index)
                if excerpt_id and key != excerpt_id:
                    continue
                # The baseline-only tab renders its own rows in the target slot too.
                frame = card['target']
                causes = frame.get('analysis_results') or []
                cause = (causes[0].get('root_cause') if causes else frame.get('root_cause')) or '未知'
                platform = frame_platform_label(frame, root)
                fields = dict(cause=cause, platform=platform, operation=card.get('atom_scene_operation') or '未知',
                              application=card.get('app_name') or '未知', case=card.get('test_scene_name') or '未知',
                              source=frame.get('source_id') or '未知')
                fields = {k:_PRIVATE.sub('[路径省略]', v) for k,v in fields.items()}
                if any(query.get(k) and query[k].casefold() not in v.casefold() for k,v in fields.items()):
                    continue
                vsync = frame.get('vsync_id')
                if query.get('vsync_id') is not None and query['vsync_id'] != vsync:
                    continue
                evidence, values = _measurements(frame, cause)
                available.update(values)
                value = values.get(metric)
                metrics = {k:str(v) for k,v in values.items()}
                baseline = card.get('baseline') if side == 'target' else None
                grade = comparison_grade(card)
                paired = bool(baseline and grade=='confirmed')
                visible = baseline and grade!='unconfirmed'
                other = delta = None
                label = '目标' if side == 'target' else '基线'
                text = f"{platform} {fields['application']} {fields['operation']}｜{cause}"
                peer_label = '匹配基线' if paired else '仅供参考的基线'
                if visible and baseline.get('application_environment'):
                    peer_label += ' · ' + frame_platform_label(baseline, root)
                for name, item in [(label, frame)] + ([(peer_label, baseline)] if visible else []):
                    if name == peer_label:
                        evidence, values = _measurements(item, cause)
                        if paired:
                            other = values.get(metric)
                    text += (f"｜{name} {item.get('source_id')} VSync {item.get('vsync_id')} "
                             + ' '.join(f'{k}={v}' for k,v in values.items()) + ' ms；' + evidence[:320])
                if side == 'target' and not visible:
                    text += '｜未匹配基线'
                text = _PRIVATE.sub('[路径省略]', text)
                if excerpt_id and causes:
                    # The card headline can be only an impact value. Keep the saved
                    # explanation with the same reference and leave details queryable.
                    for detail in causes[0].get('merged_explanations') or []:
                        evidence = _PRIVATE.sub('[路径省略]', detail.get('evidence') or '')
                        if evidence and evidence not in text and len(text)+len(evidence)+6 <= 1600:
                            text += '｜本帧补充：'+evidence
                if len(text) > 1600:
                    return dict(result, status='incomplete', message='帧证据过长，请按原文路径核验。')
                excerpt = dict(excerpt_id=key, text=text)
                if excerpt_id:
                    collection = 'items' if side == 'target' else 'baseline_items'
                    # The renderer uses the original observation as frame_key, including baseline-only cards.
                    if card.get('frame_key'):
                        result['frame_filters'] = dict(observation_id=card['frame_key'], side=side)
                    return dict(result, status='ready', excerpts=[excerpt],vsync_id=vsync,
                                card_path=f'{root}.frame.{collection}.{index}')
                group_key = (platform, fields[group])
                groups[group_key] += 1
                if value is not None and other is not None:
                    delta = value - other
                    changes['增加' if delta > 0 else '减少' if delta < 0 else '持平'] += 1
                rank = delta if sort == 'delta' else value
                row = dict(platform=platform, source=fields['source'], vsync=vsync, cause=fields['cause'],
                           operation=fields['operation'], metrics=metrics,
                           value=value, baseline_vsync=baseline.get('vsync_id') if paired else None,
                           baseline=other, delta=delta, paired=paired)
                if metric == 'count':
                    examples.setdefault(group_key, (rank, row, excerpt))
                else:
                    records.append((rank, row, excerpt))
    except ResultReadBudgetExceeded:
        scope = '所选帧卡' if excerpt_id else '帧卡列表'
        return dict(result, status='incomplete', message=f'{scope}超出本轮剩余读取预算，未读完的内容不能据此判断缺失。')
    except (ValueError, ijson.JSONError):
        return dict(result, status='incomplete', message='报告中的帧卡数据无法完整解析，不能据此判断缺失。')
    if not groups:
        return dict(result, status='no_match', message='没有匹配帧卡。可放宽条件、查首因分布或检索原文。')
    grouped=groups.most_common()
    if metric == 'count':
        records=[examples[key] for key,_ in grouped]
        grouped=grouped[offset:]
    elif metric not in available and metric not in ('duration_ms','impact_ms'):
        return dict(result, status='invalid_query', message='请按 available 中的原名重选指标。',available=sorted(available)[:40])
    records.sort(key=lambda r: (r[0] is None, -(r[0] or 0)))
    page = records[offset:offset+20]
    if not page:
        return dict(result, status='no_match', message='已超出结果范围。')
    return dict(result, status='ready', excerpts=[r[2] for r in page],
                frame_page=dict(query=query, metric=metric, total=sum(groups.values()), changes=dict(changes),
                    measured=sum(r[1]['value'] is not None for r in records),
                    confirmed=sum(r[1]['paired'] for r in records), available=sorted(available)[:40],
                    groups=[(p,k,n) for (p,k),n in grouped[:20]], group_count=len(groups),
                    next_offset=offset+20 if offset+20<len(records) else None,
                    rows=[{k:str(v) if isinstance(v,Decimal) else v for k,v in r[1].items()} for r in page]))
