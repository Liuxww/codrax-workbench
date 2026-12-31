from __future__ import annotations

from html import escape
import json
import logging
import re
from pathlib import Path
import sys
from typing import Any, Dict, Optional


LOGGER = logging.getLogger("perfsage.pipeline")


class ReportRenderError(RuntimeError):
    pass


# Codrax agent's preview renderer emits a terminal, list-only reading appendix.
# Older operation drawers hold the same document escaped inside iframe srcdoc.
_CODRAX_APPENDIX_OPEN='<section class="aux">'
_CODRAX_APPENDIX_TITLE='<h2>阅读参考</h2>'
_CODRAX_APPENDIX_POINTER='<p class="aux">（树读法与各列口径见文末「阅读参考」）</p>'
_CODRAX_APPENDICES=tuple(
    (opening,re.compile(re.escape(opening)+r'\s*'+re.escape(title)+r'.*?'+re.escape(closing),re.S),pointer)
    for opening,title,closing,pointer in (
        (_CODRAX_APPENDIX_OPEN,_CODRAX_APPENDIX_TITLE,'</section>',_CODRAX_APPENDIX_POINTER),
        tuple(escape(part,quote=True) for part in (
            _CODRAX_APPENDIX_OPEN,_CODRAX_APPENDIX_TITLE,'</section>',_CODRAX_APPENDIX_POINTER)),
    )
)
_CODRAX_RUNTIME_ATTACHMENTS=tuple(
    re.compile(rf'{left}h2\b(?:(?!{right}).)*{right}\s*(?:运行时附件|Runtime Attachments)\s*{left}/h2{right}'
               rf'\s*{left}table\b(?:(?!{right}).)*{right}.*?{left}/table{right}\s*',re.I|re.S)
    for left,right in (('<','>'),('&lt;','&gt;'))
)
_CODRAX_RUNTIME_MARKDOWN=re.compile(
    r'^##[ \t]+(?:运行时附件|Runtime Attachments)[ \t]*\r?\n(?:[ \t]*\r?\n)*'
    r'(?:^[ \t]*\|[^\r\n]*(?:\r?\n|$))+',re.I|re.M)
# Saved summaries use list items, or divs after editing. Early name reviews had no marker.
_APPLICATION_REVIEW_FACT = re.compile(
    r'<(li|div)\b[^>]*\bdata-conclusion-kind="application-mismatch"[^>]*>.*?</\1>'
    r'|<li>执行 <code>[^<]*</code>，从名称推断的待测应用为 [^<]*<strong>(?:目标|基线)疑似跑错应用</strong>。</li>', re.S)
_LEGACY_OUTSIDE_STAGE_NOTE = re.compile(r'有目标丢帧落在已核实可比阶段之外的执行 ID：[^<。]*。')


