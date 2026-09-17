"""Reuse the existing query protocol for saved facts and on-demand extraction."""
import logging
from dataclasses import replace

from .trace_context import TraceQueryResult, execute_deduplicated_batch

LOGGER = logging.getLogger('perfsage.pipeline')


class PreferredFactProvider:
    def __init__(self, extracted=None, saved=None):
        self.extracted, self.saved = extracted, saved
        self.last = {}

    def capabilities(self):
        return sorted(set(c for p in (self.saved, self.extracted) if p is not None for c in p.capabilities()))

    def query_batch(self, queries):
        output = []
        for query in queries:
            # The new engine requests raw complete trees; filtering belongs hereafter.
            query = replace(query, parameters=dict(query.parameters, min_duration_us=0))
            result = TraceQueryResult(query.query_id, 'not_extracted')
            for origin, provider in (('saved_facts', self.saved), ('trace_provider', self.extracted)):
                if provider is None or query.fact_type not in provider.capabilities():
                    continue
                result = execute_deduplicated_batch(provider, [query])[0]
                result = replace(result, source=dict(result.source, access_path=origin))
                LOGGER.info('stage=fact_access side=%s frame=%s fact_type=%s source=%s status=%s error_code=%s',
                            query.side, query.frame_key, query.fact_type, origin, result.status, result.error_code)
                # Empty is a real answer. Errors must remain visible, not be hidden by retrying elsewhere.
                if result.status not in {'not_extracted', 'unsupported'}:
                    break
            self.last[(query.side, str(query.frame_key['trace_path_id'])+'::'+str(query.frame_key['function_name']), query.fact_type)] = result
            output.append(result)
        return output
