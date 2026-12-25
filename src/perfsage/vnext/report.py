"""Render vnext analysis through the shared report projection."""

from .operation_count_projection import operation_key
from .summary_statistics import displayed_root, root_group_ref, saved_impact_ns


class OperationFrameLinks:
    """Resolve one cited example per projected finding while streaming the visible cards."""
    def __init__(self):
        self.requests={}
        self.best={}

    def request(self,row,revision,balance):
        ledger={f['observation_id']:f for f in balance.get('target_frames',())}
        by_id,by_group,controls=self.requests.setdefault(operation_key(dict(frame_card=row)),({},{},{}))
        bindings=revision['finding_ir'].get('bindings',{})
        for item in revision['items']:
            bound=[bindings[r].get('fact') or revision.get('supplemental_evidence',{}).get(r)
                   for r in item.get('refs',()) if r in bindings]
            if not bound or not bound[0]:
                continue
            primary=bound[0]
            samples={}
            if primary.get('scope')=='operation_pattern':
                # Historical patterns cite a whole population. Only a unique
                # named point in that population can identify a positive example.
                copy=item.get('title','')+' '+item['text']
                points=[v for v in primary.get('issues',()) if v['point'] and v['point'] in copy]
                if len(points)==1:
                    point=points[0]
                    group=(primary['platform'],primary['domain'],primary['baseline_status'])
                    identity=(point['category'],point['role'],point.get('lock_kind'),point['point'])
                    hits=[]
                    for key,frame in ledger.items():
                        if (frame.get('platform'),frame.get('domain'),frame['status'])!=group:
                            continue
                        for category,role,*lock,name,us in frame.get('frame_attribution_difference',{}).get('issue_deltas',()):
                            if us>0 and (category,role,lock[0] if lock else None,name)==identity:
                                hits.append((us,key))
                    samples=dict.fromkeys(key for _,key in sorted(hits,reverse=True))
            if not samples:
                for f in bound:
                    if not f or f.get('side')=='baseline':
                        continue
                    if f.get('scope')=='issue_comparison':
                        # Positive members are ordered by this issue's own increase.
                        samples=dict.fromkeys(f.get('displayed_frames',f.get('affected',())))
                        break
                    for pair in (f,*f.get('pair_examples',()),f.get('pair_summary') or {}):
                        if key:=pair.get('target_frame'):
                            samples.setdefault(key,pair.get('baseline_vsync'))
                    if f.get('observation_id'):
                        samples.setdefault(f['observation_id'],None)
                    if isinstance(f.get('frames'),dict) and len(f['frames'])==1:
                        samples.setdefault(next(iter(f['frames'])),None)
                    if samples:
                        break
                    group=f.get('root_group_ref')
                    if f.get('source')=='supply_breakdown':
                        group=root_group_ref(dict(root_cause_id='cpu_supply'))
                    if group:
                        by_group.setdefault(group,[]).append(item)
                        break
            if not samples and primary.get('scope')=='comparable_stage':
                item['stage_observation']=True
            for pos,(key,baseline) in enumerate(samples.items()):
                frame=ledger.get(key,{})
                if baseline is None or frame.get('baseline',baseline)==baseline:
                    by_id.setdefault(key,[]).append((item,pos,frame.get('baseline',baseline)))
        controls.update((key,(frame.get('excluded'),frame.get('baseline')))
                        for key,frame in ledger.items() if by_group or key in by_id)

    def observe(self,card):
        if not self.requests:
            return
        request=self.requests.get(operation_key(dict(frame_card=card)))
        if not request:
            return
        by_id,by_group,controls=request
        key=card['frame_key']
        excluded,baseline=controls.get(key,(False,None))
        if excluded:
            return
        candidates=list(by_id.get(key,()))
        target=card.get('target') or {}
        if by_group:
            visible=(card.get('ledger_heads') or {}).get('single_keys')
            for cause in target.get('analysis_results') or ():
                if visible is not None and not displayed_root(cause,visible):
                    continue
                for item in by_group.get(root_group_ref(cause),()):
                    candidates.append((item,-(saved_impact_ns(cause) or 0),baseline))
        match=card.get('baseline_match') or {}
        base=(card.get('baseline') or {}).get('vsync_id')
        reference=bool(match.get('reference_only') or (card.get('independent_samples')
            and not card.get('difference_investigation') and not card.get('difference_results')
            and not target.get('frame_attribution_difference')
            and not (target.get('frame_information') or {}).get('frame_attribution_difference')))
        paired=bool(match.get('matched') and not reference and base is not None)
        for item,pos,expected in candidates:
            if expected is not None and base!=expected:
                continue
            rank=(not paired,pos)
            if id(item) not in self.best or rank<self.best[id(item)]:
                self.best[id(item)]=rank
                item['frame_link']=dict(observation_id=key,vsync=target.get('vsync_id'),
                    baseline_vsync=base if paired or reference else None,reference_only=reference)


