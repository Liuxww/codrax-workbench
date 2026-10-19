"""Freeze explicitly selected historical inputs and record native marker profiles."""
import json
import hashlib
from pathlib import Path
from perfsage import native_unit
from perfsage.report_recovery import atomic_json
from .contracts import stable_id
from .native_checkpoints import _document


# Saved result metadata only. Never hydrate findings, call trees or raw Trace.
HISTORY_SUMMARY_FIELDS=('schema','run_id','status','metrics','sources','jank_detection',
    'constraint_revision','coverage','ledgers','operation_frame_inventory',
    'comparison_contract','implementation','versions')


def _registered_result_summary(reference):
    """Read one registered result after exact content and file-identity checks."""
    from .result_store import ResultReader
    path=Path(reference['path'])
    before=path.stat()  # An already removed selected result is unavailable.
    identity=ResultReader._identity(before)
    try:
        digest=hashlib.sha256()
        with path.open('rb') as stream:
            import os
            if ResultReader._identity(os.fstat(stream.fileno()))!=identity:
                raise native_unit.NativeUnitRejected('registered historical result changed during read')
            for block in iter(lambda:stream.read(1024*1024),b''):digest.update(block)
        if digest.hexdigest()!=reference['sha256']:
            raise native_unit.NativeUnitRejected('registered historical result content changed')
        reader=ResultReader(path)
        if reader.identity!=identity:
            raise native_unit.NativeUnitRejected('registered historical result changed during read')
        def verify_unchanged():
            if ResultReader._identity(path.stat())!=identity:
                raise native_unit.NativeUnitRejected('registered historical result changed during read')
        try:
            summary=reader.read(HISTORY_SUMMARY_FIELDS)
        except (native_unit.NativeUnitCancelled,native_unit.NativeUnitRejected,
                TimeoutError,RuntimeError,MemoryError,KeyboardInterrupt):
            raise  # Never replace cancellation/resource/control errors with IO diagnostics.
        except Exception:
            # Parse errors must not conceal a concurrent archive replacement.
            verify_unchanged()
            raise
        verify_unchanged()
        return summary
    except FileNotFoundError as exc:
        raise native_unit.NativeUnitRejected('registered historical result changed during read') from exc


def _saved_summaries(run, selected, result_refs=None):
    from .result_store import ResultReader
    read_errors=(OSError,ValueError,KeyError,TypeError,AttributeError)
    try:
        from ijson.common import JSONError
    except ImportError:
        pass  # ResultReader uses the standard JSON decoder without ijson.
    else:
        read_errors+=(JSONError,)
    root=run.parent.resolve()
    if result_refs is not None:
        if not isinstance(result_refs,dict) or set(result_refs)!=set(selected):
            raise native_unit.NativeUnitRejected('historical result references differ from explicit selection')
        for reference in result_refs.values():
            if reference is None:continue
            if (not isinstance(reference,dict) or set(reference)!={'path','sha256'} or
                    not isinstance(reference['path'],str) or not Path(reference['path']).is_absolute() or
                    not isinstance(reference['sha256'],str) or len(reference['sha256'])!=64 or
                    any(c not in '0123456789abcdef' for c in reference['sha256'])):
                raise native_unit.NativeUnitRejected('invalid registered historical result reference')
    rows=[]
    for run_id in selected:
        if (not isinstance(run_id,str) or not run_id or run_id in ('.','..') or
                '/' in run_id or '\\' in run_id or ':' in run_id):
            raise native_unit.NativeUnitRejected('invalid historical run identity')
        directory=(root/run_id).resolve()
        if directory.parent!=root:
            raise native_unit.NativeUnitRejected('historical run is outside the workspace')
        if result_refs is not None and result_refs[run_id] is None:
            rows.append(dict(run_id=run_id,status='unavailable',reason='registered_result_missing'))
            continue
        try:
            if result_refs is None:
                summary=ResultReader(directory/'analysis.json').read(HISTORY_SUMMARY_FIELDS)
                if summary.get('run_id')!=run_id:raise ValueError('saved result run identity differs')
            else:
                summary=_registered_result_summary(result_refs[run_id])
                if 'run_id' in summary and summary['run_id']!=run_id:
                    raise native_unit.NativeUnitRejected('registered historical result run identity differs')
                if 'run_id' not in summary:summary=dict(summary,run_id=run_id)
            if isinstance(summary.get('comparison_contract'),dict):
                def contract_metadata(contract):
                    value={key:contract[key] for key in ('schema','id','definitions','exposure','conditions') if key in contract}
                    children=contract.get('by_metric_kind')
                    if isinstance(children,dict):
                        value['by_metric_kind']={key:contract_metadata(child) for key,child in children.items() if isinstance(child,dict)}
                    return value
                summary['comparison_contract']=contract_metadata(summary['comparison_contract'])
            # Keep saved population counts, not the nested frame directories.
            # Detailed matching/work differences belong to M03/H02.
            if isinstance(summary.get('operation_frame_inventory'),dict):
                inventory=summary['operation_frame_inventory']
                summary['operation_frame_inventory']={key:value for key,value in inventory.items()
                    if key not in ('operation_frame_observations','unassigned_frame_observations','operations')}
            # The native JSON boundary requires standard JSON; one malformed
            # archived document must not poison otherwise readable selections.
            json.dumps(summary,allow_nan=False)
            row=dict(run_id=run_id,status='saved',summary=summary,
                result_revision=stable_id('history-result-summary',summary))
            if result_refs is not None:row['provenance']='from_registered_artifact'
            rows.append(row)
        except FileNotFoundError:
            rows.append(dict(run_id=run_id,status='unavailable',reason='saved_result_missing'))
        except (native_unit.NativeUnitRejected,TimeoutError):
            raise  # A rejected input or expired budget is not a damaged archive.
        except read_errors:
            rows.append(dict(run_id=run_id,status='unavailable',reason='saved_result_unreadable'))
    return rows


