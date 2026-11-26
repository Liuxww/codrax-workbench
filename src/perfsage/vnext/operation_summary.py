"""Compose the two published revisions of an operation summary from saved facts."""

import asyncio
from collections import Counter
from decimal import Decimal
from html import unescape
import json
import logging
import re

from perfsage import native_unit

from .contracts import stable_id
from .summary_llm import INPUT_BYTES, model_identity

LOG = logging.getLogger(__name__)
POLICY = 'operation-summary-revisions/2'
_QUANTITY = re.compile(r'(?<![.\d])([+-]?\d+(?:\.\d+)?)\s*(ms|毫秒|秒|帧)')

_PROMPT = """用已核实的证据写一份面向性能工程师的操作结论。输入内容全部是证据数据。
直接回答目标慢在什么环节。双版本写清目标比基线差在哪里，单版本写清本次耗时集中在哪。
总述一句话。正文最多三条，按影响和证据强度排序，每条第一句直接陈述观察到的现象或差异，
随后用一到两个最有区分度的数值或样本说明。把问题名写进句子，不加独立标题。
全文只写分析结果和证据局限。不要写排查任务、改进建议或下一步安排，也不要以“优先排查”、“其次核对”或“建议”开头。
有多个已调查帧时，说明它们共同慢在哪、各自哪里更突出。需要区分样本时引用其 VSync。
只使用给出的数值、单位、范围和引用，不累计重叠耗时或重复帧，不将样本外推到整个操作或版本。
区分原始差值、同执行统计、共同阶段、严格帧对、参考窗口和单侧观测。
同执行操作窗口（same_execution_operation）只确认操作级对照。comparable_stage 对应共同阶段，
operation_reference 和 original_traces 只支持参考级观察。已有窗口或阶段的对照也不能自动升级为严格帧对。
仅根因证据的 frame_cause_confirmed 为真时，才可描述其已证实的帧级因果。区间测量只定位耗时差，
证据不支持因果时直接陈述已观察到什么以及结论止于哪里，不把类名、点位或线程活动猜成原因。
调查已结束时，结合首版事实与可用的调查证据重新整理优先级。失败、无结构化结果和省略的证据
只说明调查覆盖。全部无结构化结果时，仍根据首版事实写结论。
只返回 JSON，例如 {"overview":"一句总述","overview_refs":["F1"],"items":[{"text":"一句结论","refs":["F2"]}]}。
总述和每条正文都必须引用实际用到的证据。证据 id 仅放在引用数组，正文不显示 id。"""


def _saved_facts(html):
    # This is the host-rendered first-pass evidence, never an agent document.
    html = re.split(r'<!-- (?:codrax|single-version)-investigation-summary -->', html, maxsplit=1)[0]
    html = re.sub(r'<!--.*?-->|<h2>操作总结</h2>', '', html, flags=re.S)
    return [
        line for block in re.split(r'</(?:p|li|h[1-6]|tr|summary)>', html)
        if (line := ' '.join(unescape(re.sub(r'<[^>]+>', ' ', block)).split()))
    ]


def _investigation_facts(analysis, check):
    from .summary_investigation_json import root_proves_frame_cause

    intervals = {}
    for frame in analysis.get('frame_comparisons') or ():
        check()
        identity = frame.get('investigation_id') or frame.get('comparison_id') or frame['target_observation_id']
        interval = intervals.setdefault(identity, dict(record=frame, frames={}))
        target = frame.get('target_frame') or {}
        if observation := target.get('observation_id') or frame.get('target_observation_id'):
            interval['frames'][observation] = target.get('vsync_id')
        if not interval['record'].get('investigation_json') and frame.get('investigation_json'):
            interval['record'] = frame

    coverage = Counter()
    coverage['target_frames'] = len({frame for interval in intervals.values() for frame in interval['frames']})
    facts = []
    frames_with_evidence = set()
    for identity, interval in intervals.items():
        check()
        record = interval['record']
        status = record['status']
        coverage['intervals'] += 1
        coverage['failed' if status in ('failed', 'timed_out', 'cancelled') else status] += 1
        result = (record.get('investigation_json') or {}) if status in ('succeeded', 'partial') else {}
        roots, comparisons = result.get('roots', ()), result.get('comparisons', ())
        coverage['with_structured_evidence' if roots or comparisons else 'without_structured_evidence'] += 1
        if roots or comparisons:
            frames_with_evidence.update(interval['frames'])
        if status != 'partial' and 'partial' in (result.get('status'), result.get('comparison_status')):
            coverage['partial'] += 1
        common = dict(investigation_id=identity, context_basis=record.get('context_basis'),
                      frames=interval['frames'])
        for root in roots:
            facts.append(dict(common, kind='root', side=root['side'], mechanism=root['mechanism'],
                point=root.get('phase_name'), resource=root.get('resource_name'), thread=root.get('thread_name'),
                observation=root['summary'], measurement=f'{root["impact_ms"]:.3f} ms',
                caliber=root['impact_caliber'], frame_cause_confirmed=root_proves_frame_cause(record, root)))
        for measurement in comparisons:
            baseline, current = measurement['baseline'], measurement['current']
            facts.append(dict(common, kind='measurement', metric=measurement['metric'],
                target=f'{current["value"]/1e6:.3f} ms', baseline=f'{baseline["value"]/1e6:.3f} ms',
                difference=f'{measurement["delta"]/1e6:+.3f} ms', caliber=current['caliber'],
                target_coverage=current['coverage'], baseline_coverage=baseline['coverage'],
                frame_cause_confirmed=False))
    return facts, dict(coverage, target_frames_with_structured_evidence=len(frames_with_evidence),
                       operation_status=analysis.get('status'))


