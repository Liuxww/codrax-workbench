"""Project one target/baseline pair at a time through the shared report rules."""
from contextlib import contextmanager
from pathlib import Path
from .external_rows import JsonRows
from .result_store import ResultReader


@contextmanager
def project_report(path,*,frame_rows=None):
    from .legacy_report_adapter import adapt,_project_frames
    from .trace_display_names import resolve_frame_trace_names
    from ..analysis.model_candidates import separate_llm_candidates
    from .frame_explanation_assets import open_asset
    reader=ResultReader(path)
    asset=open_asset(reader,require_display=True)
    if asset is None:raise ValueError('frame explanations must be prepared before report projection')
    asset_positions={row[0]:position for position,row in enumerate(asset._record_index()['findings'])}
    if reader.index_start is None or 'findings' not in reader._record_index():
        import tempfile
        from .result_store import write_result
        with tempfile.TemporaryDirectory(prefix='codrax-report-',dir=str(Path(path).parent)) as scratch:
            converted=Path(scratch)/'analysis.json'
            value=reader.read_metadata();value['findings']=reader.iter_findings()
            write_result(converted,value)
            # Reuse the prepared snapshot; do not investigate the converted file.
            from .frame_explanation_assets import asset_path,SCHEMA,_digest
            write_result(asset_path(converted),dict(asset.read_metadata(),source_identity=list(ResultReader(converted).identity),
                source_sha256=_digest(ResultReader(converted)),findings=asset.iter_findings()))
            with project_report(converted) as projected:yield projected
        return
    result=reader.read_metadata(exclude=('receipt_index','optimizations','native_optimization_portfolio'));summaries=[];display=asset.read_metadata()
    grouped_members={identity for group in result.get('groups',[]) for identity in group.get('members',[])}
    # Keep cohort identity, scope, hypotheses and accounting; charts and raw
    # function trees are loaded only for the active pair. The population keeps
    # only compact saved per-function measurements for resource tables.
    for position,row in enumerate(reader.iter_findings(result_fields=('status','process_name','thread_name','states_ns','unknown_ns','functions'))):
        facts=row.get('result') or {}
        small={key:facts[key] for key in ('status','process_name','thread_name','states_ns','unknown_ns') if key in facts}
        if facts.get('unknown_ns')==0:
            small['functions']=[{key:fn[key] for key in ('name','exclusive_running_ns','measurement_complete') if key in fn}
                                for fn in facts.get('functions') or []]
        from .report_io_projection import project_io_files
        summary={key:value for key,value in row.items() if key!='native_optimization_proposals'}
        summaries.append(project_io_files(dict(summary,result=small,scope=display['display_scopes'][position]),row))
    result['findings']=summaries
    positions={row['observation_id']:position for position,row in enumerate(summaries)}
    with JsonRows(summary=_frame_summary,directory=Path(path).parent) as frames,JsonRows(directory=Path(path).parent) as raw_frames,JsonRows(directory=Path(path).parent) as work_rows,JsonRows(directory=Path(path).parent) as bound_work_rows:
        def project(findings,by_id,members,profile,unmatched,history):
            from .root_cause_report import frame_evidence_summary, MAX_SAMPLE_DETAILS
            # Separate display view: adding status/impact to the established
            # summary changes older overview consumers. Keep that view intact.
            result['_report_frame_evidence'] = []
            batch=[]
            def flush():
                audit={};mechanisms={}
                for target,_ in batch:
                    identity=target['observation_id']
                    if identity not in asset_positions:
                        # Ungrouped observed frames have no supplementary
                        # investigation receipt. Render their saved conclusion
                        # without querying or inventing additional evidence.
                        if identity in grouped_members or (target.get('llm_candidates') and (target.get('selection') or {}).get('selected')):
                            raise ValueError('frame explanation snapshot is incomplete')
                        stored={'causes':[],'audit':[]}
                    else:stored=asset.finding_at(asset_positions[identity])
                    mechanisms[identity]=stored['causes']
                    if stored['audit']:audit[identity]=stored['audit']
                for target,pair in batch:
                    # Display recovery does not alter original analysis identity.
                    projected={key:dict(row,scope=by_id[key].get('scope') or {}) if key in by_id else row
                               for key,row in pair.items()}
                    items=_project_frames([target],projected,members,profile,unmatched,mechanisms,audit)
                    for item in items:raw_frames.append_row(item)
                batch.clear()
            for position,summary in enumerate(findings):
                identity=summary['observation_id']
                if summary.get('side')!='target' or summary.get('metric_kind')!='jank' or identity not in members:continue
                prepared=frame_rows.get(position,reader.identity) if frame_rows is not None and frame_rows.identity is not None else None
                if prepared is not None and (prepared or identity in asset_positions):
                    # Flush preceding uncached positions before replay so that
                    # physical finding order and duplicate identities remain exact.
                    if batch:flush()
                    for item in prepared:raw_frames.append_row(item)
                    continue
                from .paired_frame_report import frame_comparison
                baseline_id=frame_comparison(summary.get('comparison')).get('baseline_observation_id')
                target=separate_llm_candidates(reader.finding_at(position));pair={identity:target}
                if baseline_id in positions:pair[baseline_id]=separate_llm_candidates(reader.finding_at(positions[baseline_id]))
                display_target=dict(target,scope=summary.get('scope') or {})
                batch.append((display_target,pair))
                if len(batch)==8:flush()
            if batch:flush()
            name_cache={path:{int(tid):name for tid,name in names} for path,names in display['thread_names']}
            for item in raw_frames:
                if item.get('frame_key') not in asset_positions:
                    # Names absent from an older display asset remain explicit
                    # unknowns; report rendering must not reparse a large Trace.
                    from .trace_display_names import pending_name_refs
                    from ..trace_thread_names import display_thread_name
                    for path,refs in pending_name_refs([item],by_id,result.get('sources') or []).items():
                        cached=name_cache.setdefault(path,{})
                        for tid,_ in refs:cached.setdefault(tid,display_thread_name(None,tid))
                resolve_frame_trace_names([item],by_id,result.get('sources') or [],name_cache=name_cache,allow_recovery=False)
                frames.append_row(item)
                if len(result['_report_frame_evidence']) < MAX_SAMPLE_DETAILS:
                    result['_report_frame_evidence'].append(frame_evidence_summary(item))
            return frames
        data=adapt(result,frame_projector=project)
        from .saved_report_inputs import enrich_measurements
        enrich_measurements(data,result,work_rows,bound_work_rows)
        yield data,result


def _frame_summary(frame):
    summary={key:frame[key] for key in ('frame_key','baseline_match','app_name','test_scene_name','operation_ordinal','atom_scene_operation') if key in frame}
    target=frame.get('target') or {}
    summary['target']={'root_cause':target.get('root_cause'),'problem_causes':target.get('problem_causes') or [],'analysis_results':[
        {key:cause[key] for key in ('root_cause_id','root_cause_scope','root_cause_scopes','root_cause_thread_ids',
            'original_root_cause_id','original_root_cause_ids','root_cause','evidence',
            'code_guidance','code_provenance') if key in cause}
        for cause in target.get('analysis_results') or []]}
    if target.get('displayed_primary_problem') is not None:
        summary['target']['displayed_primary_problem']=target['displayed_primary_problem']
    return summary