def _project_operation_jank_distribution(evidence):
    from .vnext.operation_behavior_report import EVENT_KIND_LABELS, jank_stage_distribution

    executions = (evidence.get('execution_flow') or {}).get('executions', ())
    if not (distribution := jank_stage_distribution(executions)):
        return evidence
    pairs = distribution['execution_pairs']
    inside, outside = distribution['inside'], distribution['outside']
    stage = distribution['common_stage']
    scope = f'已核实的共同阶段（{stage}）' if stage else '已核实的共同阶段'
    timing = ''
    if duration := distribution.get('stage_duration_delta_ns'):
        lo, hi = duration
        if lo > 0 or hi < 0:
            start, end = sorted(abs(ns) for ns in duration)
            length = f'{start/1e6:.3f}' if start == end else f'{start/1e6:.3f} 至 {end/1e6:.3f}'
            timing = f'该阶段目标用时均比基线{"长" if lo > 0 else "短"} {length} ms。'
    delta = outside['target'] - outside['baseline']
    change = (f'目标多 {delta} 帧' if delta > 0 else f'目标少 {-delta} 帧' if delta < 0 else '两侧帧数相同')
    note = ('<p data-operation-jank-distribution><strong>应用行为与丢帧分布</strong>。'
            f'{pairs} 组同次操作中，{scope}内目标 {inside["target"]} 帧、基线 {inside["baseline"]} 帧。{timing}'
            f'其余已录区间内目标 {outside["target"]} 帧、基线 {outside["baseline"]} 帧，{change}。'
            '</p>')
    summary = _LEGACY_OUTSIDE_STAGE_NOTE.sub('', evidence.get('summary_html') or '')
    revision = evidence.get('operation_summary') or {}
    if revision.get('overview'):
        if any(item.get('overview_evidence') for item in revision.get('items', ())):
            markers = {}
            for execution in executions:
                for interval in execution.get('stages', ()):
                    for edge in ('start', 'end'):
                        for event in (interval.get(edge) or {}).values():
                            if event and (label := EVENT_KIND_LABELS.get(event.get('kind')) or event.get('name')):
                                markers.setdefault(label, set()).add(event.get('trace_point'))
            items = []
            for item in revision['items']:
                if item.get('overview_evidence'):
                    text = item['text']
                    for label, points in markers.items():
                        if len(points) == 1 and (point := next(iter(points))) and point != label:
                            text = re.sub(re.escape(label) + r'(?=至|期间|[前后])',
                                          lambda _: f'{label}（{point}）', text)
                    item = dict(item, text=text, stage_timing_note=timing)
                items.append(item)
            revision = dict(revision, items=items)
        return dict(evidence, summary_html=summary, operation_summary=dict(revision, jank_distribution_html=note))
    body, end, tail = summary.partition('</section>')
    return dict(evidence, summary_html=body + note + end + tail)


def _without_codrax_appendices(document):
    for opening,appendix,pointer in _CODRAX_APPENDICES:
        if opening in document:
            document=appendix.sub('',document)
        document=document.replace(pointer,'')
    for attachments in _CODRAX_RUNTIME_ATTACHMENTS:
        document=attachments.sub('',document)
    return document


def _project_operation_review(evidence):
    from .vnext.operation_behavior_report import application_mismatch_notes, render_application_review

    executions = (evidence.get('execution_flow') or {}).get('executions', ())
    notes = application_mismatch_notes(executions)
    if notes:
        notice = '<ul>' + ''.join(notes) + '</ul>'
    elif review := evidence.get('application_name_inference'):
        notice = render_application_review(review)
    else:
        return evidence

    revision = evidence.get('operation_summary') or {}
    if revision.get('overview'):
        return dict(evidence, operation_summary=dict(revision, application_review_html=notice))

    # Only the first part is the host's summary. Preserve any investigation appendix.
    summary = evidence.get('summary_html') or ''
    parts = re.split(r'(<!-- (?:codrax|single-version)-investigation-summary -->)', summary, maxsplit=1)
    body = _APPLICATION_REVIEW_FACT.sub('', parts[0])
    body = re.sub(r'<li(?: class="summary-synthesis" data-summary-topic="operation-behavior")?>\s*</li>', '', body)
    before, title, after = body.partition('<h2>操作总结</h2>')
    parts[0] = before + title + notice + after if title else notice + body
    return dict(evidence, summary_html=''.join(parts))