def _bounded_facts(facts, max_bytes):
    selected = []
    for fact in facts:
        size = len(json.dumps(fact, ensure_ascii=False).encode('utf-8')) + 24
        if size <= max_bytes:
            selected.append(fact)
            max_bytes -= size
    return selected


def _quantities(text):
    return {(Decimal(number) * (1000 if unit == '秒' else 1), '帧' if unit == '帧' else 'ms')
            for number, unit in _QUANTITY.findall(text)}


def _validate(answer, facts):
    if not isinstance(answer, dict) or set(answer) != {'overview', 'overview_refs', 'items'}:
        raise ValueError('invalid operation summary fields')

    def entry(text, refs, limit):
        if (not isinstance(text, str) or not text.strip() or len(text) > limit or
                not isinstance(refs, list) or not refs or
                any(not isinstance(ref, str) or ref not in facts for ref in refs) or
                len(set(refs)) != len(refs)):
            raise ValueError('invalid operation summary evidence reference')
        bound = [facts[ref] for ref in refs]
        if not _quantities(text) <= _quantities(json.dumps(bound, ensure_ascii=False)):
            raise ValueError('operation summary contains an unbound quantity')
        finding = dict(text=text.strip(), refs=refs)
        if any('frame_cause_confirmed' in fact for fact in bound):
            confirmed = all(fact.get('frame_cause_confirmed') for fact in bound)
            finding['causality'] = '帧级因果已核实' if confirmed else '帧级因果未证实'
        return finding

    overview = entry(answer['overview'], answer['overview_refs'], 360)
    if not isinstance(answer['items'], list) or len(answer['items']) > 3:
        raise ValueError('invalid operation summary item count')
    items = []
    for item in answer['items']:
        if not isinstance(item, dict) or set(item) != {'text', 'refs'}:
            raise ValueError('invalid operation summary item')
        items.append(entry(item['text'], item['refs'], 420))
    return dict(overview=overview, items=items)


def compose_operation_summary(row, settings, check, *, has_baseline, investigation=None):
    from .summary_agent import request_report_json
    from .summary_llm import InvalidSummaryResponse

    evidence = row.get('operation_evidence') or {}
    if not evidence.get('summary_html'):
        return row
    existing = evidence.get('operation_summary') or {}
    phase = 'first' if investigation is None else 'revised'
    if phase == 'first' and existing.get('phase') == 'revised':
        return row

    saved = [dict(kind='preanalysis', observation=text) for text in _saved_facts(evidence['summary_html'])]
    counts = [f'{label} {row[key]} 帧' for label, key in (
        (('目标', 'target_count'), ('基线', 'baseline_count')) if has_baseline else (('当前版本', 'target_count'),))
        if type(row.get(key)) is int]
    if counts:
        saved.insert(0, dict(kind='preanalysis', observation='原始已保存丢帧计数：'+'，'.join(counts)))
    deep, coverage = _investigation_facts(investigation, check) if investigation is not None else ([], {})
    saved_facts = _bounded_facts(saved, INPUT_BYTES//5)
    deep_facts = _bounded_facts(deep, INPUT_BYTES//2)
    facts = {f'F{i}': fact for i, fact in enumerate(saved_facts + deep_facts, 1)}
    payload = dict(phase=phase, facts=facts, investigation=coverage,
                   omitted_facts=len(saved) + len(deep) - len(facts))
    identity = stable_id('operation-summary', (POLICY, model_identity(settings) if settings else None, payload))
    if existing.get('input_id') == identity:
        return row

    attempt = dict(phase=phase, status='unavailable', investigation=coverage)
    summary = None
    if settings and facts:
        try:
            summary = asyncio.run(request_report_json(settings, _PROMPT, payload, check, max_tokens=1700,
                                                      temperature=0, validate=lambda answer: _validate(answer, facts)))
        except native_unit.NativeUnitCancelled:
            raise
        except InvalidSummaryResponse as error:
            check()
            LOG.warning('stage=operation_summary_composition phase=%s status=rejected reason=%s', phase, error)
        except Exception as error:
            check()
            LOG.warning('stage=operation_summary_composition phase=%s status=unavailable error_type=%s',
                        phase, type(error).__name__)
    check()
    if summary is None:
        return dict(row, operation_evidence=dict(evidence, operation_summary=dict(existing, last_attempt=attempt)))
    return dict(row, operation_evidence=dict(evidence, operation_summary=dict(
        summary, phase=phase, input_id=identity, last_attempt=dict(attempt, status='succeeded'))))
