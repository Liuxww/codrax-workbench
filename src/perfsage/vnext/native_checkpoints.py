"""Native receipt integrity, immutable checkpoint commit and recovery codec."""
from pathlib import Path
import hashlib
import json
from contextlib import contextmanager,nullcontext
from perfsage import native_unit
from perfsage.json_stream import utf8_chunks
from perfsage.report_recovery import atomic_json, staged_binary
from .execution_control import check_cancelled as _check
from .checkpoint_codec import encode as encode_checkpoint, decode as decode_checkpoint

def _encode(value):
    return json.dumps(value, ensure_ascii=False, allow_nan=False, separators=(',', ':')).encode('utf-8')


_ENCODER=json.JSONEncoder(ensure_ascii=False,allow_nan=False,separators=(',',':'))


def _write_chunk(stream,chunk):
    accepted=stream.write(chunk)
    if accepted!=len(chunk):
        detail=accepted if isinstance(accepted,int) else 'type='+type(accepted).__name__
        raise OSError('native checkpoint short write: accepted %s of %s bytes' % (detail,len(chunk)))
    return accepted


def durable_outcome(outcome):
    """Omit execution-only diagnostics after their log consumer has run.

    Keep analysis, receipts, continuation, identities and unknown extension
    fields intact. They have reduction/recovery consumers; this is not a
    report-only field whitelist or a second business decision.
    """
    return {key:value for key,value in outcome.items() if key!='diagnostics'}


@contextmanager
def _spooled(value,cancelled,path):
    # Encode once before validating/publishing the continuation, preserving the
    # original validation order. The private disk spool owns the exact hashed
    # bytes until the publication gate accepts this attempt. Prepare beside the
    # destination so commit needs only an atomic rename, not a second full write.
    with staged_binary(path) as (stream,commit):
        digest=hashlib.sha256();size=0
        for chunk in utf8_chunks(value,_ENCODER):
            _check(cancelled)
            _write_chunk(stream,chunk);digest.update(chunk);size+=len(chunk)
        yield commit,digest.hexdigest(),size

def _document(path):
    return json.loads(Path(path).read_text(encoding='utf-8'))

def _execution_status(analysis):
    return analysis.get('execution_status',analysis.get('status'))

def _sources_identity(sources):
    keys = ('source_id', 'sha256', 'side', 'file_identity', 'plan_identity',
            'test_case_name', 'test_case_execution_id')
    return [{key: row[key] for key in keys if row.get(key) is not None} for row in sources]

def _request_identity(request,*,shared=None):
    # Attempts and task-owned staging locations do not redefine an observation.
    values={key: value for key, value in request.items()
            if key not in ('attempt', 'input_assets', 'continuation', 'budget_receipt', 'execution_slots',
                           'completed_frame_results', 'marker_learning_transport', 'frame_page_columns')}
    digest=hashlib.sha256()
    if shared is None:
        config=(request.get('manifest') or {}).get('config')
        for chunk in utf8_chunks(values,_ENCODER,inline=config):digest.update(chunk)
        return digest.hexdigest()
    # Keep the exact compact JSON byte stream, including insertion order.
    # A digest of digests would invalidate existing completed frame databases.
    digest.update(b'{')
    for index,(key,value) in enumerate(values.items()):
        if index:digest.update(b',')
        digest.update(_encode(key)+b':')
        if key!='manifest':
            digest.update(_encode(value))
            continue
        digest.update(b'{')
        for position,(name,field) in enumerate(value.items()):
            if position:digest.update(b',')
            digest.update(_encode(name)+b':')
            cached=shared.get(name)
            digest.update(cached[1] if cached and cached[0] is field else _encode(field))
        digest.update(b'}')
    digest.update(b'}')
    return digest.hexdigest()


def prepare_request_identities(jobs,check):
    """Share frozen manifest bytes only for this pass, before workers start."""
    first=jobs[0]['request']['manifest']
    shared={}
    for key,value in first.items():
        if key not in ('sources','metrics') and isinstance(value,(dict,list,tuple)):
            check()
            shared[key]=(value,_encode(value))
    for job in jobs:
        check()
        job['request_identity']=_request_identity(job['request'],shared=shared)

