"""Bounded event-to-frame context, independent of performance durations.

Insertion/deletion is handled by weighted LCS in the shared similarity module.
Unilateral markers remain available in identity and difference views. Event
position can independently establish correspondence despite dissimilar work.
"""


def path_consistency(score, sequence, coverage):
    """Soft ordering constraint, weakened when event history is truncated.

    This bounded compatibility factor is an explicit prior, not a probability
    learned from labelled frame pairs. Missing sequence leaves score unchanged.
    """
    if sequence is None:return score,0.
    confidence=max(0.,min(1.,coverage))
    return score*(1-confidence+confidence*sequence),confidence


def attach_event_sequences(rows, segments, weights=None):
    """Keep actual preceding frames after the boundary, not their ordinal.

    Cap 32 preceding frames and 64 tokens per endpoint, independent of Trace
    size. Select informative tokens within each frame; preserve actual order.
    No cost/state/duration contributes to the identity sequence.
    """
    start=0
    for index,row in enumerate(rows):
        if index==0 or segments[index]!=segments[index-1]:start=index
        lo=max(start,index-32)
        tokens=[]
        for prior in rows[lo:index]:
            # Local-context sequences also contain markers before this frame.
            # The event path must only describe work actually inside each frame.
            actual=[n for n in prior['sequence'] if n[1] in prior['vectors'][n[0]]]
            selected=sorted(range(len(actual)),key=lambda k:(-(weights or {}).get(actual[k],1),k))[:4]
            tokens.extend(actual[k] for k in sorted(selected))
        row['event_sequence']=tokens[-64:]
        row['event_sequence_frames']=[r['frame'].get('function_name','') for r in rows[lo:index]]
        row['event_sequence_truncated']=lo>start or len(tokens)>64
        row['event_sequence_coverage']=((index-lo)/(index-start) if index>start else 0.)*min(1.,64/max(1,len(tokens)))
