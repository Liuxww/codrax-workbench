"""Read committed derived shards in semantic order, never reopen Trace."""
from .contracts import ObjectRef
from .source_materialization import read_descriptor


class NativeReceiptReference:
    """A verified object locator, never a Python re-projection of conclusions."""
    def __init__(self,path,metadata):self.path=path;self.metadata=dict(metadata)
    def load(self):return dict(self.metadata,path=str(self.path))


def _entries(objects,value,access_domain):
    entries=value.get('case_receipts',[])
    if not isinstance(entries,list) or len(entries)>1:raise ValueError('result supports one ordered case receipt')
    if value.get('case_receipts_ref') is not None:
        if entries:raise ValueError('receipt index and inline population cannot coexist')
        ref=ObjectRef(**value['case_receipts_ref'])
        if ref.schema_version!='codrax-case-receipt-index/1' or ref.access_domain!=access_domain:
            raise PermissionError('receipt index schema or domain mismatch')
        entries=read_descriptor(objects,ref,access_domain=access_domain,max_bytes=8*1024*1024)
        if not isinstance(entries,list) or not 1<=len(entries)<=4096:raise ValueError('invalid receipt index population')
    identities=set()
    for entry in entries:
        if not isinstance(entry,dict) or set(entry)-{'population_ref','candidates_ref','native_reference'}!={'ref','batch_id','fingerprint','visibility'} or entry['visibility']!='internal':
            raise ValueError('invalid internal case receipt')
        if any(not isinstance(entry[name],str) or not entry[name] for name in ('batch_id','fingerprint')):
            raise ValueError('invalid case receipt identity')
        ref=ObjectRef(**entry['ref'])
        if ref.schema_version not in ('codrax-case-receipt/1','codrax-native-unit-outcome/1','codrax-completed-frames/1') or ref.access_domain!=access_domain:
            raise PermissionError('case receipt schema or domain mismatch')
        if (ref.schema_version in ('codrax-native-unit-outcome/1','codrax-completed-frames/1'))!=('native_reference' in entry):
            raise ValueError('native receipt requires its exact descriptor')
        identity=entry['batch_id']
        if identity in identities:raise ValueError('duplicate case receipt')
        identities.add(identity)
    return entries


def _population(objects,entry,access_domain):
    if entry.get('population_ref') is None:return None
    ref=ObjectRef(**entry['population_ref'])
    native=entry['ref']['schema_version'] in ('codrax-native-unit-outcome/1','codrax-completed-frames/1')
    if ref.schema_version!=('codrax-native-population/1' if native else 'codrax-case-population/1') or ref.access_domain!=access_domain:
        raise PermissionError('population reference schema or domain mismatch')
    value=read_descriptor(objects,ref,access_domain=access_domain,max_bytes=1024*1024)
    if (not isinstance(value,dict) or set(value)!={'receipt_ref','batch_id','fingerprint','population'}
            or value['receipt_ref']!=entry['ref'] or value['batch_id']!=entry['batch_id']
            or value['fingerprint']!=entry['fingerprint']):raise ValueError('population provenance differs from committed receipt')
    from ..vnext.case_population import validate
    return validate(value['population'])


def _candidates(objects,entry,access_domain):
    if entry.get('candidates_ref') is None:return None
    ref=ObjectRef(**entry['candidates_ref'])
    native=entry['ref']['schema_version'] in ('codrax-native-unit-outcome/1','codrax-completed-frames/1')
    if ref.schema_version!=('codrax-native-candidates/1' if native else 'codrax-case-candidates/1') or ref.access_domain!=access_domain:
        raise PermissionError('candidate reference schema or domain mismatch')
    value=read_descriptor(objects,ref,access_domain=access_domain,max_bytes=8*1024*1024)
    if (not isinstance(value,dict) or set(value)!={'receipt_ref','batch_id','fingerprint','candidates'}
            or value['receipt_ref']!=entry['ref'] or value['batch_id']!=entry['batch_id']
            or value['fingerprint']!=entry['fingerprint']):raise ValueError('candidate provenance differs from receipt')
    from ..vnext.codrax_runner import validate_candidate_facts
    return validate_candidate_facts(value['candidates'])


