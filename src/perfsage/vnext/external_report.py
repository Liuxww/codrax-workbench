"""Project one target/baseline pair at a time through the shared report rules."""
from contextlib import contextmanager
from pathlib import Path
from .external_rows import JsonRows
from .result_store import ResultReader


@contextmanager
def project_report(path):
    from .legacy_report_adapter import adapt,_project_frames
    from .trace_display_names import resolve_frame_trace_names,pending_name_refs
    from ..analysis.model_candidates import separate_llm_candidates
    from ..analysis.mechanisms import build_frame_mechanism_context
    from ..analysis.pipeline import frame_mechanism_results
    reader=ResultReader(path)
    if reader.index_start is None or 'findings' not in reader._record_index():
        import tempfile
        from .result_store import write_result
        with tempfile.TemporaryDirectory(prefix='codrax-report-',dir=str(Path(path).parent)) as scratch:
            converted=Path(scratch)/'analysis.json'
            value=reader.read_metadata();value['findings']=reader.iter_findings()
            write_result(converted,value)
            with project_report(converted) as projected:yield projected
        return
    result=reader.read_metadata();summaries=[]
    # Keep cohort identity, scope, hypotheses and accounting; charts and raw
    # functions are loaded only for the active pair, never all report frames.
    def cohort():
        for row in reader.iter_findings():
            facts=row.get('result') or {}
            small={key:facts[key] for key in ('status','process_name','thread_name','states_ns') if key in facts}
            tracks=(facts.get('frame_trace_window') or {}).get('tracks') or []
            if tracks:small['frame_trace_window']={'tracks':[{key:track.get(key) for key in ('thread_key','thread_name')} for track in tracks]}
            summaries.append(dict(row,result=small))
            yield separate_llm_candidates(row)
    candidates={}
    context=build_frame_mechanism_context(cohort(),candidates)
    result['findings']=summaries
    positions={row['observation_id']:position for position,row in enumerate(summaries)}
    explanation_positions={row['observation_id']:position for position,row in enumerate(summaries)
        if row.get('side')=='target' and row.get('metric_kind')=='jank'}
    from ..trace_thread_names import recover_thread_names
    with JsonRows(summary=_frame_summary,directory=Path(path).parent) as frames,JsonRows(directory=Path(path).parent) as raw_frames:
        def project(findings,by_id,members,profile,unmatched,history):
            name_ids={}
            for position,summary in enumerate(findings):
                identity=summary['observation_id']
                if summary.get('side')!='target' or summary.get('metric_kind')!='jank' or identity not in members:continue
                baseline_id=(summary.get('comparison') or {}).get('baseline_observation_id')
                target=separate_llm_candidates(reader.finding_at(position));pair={identity:target}
                if baseline_id in positions:pair[baseline_id]=separate_llm_candidates(reader.finding_at(positions[baseline_id]))
                explanation_target=target if explanation_positions[identity]==position else separate_llm_candidates(
                    reader.finding_at(explanation_positions[identity]))
                explanation_pair={identity:explanation_target}
                explanation_baseline=(explanation_target.get('comparison') or {}).get('baseline_observation_id')
                if explanation_baseline in positions:
                    explanation_pair[explanation_baseline]=pair.get(explanation_baseline) or separate_llm_candidates(
                        reader.finding_at(positions[explanation_baseline]))
                audit={}
                mechanisms=frame_mechanism_results(list(explanation_pair.values()),eligible_ids={identity},audit_out=audit,
                    marker_history=history,context=context,candidate_cache=candidates)
                # Preserve display recovery separately from original analysis identity.
                projected={key:dict(row,scope=by_id[key].get('scope') or {}) if key in by_id else row for key,row in pair.items()}
                display_target=dict(target,scope=summary.get('scope') or {})
                items=_project_frames([display_target],projected,members,profile,unmatched,mechanisms,audit)
                pending=pending_name_refs(items,projected,result.get('sources') or [])
                for path,refs in pending.items():name_ids.setdefault(path,set()).update(tid for tid,_ in refs)
                for item in items:raw_frames.append_row(item)
            name_cache={path:recover_thread_names(path,tids,{}) for path,tids in name_ids.items()}
            for item in raw_frames:
                resolve_frame_trace_names([item],by_id,result.get('sources') or [],name_cache=name_cache)
                frames.append_row(item)
            return frames
        yield adapt(result,frame_projector=project),result


def _frame_summary(frame):
    summary={key:frame[key] for key in ('frame_key','baseline_match','app_name','test_scene_name','operation_ordinal','atom_scene_operation') if key in frame}
    target=frame.get('target') or {}
    summary['target']={'root_cause':target.get('root_cause'),'analysis_results':[
        {key:cause[key] for key in ('root_cause_id','root_cause','evidence') if key in cause}
        for cause in target.get('analysis_results') or []]}
    return summary
