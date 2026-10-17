"""Freeze explicitly selected historical inputs and record native marker profiles."""
from perfsage import native_unit
from perfsage.report_recovery import atomic_json
from .contracts import stable_id
from .native_checkpoints import _document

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

def freeze_history(run, fingerprint, selected_run_ids, read_revisions, guard, *, require_existing=False):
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
        return saved['revisions']
    if require_existing and selected:
        raise native_unit.NativeUnitRejected('native continuation has no frozen historical input; create a new analysis')
    revisions=read_revisions(selected_run_ids or []) if selected else []
    value=dict(schema='native-history-input/1',selected_runs=selected,revisions=revisions,
        analysis_fingerprint=fingerprint,
        identity=stable_id('native-history-input',[fingerprint,selected,revisions]))
    with guard():atomic_json(path,value,ensure_ascii=False)
    return revisions