def _project_codrax_reports(overview, has_baseline, pack_answer, frame_links=None):
    projected=dict(overview)
    if apps:=overview.get('application_comparison'):
        # Keep the internal review record in analysis.json only.
        rows=[]
        for app in apps['rows']:
            summary=app.get('application_summary') or {}
            if 'review' in summary:
                app=dict(app,application_summary={k:v for k,v in summary.items() if k!='review'})
            rows.append(app)
        projected['application_comparison']=dict(apps,rows=rows)
    if (summary:=overview.get('agent_version_summary')) and summary.get('html'):
        html=_without_codrax_appendices(summary['html'])
        # Retain the review receipt separately. Place its observation with the version conclusion.
        opening='<section lang="zh-CN"><p>'
        head,marker,tail=html.partition('<!-- goal-review --><p><strong>系统资源</strong> · ')
        if marker and opening in head:
            observation,end,after=tail.partition('</p><!-- end-goal-review -->')
            if end:
                prefix,_,body=head.partition(opening)
                lead,close,rest=body.partition('</p>')
                html=prefix+opening+lead+('' if observation in lead else observation)+close+rest+after
        projected['agent_version_summary']=dict(summary,html=html)
    for group,rows_key in (('operation_comparison','rows'),('trace_frame_analysis','groups')):
        section=overview.get(group) or {}
        if not section.get(rows_key):
            continue
        rows=[]
        for row in section[rows_key]:
            if row.get('execution_alerts'):
                from .vnext.operation_validity import review_labels
                row=dict(row,execution_checks=review_labels(row))
                row.pop('execution_alerts')
            original_evidence=row.get('operation_evidence') or {}
            evidence=original_evidence
            if has_baseline and group=='operation_comparison' and evidence:
                evidence=_project_operation_review(evidence)
                evidence=_project_operation_jank_distribution(evidence)
                if statistics := row.get('operation_statistics'):
                    html = statistics.get('html', '')
                    from .vnext.operation_behavior_report import aligned_operation_statistics
                    clean, evidence = aligned_operation_statistics(row, evidence, _LEGACY_OUTSIDE_STAGE_NOTE.sub('', html))
                    if clean != html:
                        row = dict(row, operation_statistics=dict(statistics, html=clean))
            revision=evidence.get('operation_summary') or {}
            if published:=revision.get('overview'):
                from .vnext.operation_summary_evidence import operation_overview_wording, summary_wording

                wording = summary_wording if revision.get('presentation') == 'evidence_details' else operation_overview_wording
                from .vnext.operation_summary import comparison_wording
                from .vnext.operation_story import operation_lead
                bindings=(revision.get('finding_ir') or {}).get('bindings',{})
                facts={ref:b.get('fact',{}) for ref,b in bindings.items()}
                revision=dict(revision,overview=dict(published,text=wording(comparison_wording(published,facts))),
                              items=[dict(item,text=summary_wording(comparison_wording(item,facts))) for item in revision['items']])
                resources=evidence.get('resource_review') or {}
                if resources.get('highlight') or resources.get('frame_attribution'):
                    revision['resource_conclusion']=resources['text'].removeprefix('仅核实客体主线程，宿主资源未知。')
                if has_baseline and facts:
                    from .vnext.attribution_review import change_title
                    from .vnext.summary_statistics import version_issue_counts, version_pair_totals
                    for item in revision['items']:
                        cited=[facts[r] for r in item.get('refs',()) if facts.get(r)]
                        roots=[dict(f,operation='current') for f in cited if f.get('kind')=='preanalysis_root']
                        pairs=[f for f in cited if f.get('scope')=='issue_comparison']
                        if len(roots)!=1 or len(pairs)!=1:
                            continue
                        root=roots[0]
                        if not (pairs[0]['category']=='load' and pairs[0]['point'] in root.get('points',())
                                or pairs[0]['category']=='io' and root.get('category')=='io_blocking'):
                            continue
                        sources={'current':row}
                        counts=version_issue_counts(roots,sources)
                        if title:=change_title(root,version_pair_totals(roots),counts,sources):
                            item['change_title']=title
                if has_baseline and evidence.get('frame_count_balance'):
                    if lead:=operation_lead(row,evidence,revision,facts):
                        revision['reading_summary']=lead
                if frame_links is not None and group=='operation_comparison' and revision.get('finding_ir'):
                    frame_links.request(row,revision,evidence.get('frame_count_balance') or {})
                evidence=dict(evidence,operation_summary=revision)
            # Project warnings and jank statistics before dropping the raw execution flow.
            if group=='operation_comparison' and evidence:
                ledger=evidence.get('comparison_ledger') or {}
                gaps=ledger.get('gaps') or {}
                if 'execution_flow' in evidence or 'resources' in evidence or 'frame_count_balance' in evidence or 'targeted_resources' in gaps:
                    evidence=dict(evidence)
                    # The frame ledger has already supplied the statistics and links.
                    # Retain the full investigation input only in analysis.json.
                    evidence.pop('frame_count_balance',None)
                    evidence.pop('execution_flow',None)
                    evidence.pop('resources',None)
                    if 'targeted_resources' in gaps:
                        visible={k:v for k,v in gaps.items() if k!='targeted_resources'}
                        evidence['comparison_ledger']=dict(ledger,gaps=visible)
            if evidence is not original_evidence:
                row=dict(row,operation_evidence=evidence)
            if analysis:=row.get('agent_analysis'):
                analysis=dict(analysis)
                if (analysis.get('frame_decisions') or {}).get('schema')=='frame-decisions/2':
                    from .vnext.frame_investigation import depth_measurements
                    roster=analysis.pop('frame_decisions')
                    analysis['depth_rows']=[dict(vsync=f['vsync'],scope=f['scope'],text=f['observation'])
                                            for f in depth_measurements(roster)]
                frames=analysis.get('frame_comparisons') or []
                staged_comparison=(has_baseline and evidence.get('summary_html') and row.get('operation_statistics')
                    and (revision or evidence.get('investigation_html') or frames or overview.get('operation_summary_completed_stages')))
                if group=='operation_comparison' and staged_comparison:
                    # The drawer uses operation_statistics and opens the frame
                    # answers individually in this layout.
                    analysis.pop('html',None)
                elif analysis.get('html'):
                    analysis['html']=_without_codrax_appendices(analysis['html'])
                if frames:
                    projected_frames=[]
                    for frame in frames:
                        # Keep investigation diagnostics and local files in analysis.json.
                        frame={k:v for k,v in frame.items() if k not in ('attempts','investigation_json_path','report')}
                        if frame.get('clips'):
                            frame['clips']=[{k:v for k,v in clip.items() if k!='path'} for clip in frame['clips']]
                        if frame.get('answer_html'):
                            html=_without_codrax_appendices(frame.pop('answer_html'))
                            # The original answer iframe has no script permissions.
                            html=re.sub(r'<script\b[^>]*>.*?</script\s*>','',html,flags=re.I|re.S)
                            if reference:=pack_answer(html):
                                frame['answer_html_ref']=reference
                            else:
                                frame['answer_html']=html
                        if frame.get('answer_html_ref') or (frame.get('answer_html') or '').strip():
                            frame.pop('answer_markdown',None)
                        elif markdown:=frame.get('answer_markdown'):
                            frame['answer_markdown']=_CODRAX_RUNTIME_MARKDOWN.sub('',markdown)
                        projected_frames.append(frame)
                    analysis['frame_comparisons']=projected_frames
                row=dict(row,agent_analysis=analysis)
            if group=='operation_comparison' and overview.get('application_comparison'):
                from .vnext.finding_evidence import operation_key
                row=dict(row,operation_id=operation_key(row))
            rows.append(row)
        projected[group]=dict(section,**{rows_key:rows})
    return projected


