"""Reuse the existing query protocol for saved facts and on-demand extraction."""
import logging
from dataclasses import replace

from .trace_context import TraceQueryResult, execute_deduplicated_batch

LOGGER = logging.getLogger('perfsage.pipeline')


class PreferredFactProvider:
    def __init__(self, extracted=None, saved=None):
        self.extracted, self.saved = extracted, saved
        self.last = {}

    def extract_thread(self, **request):
        method=getattr(self.extracted,'extract_thread',None)
        if method is None:
            raise NotImplementedError('thread interval extraction unavailable')
        return method(**request)

    def capabilities(self):
        return sorted(set(c for p in (self.saved, self.extracted) if p is not None for c in p.capabilities()))

    def query_batch(self, queries):
        queries = [replace(q, parameters=dict(q.parameters, min_duration_us=0)) for q in queries]
        output = [TraceQueryResult(q.query_id, 'not_extracted') for q in queries]
        for origin, provider in (('saved_facts', self.saved), ('trace_provider', self.extracted)):
            if provider is None:
                continue
            capabilities = set(provider.capabilities())
            indices = [i for i,q in enumerate(queries)
                       if output[i].status in {'not_extracted', 'unsupported'} and q.fact_type in capabilities]
            if not indices:
                continue
            results = execute_deduplicated_batch(provider, [queries[i] for i in indices])
            for i, result in zip(indices, results):
                query = queries[i]
                output[i] = replace(result, source=dict(result.source, access_path=origin))
                LOGGER.info('stage=fact_access side=%s frame=%s fact_type=%s source=%s status=%s error_code=%s',
                            query.side, query.frame_key, query.fact_type, origin, result.status, result.error_code)
        for query, result in zip(queries, output):
            self.last[(query.side, str(query.frame_key['trace_path_id'])+'::'+str(query.frame_key['function_name']), query.fact_type)] = result
        return output
