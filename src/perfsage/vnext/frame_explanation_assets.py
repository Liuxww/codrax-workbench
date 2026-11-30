"""Publish supplementary decisions before the read-only report projection."""
import hashlib
from pathlib import Path
from .result_store import ResultReader, write_result

SCHEMA='codrax-frame-explanations/2'
_DISPLAY_FIELDS=('process_name','thread_name','frame_trace_window')


def asset_path(path):
    path=Path(path)
    return path.with_name(path.stem+'-frame-explanations.json')


def _digest(reader):
    digest=hashlib.sha256()
    with reader._open() as stream:
        while True:
            block=stream.read(1024*1024)
            if not block:break
            digest.update(block)
    return digest.hexdigest()


def open_asset(reader,*,require_display=False,verified_source_sha256=None):
    """Quick local generation check; content check permits archive relocation."""
    path=asset_path(reader.path)
    if not path.is_file():return None
    asset=ResultReader(path);header=asset.read_metadata()
    if header.get('schema') not in (SCHEMA,'codrax-frame-explanations/1'):return None
    if require_display and header.get('schema')!=SCHEMA:return None
    if header.get('source_identity')!=list(reader.identity):
        source_sha256=verified_source_sha256 or _digest(reader)
        if header.get('source_sha256')!=source_sha256:return None
    return asset