def _compact_trace_marks(evidence):
    """Share repeated display fields; retain ordered exact event references."""
    from itertools import groupby
    if not isinstance(evidence,dict):return evidence
    def shared_fields(mark):
        label=mark.get('label') if isinstance(mark,dict) else None
        if (not isinstance(label,str) or 'id' not in mark or 'events' in mark or
                not any(name in label.upper() for name in ('IO阻塞','I/O阻塞','CPU调度延迟'))):return None
        return {key:mark[key] for key in ('source_id','thread_id','refkind','rank','label') if key in mark}
    result=evidence
    for side in ('target','baseline'):
        window=evidence.get(side)
        if not isinstance(window,dict):continue
        marks=window.get('evidence_events') or []
        packed=[];changed=False
        for common,group in groupby(marks,key=shared_fields):
            run=list(group)
            if common is not None and len(run)>1:
                packed.append(dict(common,events=[{key:value for key,value in mark.items()
                    if key not in common} for mark in run]))
                changed=True
            else:packed.extend(run)
        if changed:
            if result is evidence:result=dict(evidence)
            result[side]=dict(window,evidence_events=packed)
    return result


def _compact_frame_item(item):
    if not isinstance(item,dict):return item
    from .report_html_projection import project_frame_fields
    result=project_frame_fields(item)
    if result.get('trace_evidence'):
        evidence=_compact_trace_marks(result['trace_evidence'])
        if evidence is not result['trace_evidence']:
            if result is item:result=dict(item)
            result['trace_evidence']=evidence
    return result


