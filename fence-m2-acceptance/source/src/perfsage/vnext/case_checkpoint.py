"""Saved-result labels and presentation only; analysis decisions belong to C++."""

from dataclasses import dataclass

from pathlib import Path

def checkpoint_header(checkpoint):
    summary=checkpoint['receipt']['investigation'].get('codrax_summary') or {}
    delegation={key:summary.get(key,0) for key in
                ('total_target_jank','admitted','submitted','cache_hits')}
    if 'admitted' not in summary:delegation.pop('admitted')
    header={key:checkpoint.get(key) for key in ('schema','fingerprint','batch_id','reusable')}
    header['delegation']=delegation
    from .case_population import measure,validate
    population=checkpoint.get('model_population')
    population=validate(population) if population is not None else measure(checkpoint['receipt'].get('facts'))
    if population is not None:header['model_population']=population
    if checkpoint.get('candidate_facts') is not None:header['candidate_facts']=checkpoint['candidate_facts']
    return header



def read_checkpoint_header(path,*,include_metadata=True):
    from .result_store import ResultReader
    reader=ResultReader(path)
    if reader.has_field('delegation'):
        keys=('schema','fingerprint','batch_id','reusable','delegation')
        if include_metadata and reader.has_field('model_population'):keys+=('model_population',)
        if include_metadata and reader.has_field('candidate_facts'):keys+=('candidate_facts',)
        return reader.read(keys)
    # Historic receipt codec remains a data read, not a second writer/engine.
    return checkpoint_header(reader.read())



@dataclass(frozen=True)
class ReceiptReference:
    """Completed derived shard; no raw Trace, query cache or open DB handle."""
    path: Path
    fingerprint: str
    batch_id: str
    delegation: dict
    model_population: dict=None

    @classmethod
    def from_checkpoint(cls,path,checkpoint):
        return cls.from_header(path,checkpoint_header(checkpoint))

    @classmethod
    def from_header(cls,path,header):
        from .case_population import validate
        population=header.get('model_population')
        return cls(Path(path),header['fingerprint'],header['batch_id'],dict(header['delegation']),
            validate(population) if population is not None else None)

    def load(self):
        from .result_store import read_result
        checkpoint=read_result(self.path)
        if (checkpoint.get('fingerprint')!=self.fingerprint or
                checkpoint.get('batch_id')!=self.batch_id):
            raise ValueError('case receipt identity changed before reduction')
        from .checkpoint_evidence import decode
        return decode(checkpoint)