def prepare(path,*,frame_rows=None,verified_source_sha256=None):
    """Snapshot saved conclusions and display facts without new investigation."""
    from ..analysis.model_candidates import separate_llm_candidates
    reader=ResultReader(path)
    from .frame_card_records import SCHEMA as FRAME_CARD_SCHEMA
    if reader.read(('frame_card_schema',)).get('frame_card_schema')==FRAME_CARD_SCHEMA:
        return None # Final cards already own every saved explanation/display fact.
    existing=open_asset(reader,verified_source_sha256=verified_source_sha256)
    if existing is not None and existing.read_metadata().get('schema')==SCHEMA:return asset_path(path)
    if reader.index_start is None:
        import tempfile
        with tempfile.TemporaryDirectory(prefix='codrax-explanations-',dir=str(Path(path).parent)) as scratch:
            converted=Path(scratch)/'analysis.json'
            value=reader.read_metadata();value['findings']=reader.iter_findings()
            write_result(converted,value)
            if existing is not None:
                converted_reader=ResultReader(converted)
                write_result(asset_path(converted),dict(existing.read_metadata(),
                    source_identity=list(converted_reader.identity),source_sha256=_digest(converted_reader),
                    findings=existing.iter_findings()))
            prepare(converted)
            generated=ResultReader(asset_path(converted))
            header=generated.read_metadata()
            if existing is not None:header['supersedes_sha256']=_digest(existing)
            write_result(asset_path(path),dict(header,source_identity=list(reader.identity),
                source_sha256=verified_source_sha256 or _digest(reader),findings=generated.iter_findings()))
        return asset_path(path)
    metadata=reader.read_metadata(exclude=('receipt_index',));summaries=[];positions={};targets={}
    native_decisions=(metadata.get('analysis_execution_contract')=='native-complete-unit/1'
        or metadata.get('schema')=='native-analysis-unit-analysis/1'
        or ('unit_count' in metadata and reader.has_field('receipt_index')))
    def cohort():
        for position,row in enumerate(reader.iter_findings(result_fields=_DISPLAY_FIELDS)):
            row=separate_llm_candidates(row)
            identity=row['observation_id'];positions[identity]=position
            if row.get('side')=='target' and row.get('metric_kind')=='jank':targets[identity]=position
            facts=row.get('result') or {}
            small={key:facts[key] for key in ('process_name','thread_name') if key in facts}
            tracks=(facts.get('frame_trace_window') or {}).get('tracks') or []
            if tracks:small['frame_trace_window']={'tracks':[{key:track.get(key) for key in ('thread_key','thread_name')}
                                                            for track in tracks]}
            summaries.append(dict(row,result=small))
            yield row
    for _ in cohort():pass
    members={identity for group in metadata.get('groups') or [] for identity in group.get('members') or []}
    members.update(row['observation_id'] for row in summaries if row.get('llm_candidates')
                   and (row.get('selection') or {}).get('selected'))
    from .trace_display_names import recover_application_labels
    display_summaries=recover_application_labels(summaries,metadata.get('sources') or [],allow_recovery=False)
    saved={} if existing is None else {row[0]:position for position,row in enumerate(existing._record_index()['findings'])}
    name_ids={}
    from .legacy_report_adapter import _project_frames,_report_profile,_saved_frame_explanations
    from .trace_display_names import pending_name_refs
    display_by_id={row['observation_id']:row for row in display_summaries}
    profile=_report_profile(metadata,display_summaries)
    unmatched={row['target_observation_id']:row.get('reason') for row in
        ((metadata.get('comparison_contract') or {}).get('frame_matching') or {}).get('rows',[])
        if row.get('status')=='unmatched' and row.get('target_observation_id')}
    name_positions={}
    from .paired_frame_report import baseline_jank_index,saved_baseline_jank
    baseline_janks=baseline_jank_index(summaries)
    def collect_name_refs(position,row,baseline_rows,stored):
        identity=row['observation_id'];pair={identity:row}
        from .paired_frame_report import frame_comparison
        baseline=frame_comparison(row.get('comparison')).get('baseline_observation_id')
        if baseline in baseline_rows:pair[baseline]=baseline_rows[baseline]
        if frame_comparison(row.get('comparison')).get('frame_match_status')=='baseline_jank':
            detected=saved_baseline_jank(pair.get(baseline),baseline_janks)
            if detected and detected['observation_id'] not in pair:
                detected_id=detected['observation_id']
                pair[detected_id]=separate_llm_candidates(reader.finding_at(positions[detected_id]))
        pair={key:dict(value,scope=display_by_id[key].get('scope') or {}) for key,value in pair.items()}
        frames=_project_frames([dict(row,scope=display_summaries[position].get('scope') or {})],pair,members,profile,
            unmatched,{identity:stored['causes']},{identity:stored['audit']} if stored['audit'] else {})
        refs=pending_name_refs(frames,pair,metadata.get('sources') or [])
        if frame_rows is not None:frame_rows.add(position,frames)
        name_positions[position]=len(name_records)
        name_records.append_row([[source_path,[tid for tid,_ in rows]] for source_path,rows in refs.items()])
    def records():
        batch=[]
        def flush():
            findings={};ids=set();baseline_rows={}
            for row in batch:
                identity=row['observation_id'];ids.add(identity);findings[identity]=row
                from .paired_frame_report import frame_comparison
                baseline=frame_comparison(row.get('comparison')).get('baseline_observation_id')
                if baseline in positions:
                    baseline_rows[baseline]=separate_llm_candidates(reader.finding_at(positions[baseline]))
                    findings[baseline]=baseline_rows[baseline]
            audit={}
            if existing is None:
                values=_saved_frame_explanations(list(findings.values()),eligible_ids=ids,audit_out=audit,
                    native_required=native_decisions)
            else:
                values={}
                for identity in ids:
                    if identity not in saved:raise ValueError('frame explanation snapshot is incomplete')
                    old=existing.finding_at(saved[identity]);values[identity]=old['causes']
                    if old['audit']:audit[identity]=old['audit']
            for row in batch:
                identity=row['observation_id']
                stored=dict(observation_id=identity,causes=values.get(identity,[]),audit=audit.get(identity,[]))
                collect_name_refs(targets[identity],row,baseline_rows,stored)
                yield stored
            batch.clear()
        for identity,position in targets.items():
            if identity not in members:continue
            batch.append(separate_llm_candidates(reader.finding_at(position)))
            if len(batch)==8:yield from flush()
        if batch:yield from flush()
    from .external_rows import JsonRows
    from ..trace_thread_names import display_thread_name
    with JsonRows(directory=Path(path).parent) as decisions,JsonRows(directory=Path(path).parent) as name_records:
        for row in records():decisions.append_row(row)
        decision_positions={identity:position for position,identity in enumerate(identity for identity in targets if identity in members)}
        # Every physical finding can carry different display facts, even when
        # supplementary decisions intentionally use the last duplicate identity.
        for position,summary in enumerate(summaries):
            identity=summary['observation_id']
            if identity not in decision_positions or summary.get('side')!='target' or summary.get('metric_kind')!='jank':continue
            if position not in name_positions:
                # Only earlier duplicate identities were not in the decision
                # batch. Their distinct display facts must still be preserved.
                row=separate_llm_candidates(reader.finding_at(position));baseline_rows={}
                from .paired_frame_report import frame_comparison
                baseline=frame_comparison(row.get('comparison')).get('baseline_observation_id')
                if baseline in positions:baseline_rows[baseline]=separate_llm_candidates(reader.finding_at(positions[baseline]))
                collect_name_refs(position,row,baseline_rows,decisions[decision_positions[identity]])
            for source_path,tids in name_records[name_positions[position]]:
                name_ids.setdefault(source_path,set()).update(tids)
        saved_names={} if existing is None else {path:{int(tid):name for tid,name in names}
            for path,names in existing.read_metadata().get('thread_names',[])}
        names=[[source_path,[(tid,saved_names.get(source_path,{}).get(tid,display_thread_name(None,tid)))
            for tid in sorted(tids)]] for source_path,tids in name_ids.items()]
        write_result(asset_path(path),dict(schema=SCHEMA,source_identity=list(reader.identity),
            supersedes_sha256=_digest(existing) if existing is not None else None,
            source_sha256=verified_source_sha256 or _digest(reader),
            display_scopes=[row.get('scope') or {} for row in display_summaries],
            thread_names=names,findings=decisions))
    if frame_rows is not None:frame_rows.bind(reader.identity)
    return asset_path(path)
