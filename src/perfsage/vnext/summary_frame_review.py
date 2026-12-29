"""Publish the latest verified correspondence without editing saved frame facts."""
from .external_rows import JsonRows
import json

ADMITTED_FRAME_BASES = ('retain', 'comparable_group', 'single_control')
_SCOPE = ('app_name', 'test_scene_name', 'atom_scene_operation')


class ReviewedFrames(JsonRows):
    """Lazy read-only view; keeps large per-frame evidence out of an index."""
    def __init__(self, rows, reviews):
        self.rows, self.reviews = rows, reviews

    def __len__(self):return len(self.rows)
    def __iter__(self):
        for row in self.rows:yield project_frame_review(row, self.reviews)
    def __getitem__(self, index):
        if isinstance(index, slice):return [self[i] for i in range(*index.indices(len(self)))]
        return project_frame_review(self.rows[index], self.reviews)
    def iter_summaries(self):return iter(self)
    def iter_encoded(self):
        for row in self:yield json.dumps(row,ensure_ascii=False,separators=(',',':'))
    def close(self):pass  # The caller owns the underlying saved rows.
    append_row=reset_rows=JsonRows._readonly


def candidate_frame_key(frame):
    identity = tuple(frame.get(key) for key in ('source_id','thread_id','frame_id','start_ns','end_ns'))
    return ':'.join(map(str,identity)) if all(part is not None for part in identity) else None


def review_index(overview):
    """Bind host-validated standard requests to exact target aliases only."""
    index = {}
    operations=(overview.get('operation_comparison') or {}).get('rows') or []
    groups=list(operations)
    groups.extend((overview.get('trace_frame_analysis') or {}).get('groups') or [])
    for operation in groups:
        scope = tuple(operation.get(k) for k in ('app_name','test_scene_name','atom_scene_operation'))
        for result in (operation.get('agent_analysis') or {}).get('frame_comparisons') or []:
            frame_scope=tuple(result['report_scope'].get(k) for k in ('app_name','test_scene_name','atom_scene_operation')) if result.get('report_scope') else scope
            if result.get('method') != 'standard_request':continue
            target = result.get('target_frame') or {}
            review = result.get('matching_review') or {}
            if review.get('target_observation_id') != target.get('observation_id'):continue
            for identity in target.get('report_frame_keys') or [target.get('observation_id')]:
                if not identity:continue
                key = (identity,) + frame_scope
                # Conflicting saved summaries must not choose a winner by order.
                value = dict(review=review, baseline_frames=result.get('baseline_frames') or [])
                if key not in index:index[key]=value
                elif index[key] != value:index[key]=None
    for operation in operations:
        scope = tuple(operation.get(key) for key in _SCOPE)
        evidence = operation.get('operation_evidence') or {}
        frames = (evidence.get('comparison_ledger') or {}).get('frame_cpu') or ()
        snapshot = evidence.get('frame_review_snapshot') or {}
        bindings = {row['observation_id']:row for row in snapshot.get('rows', ())
                    if row['side']=='target'}
        for row in frames:
            identity = row['identity']
            basis = row['basis']
            candidates = []
            binding = bindings.get(identity, {})
            preferred = binding.get('preferred_candidate')
            if basis in ADMITTED_FRAME_BASES:
                by_id = {frame['frame_id']:frame for frame in binding.get('admitted', ())}
                sources = {(frame['frame_id'],frame['start_ns']):frame['source_id']
                           for frame in binding.get('preanalysis_candidates', ())}
                reviews = snapshot.get('reviews') or {}
                controls = snapshot.get('control_rows') or {}
                for control_id in reviews.get(identity,{}).get('candidate_observation_ids', ()):
                    if control := controls.get(control_id):
                        sources[control['vsync_id'],control['start_ns']] = control['source_id']
                states = row.get('baseline_states', ())
                for i, frame_id in enumerate(row['candidates']):
                    candidate = by_id.get(frame_id, {})
                    state = states[i] if i<len(states) else None
                    item = dict(frame_id=frame_id, status={0:'normal',1:'jank'}.get(state),
                                **{k:candidate[k] for k in ('thread_id','start_ns','end_ns') if k in candidate})
                    if source := candidate.get('source_id') or sources.get((frame_id,candidate.get('start_ns'))):
                        item['source_id']=source
                        item['detail_key']=candidate_frame_key(item)
                    candidates.append(item)
            if preferred and preferred['status']=='group_preferred':
                candidates.sort(key=lambda item:item['frame_id']!=preferred['frame_id'])
            panel = None
            if len(candidates)>1:
                panel = dict(frame_display_name='、'.join(str(c['frame_id']) for c in candidates))
                statuses = {c['status'] for c in candidates}
                panel['frame_status'] = next(iter(statuses)) if len(statuses)==1 else 'mixed'
                if all('start_ns' in c and 'end_ns' in c for c in candidates):
                    durations = [c['end_ns']-c['start_ns'] for c in candidates]
                    panel['duration_range_ns'] = [min(durations),max(durations)]
                if ranges := row.get('candidate_scheduler_ranges_ns'):
                    panel['scheduler_ranges_ns'] = ranges
                    if len(threads := {c.get('thread_id') for c in candidates})==1:
                        panel['scheduler_range_thread_id'] = next(iter(threads))
            match = dict(basis=basis,candidates=candidates,panel=panel)
            # A stage review may clear the old pair. Retain only its catalogue
            # coordinates, never the withdrawn analysis or its comparison tables.
            original = next((ref for ref in binding.get('saved_operation_references', ())
                             if ref.get('original_selection')), None)
            if original:
                match['original_selection'] = original
            if binding.get('matching_scope') == 'same_operation_stage':
                match['reason'] = binding['verification_reason']
            if preferred:
                match['preferred_candidate']=preferred
            index[(identity,) + scope] = dict(operation_match=match)
    # The saved observation still carries the recorded comm. The rendered
    # card uses the resolved name. Both must see the same frame-specific review.
    aliases={tuple(row[k] for k in _SCOPE):row['app_aliases'] for row in operations if row.get('app_aliases')}
    if aliases:
        recorded={}
        for (identity,app,case,name),review in index.items():
            for alias in aliases.get((app,case,name),()):
                key=(identity,alias,case,name)
                recorded[key]=review if index.get(key,review)==review else None
        index.update(recorded)
    return index