def _save_outcome(root, request, outcome, guard, cancelled, *, prepared=None):
    expected=(request['unit_identity'], request['analysis_fingerprint'], request['attempt'])
    if outcome.get('schema') != 'native-analysis-unit-result/1' or tuple(
            outcome.get(key) for key in ('unit_identity', 'analysis_fingerprint', 'attempt')) != expected:
        raise native_unit.NativeUnitRejected('native unit returned a different request/attempt identity')
    receipt=outcome.get('receipt')
    if not isinstance(receipt, dict) or receipt.get('schema') != 'native-analysis-unit-receipt/1':
        raise native_unit.NativeUnitRejected('native unit omitted its durable receipt')
    if (receipt.get('unit_identity') != request['unit_identity'] or
            receipt.get('analysis_unit_identity',receipt.get('unit_identity')) !=
                request.get('analysis_unit_identity',request['unit_identity']) or
            receipt.get('analysis_fingerprint') != request['analysis_fingerprint'] or
            receipt.get('source_identities') != _sources_identity(request['manifest']['sources']) or
            receipt.get('kind') != request['kind'] or
            receipt.get('run_id') != request['manifest']['run_id'] or
            receipt.get('configuration') != request['manifest']['config']):
        raise native_unit.NativeUnitRejected('native receipt does not cover the frozen source identities')
    analysis=outcome.get('analysis')
    if not isinstance(analysis, dict) or not isinstance(_execution_status(analysis), str):
        raise native_unit.NativeUnitRejected('native unit omitted its business result/status')
    destination=root/(request['unit_identity']+'.json')
    spool=(_spooled(encode_checkpoint(durable_outcome(outcome),cancelled),cancelled,destination)
           if prepared is None else nullcontext(prepared))
    with spool as (commit,digest,size):
        sources=analysis.get('sources')
        reusable=(all(row.get('status')=='observed' or row.get('analysis_skipped') for row in sources)
                  if isinstance(sources, list) and sources else
                  str(_execution_status(analysis)).lower() in ('succeeded', 'completed', 'pass'))
        reusable=reusable and str(_execution_status(analysis)).lower() not in ('partial','failed','cancelled')
        reference=dict(schema='native-analysis-unit-reference/1', path=str(destination),
                       sha256=digest, bytes=size,
                       run_id=request['manifest']['run_id'],
                       unit_identity=request['unit_identity'], analysis_fingerprint=request['analysis_fingerprint'],
                       analysis_unit_identity=request.get('analysis_unit_identity',request['unit_identity']),
                       request_identity=_request_identity(request), implementation=request['implementation'],
                       source_identities=_sources_identity(request['manifest']['sources']), reusable=reusable)
        continuation=outcome.get('continuation')
        if not isinstance(continuation,dict) or not isinstance(continuation.get('investigation',{}),dict):
            raise native_unit.NativeUnitRejected('native unit omitted its continuation object')
        eligible=continuation.get('investigation',{}).get('eligible_observation_ids')
        if request['kind']=='trace' or eligible is not None:
            if (not isinstance(eligible,list) or any(not isinstance(value,str) or not value for value in eligible)
                    or len(set(eligible))!=len(eligible)):
                raise native_unit.NativeUnitRejected('native unit omitted the continuation eligibility inventory')
            reference['continuation_observation_ids']=eligible
        # Both fsync operations are prepared before the task's fencing lock.
        commit.prepare()
        with _spooled(reference,cancelled,destination.with_suffix('.reference.json')) as (reference_commit,_,__):
            reference_commit.prepare()
            with guard():
                _check(cancelled)
                commit.publish()
                reference_commit.publish()
        return reference


def _save_native_checkpoint(root,request,guard,cancelled,*,on_stream=None,producer=None):
    """Native-authored complete checkpoint, one encoding/write and original gate."""
    destination=root/(request['unit_identity']+'.json')
    with staged_binary(destination) as (stream,commit):
        digest=hashlib.sha256();size=0
        def write(chunk):
            nonlocal size
            _check(cancelled);accepted=_write_chunk(stream,chunk);digest.update(chunk);size+=len(chunk)
            return accepted
        outcome=(producer(write,cancelled=cancelled,on_stream=on_stream) if producer is not None else
                 native_unit.execute_checkpoint(request,write,cancelled=cancelled,on_stream=on_stream))
        if size<=0 or size!=outcome.get('streamed_bytes'):
            raise native_unit.NativeUnitRejected('native checkpoint stream length mismatch')
        reference=_save_outcome(root,request,outcome,guard,cancelled,
                               prepared=(commit,digest.hexdigest(),size))
    return reference,outcome

