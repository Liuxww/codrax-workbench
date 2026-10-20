"""Seal reference-only case execution units using existing scope ownership."""
from dataclasses import asdict
from io import BytesIO

from .contracts import ObjectRef,WorkUnit,content_digest,encode
from .source_materialization import read_descriptor


class UnsupportedExecutionPlan(ValueError):pass


class WorkPlanner:
    def __init__(self,objects):self.objects=objects

    def freeze_request(self,sources,prepared_ref,configuration,*,access_domain,plan_revision,input_owner=None):
        if not isinstance(plan_revision,str) or not plan_revision:raise ValueError('plan revision required')
        raw=encode(sources).encode()
        if len(raw)>8*1024*1024:raise ValueError('source registration manifest exceeds its limit')
        manifest=self.objects.put(BytesIO(raw),schema_version='codrax-registered-sources/1',access_domain=access_domain)
        request=dict(sources_ref=asdict(manifest),prepared_ref=asdict(prepared_ref),configuration=configuration,plan_revision=plan_revision)
        if input_owner is not None:request['input_owner']=input_owner
        raw=encode(request).encode()
        if len(raw)>65536:raise ValueError('analysis plan request exceeds descriptor limit')
        return self.objects.put(BytesIO(raw),schema_version='codrax-analysis-plan/2',access_domain=access_domain)

    def plan(self,task):
        domain=task.request_ref.access_domain
        if task.request_ref.schema_version!='codrax-analysis-plan/2':raise ValueError('task needs a new frozen analysis plan')
        request=read_descriptor(self.objects,task.request_ref,access_domain=domain)
        if set(request)-{'input_owner'}!={'sources_ref','prepared_ref','configuration','plan_revision'}:raise ValueError('invalid frozen plan request')
        prepared_ref=ObjectRef(**request['prepared_ref']);manifest_ref=ObjectRef(**request['sources_ref'])
        if manifest_ref.schema_version!='codrax-registered-sources/1' or manifest_ref.access_domain!=domain:
            raise PermissionError('source registration belongs to another domain')
        sources=read_descriptor(self.objects,manifest_ref,access_domain=domain,max_bytes=8*1024*1024)
        configuration=request['configuration'];plan_revision=request['plan_revision']
        if not isinstance(configuration,dict) or not isinstance(plan_revision,str) or not plan_revision:
            raise ValueError('invalid frozen configuration or plan revision')
        if prepared_ref.schema_version!='codrax-prepared-inputs/1' or prepared_ref.access_domain!=domain:
            raise PermissionError('prepared plan belongs to another domain')
        metadata=read_descriptor(self.objects,prepared_ref,access_domain=domain,max_bytes=16*1024*1024)
        if set(metadata)!={'contexts','prepared_local_tools','maps'}:raise ValueError('invalid prepared plan')
        if not isinstance(sources,list) or not sources:raise ValueError('plan needs registered sources')
        registered={};logical=[]
        for row in sources:
            if set(row)!={'source_id','path','side','name','ref'}:raise ValueError('invalid registered source')
            ref=ObjectRef(**row['ref'])
            if ref.schema_version not in ('codrax-trace-source/1','codrax-trace-source/2') or ref.access_domain!=domain:
                raise PermissionError('registered source domain or schema mismatch')
            if row['source_id'] in registered:raise ValueError('duplicate registered source')
            registered[row['source_id']]=row
            context=metadata['contexts'].get(row['source_id'])
            if not isinstance(context,dict):raise ValueError('source has no prepared context')
            logical.append(dict(source_id=row['source_id'],path=row['path'],side=row['side'],status='observed',**context))
        if set(registered)!=set(metadata['contexts']):raise ValueError('prepared plan covers another source selection')
        bindings={identity:dict(source_id=identity,side=row['side'],sha256=row['ref']['checksum']) for identity,row in registered.items()}
        from ..vnext.source_bindings import validate_bindings
        from .prepared_inputs import validate_prepared
        validate_bindings(bindings,list(bindings))
        validate_prepared(metadata,bindings,access_domain=domain)
        from ..vnext.case_batches import source_batches
        from ..vnext.local_tools import _index_scope_records
        scopes=metadata['prepared_local_tools']['scopes']
        aliases={(source['side'],source['data_directory'],source.get('prepared_source_id',source['source_id'])):
            source['source_id'] for source in logical}
        indexed=[]
        for index,row in enumerate(scopes):
            matching=dict(row)
            key=(row.get('side'),row.get('data_directory'),row.get('source_id'))
            if row.get('source_id') and key in aliases:matching['source_id']=aliases[key]
            matching['_plan_ordinal']=index;indexed.append(matching)
        scope_index,_=_index_scope_records({source['source_id']:source for source in logical},indexed)
        batches=source_batches(logical,indexed,configuration.get('trace_conversion'))
        selected={source['source_id'] for batch in batches for source in batch['sources']}
        if selected!=set(registered):raise ValueError('work planning cannot silently omit registered inputs')
        if len(batches)>1 and any((configuration.get(name) or {}).get('enabled') for name in ('llm','codrax')):
            raise UnsupportedExecutionPlan('multi-unit model investigation requires a shared frozen budget adapter')
        coverage_index={}
        for row in metadata['prepared_local_tools']['coverage']:
            coverage_index.setdefault((row['side'],row['data_directory']),[]).append(row)
        map_index={identity:[] for identity in registered}
        for index,row in enumerate(metadata['maps']):
            for identity in row['source_ids']:map_index[identity].append(index)
        units=[]
        for ordinal,batch in enumerate(batches):
            members=batch['sources'];ids={source['source_id'] for source in members}
            if not any(source['side']=='target' for source in members):
                raise UnsupportedExecutionPlan('baseline-only scope requires a separate measurement unit')
            selected_scopes=sorted({row['_plan_ordinal'] for identity in ids for row in scope_index[identity]})
            directories={(source['side'],source['data_directory']) for source in members}
            prepared=dict(contexts={source['source_id']:metadata['contexts'][source['source_id']] for source in members},
                prepared_local_tools=dict(scopes=[scopes[index] for index in selected_scopes],
                    coverage=[row for key in sorted(directories) for row in coverage_index.get(key,())]),maps=[])
            for index in sorted({index for identity in ids for index in map_index[identity]}):
                row=metadata['maps'][index]
                owners=[identity for identity in row['source_ids'] if identity in ids]
                if owners:prepared['maps'].append(dict(source_ids=owners,ref=row['ref']))
            raw=encode(prepared).encode()
            if len(raw)>1024*1024:raise UnsupportedExecutionPlan('case unit metadata exceeds descriptor limit')
            metadata_ref=self.objects.put(BytesIO(raw),schema_version='codrax-prepared-inputs/1',access_domain=domain)
            request=dict(configuration=configuration,metadata_ref=asdict(metadata_ref),inputs=[
                {key:registered[source['source_id']][key] for key in ('source_id','side','name','ref')} for source in members])
            request_ref=self.objects.put(BytesIO(encode(request).encode()),schema_version='codrax-trace-unit/3',access_domain=domain)
            if len(encode(request).encode())>65536:raise UnsupportedExecutionPlan('case unit request exceeds descriptor limit')
            identities=batch['case_identities']
            case=(identities[0]['test_case_name'],identities[0]['test_case_execution_id']) if len(identities)==1 else None
            semantic_key='case-'+content_digest([batch['ownership'],identities,[source['source_id'] for source in members]])
            units.append(WorkUnit(task.task_id,task.request_revision,semantic_key,plan_revision,'trace-analysis',
                (request_ref,),semantic_ordinal=ordinal,case_execution=case))
        parents=tuple(unit.unit_id for unit in units)
        units.append(WorkUnit(task.task_id,task.request_revision,'unified-result',plan_revision,'result-assembly',
            (task.request_ref,),dependencies=parents,semantic_ordinal=len(units)))
        return tuple(units)