class ReportRenderer:
    """Render the bundled Jinja report as one self-contained offline HTML file."""

    def __init__(
        self,
        project_root: Optional[Path] = None,
        template_dir: Optional[Path] = None,
        static_dir: Optional[Path] = None,
    ):
        root = project_root or Path(__file__).resolve().parents[2]
        source_templates=root / "templates"
        source_static=root / "static"
        installed_root=Path(sys.prefix)
        self.template_dir = template_dir or (source_templates if source_templates.is_dir() else installed_root / "templates")
        self.static_dir = static_dir or (source_static if source_static.is_dir() else installed_root / "static")

    def asset_paths(self):
        """Template, style sheet and scripts in their actual embedding order."""
        return (self.template_dir / "report.html", self.static_dir / "report.css", self.static_dir / "platform_payload.js",
                *(self.static_dir / name for name in
                  ("frame_trace_evidence.js", "frame_evidence_sheet.js", "resource_tables.js", "replay_artwork.js", "user_operation_replay.js",
                   "report.js", "local_trace.js")))

    def _template(self, report_data, report_title):
        try:
            from jinja2 import Environment, FileSystemLoader, select_autoescape
        except ImportError as exc:
            raise ReportRenderError(
                "Jinja2 is required for report rendering; reinstall the complete workbench package"
            ) from exc

        template_path, css_path, platform_reader, *scripts = self.asset_paths()
        for path in (template_path, css_path, self.static_dir / "report.js"):
            if not path.is_file():
                raise ReportRenderError("report asset not found: %s" % path)

        environment = Environment(
            loader=FileSystemLoader(str(self.template_dir)),
            autoescape=select_autoescape(["html", "xml"]),
        )
        template = environment.get_template("report.html")
        context = dict(
            report_title=report_title,
            report_data=report_data,
            report_css=css_path.read_text(encoding="utf-8"),
            platform_reader=platform_reader.read_text(encoding="utf-8"),
            report_js="\n".join(p.read_text(encoding="utf-8") for p in scripts if p.exists()),
        )
        return environment, template, context

    def chunks(self, report_data, report_title="codrax分析报告", transform=None, lazy_evidence=False,scratch_dir=None,platform_view=None):
        from contextlib import ExitStack
        with ExitStack() as resources:
            yield from self._chunks(report_data,report_title,transform,lazy_evidence,resources,scratch_dir,platform_view)

    def _chunks(self, report_data, report_title, transform, lazy_evidence, resources,scratch_dir,platform_view):
        """Stream the data script without allocating a full JSON/HTML copy.

        The shell is still rendered by the same template. Its other tojson
        filters, HTML escaping and branding stay unchanged. Repeated trace
        marks share display fields; JSON escaping follows Jinja's policy.
        """
        from itertools import islice
        from base64 import b64encode
        from gzip import compress
        from hashlib import sha256
        from markupsafe import Markup
        from .vnext.external_rows import JsonRows
        self._validate_data(report_data,defer_rows=lazy_evidence)
        # At most three short-lived streams per platform (two sides and evidence).
        spool_bytes=4*1024*1024
        LOGGER.info(json.dumps({'stage':'html_render','status':'started'},sort_keys=True))
        sidecars=[]
        def append_sidecar(identity,value):
            nonlocal sidecars
            if not isinstance(sidecars,JsonRows):
                sidecars=resources.enter_context(JsonRows(directory=scratch_dir,spool_bytes=spool_bytes))
            sidecars.append_row((identity,value))

        answer_ids={}
        def pack_answer(html):
            encoded=json.dumps(html,ensure_ascii=False).encode('utf-8')
            if len(encoded)<4096:return None
            digest=sha256(encoded).digest()
            if digest not in answer_ids:
                packed=b64encode(compress(encoded,compresslevel=3,mtime=0)).decode('ascii')
                identity=None
                if len(packed)<len(encoded):
                    identity='codrax-answer-'+str(len(answer_ids))
                    append_sidecar(identity,packed)
                answer_ids[digest]=identity
            return answer_ids[digest]

        # Failure diagnostics stay in the saved result, never in public HTML
        # or its embedded REPORT_DATA payload.
        has_baseline=bool((report_data.get('report_layout') or {}).get('has_baseline'))
        from .vnext.report import OperationFrameLinks
        frame_links=OperationFrameLinks()
        overview=_project_codrax_reports(report_data['overview'],has_baseline,pack_answer,frame_links)
        report_data=dict(report_data,overview=overview)
        summary=overview.get('agent_version_summary')
        if isinstance(summary,dict) and summary.get('status')!='succeeded':
            report_data=dict(report_data,overview=dict(overview,
                agent_version_summary=dict(status=summary.get('status','failed'),
                    transport='direct_llm' if summary.get('transport')=='direct_llm' else '')))
        window_ids={}
        def shared_evidence(evidence):
            evidence=_compact_trace_marks(evidence)
            if not isinstance(evidence,dict):return evidence
            result=evidence
            for side in ('target','baseline'):
                window=evidence.get(side)
                if not isinstance(window,dict):continue
                encoded=json.dumps(window,ensure_ascii=False,sort_keys=True,separators=(',',':')).encode('utf-8')
                # Small windows cost less inline. Hash the entire window,
                # including source, timing and marks; never deduplicate by ID.
                if len(encoded)<4096:continue
                digest=sha256(encoded).digest()
                identity=window_ids.get(digest)
                if identity is None:
                    identity='codrax-trace-window-'+str(len(window_ids))
                    window_ids[digest]=identity
                    packed=b64encode(compress(encoded,compresslevel=3,mtime=0)).decode('ascii')
                    append_sidecar(identity,packed if len(packed)<len(encoded) else window)
                if result is evidence:result=dict(evidence)
                result[side]={'_codrax_lazy_window':identity}
            return result
        # References are local to this platform section. Keep only the digest
        # and address of the first full ledger, never all frame objects.
        ledger_locations = {}
        def share_ledgers(item, field, position):
            for side in ('target', 'baseline'):
                info = (item.get(side) or {}).get('frame_information') or {}
                ledger = info.get('frame_attribution')
                if not ledger:
                    continue
                encoded = json.dumps(ledger, ensure_ascii=False, sort_keys=True, separators=(',', ':')).encode()
                digest = sha256(encoded).digest()
                if digest in ledger_locations:
                    info['frame_attribution_ref'] = ledger_locations[digest]
                    del info['frame_attribution']
                else:
                    ledger_locations[digest] = (field, position, side)
            return item

        if candidate_details := (report_data.get('frame') or {}).get('candidate_details'):
            details={}
            for identity,item in candidate_details.items():
                item=_compact_frame_item(item)
                if evidence:=shared_evidence(item.get('trace_evidence')):
                    item=dict(item,trace_evidence=evidence)
                details[identity]=share_ledgers(item, 'candidate_details', identity)
            report_data=dict(report_data,frame=dict(report_data['frame'],candidate_details=details))

        environment, template, context = self._template(report_data, report_title)
        encoder = json.JSONEncoder(**dict(environment.policies['json.dumps_kwargs'],
            ensure_ascii=False,separators=(',',':')))
        # Evidence IDs follow target-first ingestion. Ledger references follow
        # JSON key order, which puts baseline_items first with Jinja defaults.
        # Spool the first field in its final encoding. Only a target that may
        # reference a later baseline needs to wait for the baseline's ledger IDs.
        encoded_rows = None
        for field in ('items','baseline_items'):
            items=(report_data.get('frame') or {}).get(field) or []
            if lazy_evidence and items:
                count_matching = field=='items' and report_data['frame'].get('operation_matching_applied')
                matched = unmatched = 0
                projected=resources.enter_context(JsonRows(directory=scratch_dir,spool_bytes=spool_bytes))
                defer_ledgers = encoded_rows is not None or (field=='items' and encoder.sort_keys and report_data['frame'].get('baseline_items'))
                if not defer_ledgers:
                    encoded_rows = projected
                for position,item in enumerate(items):
                    if isinstance(items,JsonRows):
                        self._validate_frame(item,"frame.%s[%d]" % (field,position))
                    if count_matching:
                        match = item.get('baseline_match') or {}
                        if match.get('matched') or match.get('reference_only'):
                            matched += item.get('frame_count',1)
                        elif not match.get('not_applicable'):
                            unmatched += item.get('frame_count',1)
                    if field=='items':
                        frame_links.observe(item)
                    item=_compact_frame_item(item)
                    evidence=shared_evidence(item.get('trace_evidence'))
                    if evidence and len(items)>=256:
                        identity=('codrax-frame-evidence-' if field=='items' else 'codrax-baseline-evidence-')+str(position)
                        append_sidecar(identity,evidence)
                        item=dict(item,trace_evidence={'_codrax_lazy_evidence':identity})
                    elif evidence:
                        item=dict(item,trace_evidence=evidence)
                    if defer_ledgers:
                        projected.append_row(item)
                    else:
                        # Re-project after replacing the live window with its
                        # lazy reference. Display-only fields depend on it.
                        projected.append_row(share_ledgers(_compact_frame_item(item), field, position), encoder=encoder)
                report_data=dict(report_data,frame=dict(report_data['frame'],**{field:projected}))
                if count_matching:
                    report_data['frame']['reviewed_match_counts'] = dict(matched=matched,unmatched=unmatched)
            elif items:
                if not isinstance(items,JsonRows):
                    if field=='items' and frame_links.requests:
                        for item in items:
                            frame_links.observe(item)
                    report_data=dict(report_data,frame=dict(report_data['frame'],
                        **{field:[share_ledgers(_compact_frame_item(item), field, pos)
                                  for pos, item in enumerate(items)]}))
        # Keep the detailed control population in saved evidence, out of the page.
        if (report_data.get('frame') or {}).get('user_operation_replays'):
            frame=dict(report_data['frame'])
            frame['user_operation_replays']=[{k:v for k,v in run.items() if k!='preceding_work'}
                                             for run in frame['user_operation_replays']]
            report_data=dict(report_data,frame=frame)
        context['report_data'] = report_data
        marker = '__CODRAX_STREAMED_REPORT_PAYLOAD_72dc93__'
        original = environment.filters['tojson']
        from jinja2 import pass_eval_context
        @pass_eval_context
        def data_filter(eval_context, value, indent=None):
            if value is report_data: return Markup(marker)
            return original(eval_context, value, indent)
        environment.filters['tojson'] = data_filter
        shell = template.render(**context,platform_view=platform_view)
        from .output_branding import watermark_html
        shell = watermark_html(shell)
        if transform is not None: shell = transform(shell)
        if platform_view:
            header,section=shell.split('<!--platform-section-start-->',1)
            section,footer=section.split('<!--platform-section-end-->',1)
            shell=(header if platform_view['first'] else '')+section+(footer if platform_view['last'] else '')
        if shell.count(marker) != 1:
            raise ReportRenderError('report template must contain one data payload')
        prefix, suffix = shell.split(marker)
        size=len(prefix.encode('utf-8'))
        yield prefix
        def project_row(rows, position, row):
            item = _compact_frame_item(row)
            for field in ('items', 'baseline_items'):
                if rows is (report_data.get('frame') or {}).get(field):
                    return share_ledgers(item, field, position)
            return item

        def encode(value):
            from .vnext.external_rows import encode_rows
            tokens=encode_rows(value,encoder,row_transform=project_row,encoded_rows=encoded_rows)
            while True:
                batch=tuple(islice(tokens,128))
                if not batch: break
                yield ''.join(batch).replace('<','\\u003c').replace('>','\\u003e').replace('&','\\u0026').replace("'",'\\u0027')
        for chunk in encode(report_data):
            size+=len(chunk.encode('utf-8'))
            yield chunk
        if sidecars:
            # Place inert JSON before executable report scripts. No network
            # request, external path, or online server is needed to open it.
            closing,suffix=suffix.split('</script>',1)
            closing+='</script>'
            size+=len(closing.encode('utf-8'));yield closing
            for identity,value in sidecars:
                compressed=isinstance(value,str)
                media_type='application/gzip' if compressed else 'application/json'
                opening=f'<script type="{media_type}" id="{identity}">'
                size+=len(opening);yield opening
                if compressed:
                    size+=len(value);yield value
                else:
                    for chunk in encode(value):
                        size+=len(chunk.encode('utf-8'));yield chunk
                size+=len('</script>');yield '</script>'
        yield suffix
        LOGGER.info(json.dumps({'stage':'html_render','status':'completed',
            'html_bytes':size+len(suffix.encode('utf-8')),
            'frame_solution_count':len((report_data.get('solutions') or {}).get('frame',{})),
            'overview_solution_count':len((report_data.get('solutions') or {}).get('overview',[]))},sort_keys=True))

    def render(self, report_data: Dict[str, Any], report_title: str = "codrax分析报告") -> str:
        return ''.join(self.chunks(report_data, report_title))

    def render_file(
        self,
        input_path: Path,
        output_path: Path,
        report_title: str = "codrax分析报告",
    ) -> Path:
        try:
            from .vnext.result_store import read_result
            report_data = read_result(input_path)
        except (OSError, ValueError) as exc:
            raise ReportRenderError("cannot read report data: %s" % exc) from exc
        html = self.render(report_data, report_title=report_title)
        output_path.parent.mkdir(parents=True, exist_ok=True)
        from .output_branding import write_report
        from .report_recovery import atomic_text
        return write_report(output_path,html,atomic_text)

    @staticmethod
    def _validate_frame(item,path):
        if not isinstance(item, dict):
            raise ReportRenderError("%s must be an object" % path)
        frame_key = item.get("frame_key")
        if not isinstance(frame_key, str) or not frame_key:
            raise ReportRenderError("%s.frame_key is required" % path)
        target = item.get("target")
        if not isinstance(target, dict):
            raise ReportRenderError("%s.target must be an object" % path)
        if "frame_id" in target:
            raise ReportRenderError(
                "%s.target.frame_id is unsupported; use target.function_name" % path
            )
        function_name = target.get("function_name")
        if not isinstance(function_name, str) or not function_name:
            raise ReportRenderError("%s.target.function_name is required" % path)
        baseline = item.get("baseline")
        if baseline is not None:
            if not isinstance(baseline, dict):
                raise ReportRenderError("%s.baseline must be an object or null" % path)
            if "frame_id" in baseline:
                raise ReportRenderError(
                    "%s.baseline.frame_id is unsupported; use baseline.function_name" % path
                )
            if not isinstance(baseline.get("function_name"), str) or not baseline.get("function_name"):
                raise ReportRenderError("%s.baseline.function_name is required" % path)

    @staticmethod
    def _validate_data(report_data: Dict[str, Any], *, defer_rows=False) -> None:
        from .vnext.external_rows import JsonRows
        if not isinstance(report_data, dict):
            raise ReportRenderError("report_data must be an object")
        missing = [key for key in ("overview", "frame") if key not in report_data]
        if missing:
            raise ReportRenderError("report_data missing sections: %s" % ", ".join(missing))
        if not isinstance(report_data["overview"], dict) or not isinstance(report_data["frame"], dict):
            raise ReportRenderError("overview and frame must be objects")
        for field in ("baseline_items","items"):
            items=report_data["frame"].get(field,[])
            if not isinstance(items,list):
                raise ReportRenderError("frame.%s must be an array" % field)
            # SavedFrameCards hydrates evidence on iteration. In lazy mode
            # validate those rows while projecting them, before any HTML is emitted.
            if defer_rows and isinstance(items,JsonRows):continue
            for index,item in enumerate(items):
                ReportRenderer._validate_frame(item,"frame.%s[%d]" % (field,index))

        issue_list = report_data["overview"].get("issue_list", [])
        if not isinstance(issue_list, list):
            raise ReportRenderError("overview.issue_list must be an array")
        for index, issue in enumerate(issue_list):
            if not isinstance(issue, dict):
                raise ReportRenderError("overview.issue_list[%d] must be an object" % index)
            if "representative_frame_ids" in issue:
                raise ReportRenderError(
                    "overview.issue_list[%d].representative_frame_ids is unsupported; "
                    "use representative_frame_keys" % index
                )
            frame_keys = issue.get("representative_frame_keys", [])
            if not isinstance(frame_keys, list) or any(
                not isinstance(value, str) or not value for value in frame_keys
            ):
                raise ReportRenderError(
                    "overview.issue_list[%d].representative_frame_keys must be an array of strings"
                    % index
                )
