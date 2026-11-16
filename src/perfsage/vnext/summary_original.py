"""Existing statistical conclusion with the autonomous agent's original prose.

No model is called to extract, validate, rewrite or structure the answer.
SavedStatistics remains the sole owner of numerical report projections.
"""
from pathlib import Path
import json

from perfsage import native_unit
from perfsage.report_recovery import atomic_json
from .execution_control import check_cancelled
from .importer import digest
from .summary_evidence import SummaryEvidence
from .summary_llm import render_saved_summary

TRANSPORT = 'codrax-original-summary/1'
PRESENTATION = 'original-summary/5-inline-answer'


def invoke_summary(directory, packet, timeout, cancelled, investigations):
    directory = Path(directory)
    check = lambda: check_cancelled(cancelled)
    check()
    evidence = SummaryEvidence(packet['evidence_path'], packet, check)
    try:
        version = packet['analysis_task'] == 'version_investigation_summary'
        operation = packet.get('operation') or {}
        has_baseline = packet.get('has_baseline', operation.get('has_baseline', True))
        question = ('解释版本间劣化差在哪、问题出在哪、调查证据能支持多少数量差异。'
                    if has_baseline else '调查当前版本的主要丢帧问题。')
        question += '自主选择代表执行和对照，可调查冷热构成、帧内点位及帧间操作时序；宿主线索仅供参考。'
        original = None
        failure = None
        raw_html = raw_markdown = ''
        try:
            if version:
                original = investigations.investigate_version(packet.get('operation_summaries') or [], question, check, timeout)
            else:
                original = investigations.investigate(operation['operation_id'], question, check, timeout)
            paths = original.get('report') or {}
            # Decode bytes directly: preserve CRLF, BOM and all original markup.
            # Presentation selects answer sections; the original stays intact.
            if original.get('status')=='not_applicable':
                pass
            elif not paths:
                failure=original.get('failure') or dict(step='codrax_summary',error_type='MissingReport',error='agent report unavailable')
            else:
                raw_html = Path(paths['html_path']).read_bytes().decode('utf-8')
                if not raw_html:raise ValueError('codrax summary HTML is empty')
            if paths.get('markdown_path'):
                raw_markdown = Path(paths['markdown_path']).read_bytes().decode('utf-8')
        except native_unit.NativeUnitCancelled:
            raise
        except Exception as error:
            check()
            failure = dict(step='codrax_summary', error_type=type(error).__name__, error=str(error))
        check()
        deterministic=bool(original and original.get('status')=='not_applicable')
        status = 'not_applicable' if deterministic else original.get('status', 'failed') if original and raw_html else 'failed'
        complete = (status == 'succeeded' or deterministic) and failure is None
        source = ((packet.get('version_overview') or {}).get('version_comparison') or {}) if version else operation
        root_rows = evidence.statistics.display_groups(list(evidence.statistics.roots))
        display = dict(presentation='compact/1', original_presentation=PRESENTATION, agent_status=status, has_baseline=has_baseline,
            report_title=operation.get('test_scene_name') or '数量差异与主要问题',
            summary='', highlights=[], agent_answer_html=raw_html, agent_answer_markdown=raw_markdown,
            totals=dict(target_frames=source.get('target_frame_count' if version else 'target_count'),
                baseline_frames=source.get('baseline_frame_count' if version else 'baseline_count'),
                frame_delta=source.get('frame_count_delta')),
            issues=[dict(title='原始根因统计', priority='', detail='', recommendation='',
                root_statistics=root_rows, patterns=[], evidence_refs=[])] if root_rows else [],
            other_issues='', limitations='' if complete else 'agent 分析未完整完成，保留现有统计及已生成的原文。')
        if deterministic:
            display['deterministic_notice']='基线没有对应的 Trace'
            display['summary']=display['deterministic_notice']
        operations = packet.get('operations') or evidence.header.get('operations') or [operation]
        labels = {op['operation_id']:op.get('test_scene_name') or op.get('atom_scene_operation') or '当前操作'
            for op in operations if op.get('operation_id')}
        execution_ids = sorted({item['test_case_execution_id'] for item in evidence.executions.values()})
        labels.update({identity:'执行 '+str(i) for i,identity in enumerate(execution_ids,1)})
        report_path = ((original or {}).get('report') or {}).get('html_path')
        label_index = Path(report_path).parent/'facts-index.jsonl' if report_path else None
        if label_index and label_index.is_file():
            for line in label_index.read_text('utf8').splitlines():
                item = json.loads(line)
                if item.get('execution_id') and item.get('execution_label'):
                    labels[item['execution_id']] = item['execution_label']
        display['display_labels'] = labels
        comparison_scope=(original or {}).get('comparison_scope')
        if comparison_scope:
            comparison_scope=dict(comparison_scope,partitions=[p for p in comparison_scope['partitions'] if version or p['operation_id']==operation['operation_id']])
            display['comparison_scope']=comparison_scope
        detail = failure or (original or {}).get('failure')
        if detail:
            display['agent_failure'] = detail.get('step','codrax_summary')+': '+detail['error_type']+': '+detail['error']
        coverage = (packet.get('version_overview') or {}).get('execution_coverage_comparison')
        if not version and hasattr(investigations,'execution_coverage'):
            coverage=investigations.execution_coverage(operation['operation_id'])
            coverage={k:v for k,v in coverage.items() if k!='executions'}
        if coverage:
            display['execution_coverage_comparison'] = coverage
        report = render_saved_summary(directory, display, {}, operation=True)
        # These are transport/status receipts, not a claimed agent comparison JSON.
        receipt = dict(transport=TRANSPORT, agent_status=status, failure=failure,
            frame_comparisons=[row for row in (original or {}).get('frame_comparisons') or []
                               if version or row.get('operation_id') == operation['operation_id']],
            frame_comparison_diagnostics=(original or {}).get('frame_comparison_diagnostics') or [],
            generation_mode='deterministic_no_correspondence' if deterministic else 'agent_original',comparison_scope=comparison_scope,
            codrax_investigations=[original] if original and original.get('report') else [],
            synthesis_status='complete' if complete else 'partial' if raw_html else 'unavailable')
        atomic_json(directory/'response.json', receipt, ensure_ascii=False)
        if digest(packet['evidence_path']) != packet['input_sha256']:
            raise ValueError('summary facts changed during agent execution')
        return dict(report, **receipt, answer={}, display_answer=display)
    finally:
        evidence.close()
