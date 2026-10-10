"""Read-only interval views over shared startup facts; no Trace array copies."""
from .fact_query_index import FactQueryIndex


class StartupFactView:
    def __init__(self,facts):
        self.facts=facts
        self.index=FactQueryIndex()
        # Warm once before concurrent readers; records themselves stay shared.
        for family in ('slices','states'):
            self._rows(family,0,0)

    def _rows(self,family,start,end):
        return self.index.span_rows(family,self.facts.get(family) or [],None,start,end,
            threads=lambda row:(None,),bounds=lambda row:(row['start_us'],row['end_us']))

    def for_startup(self,row):
        facts=dict(self.facts)
        start=row.get('start_us')
        end=row.get('complete_us')
        if end is None and row.get('first_frame_us') is not None:
            end=min(facts.get('end_us',row['first_frame_us']+2_000_000),row['first_frame_us']+2_000_000)
        if start is not None and end is not None:
            for family in ('slices','states'):facts[family]=self._rows(family,start,end)
            facts.pop('_startup_state_index',None)
        return facts
