"""Read committed derived shards in semantic order, never reopen Trace."""
from .contracts import ObjectRef
from .source_materialization import read_descriptor


def validate_case_receipts(objects,value,access_domain):
    from ..vnext.case_checkpoint import read_checkpoint_header,ReceiptReference
    entries=value.get('case_receipts',[])
    if not isinstance(entries,list) or len(entries)>1:raise ValueError('result supports one ordered case receipt')
    references=[]
    for entry in entries:
        if not isinstance(entry,dict) or set(entry)!={'ref','batch_id','fingerprint','visibility'} or entry['visibility']!='internal':
            raise ValueError('invalid internal case receipt')
        ref=ObjectRef(**entry['ref'])
        if ref.schema_version!='codrax-case-receipt/1' or ref.access_domain!=access_domain:
            raise PermissionError('case receipt schema or domain mismatch')
        objects.verify(ref)
        path=objects.local_read_path(ref,access_domain=access_domain)
        header=read_checkpoint_header(path)
        if (header.get('schema')!='case-checkpoint/1' or header.get('batch_id')!=entry['batch_id']
                or header.get('fingerprint')!=entry['fingerprint']):
            raise ValueError('case receipt identity differs from its manifest')
        references.append(ReceiptReference.from_header(path,header))
    return tuple(references)


class CommittedCaseResults:
    def __init__(self,repository,objects):self.repository=repository;self.objects=objects

    def references(self,task_id):
        for _,reference in self._references(task_id):yield reference

    def receipts(self,task_id):
        for unit,reference in self._references(task_id):
            request=read_descriptor(self.objects,unit.input_refs[0],access_domain=unit.input_refs[0].access_domain)
            expected=[(row['source_id'],row['side'],row['ref']['checksum']) for row in request['inputs']]
            receipt=reference.load()
            actual=[(row['source_id'],row['side'],row['sha256']) for row in receipt['facts']['sources']]
            if actual!=expected:raise ValueError('case receipt contains another source population')
            yield receipt

    def _references(self,task_id):
        task=self.repository.load(task_id)
        units=self.repository.list_units(task_id)
        units=sorted(units,key=lambda unit:(unit.semantic_ordinal,unit.unit_id))
        for unit in units:
            if unit.stage!='trace-analysis':continue
            if unit.request_revision!=task.request_revision:raise ValueError('case result belongs to another request revision')
            commit=self.repository.load_unit_commit(unit.unit_id)
            if commit is None:raise ValueError('case result has not committed')
            if len(commit.artifacts)!=1:raise ValueError('case requires one result manifest')
            ref=commit.artifacts[0]
            if ref.schema_version!='codrax-engine-result-set/1':raise ValueError('case result schema mismatch')
            value=read_descriptor(self.objects,ref,access_domain=task.request_ref.access_domain)
            references=validate_case_receipts(self.objects,value,task.request_ref.access_domain)
            if len(references)!=1:raise ValueError('case lacks an aggregatable derived receipt')
            yield unit,references[0]
