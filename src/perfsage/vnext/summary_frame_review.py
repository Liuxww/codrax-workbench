"""Project saved matching reviews without altering native facts or statistics.

This boundary can downgrade a saved correspondence, never remove its baseline.
Changing a candidate requires a new native pair investigation first.
"""
from .external_rows import JsonRows
import json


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


def review_index(overview):
    """Bind host-validated standard requests to exact target aliases only."""
    index = {}
    groups=list((overview.get('operation_comparison') or {}).get('rows') or [])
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
    return index


def project_frame_review(card, reviews):
    key = (card.get('frame_key'),) + tuple(card.get(k) for k in
        ('app_name','test_scene_name','atom_scene_operation'))
    saved = reviews.get(key)
    if not saved:return card
    review = saved['review'];decision = review.get('decision')
    if decision not in ('retain','reference_only','no_correspondence','insufficient','target_only'):return card
    if review.get('review_origin')=='native_saved':
        return dict(card,matching_review=review)
    if decision == 'retain':
        # A retained match has no changed pair-dependent analysis.
        return dict(card, matching_review=review)
    reference = bool(card.get('baseline'))
    if reference and decision != 'reference_only':
        review=dict(review,original_decision=decision,decision='reference_only')
        decision='reference_only'
    if reference:
        baseline = card.get('baseline') or {}
        candidates = saved['baseline_frames']
        if candidates:
            if len(candidates) != 1:return card
            candidate = candidates[0]
            aliases = candidate.get('report_frame_keys') or [candidate.get('observation_id')]
            if (baseline.get('observation_id') not in aliases or
                    review.get('candidate_observation_id') != candidate.get('observation_id')):
                return card  # Never replace/relabel an old baseline from a review.
    page = dict(card, matching_review=review,
        baseline_match=dict(matched=False, reference_only=reference,
            reason=review.get('reason') or '匹配复核未确认原对应关系',
            **({'codrax_context':card['baseline_match']['codrax_context']} if 'codrax_context' in (card.get('baseline_match') or {}) else {}),
            **({'not_applicable':True} if decision == 'target_only' else {})),
        conclusion_mode='target', difference_results=[],
        difference_investigation=dict(status='matching_review_withdrawn'),
        comparison_summary='', comparison_evidence=[])
    page.pop('work_measurement_comparison',None)
    page['key_evidence']=[{k:v for k,v in row.items() if k!='comparison_tables'}
                          for row in card.get('key_evidence') or []]
    if reference:
        page['baseline']=dict(card['baseline'],correspondence_use='reference_only')
    else:
        page['baseline']=None
        if card.get('trace_evidence'):
            page['trace_evidence']={k:v for k,v in card['trace_evidence'].items() if k!='baseline'}
    return page


def project_reviewed_frames(data):
    """Apply once at the common adapter; preserve original baseline and counts."""
    reviews = review_index(data.get('overview') or {})
    if not reviews:return data
    frame = data.get('frame') or {}
    return dict(data, frame=dict(frame, items=ReviewedFrames(frame.get('items') or [],reviews),
        matching_review_applied=True))