def render_saved_chunks(path,transform=None,projection=None,*,frame_rows=None,gap_collection_status=None,
                        verified_source_sha256=None):
    from pathlib import Path
    from .result_store import ResultReader
    from .frame_card_records import SCHEMA
    if ResultReader(path).read(('frame_card_schema',)).get('frame_card_schema')==SCHEMA:
        from .frame_card_report import render_chunks
        yield from render_chunks(path,transform,projection,gap_collection_status=gap_collection_status)
        return
    from .external_report import project_report
    with project_report(path,frame_rows=frame_rows,
                        verified_source_sha256=verified_source_sha256) as (data,result):
        if projection is None:
            yield from _render_projected(data,result,transform,scratch_dir=Path(path).parent,gap_collection_status=gap_collection_status)
        else:
            from .external_rows import JsonRows
            with JsonRows(directory=Path(path).parent) as frames:
                for row in data.get('frame',{}).get('items') or []:frames.append_row(projection(row))
                shell=dict(data,frame=dict(data['frame'],items=[]))
                clean=projection(shell);clean['frame']['items']=frames
                yield from _render_projected(clean,result,transform,scratch_dir=Path(path).parent,gap_collection_status=gap_collection_status)


def _render_projected(data,result,transform,scratch_dir=None,gap_collection_status=None,platform_view=None):
    from perfsage.reporting import ReportRenderer
    from .summary_frame_review import project_reviewed_frames
    data=project_reviewed_frames(data)
    layout=dict(data.get('report_layout') or {})
    layout['pages']=[page for page in layout.get('pages',['overview','frame'])
                     if page in ('overview','frame')]
    data['report_layout']=layout
    # Historical results can carry old page products; they are never consumed
    # or re-published. Current native units do not produce these fields.
    for key in ('operation_page_enabled','application_operation_comparison','application_operation_distribution',
                'root_cause_evidence','root_version_comparison','saved_core_evidence','unified_scope_previews',
                'progressive_diagnosis','cross_scope_mining','solutions','application_resource_previews',
                'application_function_running','application_special_jank','comparison_work_measurements'):
        data.pop(key,None)
    data['overview']=dict(data.get('overview') or {})
    data['overview'].pop('operation_distribution',None)
    overview=data['overview']
    if layout.get('has_baseline') is False and overview.get('operation_comparison'):
        from .attribution_review import impact_headlines
        comparison=overview['operation_comparison']
        rows=list(comparison.get('rows',()))
        for index,row in enumerate(rows):
            evidence=row.get('operation_evidence') or {}
            revision=evidence.get('operation_summary') or {}
            story=revision.get('operation_story') or {}
            if story.get('mode')!='single' or not revision.get('finding_ir'):
                continue
            bindings=revision['finding_ir']['bindings']
            items=revision['items']
            display=impact_headlines(items,([bindings[ref].get('fact',{}) for ref in item['refs']]
                                            for item in items),single=True)
            if not display:
                continue
            # Story tracks and the audit use original item indices, including supplementary observations.
            remaining=[i for i in range(len(items)) if i not in display]
            revision=dict(revision,items=[dict(item,**display.get(i,{})) for i,item in enumerate(items)],
                          reading_order=[*display,*remaining],impact_ordered=True,
                          operation_story=dict(story,support_indices=remaining))
            rows[index]=dict(row,operation_evidence=dict(evidence,operation_summary=revision))
        overview['operation_comparison']=dict(comparison,rows=rows)
    summary=overview.get('agent_version_summary') or {}
    saved_html=summary.get('html','')
    lead,section,rest=saved_html.partition('<section lang="zh-CN">')
    _,end,tail=rest.partition('</section>')
    if summary.get('version_agent') and ('class="version-counts"' in saved_html or
            (section and end and '次丢帧' in rest and summary.get('finding_ir'))):
        # Older receipts include rendered statistics. Reproject only their published
        # findings, using the original evidence and the current operation row order.
        from .finding_evidence import operation_key, resolve_source
        from .operation_summary import version_findings_html
        from .version_summary import _version_result_html
        rows=overview['operation_comparison']['rows']
        by_id={operation_key(row):row for row in rows}
        ir=summary['finding_ir']
        labels={info['operation_id']:label for label,info in ir.get('operation_context',{}).items()}
        facts={}
        for ref,source in ir['bindings'].items():
            row=by_id.get(source['operation_id'])
            if row is None or (fact:=resolve_source(row,source)) is None:
                break
            facts[ref]=dict(fact,operation=labels.get(source['operation_id'],fact.get('operation') or row['atom_scene_operation']))
        else:
            body=version_findings_html(ir,rows,facts,summary['version_agent'].get('audit'),
                                       overview.get('version_problem_groups'),single=not layout.get('has_baseline'))
            if 'class="version-counts"' in saved_html:
                html=_version_result_html(body,overview.get('version_execution_account'),
                                          overview.get('version_comparison') or {},rows)
            else:
                html=lead+body+tail
            overview['agent_version_summary']=dict(summary,html=html)
    if (layout.get('has_baseline') and summary.get('generation_mode')=='deterministic_saved_operations'
            and '<!-- codrax-investigation-summary -->' in summary.get('html','')):
        from .version_summary import published_operation_findings_html
        rows=(overview.get('operation_comparison') or {}).get('rows') or ()
        html=published_operation_findings_html(rows,overview.get('version_comparison') or {})
        if html:
            summary=dict(summary,html=html,generation_mode='deterministic_published_operation_findings')
            summary.pop('investigation_editor_receipt',None)
            overview['agent_version_summary']=summary
    yield from ReportRenderer().chunks(data,report_title='codrax分析报告',transform=transform,lazy_evidence=True,scratch_dir=scratch_dir,platform_view=platform_view)
