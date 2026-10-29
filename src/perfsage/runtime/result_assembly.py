"""Business assembly of committed evidence through the shared native projector."""
from pathlib import Path
import re

from .contracts import ObjectRef,content_digest
from .case_results import validate_case_receipts
from .source_materialization import read_descriptor
from .node_workspace import verify_workspace


def assemble(unit,objects,engine_root,namespace,parents_ref,workers,descriptor_digest):
    if not isinstance(namespace,str) or not re.fullmatch(r'[0-9a-f]{24}',namespace):raise ValueError('invalid assembly namespace')
    workspace=Path(engine_root).resolve()/'node-units'/namespace
    verify_workspace(workspace,unit,namespace)
    request_ref=ObjectRef(**unit['input_refs'][0]);domain=request_ref.access_domain
    if request_ref.schema_version!='codrax-analysis-plan/2':raise ValueError('assembly needs the current frozen plan')
    if parents_ref.schema_version!='codrax-case-commits/1' or parents_ref.access_domain!=domain:
        raise PermissionError('assembly parent references differ from plan domain')
    packet=read_descriptor(objects,parents_ref,access_domain=domain,max_bytes=8*1024*1024)
    if not isinstance(packet,dict) or set(packet)!={'dependency_ids','commits'}:raise ValueError('invalid assembly reference packet')
    parents=packet['commits'];dependencies=packet['dependency_ids']
    restored=dict(unit,dependencies=dependencies)
    if content_digest(restored)!=descriptor_digest:raise ValueError('assembly descriptor differs from frozen unit')
    if not isinstance(parents,list) or [row.get('unit_id') for row in parents]!=dependencies:
        raise ValueError('assembly parent order differs from frozen dependencies')
    plan=read_descriptor(objects,request_ref,access_domain=domain)
    sources_ref=ObjectRef(**plan['sources_ref'])
    if sources_ref.schema_version!='codrax-registered-sources/1':raise ValueError('invalid assembly source schema')
    sources=read_descriptor(objects,sources_ref,access_domain=domain,max_bytes=8*1024*1024)
    expected={row['source_id']:(row['side'],row['ref']['checksum']) for row in sources}
    references=[];configuration=None
    for parent in parents:
        artifacts=parent.get('artifacts')
        if not isinstance(artifacts,list) or len(artifacts)!=1:raise ValueError('parent requires one result manifest')
        if parent.get('content_digest')!=content_digest(artifacts):raise ValueError('parent artifact set digest differs')
        ref=ObjectRef(**artifacts[0])
        if ref.schema_version!='codrax-engine-result-set/1':raise ValueError('parent result schema differs')
        value=read_descriptor(objects,ref,access_domain=domain)
        if value.get('status') not in ('completed','partial'):raise ValueError('parent result is not terminal')
        shard=validate_case_receipts(objects,value,domain)
        if not shard:raise ValueError('parent is not an aggregatable case')
        references.extend(shard)
        config_ref=ObjectRef(**value['resolved_configuration'])
        if config_ref.schema_version!='codrax-resolved-configuration/1':raise ValueError('parent configuration schema differs')
        current=read_descriptor(objects,config_ref,access_domain=domain)
        if configuration is None:configuration=current
        elif configuration!=current:raise ValueError('case configurations differ')
    if not references:raise ValueError('no committed cases to assemble')
    prepared_ref=ObjectRef(**plan['prepared_ref'])
    if prepared_ref.schema_version!='codrax-prepared-inputs/1':raise ValueError('assembly metadata schema differs')
    prepared=read_descriptor(objects,prepared_ref,access_domain=domain,max_bytes=16*1024*1024)
    contexts=prepared['contexts']
    aliases={(row['side'],contexts[row['source_id']]['data_directory'],
        contexts[row['source_id']].get('prepared_source_id',row['source_id'])):row['source_id'] for row in sources}
    scopes=[]
    for row in prepared['prepared_local_tools']['scopes']:
        copied=dict(row)
        key=(row.get('side'),row.get('data_directory'),row.get('source_id'))
        if row.get('source_id') and key in aliases:copied['source_id']=aliases[key]
        scopes.append(copied)
    run_id='aggregate-'+namespace
    manifest=dict(schema='perfsage-vnext-import/1',run_id=run_id,config=configuration,
        sources=[dict(source_id=row['source_id'],path=row['path'],side=row['side'],sha256=row['ref']['checksum'],status='observed') for row in sources],
        metrics=[],present_fences=[],provider_events=[],local_scopes=scopes,comparison_context={})
    seen=set()
    def receipts():
        for reference in references:
            part=reference.load()
            population=(part['source_identities'] if part.get('schema') in ('native-analysis-unit-reference/1','completed-frame-result-reference/1')
                        else part['facts']['sources'])
            for source in population:
                identity=source['source_id']
                if identity in seen or expected.get(identity)!=(source['side'],source['sha256']):
                    raise ValueError('case source population duplicates or differs from plan')
                seen.add(identity)
            yield part
        if seen!=set(expected):raise ValueError('case receipts omit frozen sources')
    from ..vnext.engine import publish_derived_run
    run=workspace/'e'/run_id
    result=publish_derived_run(manifest,run,receipts(),len(references),workers=workers)
    status='completed' if result['status']=='succeeded' else result['status']
    if status not in ('completed','partial'):raise ValueError('unified report did not complete')
    from .analysis_child import deliver_assets
    from ..output_branding import report_path
    return deliver_assets(objects,request_ref,workspace,run_id,status,
        {'analysis.json':str(run/'analysis.json'),'report.html':str(report_path(run))},workers)
