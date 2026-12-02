"""Validate a seed measurement against the exact Workbench handoff."""
KIND = 'frame_thread_runnable_at_least'


def validate_receipt(receipt, request):
    target = request['target']
    frame = dict(target['frame'])
    frame['thread_id'] = frame.pop('tid')
    expected = dict(frame, **{key:target[key] for key in ('source_id','source_version','platform')})
    rule = request.get('replay_rule') or dict(kind=KIND, threshold_ns=4_000_000)
    if (not isinstance(receipt,dict) or receipt.get('schema')!='frame-issue-replay/1'
            or receipt.get('seed')!=expected or any(receipt.get(k)!=v for k,v in rule.items())
            or receipt.get('status') not in ('confirmed','excluded','insufficient')):
        raise ValueError('Codrax replay receipt does not match the requested seed or rule')
    if receipt['status']!='insufficient' and (type(receipt.get('measured_ns')) is not int
            or not 0<=receipt['measured_ns']<=expected['end_ns']-expected['start_ns']
            or (receipt['status']=='confirmed')!=(receipt['measured_ns']>=receipt['threshold_ns'])
            or not isinstance(receipt.get('evidence_ref'),str) or not receipt['evidence_ref'].startswith(
                f"{expected['source_id']}@{expected['source_version']}#")):
        raise ValueError('Codrax replay receipt lacks a consistent measurement and source reference')
    return receipt