def project_frame_review(card, reviews):
    # A rejected operation has no eligible frame pair for a later review to restore.
    saved_match = card.get('baseline_match') or {}
    if saved_match.get('operation_behavior') or saved_match.get('comparison_exclusion'):
        return card
    key = (card.get('frame_key'),) + tuple(card.get(k) for k in _SCOPE)
    saved = reviews.get(key)
    if not saved:return card
    if match := saved.get('operation_match'):
        candidates = match['candidates']
        original = card.get('baseline') or {}
        old_match = saved_match
        same_frame = False
        if len(candidates)==1:
            candidate = candidates[0]
            start = candidate.get('start_ns')
            same_frame = (candidate['frame_id']==original.get('vsync_id') and
                          candidate.get('thread_id')==original.get('thread_id') and
                          start is not None and original.get('start_ns',start+1)<=start<original.get('end_ns',start))
        reason = match.get('reason') or ('已通过操作总结的帧匹配复核' if candidates else
            (old_match.get('reason') if not old_match.get('matched') else None) or '操作总结复核未匹配到基线帧')
        baseline_match = dict(matched=bool(candidates),reason=reason)
        if 'codrax_context' in old_match:
            context = old_match['codrax_context']
            if same_frame:
                baseline_match['codrax_context'] = dict(context,baseline_frame_confirmed=True)
            elif not candidates:
                baseline_match['codrax_context'] = dict(context,baseline_frame_confirmed=False)
        page = dict(card,baseline_match=baseline_match,operation_frame_match=match)
        page.pop('matching_review',None)
        if same_frame:
            page['baseline'] = {k:v for k,v in original.items() if k!='correspondence_use'}
            if old_match.get('matched') and match['basis']=='retain':
                return page
        else:
            page['baseline'] = None
            if card.get('trace_evidence'):
                page['trace_evidence'] = {k:v for k,v in card['trace_evidence'].items() if k!='baseline'}
        page.update(conclusion_mode='target',difference_results=[],
                    difference_investigation=dict(status='matching_review_withdrawn'),
                    comparison_summary='',comparison_evidence=[])
        page.pop('work_measurement_comparison',None)
        page['key_evidence'] = [{k:v for k,v in row.items() if k!='comparison_tables'}
                                for row in card.get('key_evidence') or ()]
        return page
    review = saved['review'];decision = review.get('decision')
    if decision not in ('retain','reference_only','no_correspondence','insufficient','target_only'):return card
    if review.get('review_origin')=='native_saved':
        return dict(card,matching_review=review)
    if decision == 'retain':
        # A retained match has no changed pair-dependent analysis.
        return dict(card, matching_review=review)
    if card.get('baseline'):
        baseline = card.get('baseline') or {}
        candidates = saved['baseline_frames']
        if candidates:
            if len(candidates) != 1:return card
            candidate = candidates[0]
            aliases = candidate.get('report_frame_keys') or [candidate.get('observation_id')]
            if (baseline.get('observation_id') not in aliases or
                    review.get('candidate_observation_id') != candidate.get('observation_id')):
                return card  # Never replace/relabel an old baseline from a review.
        return dict(card, matching_review=dict(review, decision='retain', original_decision=decision))
    page = dict(card, matching_review=review,
        baseline_match=dict(matched=False,
            reason=review.get('reason') or '匹配复核未确认原对应关系',
            **({'codrax_context':card['baseline_match']['codrax_context']} if 'codrax_context' in (card.get('baseline_match') or {}) else {}),
            **({'not_applicable':True} if decision == 'target_only' else {})),
        conclusion_mode='target', difference_results=[],
        difference_investigation=dict(status='matching_review_withdrawn'),
        comparison_summary='', comparison_evidence=[])
    page.pop('work_measurement_comparison',None)
    page['key_evidence']=[{k:v for k,v in row.items() if k!='comparison_tables'}
                          for row in card.get('key_evidence') or []]
    page['baseline']=None
    if card.get('trace_evidence'):
        page['trace_evidence']={k:v for k,v in card['trace_evidence'].items() if k!='baseline'}
    return page


def project_reviewed_frames(data):
    """Apply the verified correspondence once at the common report adapter."""
    reviews = review_index(data.get('overview') or {})
    if not reviews:return data
    frame = data.get('frame') or {}
    return dict(data, frame=dict(frame, items=ReviewedFrames(frame.get('items') or [],reviews),
        matching_review_applied=True,
        operation_matching_applied=any(value and 'operation_match' in value for value in reviews.values())))
