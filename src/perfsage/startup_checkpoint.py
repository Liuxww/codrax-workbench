"""Lossless startup decision checkpoints, separate from report projections."""
from concurrent.futures import CancelledError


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