def _saved(root, request, *, resume):
    path=root/(request['unit_identity']+'.reference.json')
    if not resume or not path.is_file(): return None
    reference=_document(path)
    destination=root/(request['unit_identity']+'.json')
    if (reference.get('schema') != 'native-analysis-unit-reference/1' or
            reference.get('path') != str(destination) or
            reference.get('request_identity') != _request_identity(request) or
            reference.get('implementation') != request['implementation'] or
            reference.get('source_identities') != _sources_identity(request['manifest']['sources'])):
        return None
    if not destination.is_file() or destination.stat().st_size != reference.get('bytes'): return None
    # Integrity is verified while native reduction reads the immutable bytes.
    return reference

def _load_outcome(reference,*,cancelled=lambda:False,resume_only=False):
    from perfsage.json_stream import read_json_chunks
    with Path(reference['path']).open('rb') as stream:
        digest=hashlib.sha256();size=0
        class VerifiedReader:
            def read(self,count=-1):
                nonlocal size
                _check(cancelled)
                block=stream.read(count);digest.update(block);size+=len(block)
                return block
        reader=VerifiedReader();parse_error=None
        try:value=read_json_chunks(reader,cancelled)
        except (UnicodeError,ValueError) as exc:parse_error=exc
        # Preserve integrity-error priority even if malformed JSON ended early.
        for block in iter(lambda:reader.read(65536),b''):pass
        if type(reference.get('bytes')) is not int or size!=reference['bytes'] or digest.hexdigest()!=reference['sha256']:
            raise native_unit.NativeUnitRejected('native checkpoint integrity check failed')
        if parse_error is not None:
            raise native_unit.NativeUnitRejected('native checkpoint contains invalid UTF-8/JSON') from parse_error
    if not isinstance(value,dict):raise native_unit.NativeUnitRejected('native checkpoint is not an outcome object')
    value=decode_checkpoint(value,resume_only=resume_only,cancelled=cancelled)
    receipt=value.get('receipt') or {}
    if not isinstance(receipt,dict):
        raise native_unit.NativeUnitRejected('native checkpoint receipt is not an object')
    if (value.get('schema')!='native-analysis-unit-result/1' or
            any(value.get(key)!=reference.get(key) for key in ('unit_identity','analysis_fingerprint')) or
            receipt.get('source_identities')!=reference.get('source_identities') or
            receipt.get('run_id')!=reference.get('run_id') or
            receipt.get('analysis_unit_identity',receipt.get('unit_identity'))!=
                reference.get('analysis_unit_identity',reference.get('unit_identity')) or
            not isinstance(value.get('analysis'),dict) or not isinstance(value.get('continuation'),dict)):
        raise native_unit.NativeUnitRejected('native checkpoint differs from its frozen reference')
    return value

def _resume_state(reference):
    value=_load_outcome(reference,resume_only=True)
    return dict(previous=value.get('continuation') or {}, completed_analysis=value.get('analysis') or {})

def completed_kernel_matches(run):
    """A completed result cannot bypass the durable kernel identity on resume."""
    path=Path(run)/'native-unit-order.json'
    try:order=_document(path)
    except (OSError,ValueError):return False
    return (isinstance(order,dict) and order.get('schema')=='native-analysis-unit-order/1'
            and order.get('implementation')==native_unit.implementation_identity())


def stage_derived_receipts(run,receipts,fingerprint,guard,cancelled):
    from perfsage.runtime_storage import artifact_directory
    root=artifact_directory(run,'native-unit-checkpoints');references=[]
    root.mkdir(parents=True,exist_ok=True)
    for index,part in enumerate(receipts):
        _check(cancelled)
        if part.get('schema')=='native-analysis-unit-reference/1':references.append(part);continue
        path=root/('derived-%d.json'%index)
        with _spooled(part,cancelled,path) as (commit,digest,size):
            commit.prepare()
            with guard():
                _check(cancelled);commit.publish()
            references.append(dict(schema='native-derived-receipt-reference/1',path=str(path),
                sha256=digest,bytes=size,codec='case-checkpoint-receipt/1',analysis_fingerprint=fingerprint))
    return references
