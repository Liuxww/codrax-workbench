"""Reuse the existing query protocol for saved facts and on-demand extraction."""
import logging
from dataclasses import replace

from .trace_context import TraceQueryResult, execute_deduplicated_batch

LOGGER = logging.getLogger('perfsage.pipeline')


def extract_thread_requests(provider, requests):
    """Aligned internal results, with compatibility for legacy single-query providers."""
    requests = list(requests)
    batch = getattr(provider,'extract_threads',None)
    if callable(batch):
        results = batch(requests)
        if not isinstance(results,list) or len(results) != len(requests):
            raise ValueError('extract_threads must return one result per interval')
        return results
    single = getattr(provider,'extract_thread',None)
    results = []
    for request in requests:
        try:
            if not callable(single):
                raise NotImplementedError('thread interval extraction unavailable')
            results.append(dict(payload=single(**request),error=None))
        except Exception as exc:
            results.append(dict(payload=None,error=exc))
    return results


class PreferredFactProvider:
    def __init__(self, extracted=None, saved=None):
        self.extracted, self.saved = extracted, saved
        self.last = {}

    def extract_thread(self, **request):
        method=getattr(self.extracted,'extract_thread',None)
        if method is None:
            raise NotImplementedError('thread interval extraction unavailable')
        return method(**request)

    def extract_threads(self, requests):
        return extract_thread_requests(self.extracted,requests)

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
