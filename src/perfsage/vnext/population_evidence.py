"""Explicit population views; publication-only facts stay in owned disk rows.

This is not a lazy mutable mapping. Cohort consumers receive ordinary dicts;
publication explicitly restores the untouched evidence for each stored position.
New fact families are retained unless their consumer boundary is verified here.
"""
from .external_rows import JsonRows


PUBLICATION_FACTS=frozenset(('frame_trace_window','frame_timeline',
    'associated_render_functions','causal_dependency_functions','binder_context',
    'scenario_evidence'))


class PopulationEvidence:
    def __init__(self,directory):
        self._rows=JsonRows(directory=directory)
        self._views=[]

    def add(self,finding):
        facts=finding.get('result')
        if isinstance(facts,dict):
            self._rows.append_row({key:value for key,value in facts.items() if key in PUBLICATION_FACTS})
            view=dict(finding,result={key:value for key,value in facts.items() if key not in PUBLICATION_FACTS})
        else:
            self._rows.append_row({});view=dict(finding)
        self._views.append(view)
        return view

    def iter_expanded(self):
        for index,view in enumerate(self._views):
            evidence=self._rows[index]
            if evidence:
                facts=view.get('result') or {}
                if PUBLICATION_FACTS.intersection(facts):
                    raise ValueError('publication-only evidence changed in a population view')
                yield dict(view,result=dict(facts,**evidence))
            else:yield dict(view)

    def close(self):self._rows.close()
    def __enter__(self):return self
    def __exit__(self,*args):self.close()