def validate_case_receipts(objects,value,access_domain):
    from ..vnext.case_checkpoint import read_checkpoint_header,ReceiptReference
    references=[]
    for entry in _entries(objects,value,access_domain):
        ref=ObjectRef(**entry['ref'])
        objects.verify(ref)
        path=objects.local_read_path(ref,access_domain=access_domain)
        if ref.schema_version=='codrax-completed-frames/1':
            metadata=entry['native_reference']
            if (not isinstance(metadata,dict) or metadata.get('schema')!='completed-frame-result-reference/1' or
                    'path' in metadata or metadata.get('unit_identity')!=entry['batch_id'] or
                    metadata.get('analysis_fingerprint')!=entry['fingerprint'] or
                    metadata.get('sha256')!=ref.checksum or metadata.get('bytes')!=path.stat().st_size or
                    not isinstance(metadata.get('implementation'),dict) or
                    not isinstance(metadata.get('source_identities'),list) or not metadata['source_identities']):
                raise ValueError('completed case identity differs from committed metadata')
            from ..vnext.completed_reports import CompletedReportSource
            locator=dict(metadata,path=str(path))
            with CompletedReportSource([locator],lambda:False) as source:
                header=source.read(0,['frame_card_schema','analysis_fingerprint','source_identities'])
            if header.get('source_identities')!=metadata.get('source_identities') or header.get('analysis_fingerprint')!=entry['fingerprint']:
                raise ValueError('completed case source header differs')
            from ..vnext.frame_card_records import SCHEMA
            if header.get('frame_card_schema')!=SCHEMA:
                raise ValueError('completed case requires final frame-page records')
            if entry.get('population_ref') is not None or entry.get('candidates_ref') is not None:
                raise ValueError('frame-page checkpoint cannot carry model projections')
            references.append(NativeReceiptReference(path,metadata));continue
        if ref.schema_version=='codrax-native-unit-outcome/1':
            metadata=entry['native_reference']
            if (not isinstance(metadata,dict) or metadata.get('schema')!='native-analysis-unit-reference/1' or
                    'path' in metadata or metadata.get('unit_identity')!=entry['batch_id'] or
                    metadata.get('analysis_fingerprint')!=entry['fingerprint'] or
                    metadata.get('sha256')!=ref.checksum or metadata.get('bytes')!=path.stat().st_size or
                    not isinstance(metadata.get('implementation'),dict) or
                    not isinstance(metadata.get('source_identities'),list) or not metadata['source_identities']):
                raise ValueError('native receipt identity differs from committed metadata')
            if entry.get('population_ref') is not None or entry.get('candidates_ref') is not None:
                from ..vnext.result_store import ResultReader
                header=ResultReader(path).read(('receipt',)).get('receipt') or {}
                if not isinstance(header,dict):
                    raise ValueError('native projection parent receipt is not an object')
                if (header.get('unit_identity')!=entry['batch_id'] or header.get('analysis_fingerprint')!=entry['fingerprint'] or
                        header.get('source_identities')!=metadata['source_identities']):
                    raise ValueError('native projection parent differs from committed receipt')
                payload=header.get('payload') or {}
                if not isinstance(payload,dict):
                    raise ValueError('native projection parent payload is not an object')
                population=_population(objects,entry,access_domain)
                candidates=_candidates(objects,entry,access_domain)
                if population!=payload.get('model_population') or candidates!=payload.get('candidate_facts'):
                    raise ValueError('native projections differ from verified producer receipt')
            references.append(NativeReceiptReference(path,metadata));continue
        header=read_checkpoint_header(path)
        if (header.get('schema')!='case-checkpoint/1' or header.get('batch_id')!=entry['batch_id']
                or header.get('fingerprint')!=entry['fingerprint']):
            raise ValueError('case receipt identity differs from its manifest')
        population=_population(objects,entry,access_domain)
        if population is not None and population!=header.get('model_population'):
            raise ValueError('population projection differs from verified receipt')
        candidates=_candidates(objects,entry,access_domain)
        if candidates is not None and candidates!=header.get('candidate_facts'):
            raise ValueError('candidate projection differs from verified receipt')
        references.append(ReceiptReference.from_header(path,header))
    return tuple(references)