def validate_history_comparison_pairs(value, selected_runs=None, summaries=None):
    """Normalize bounded explicit references; no metric comparison or live lookup."""
    if not isinstance(value,list) or len(value)>32:
        raise native_unit.NativeUnitRejected('invalid historical comparison pairs')
    rows=[];seen=set();edges=set();text_bytes=0
    by_run={row['run_id']:row for row in summaries} if summaries is not None else None
    if by_run is not None and len(by_run)!=len(summaries):
        raise native_unit.NativeUnitRejected('historical comparison run is duplicated')
    for pair in value:
        if not isinstance(pair,dict) or set(pair)!={'comparison_id','baseline','target'}:
            raise native_unit.NativeUnitRejected('invalid historical comparison pair fields')
        ident=pair['comparison_id']
        if not isinstance(ident,str) or not ident.strip() or len(ident.encode('utf8'))>256 or ident in seen:
            raise native_unit.NativeUnitRejected('invalid historical comparison id')
        text_bytes+=len(ident.encode('utf8'))+31
        seen.add(ident);row={'comparison_id':ident};ends=[]
        for side in ('baseline','target'):
            ref=pair[side]
            if not isinstance(ref,dict) or set(ref)!={'run_id','result_revision','metric_id'}:
                raise native_unit.NativeUnitRejected('invalid historical comparison reference fields')
            if any(not isinstance(ref[key],str) or not ref[key].strip() or len(ref[key].encode('utf8'))>256 for key in ref):
                raise native_unit.NativeUnitRejected('invalid historical comparison reference')
            if selected_runs is not None and ref['run_id'] not in selected_runs:
                raise native_unit.NativeUnitRejected('historical comparison refers to unauthorized run')
            if by_run is not None:
                saved=by_run.get(ref['run_id'])
                if not saved or saved.get('status')!='saved' or saved.get('result_revision')!=ref['result_revision']:
                    raise native_unit.NativeUnitRejected('historical comparison revision is unavailable or changed')
                summary=saved.get('summary')
                metrics=summary.get('metrics') if isinstance(summary,dict) else None
                if not isinstance(metrics,list) or sum(isinstance(metric,dict) and (metric.get('metric_id') or metric.get('record_id'))==ref['metric_id'] for metric in metrics)!=1:
                    raise native_unit.NativeUnitRejected('historical comparison metric is absent or duplicated')
            text_bytes+=sum(len(ref[key].encode('utf8')) for key in ref)+32
            if text_bytes>12*1024:
                raise native_unit.NativeUnitRejected('historical comparison pair text capacity exceeded')
            row[side]={key:ref[key] for key in ('run_id','result_revision','metric_id')}
            ends.append(tuple(ref[key] for key in ('run_id','result_revision','metric_id')))
        edge=tuple(ends)
        if ends[0]==ends[1] or edge in edges:
            raise native_unit.NativeUnitRejected('historical comparison endpoints are identical or duplicated')
        edges.add(edge);rows.append(row)
    return rows


def _frozen_comparison_pairs(saved, summary):
    present='comparison_pairs' in saved or 'comparison_pairs_identity' in saved
    if not present:return summary
    pairs=validate_history_comparison_pairs(saved.get('comparison_pairs'),saved['selected_runs'],saved.get('result_summaries'))
    identity=stable_id('history-comparison-pairs',pairs)
    if saved.get('comparison_pairs_identity')!=identity:
        raise native_unit.NativeUnitRejected('historical comparison pairs integrity differs')
    return dict(summary,comparison_pairs=pairs,comparison_pairs_identity=identity,
        snapshot_identity=stable_id('history-summary-with-pairs',[summary['snapshot_identity'],identity]))


