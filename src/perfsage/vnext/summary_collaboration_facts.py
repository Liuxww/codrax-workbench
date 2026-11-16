"""Bounded projections of saved producer measurements, not a Trace scanner.

Arithmetic delegates to the existing native integer projector. Python owns
source admission, units, citation identity and validation of the LLM contract.
"""
from decimal import Decimal, ROUND_HALF_EVEN
import hashlib
import json
from pathlib import Path
import re


class MeasurementSourceChanged(RuntimeError):
    """A source generation failure is not a model-format repair opportunity."""


def ns(value, scale):
    number = Decimal(str(value)) * scale
    if not number.is_finite():
        raise ValueError('non-finite producer measurement')
    result = int(number.to_integral_value(rounding=ROUND_HALF_EVEN))
    if not -(2**63) < result < 2**63:
        raise ValueError('measurement exceeds native integer range')
    return result


class Measurements:
    def __init__(self, sources, check=lambda: None):
        self.sources = {str(Path(s['path']).resolve()): s for s in sources}
        self.check = check
        self.facts = {}
        self.imported = set()
        self.selected = {}
        self.identities, self.calculation_ids = {}, {}
        self.asset_refs = {}
        self.coverage = {}
        self.saved_conclusions = []

    def add(self, asset, pointer, label, value, scale, source, thread, start, end,
            quantity, caliber, metric, partition='', producer='supplemental_query',thread_group_id=None):
        if len(self.facts) >= 128:
            return
        self.check()
        digest = hashlib.sha256((asset['sha256']+pointer).encode()).hexdigest()
        identity = self.identities.setdefault(digest,'fact:'+format(len(self.identities)+1,'03x'))
        fact = dict(id=identity, identity_sha256=digest, label=label, value_ns=ns(value, scale), unit='ns',
                    source_id=source['source_id'], thread_id=thread,
                    start_ns=start, end_ns=end, quantity=quantity, caliber=caliber,
                    metric=metric, partition=partition, evidence_id=asset['id'],
                    pointer=pointer, sha256=asset['sha256'],producer=producer,thread_group_id=thread_group_id)
        if identity in self.facts and self.facts[identity] != fact:
            raise ValueError('conflicting measurement identity')
        self.facts[identity] = fact
        return identity

    def import_asset(self, asset, comparison):
        """Only known producer JSON fields, at most 1 MiB per registered asset."""
        if asset['sha256'] in self.imported:
            return
        path = Path(asset['path'])
        if path.stat().st_size > 1048576:
            return
        raw = path.read_bytes()
        if hashlib.sha256(raw).hexdigest() != asset['sha256']:
            raise ValueError('changed measurement asset')
        self.asset_refs[asset['id']] = dict(path=str(path),sha256=asset['sha256'])
        self.imported.add(asset['sha256'])
        if path.suffix not in ('.json', '.jsonl'):
            return
        if path.suffix == '.jsonl':
            rows = [json.loads(line) for line in raw.decode('utf-8-sig').splitlines() if line.strip()]
            if len(rows) > 128:
                return  # Operation-wide facts remain in their existing bounded reader.
            observations = [comparison['target']] + comparison['candidates']
            for index, row in enumerate(rows):
                scope = next((s for s in observations if s['observation_id'] == row.get('observation_id')), None)
                source = next((s for s in self.sources.values() if scope and s['source_id'] == scope['source_id']), None)
                if source is None:
                    continue
                start, end, tid = row['start_ns'], row['end_ns'], row['thread_id']
                self.selected[source['source_id']] = dict(thread_id=tid,
                    vsync_id=(row.get('frame_metrics') or {}).get('vsync_id'))
                self._endpoints(asset, '/line/'+str(index+1), 'observation', source, tid, start, end,
                                producer='frozen_analysis_result')
                metrics = row.get('frame_metrics', {})
                context=row.get('summary_context') or {}
                self.coverage[source['source_id']]={key:context[key] for key in
                    ('scan_complete','input_coverage','observed_events','events_truncated') if key in context}
                if 'frame_duration_ms' in metrics:
                    self.add(asset, '/line/%d/frame_metrics/frame_duration_ms' % (index+1),
                        'observation.duration', metrics['frame_duration_ms'], 1000000,
                        source, tid, start, end, 'wall', 'saved_frame', 'observation.duration',producer='frozen_analysis_result')
                for index_state,state in enumerate(metrics.get('scheduler_states',[])[:8]):
                    name=state['name']
                    self.add(asset,'/line/%d/frame_metrics/scheduler_states/%d/duration_ms' % (index+1,index_state),
                        'observation.'+name,state['duration_ms'],1000000,source,tid,start,end,
                        'cpu' if name=='running' else 'state:'+name,
                        'saved_scheduler:'+str(metrics.get('scheduler_accounting','not_provided')),'observation.'+name,
                        producer='frozen_analysis_result')
                for rank,cause in enumerate(row.get('conclusions',[])[:8]):
                    keys=('root_cause','root_cause_id','rank','status','evidence','impact_duration_ns',
                          'scheduler_state','impact_admission','primary_function','root_cause_scope','thread_id')
                    saved={key:(cause[key][:1200] if isinstance(cause[key],str) else cause[key]) for key in keys if key in cause}
                    self.saved_conclusions.append(dict(source_id=source['source_id'],
                        observation_id=row['observation_id'],evidence_truncated=len(str(cause.get('evidence','')))>1200,**saved))
                    if 'impact_duration_ns' in cause:
                        label='saved_root.'+str(cause.get('primary_function',cause.get('root_cause_id','unknown')))+'.impact'
                        self.add(asset,'/line/%d/conclusions/%d/impact_duration_ns' % (index+1,rank),label,
                            cause['impact_duration_ns'],1,source,cause.get('thread_id',tid),start,end,
                            'admitted_impact','saved_root_impact:'+str(cause.get('impact_admission','not_provided')),
                            label,producer='frozen_analysis_result')
            return
        row = json.loads(raw.decode('utf-8-sig'))
        if not isinstance(row, dict):
            return
        source_path = row.get('source_trace') or row.get('source_path')
        source = self.sources.get(str(Path(source_path).resolve())) if source_path else None
        if source is None:
            return
        if 'spans' in row and 'thread_id' in row:
            if row.get('status'):
                self.coverage.setdefault(source['source_id'],{})['span_enumeration_status']=row['status']
            for index, span in enumerate(row['spans'][:64]):
                self._span(asset, '/spans/'+str(index), span, source, row['thread_id'], saved=True)
        if row.get('target_window_states') or row.get('view') == 'window_stats':
            state = row.get('target_window_states') or {}
            self._states(asset, '/target_window_states', 'query_window', state, source)
            for index, span in enumerate((row.get('window_stats') or {}).get('trace_spans', [])[:64]):
                tid = (span.get('thread') or {}).get('pid')
                self._span(asset, '/window_stats/trace_spans/'+str(index), span, source, tid)

    def verify_refs(self,refs,calculations):
        needed=set()
        for identity in refs:
            if identity in self.facts:
                needed.add(self.facts[identity]['evidence_id'])
            elif identity in calculations:
                needed.update(self.facts[x]['evidence_id'] for x in calculations[identity]['fact_ids'])
        for identity in needed:
            self.check()
            asset=self.asset_refs.get(identity)
            if asset:
                path=Path(asset['path'])
                if path.stat().st_size>1048576 or hashlib.sha256(path.read_bytes()).hexdigest()!=asset['sha256']:
                    raise MeasurementSourceChanged('measurement source changed before review acceptance')

    def _endpoints(self, asset, pointer, label, source, tid, start, end, keys=('start_ns','end_ns'),producer='supplemental_query',thread_group_id=None):
        if type(tid) is not int or not source['start_ns'] <= start < end <= source['end_ns']:
            return
        for role, key, value in (('start', keys[0], start), ('end', keys[1], end)):
            self.add(asset, pointer+'/'+key, label+'.'+role, value, 1, source, tid,
                     start, end, 'timestamp', 'source_clock', label+'.'+role,producer=producer,thread_group_id=thread_group_id)

    def _span(self, asset, pointer, row, source, tid, saved=False):
        name = row.get('name', '')
        selected = self.selected.get(source['source_id'])
        if name.startswith('Choreographer#doFrame ') and selected:
            if tid != selected['thread_id'] or name != 'Choreographer#doFrame '+str(selected['vsync_id']):
                return
        # Project only explicitly named producer spans; never pair or rebuild calls.
        if not (name.startswith('Choreographer#doFrame ') and 'resynced' not in name or
                name in ('traversal', 'measure', 'layout', 'inflate','CollectorTransition concurrent copying GC','CopyingPhase') or 'relayoutWindow' in name):
            return
        start = ns(row['start_s' if saved else 'start_ts'], 1000000000)
        end = ns(row['end_s' if saved else 'end_ts'], 1000000000)
        if type(tid) is not int or not source['start_ns'] <= start < end <= source['end_ns']:
            return
        label = 'doFrame' if name.startswith('Choreographer#doFrame ') else name
        tgid=None if saved else (row.get('thread') or {}).get('tgid')
        clipped = not saved and (ns(row.get('actual_start_ts',row['start_ts']),1000000000) != start or
                                 ns(row.get('actual_end_ts',row['end_ts']),1000000000) != end)
        if clipped:
            label += '.clipped'
        if label == 'doFrame':
            self._endpoints(asset, pointer, label, source, tid, start, end,
                            ('start_s','end_s') if saved else ('start_ts','end_ts'),thread_group_id=tgid)
        self.add(asset, pointer+'/duration_ms', label+'.wall', row['duration_ms'], 1000000,
                 source, tid, start, end, 'wall', 'marker_inclusive_clipped' if clipped else 'marker_inclusive', label+'.wall',thread_group_id=tgid)
        if not saved:
            self._states(asset, pointer+'/scheduler_states', label, row.get('scheduler_states') or {}, source)

    def _states(self, asset, pointer, label, state, source):
        window, tid = state.get('window'), (state.get('thread') or {}).get('pid')
        if not window or type(tid) is not int:
            return
        start, end = ns(window['start_ts'], 1000000000), ns(window['end_ts'], 1000000000)
        if not source['start_ns'] <= start < end <= source['end_ns']:
            return
        partition = (state.get('measurement_domain') or {}).get('partition_id', '')
        for key in ('running_ms', 'runnable_ms', 'sleep_ms', 'd_state_ms', 'io_wait_ms', 'accounted_ms', 'total_ms'):
            if key in state:
                metric = key.removesuffix('_ms')
                self.add(asset, pointer+'/'+key, label+'.'+metric, state[key], 1000000,
                         source, tid, start, end, 'cpu' if metric == 'running' else 'state:'+metric,
                         'scheduler_partition', label+'.'+metric, partition,thread_group_id=(state.get('thread') or {}).get('tgid'))
        binder=state.get('binder_wait_inventory') or {}
        if binder.get('window') == window and (binder.get('thread') or {}).get('pid') == tid and 'confirmed_ms' in binder:
            identity=self.add(asset,pointer+'/binder_wait_inventory/confirmed_ms',label+'.binder_confirmed',
                binder['confirmed_ms'],1000000,source,tid,start,end,'verified_wait_subset',
                'native_binder_wait_inventory',label+'.binder_confirmed')
            fact=self.facts.get(identity)
            if fact and fact['pointer']==pointer+'/binder_wait_inventory/confirmed_ms':
                fact['producer_scope']={key:binder[key] for key in
                    ('scope','scan_status','output_status','causal_attribution_status') if key in binder}

    def calculate(self, operation, fact_ids):
        """Arithmetic validates typed operands; it never establishes a cause."""
        self.check()
        if not 1 <= len(fact_ids) <= 8 or any(x not in self.facts for x in fact_ids):
            raise ValueError('arithmetic requires registered measurement IDs')
        facts = [self.facts[x] for x in fact_ids]
        if operation == 'interval_difference' and len(facts) == 4:
            a_end,a_start,b_end,b_start=facts
            if (any(f['quantity']!='timestamp' for f in facts) or
                (a_end['source_id'],a_end['thread_id'])!=(a_start['source_id'],a_start['thread_id']) or
                (b_end['source_id'],b_end['thread_id'])!=(b_start['source_id'],b_start['thread_id'])):
                raise ValueError('interval difference requires two separately valid source-local endpoint pairs')
            values=[a_end['value_ns'],-a_start['value_ns'],-b_end['value_ns'],b_start['value_ns']]
        elif operation == 'subtract' and len(facts) == 2:
            a, b = facts
            if a['quantity'] == b['quantity'] == 'timestamp':
                if (a['source_id'], a['thread_id']) != (b['source_id'], b['thread_id']):
                    raise ValueError('cannot subtract independent source clocks')
            else:
                same_kind = (a['quantity'],a['caliber']) == (b['quantity'],b['caliber'])
                same_metric = a['metric'] == b['metric']
                nested_same_thread = ((a['source_id'],a['thread_id']) == (b['source_id'],b['thread_id']) and
                    (a['start_ns'] <= b['start_ns'] < b['end_ns'] <= a['end_ns'] or
                     b['start_ns'] <= a['start_ns'] < a['end_ns'] <= b['end_ns']))
                if not same_kind or not (same_metric or nested_same_thread):
                    raise ValueError('CPU/wall or measurement caliber mismatch')
            values = [a['value_ns'], -b['value_ns']]
        elif operation == 'partition_sum':
            first = facts[0]
            scope = lambda f: (f['source_id'],f['thread_id'],f['start_ns'],f['end_ns'],f['partition'])
            if (len(set(fact_ids)) != len(fact_ids) or not first['partition'] or
                len({f['metric'].rsplit('.',1)[-1] for f in facts}) != len(facts) or
                any(scope(f) != scope(first) or f['caliber'] != 'scheduler_partition' or
                    f['metric'].endswith(('.accounted', '.total')) for f in facts)):
                raise ValueError('sum requires distinct states of one producer partition')
            values = [f['value_ns'] for f in facts]
        else:
            raise ValueError('unsupported typed arithmetic')
        from perfsage.analysis.decision_kernel import project_counts
        result = project_counts([(0,i,0,0,value) for i,value in enumerate(values)], 1, 2)
        if result is None:
            raise RuntimeError('native integer projection unavailable; no Python fallback')
        digest = hashlib.sha256(json.dumps([operation,fact_ids]).encode()).hexdigest()
        identity = self.calculation_ids.setdefault(digest,'calc:'+format(len(self.calculation_ids)+1,'03x'))
        return dict(id=identity, identity_sha256=digest, operation=operation, fact_ids=fact_ids,
                    value_ns=int(result[2]), unit='ns', scope='arithmetic only, not causal contribution')


