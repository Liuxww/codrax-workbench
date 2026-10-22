"""Read-only report inputs: verified unit measurements and exact frame scopes."""
from collections import defaultdict
import hashlib
import os
from pathlib import Path


def source_applications(result):
    names=defaultdict(set)
    for source in result.get('sources',[]):
        for app in source.get('frame_applications') or []:
            if isinstance(app,str) and app:names[source['source_id']].add(app)
    for finding in result.get('findings',[]):
        scope=finding.get('scope') or {};app=scope.get('application') or scope.get('application_name')
        if app:names[finding.get('source_id')].add(app)
    return {source:next(iter(apps)) for source,apps in names.items() if len(apps)==1}


def frame_scopes(result, measurements):
    wanted=set()
    for row in measurements:
        ref=row.get('frame_ref') or {}
        key=tuple(ref.get(field) for field in ('source_id','thread_id','start_ns','end_ns'))
        if all(value is not None for value in key):wanted.add(key)
    apps=source_applications(result);output={}
    for operation in (result.get('operation_frame_inventory') or {}).get('operations',[]):
        source=operation.get('source_id');scope=dict(operation.get('scope') or {})
        app=scope.get('application') or scope.get('application_name') or apps.get(source)
        if not app:continue
        scope.update(application=app,application_name=app)
        for frame in operation.get('frames',[]):
            key=(source,frame.get('thread_id'),frame.get('start_ns'),frame.get('end_ns'))
            if key not in wanted:continue
            binding=dict(schema='saved-frame-scope-binding/1',side=operation.get('side'),
                         source_id=source,thread_id=key[1],start_ns=key[2],end_ns=key[3],scope=scope)
            output[key]=None if key in output and output[key]!=binding else binding
    return output


def _unit_measurements(reference):
    """Verify the immutable asset, then select its small measurement section."""
    import ijson
    from ijson.common import ObjectBuilder
    path=Path(reference['path'])
    with path.open('rb') as stream:
        before=os.fstat(stream.fileno());digest=hashlib.sha256()
        for block in iter(lambda:stream.read(1024*1024),b''):digest.update(block)
        if digest.hexdigest()!=reference['sha256']:raise ValueError('saved work asset digest mismatch')
        stream.seek(0);builder=None;measurements=None;identity=None;schema=None
        prefix='analysis.comparison_contract.comparison_measurements'
        for name,event,value in ijson.parse(stream,use_float=True):
            if name=='unit_identity' and event=='string':identity=value
            if name=='schema' and event=='string':schema=value
            if name==prefix and event=='start_map':builder=ObjectBuilder()
            if builder is not None and (name==prefix or name.startswith(prefix+'.')):
                builder.event(event,value)
                if name==prefix and event=='end_map':measurements=builder.value;builder=None
        after=os.fstat(stream.fileno())
        if (before.st_size,before.st_mtime_ns,before.st_ino)!=(after.st_size,after.st_mtime_ns,after.st_ino):
            raise ValueError('saved work asset changed during read')
    if schema!='native-analysis-unit-result/1' or identity!=reference['unit_identity']:
        raise ValueError('saved work asset identity mismatch')
    return measurements


def enrich_measurements(data,result,rows,bound_rows):
    from .paired_frame_report import project_comparison_measurements
    from ijson.common import JSONError
    work=data.get('comparison_work_measurements')
    if not isinstance(work,dict):return
    for row in work.get('measurements',[]):rows.append_row(row)
    loaded=0;unavailable=0;seen=set();bytes_read=0
    for item in work.get('unit_refs',[]):
        ref=item.get('asset_ref') or {}
        if item.get('status')=='unavailable' or not ref:unavailable+=1;continue
        key=(ref.get('path'),ref.get('sha256'))
        if key in seen:continue
        seen.add(key)
        try:
            size=Path(ref['path']).stat().st_size
            # Bound report-only asset IO; never expand analysis/query budgets.
            if loaded>=64 or bytes_read+size>256*1024*1024:unavailable+=1;continue
            bytes_read+=size
            value=_unit_measurements(ref)
            projected=project_comparison_measurements(dict(comparison_contract=dict(comparison_measurements=value)))
            if not projected or projected.get('status')=='unavailable':unavailable+=1;continue
            for row in projected.get('measurements',[]):rows.append_row(row)
            loaded+=1
        except (OSError,ValueError,KeyError,JSONError):unavailable+=1
    bindings=frame_scopes(result,rows)
    # Append to a new owned row collection at the composition layer, avoiding
    # mutation of saved assets or of the canonical report measurements.
    for row in rows:
        ref=row.get('frame_ref') or {}
        key=tuple(ref.get(field) for field in ('source_id','thread_id','start_ns','end_ns'))
        binding=bindings.get(key)
        bound_rows.append_row(dict(row,report_scope_binding=binding) if binding and binding.get('side')==ref.get('side') else row)
    data['comparison_work_measurements']=dict(work,measurements=bound_rows,
        report_asset_loading=dict(loaded_units=loaded,unavailable_units=unavailable,verified_bytes=bytes_read))