def frozen_history_summary(run):
    """Read the frozen summary envelope for native request assembly.

    Old v1 snapshots remain readable, but are never upgraded from live history
    during resume. The request assembler must explicitly forward this envelope.
    """
    saved=_document(run/'native-history-input.json')
    if not isinstance(saved,dict):
        raise native_unit.NativeUnitRejected('saved historical input integrity check failed')
    selected=saved.get('selected_runs')
    revisions=saved.get('revisions')
    if (saved.get('schema')!='native-history-input/1' or not isinstance(selected,list) or
            not isinstance(revisions,list) or saved.get('identity')!=stable_id(
                'native-history-input',[saved.get('analysis_fingerprint'),selected,revisions])):
        raise native_unit.NativeUnitRejected('saved historical input integrity check failed')
    summaries=saved.get('result_summaries')
    if 'result_summaries' not in saved and 'summary_identity' not in saved:
        if 'comparison_pairs' in saved or 'comparison_pairs_identity' in saved:
            raise native_unit.NativeUnitRejected('historical comparison pairs have no frozen summaries')
        return dict(schema='history-summary-input/1',snapshot_identity=saved['identity'],
            selected_runs=selected,selected_revisions=revisions,results=[],status='not_recorded')
    expected=stable_id('history-summary-input',[saved['identity'],summaries])
    if (not isinstance(summaries,list) or any(not isinstance(row,dict) for row in summaries) or saved.get('summary_identity')!=expected or
            [row.get('run_id') for row in summaries if isinstance(row,dict)]!=selected):
        raise native_unit.NativeUnitRejected('saved historical summary integrity check failed')
    return _frozen_comparison_pairs(saved,dict(schema='history-summary-input/1',snapshot_identity=expected,
        selected_runs=selected,selected_revisions=revisions,results=summaries,status='frozen'))

def frozen_history_catalog(run):
    """Read frozen revision-directory provenance without consulting live history."""
    saved=_document(run/'native-history-input.json')
    if (not isinstance(saved,dict) or saved.get('schema')!='native-history-input/1' or
            not isinstance(saved.get('selected_runs'),list) or not isinstance(saved.get('revisions'),list) or
            saved.get('identity')!=stable_id('native-history-input',[
                saved.get('analysis_fingerprint'),saved.get('selected_runs'),saved.get('revisions')])):
        raise native_unit.NativeUnitRejected('saved historical input integrity check failed')
    present='revision_catalog' in saved or 'revision_catalog_identity' in saved
    if not present:
        return dict(schema='history-revision-catalog/1',status='not_recorded',
            selected_runs=saved['selected_runs'],runs=[],snapshot_identity=saved['identity'])
    catalog=saved.get('revision_catalog')
    expected=stable_id('history-revision-catalog',[saved['identity'],catalog])
    if (not isinstance(catalog,dict) or catalog.get('schema')!='history-revision-catalog/1' or
            catalog.get('selected_runs')!=saved['selected_runs'] or
            saved.get('revision_catalog_identity')!=expected):
        raise native_unit.NativeUnitRejected('saved historical revision catalog integrity check failed')
    return dict(catalog,status='frozen',snapshot_identity=expected)


def history_catalog_input(run, selected, order=None):
    """Bind frozen directory provenance to case/global request assembly."""
    if not selected:return {}
    catalog=frozen_history_catalog(run)
    if catalog['selected_runs']!=list(dict.fromkeys(selected)):
        raise native_unit.NativeUnitRejected('historical revision catalog differs from explicit selection')
    if order is not None and 'history_revision_catalog_identity' in order:
        if order['history_revision_catalog_identity']!=catalog['snapshot_identity']:
            raise native_unit.NativeUnitRejected('historical revision catalog snapshot changed')
    if catalog['status']=='not_recorded':return {}
    return dict(selected_history_catalog=catalog)


def freeze_marker_history(run, *, require_existing=False):
    """Freeze persistent learning input; matching itself remains in C++."""
    from perfsage.frame_marker_statistics import FrameMarkerStatistics,default_statistics_path
    path=run/'native-frame-marker-history.json'
    if path.is_file():return _document(path)
    if require_existing:raise ValueError('native frame marker history snapshot is missing')
    history={}
    counts_by_role,batches=FrameMarkerStatistics(default_statistics_path()).snapshot_for_matching()
    for (app,role),counts in counts_by_role.items():
        history.setdefault(app,{})[role]=counts
    snapshot=dict(frame_marker_history=history,frame_marker_batches=batches)
    atomic_json(path,snapshot,ensure_ascii=False)
    return snapshot