def render_measurements(template, facts, calculations):
    """Render verified values; the model writes explanation, not copied numbers."""
    values = dict(facts, **calculations)
    # Thread identity is not a duration. Validate the observed failure before
    # substitution hides the placeholder's type behind a plausible number.
    for match in re.finditer(r'(?:TGID|TID|thread_group_id|thread_id)\s*[:=]?\s*\{\{((?:fact|calc):[a-f0-9]+)\}\}',template,re.I):
        if match.group(1) in values:
            raise ValueError('thread identity cannot use a time measurement placeholder')
    def replace(match):
        identity = match.group(1)
        if identity not in values:
            raise ValueError('unknown measurement placeholder')
        return format(Decimal(values[identity]['value_ns'])/1000000, '.6f').rstrip('0').rstrip('.')+' ms'
    # Reject copied performance measurements, including unsupported percentages.
    copied = re.findall(r'\d(?:[\d.,]*\d)?\s*(?:ms(?![a-z])|ns(?![a-z])|us(?![a-z])|[μµ]s(?![a-z])|s(?![a-z])|毫秒|纳秒|%|秒)', re.sub(r'\{\{[^{}]+\}\}', '', template), re.I)
    if copied:
        raise ValueError('numeric measurements must use verified placeholders: '+', '.join(copied))
    bare=re.findall(r'\b(?:fact|calc):[a-f0-9]+\b',re.sub(r'\{\{[^{}]+\}\}', '', template))
    if bare:
        raise ValueError('measurement handles must use {{handle}} placeholders: '+', '.join(bare))
    result = re.sub(r'\{\{((?:fact|calc):[a-f0-9]+)\}\}', replace, template)
    if '{{' in result or '}}' in result:
        raise ValueError('unresolved measurement placeholder')
    return result