class CommittedCaseResults:
    def __init__(self,repository,objects):self.repository=repository;self.objects=objects

    def references(self,task_id):
        for _,reference in self._references(task_id):yield reference

    def candidates(self,task_id):
        for task,unit,value in self._manifests(task_id):
            request=read_descriptor(self.objects,unit.input_refs[0],access_domain=task.request_ref.access_domain)
            targets={row['source_id'] for row in request['inputs'] if row['side']=='target'}
            seen=set()
            for entry in _entries(self.objects,value,task.request_ref.access_domain):
                facts=_candidates(self.objects,entry,task.request_ref.access_domain)
                if facts is not None and facts['status']=='complete':
                    for row in facts['records']:
                        if row['source_id'] not in targets or row['observation_id'] in seen:
                            raise ValueError('candidate facts differ from frozen target ownership')
                        seen.add(row['observation_id'])
                yield dict(unit_id=unit.unit_id,batch_id=entry['batch_id'],
                    status=facts['status'] if facts else 'not_recorded',candidates=facts,candidate_ref=entry.get('candidates_ref'))

    def populations(self,task_id):
        """Read small committed headers; absent legacy data stays unknown."""
        current=None;expected=[];seen=[]
        for unit,entry,population in self._populations(task_id):
            if unit.unit_id!=current:
                if current is not None and seen is not None and seen!=expected:raise ValueError('population headers omit frozen targets')
                current=unit.unit_id;seen=[]
                request=read_descriptor(self.objects,unit.input_refs[0],access_domain=unit.input_refs[0].access_domain)
                expected=[[row['source_id'],row['ref']['checksum']] for row in request['inputs'] if row['side']=='target']
            if population is None:
                # Cannot infer a measured zero from a historical delegation summary.
                yield dict(unit_id=unit.unit_id,batch_id=entry['batch_id'],status='not_recorded',population=None)
                seen=None
                continue
            if seen is not None:
                targets=population['target_sources']
                if targets!=expected[len(seen):len(seen)+len(targets)]:raise ValueError('population headers differ from frozen targets')
                seen.extend(targets)
            yield dict(unit_id=unit.unit_id,batch_id=entry['batch_id'],
                status='complete' if population['complete'] else 'unmeasured',population=population)
        if current is not None and seen is not None and seen!=expected:raise ValueError('population headers omit frozen targets')

    def receipts(self,task_id):
        current=None;expected=[];offset=0
        for unit,reference in self._references(task_id):
            if unit.unit_id!=current:
                if current is not None and offset!=len(expected):raise ValueError('case receipts omit frozen sources')
                current=unit.unit_id;offset=0
                request=read_descriptor(self.objects,unit.input_refs[0],access_domain=unit.input_refs[0].access_domain)
                expected=[(row['source_id'],row['side'],row['ref']['checksum']) for row in request['inputs']]
            receipt=reference.load()
            sources=(receipt['source_identities'] if receipt.get('schema') in ('native-analysis-unit-reference/1','completed-frame-result-reference/1')
                     else receipt['facts']['sources'])
            actual=[(row['source_id'],row['side'],row['sha256']) for row in sources]
            if actual!=expected[offset:offset+len(actual)]:raise ValueError('case receipt contains another source population')
            offset+=len(actual)
            yield receipt
        if current is not None and offset!=len(expected):raise ValueError('case receipts omit frozen sources')

    def _references(self,task_id):
        for task,unit,value in self._manifests(task_id):
            references=validate_case_receipts(self.objects,value,task.request_ref.access_domain)
            if not references:raise ValueError('case lacks an aggregatable derived receipt')
            for reference in references:yield unit,reference

    def _populations(self,task_id):
        for task,unit,value in self._manifests(task_id):
            entries=_entries(self.objects,value,task.request_ref.access_domain)
            if not entries:raise ValueError('case lacks an aggregatable derived receipt')
            for entry in entries:yield unit,entry,_population(self.objects,entry,task.request_ref.access_domain)

    def _manifests(self,task_id):
        task,results=self.repository.result_snapshot(task_id)
        for unit,commit in results:
            if unit.stage!='trace-analysis':continue
            if unit.request_revision!=task.request_revision:raise ValueError('case result belongs to another request revision')
            if commit is None:raise ValueError('case result has not committed')
            if len(commit.artifacts)!=1:raise ValueError('case requires one result manifest')
            ref=commit.artifacts[0]
            if ref.schema_version!='codrax-engine-result-set/1':raise ValueError('case result schema mismatch')
            value=read_descriptor(self.objects,ref,access_domain=task.request_ref.access_domain)
            yield task,unit,value
