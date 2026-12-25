"""Trusted executable adapter; model output remains an unvalidated explanation."""
from dataclasses import asdict
from io import BytesIO
import json
from pathlib import Path
import sys

from .artifacts import LocalArtifactStore
from .contracts import ObjectRef,content_digest,encode
from .source_materialization import read_descriptor


def main(argv=None):
    object_root,descriptor,token,timeout=(sys.argv[1:] if argv is None else argv)
    if json.loads(sys.stdin.buffer.readline(4097))!={'gate':token}:raise ValueError('model launch gate rejected')
    directory=Path(descriptor).parent
    raw=Path(descriptor).read_bytes()
    if len(raw)>65536:raise ValueError('model envelope exceeds 64 KiB')
    envelope=json.loads(raw)
    if set(envelope)!={'unit','execution_workers','frame_request_ref'}:raise ValueError('invalid model envelope')
    unit=envelope['unit']
    if unit['stage']!='frame-deepening' or len(unit['input_refs'])!=1:raise ValueError('invalid model work unit')
    objects=LocalArtifactStore(object_root);ref=ObjectRef(**unit['input_refs'][0]);domain=ref.access_domain
    value=read_descriptor(objects,ref,access_domain=domain)
    frame_ref=ObjectRef(**envelope['frame_request_ref'])
    if frame_ref.schema_version!='codrax-frame-request/1':raise ValueError('invalid frame request schema')
    request=read_descriptor(objects,frame_ref,access_domain=domain,max_bytes=1024*1024)
    if request['observation_id']!=value['observation_id'] or request['trace']['source_id']!=value['source_id']:
        raise ValueError('model request identity differs from frozen work')
    profile=ObjectRef(**value['model_profile_ref'])
    if profile.schema_version!='codrax-model-profile/1':raise ValueError('invalid model profile schema')
    from ..vnext.codrax_runner import validate_config,_execute
    config=validate_config(read_descriptor(objects,profile,access_domain=domain))
    if not config['enabled'] or not config['executables']:raise ValueError('model profile is disabled')
    # Existing prompt/result adapter and capacity gate; no new causal rules.
    deadline=min(float(timeout),config['timeout_seconds'])
    try:
        endpoints=config['executables']
        result=_execute(endpoints[0],directory/'model',request,deadline,alternatives=endpoints[1:])
        status='candidate'
    except TimeoutError:
        result=None;status='timeout'
    value=dict(schema='codrax-investigation-result/1',status=status,timeout_seconds=deadline,observation_id=request['observation_id'],
        plan_ref=unit['budget_slice_ref'],profile_ref=asdict(profile),request_digest=content_digest(request),output=result)
    raw=encode(value).encode()
    if len(raw)>8*1024*1024:raise ValueError('model result exceeds 8 MiB')
    ref=objects.put(BytesIO(raw),schema_version=value['schema'],access_domain=domain)
    from ..report_recovery import atomic_text
    atomic_text(directory/'completion.json',encode([asdict(ref)]))


if __name__=='__main__':main()
