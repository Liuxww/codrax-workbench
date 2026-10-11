"""Lossless startup decision checkpoints, separate from report projections."""
from concurrent.futures import CancelledError
from .vnext.contracts import stable_id


def startup_identity(record):
    record={key:value for key,value in record.items() if key!='_startup_pair_queries'}
    # Old completed decisions may include counter/async markers as function work.
    return stable_id('startup-decision', dict(marker_policy='non-stack-marker-exclusion/1',
                                             state_analysis_policy='state-mix-60/1',
                                             investigation_pruning_policy='startup-contribution/1',
                                             first_frame_policy='frame-id-linked-draw-completion/2',
                                             desktop_response_policy='receive-transaction-rs-fence/1', record=record))


def check_cancelled(cancelled):
    if cancelled():
        raise CancelledError('startup task cancelled')


def encode_decision(decision):
    # Feature keys contain tuples; keep the original analysis model on replay.
    value=dict(decision)
    value['features']=[[list(key),item] for key,item in decision['features'].items()]
    return dict(version=1,decision=value)


def decode_decision(checkpoint):
    if checkpoint.get('version')!=1:
        raise ValueError('unsupported startup checkpoint')
    value=dict(checkpoint['decision'])
    value['features']={(key[0],key[1],tuple(key[2])):item
                       for key,item in value['features']}
    return value