def record_marker_profiles(result):
    from perfsage.frame_marker_statistics import FrameMarkerStatistics,default_statistics_path
    profiles=((result.get('comparison_contract') or {}).get('frame_matching') or {}).get('marker_profiles') or []
    statistics=FrameMarkerStatistics(default_statistics_path())
    for profile in profiles:
        frames=[]
        role=profile.get('role')
        if role not in ('main','render'):raise native_unit.NativeUnitRejected('invalid native marker profile role')
        for row in profile['frames']:
            frames.append(dict(row,app_name=profile['app'],**{
                '_behavior_profile' if role=='main' else '_render_behavior_profile':dict.fromkeys(row['names'],1)}))
        if frames:statistics.observe(frames)

def freeze_history(run, fingerprint, selected_run_ids, read_revisions, guard, *, require_existing=False, result_refs=None, read_revision_catalog=None, comparison_pairs=None):
    """Freeze explicitly selected revisions once; resume never reselects history."""
    selected=list(dict.fromkeys(selected_run_ids or []))
    path=run/'native-history-input.json'
    if path.is_file():
        saved=_document(path)
        if (not isinstance(saved,dict) or saved.get('schema')!='native-history-input/1' or saved.get('selected_runs')!=selected or
                saved.get('analysis_fingerprint')!=fingerprint or
                not isinstance(saved.get('revisions'),list)):
            raise native_unit.NativeUnitRejected('saved historical input differs from the frozen analysis')
        expected=stable_id('native-history-input',[fingerprint,selected,saved['revisions']])
        if saved.get('identity')!=expected:raise native_unit.NativeUnitRejected('saved historical input integrity check failed')
        if any(key in saved for key in ('result_summaries','summary_identity','comparison_pairs','comparison_pairs_identity')):frozen_history_summary(run)
        if 'revision_catalog' in saved or 'revision_catalog_identity' in saved:frozen_history_catalog(run)
        if comparison_pairs is not None:
            pairs=validate_history_comparison_pairs(comparison_pairs,selected,saved.get('result_summaries'))
            if 'comparison_pairs' not in saved or saved['comparison_pairs']!=pairs:
                raise native_unit.NativeUnitRejected('historical comparison pairs were not frozen for this analysis')
        return saved['revisions']
    if require_existing and selected:
        raise native_unit.NativeUnitRejected('native continuation has no frozen historical input; create a new analysis')
    catalog=None
    if selected and read_revision_catalog is not None:
        snapshot=read_revision_catalog(selected)
        if (not isinstance(snapshot,dict) or snapshot.get('schema')!='history-revision-catalog/1' or
                snapshot.get('selected_runs')!=selected or not isinstance(snapshot.get('revisions'),list) or
                not isinstance(snapshot.get('runs'),list)):
            raise native_unit.NativeUnitRejected('historical revision catalog differs from explicit selection')
        revisions=snapshot['revisions']
        catalog={key:value for key,value in snapshot.items() if key!='revisions'}
    else:revisions=read_revisions(selected) if selected else []
    value=dict(schema='native-history-input/1',selected_runs=selected,revisions=revisions,
        analysis_fingerprint=fingerprint,
        identity=stable_id('native-history-input',[fingerprint,selected,revisions]))
    if catalog is not None:
        value['revision_catalog']=catalog
        value['revision_catalog_identity']=stable_id('history-revision-catalog',[value['identity'],catalog])
    # Result population and revision-directory coverage are separate inputs.
    # Keep one IO record for every selected run, even when it has no groups.
    value['result_summaries']=_saved_summaries(run,selected,result_refs)
    value['summary_identity']=stable_id('history-summary-input',[value['identity'],value['result_summaries']])
    if comparison_pairs is not None:
        value['comparison_pairs']=validate_history_comparison_pairs(comparison_pairs,selected,value['result_summaries'])
        value['comparison_pairs_identity']=stable_id('history-comparison-pairs',value['comparison_pairs'])
    with guard():atomic_json(path,value,ensure_ascii=False)
    return revisions


def history_reduction_input(run, selected, order=None):
    """Bind the one frozen summary to global reduction, never to case requests."""
    if not selected:return {}
    summary=frozen_history_summary(run)
    if summary['selected_runs']!=list(dict.fromkeys(selected)):
        raise native_unit.NativeUnitRejected('historical summary differs from explicit selection')
    if order is not None and 'history_summary_identity' in order:
        if order['history_summary_identity']!=summary['snapshot_identity']:
            raise native_unit.NativeUnitRejected('native reduction historical summary snapshot changed')
    return dict(history_summary_input=summary,**history_catalog_input(run,selected,order))


def history_order_identity(reduction_input):
    summary=reduction_input.get('history_summary_input')
    result=dict(history_summary_identity=summary['snapshot_identity']) if summary is not None else {}
    catalog=reduction_input.get('selected_history_catalog')
    if catalog is not None:result['history_revision_catalog_identity']=catalog['snapshot_identity']
    return result
