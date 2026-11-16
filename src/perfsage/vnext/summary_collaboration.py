"""Opt-in, bounded LangChain -> Codrax -> LangChain experiment.

Consumes registered facts and physically scoped clips. No Trace parsing, matching
algorithm, statistics, default summary routing or scheduler is implemented here.
"""
import asyncio
from dataclasses import asdict, dataclass
import hashlib
import json
import os
from pathlib import Path
from time import monotonic

from perfsage.report_recovery import atomic_json
from .execution_control import check_cancelled

SCHEMA = 'operation-collaboration-experiment/1'
GUIDE = Path(__file__).with_name('guides') / 'operation-collaboration.md'


def encoded(value):
    return json.dumps(value, ensure_ascii=False, separators=(',', ':'))


def sha256(path):
    result = hashlib.sha256()
    with Path(path).open('rb') as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b''):
            result.update(block)
    return result.hexdigest()


@dataclass(frozen=True)
class Limits:
    total_seconds: float = 1200
    phase_seconds: float = 180
    deep_seconds: float = 600
    model_calls: int = 8
    tool_calls: int = 24
    delivered_bytes: int = 200000
    model_input_chars: int = 240000
    output_tokens: int = 3500
    review_output_tokens: int = 3500
    selection_output_tokens: int = 1536
    model_output_tokens: int = 20000
    asset_bytes: int = 262144
    page_chars: int = 14000
    context_lines: int = 160
    context_bytes: int = 24000
    clip_bytes: int = 16777216
    clip_window_ns: int = 1000000000
    sources: int = 4
    preload_bytes: int = 60000

    def __post_init__(self):
        if any(isinstance(v, bool) or not isinstance(v, (int, float)) or v <= 0
               for v in asdict(self).values()):
            raise ValueError('collaboration limits must be positive numbers')
        import math
        if any(not math.isfinite(v) for v in asdict(self).values()):
            raise ValueError('collaboration limits must be finite')
        if any(type(value) is not int for name, value in asdict(self).items()
               if name not in ('total_seconds', 'phase_seconds', 'deep_seconds')):
            raise ValueError('collaboration count/size limits must be integers')


class Budget:
    def __init__(self, limits, cancelled=lambda: False):
        self.limits = limits
        self.cancelled = cancelled
        self.started = monotonic()
        self.models = self.tools = self.bytes = self.input_chars = 0
        self.output_tokens = 0
        self.calls = []

    def check(self):
        check_cancelled(self.cancelled)
        if monotonic() - self.started >= self.limits.total_seconds:
            raise TimeoutError('collaboration total deadline exhausted')

    def model(self, chars):
        self.check()
        if self.models >= self.limits.model_calls or self.input_chars + chars > self.limits.model_input_chars:
            raise RuntimeError('collaboration cumulative model budget exhausted')
        self.models += 1
        self.input_chars += chars

    def tool(self):
        self.check()
        if self.tools >= self.limits.tool_calls:
            raise RuntimeError('collaboration cumulative tool budget exhausted')
        self.tools += 1

    def delivery(self, value):
        size = len(encoded(value).encode('utf8'))
        if self.bytes + size > self.limits.delivered_bytes:
            raise RuntimeError('collaboration cumulative evidence byte budget exhausted')
        self.bytes += size
        return value

    def receipt(self):
        return dict(model_calls=self.models, tool_calls=self.tools, delivered_bytes=self.bytes,
                    model_output_tokens=self.output_tokens,
                    model_input_chars=self.input_chars, elapsed_seconds=round(monotonic()-self.started, 3),
                    limits=asdict(self.limits), calls=self.calls)


class Evidence:
    """Read only explicitly registered artifacts. Never reconstruct Trace facts."""
    def __init__(self, packet, budget):
        self.packet, self.budget = packet, budget
        from .summary_collaboration_review import CONTRACT
        if packet.get('review_contract') not in (None,CONTRACT):
            raise ValueError('unsupported explicit collaboration review contract')
        if packet.get('review_contract'):
            chosen=[row.get('source_id') for row in [packet['comparison']['target']]+packet['comparison']['candidates'] if row.get('source_id')]
            if len(chosen)!=len(set(chosen)):
                raise ValueError('bounded review projection currently supports one selected observation per source')
        self.guide = GUIDE.read_text('utf8')
        self.guide_digest = hashlib.sha256(self.guide.encode('utf8')).hexdigest()
        kind = packet.get('task_kind')
        candidates = packet['comparison'].get('candidates', [])
        if kind == 'single_version' and candidates:
            raise ValueError('single-version input must not include baseline candidates')
        if kind == 'comparison' and not candidates:
            raise ValueError('comparison needs declared candidates')
        self.assets, self.seen, self.read_pages = {}, set(), {}
        self.content_pages = {}
        self.context_requests = set()
        self.catalogues = set()
        for asset in packet['assets']:
            identity = asset['id']
            if not isinstance(identity, str) or not identity or identity in self.assets:
                raise ValueError('duplicate or invalid evidence id')
            if packet.get('review_contract') and (identity.startswith(('fact:','calc:','deep-query:','context:','catalogue:')) or
                    identity in ('measurements','measurement-checks','deep-result','triage-result')):
                raise ValueError('input evidence ID uses a reserved review namespace')
            path = Path(asset['path']).resolve()
            if path.stat().st_size > budget.limits.asset_bytes:
                raise ValueError('registered evidence too large: ' + identity)
            if sha256(path) != asset['sha256']:
                raise ValueError('registered evidence digest mismatch: ' + identity)
            self.assets[identity] = dict(asset, path=str(path))
        self.sources = {}
        if not 1 <= len(packet['comparison']['sources']) <= budget.limits.sources:
            raise ValueError('invalid bounded source count')
        for source in packet['comparison']['sources']:
            if source['source_id'] in self.sources:
                raise ValueError('duplicate source identity')
            if not (type(source['start_ns']) is int and type(source['end_ns']) is int and
                    0 <= source['start_ns'] < source['end_ns']):
                raise ValueError('source requires an explicit half-open clip range')
            if not source.get('physically_scoped'):
                raise ValueError('only explicitly scoped clips are admitted')
            if (source['end_ns']-source['start_ns'] > budget.limits.clip_window_ns or
                    Path(source['path']).stat().st_size > budget.limits.clip_bytes):
                raise ValueError('source exceeds explicit physical clip allowance')
            if sha256(source['path']) != source['sha256']:
                raise ValueError('clip digest mismatch')
            self.sources[source['source_id']] = source
        from .summary_collaboration_facts import Measurements
        self.measurements = Measurements(list(self.sources.values()), budget.check)
        self.calculations, self.review_claims, self.review_results = {}, [], []
        self.review_unknowns = []
        self.review_pending_errors = []

    def prepare_measurements(self, assets=None):
        before = set(self.measurements.facts)
        candidates = list(assets if assets is not None else self.assets.values())
        for asset in sorted(candidates,key=lambda a: Path(a['path']).suffix != '.jsonl'):
            self.measurements.import_asset(asset, self.packet['comparison'])
        new = [row for key,row in self.measurements.facts.items() if key not in before]
        if new:
            self.budget.tool()
            value = self.budget.delivery(dict(evidence_id='measurements', measurements=new,
                scope='Saved producer fields only; complete source assets need not be fully delivered.'))
            self.seen.update(row['id'] for row in new)
            self.content_pages[('measurements', len(self.content_pages))] = value
        self.prepare_relations()

    def prepare_relations(self):
        """Project basic selected-frame endpoint relations using existing C++ sums."""
        roles = [self.packet['comparison']['target']] + self.packet['comparison']['candidates']
        def find(scope, label):
            return next((f for f in self.measurements.facts.values()
                         if f['source_id'] == scope.get('source_id') and f['label'] == label), None)
        requests = []
        for scope in roles:
            marker, observation = find(scope,'doFrame.start'), find(scope,'observation.start')
            if marker and observation:
                requests.append((scope['source_id']+':pre_doFrame_distance',[marker['id'],observation['id']]))
        if len(roles) == 2:
            for label in ('observation.duration','doFrame.wall','doFrame.running'):
                a,b = find(roles[0],label),find(roles[1],label)
                if a and b:
                    requests.append((label+':reference_difference',[a['id'],b['id']]))
        new = []
        requests = [('subtract', label, ids) for label,ids in requests]
        if len(roles)==2:
            endpoints=[find(roles[0],'doFrame.start'),find(roles[0],'observation.start'),
                       find(roles[1],'doFrame.start'),find(roles[1],'observation.start')]
            if all(endpoints):
                requests.append(('interval_difference','pre_doFrame_distance:reference_difference',[f['id'] for f in endpoints]))
        for scope in roles:
            states = [find(scope,'doFrame.'+name) for name in ('running','runnable','sleep','d_state','io_wait')]
            if all(states):
                requests.append(('partition_sum',scope['source_id']+':doFrame_state_sum',[f['id'] for f in states]))
        groups={}
        for fact in self.measurements.facts.values():
            prefix,_,name=fact['metric'].rpartition('.')
            if fact['caliber']=='scheduler_partition' and prefix in ('query_window','doFrame','doFrame.clipped'):
                key=(fact['source_id'],fact['thread_id'],fact['start_ns'],fact['end_ns'],fact['partition'],prefix)
                groups.setdefault(key,{})[name]=fact['id']
        for key,states in list(groups.items())[:8]:
            names=('running','runnable','sleep','d_state','io_wait')
            present=[states[name] for name in names if name in states]
            if len(present)>=2:
                requests.append(('partition_sum',key[0]+':'+key[-1]+':'+str(key[2])+':provided_state_sum',present))
        for operation, label, ids in requests:
            # Cache by exact operands; no repeated native computation across imports.
            if any(c['fact_ids'] == ids and c['operation'] == operation for c in self.calculations.values()):
                continue
            value = dict(self.measurements.calculate(operation,ids), label=label)
            self.calculations[value['id']] = value
            self.seen.add(value['id'])
            new.append(value)
        if new:
            self.content_pages[('measurement-checks',len(self.content_pages))] = self.budget.delivery(
                dict(evidence_id='measurement-checks',calculations=new))

    def register_deep(self, result, root, project=False):
        for index, artifact in enumerate(result.get('registered_artifacts', [])):
            identity = 'deep-query:'+str(index+1)
            path = Path(artifact['path']).resolve()
            path.relative_to(Path(root).resolve())
            if sha256(path) != artifact['sha256']:
                raise ValueError('deep evidence changed before synthesis')
            asset = dict(id=identity, path=str(path), sha256=artifact['sha256'],
                coverage='Host-registered native query; '+encoded({k:v for k,v in artifact.items() if k != 'path'}))
            if project:
                self.prepare_measurements([asset])
            if path.stat().st_size > self.budget.limits.asset_bytes:
                result.setdefault('evidence_gaps', []).append(identity+': exceeds quick evidence asset limit')
                continue
            self.assets[identity] = asset
        delivered = {k:v for k,v in result.items() if k not in ('registered_artifacts','runtime_usage')} if project else result
        self.budget.delivery(delivered)
        self.seen.add('deep-result')

    def read(self, evidence_id, part=0):
        self.budget.tool()
        if type(part) is not int or part < 0:
            raise ValueError('invalid evidence page')
        if evidence_id in ('measurements','measurement-checks') or evidence_id in self.measurements.facts or evidence_id in self.calculations:
            if part!=0:raise ValueError('typed measurement views are bounded, not paginated Trace sources')
            if evidence_id=='measurements':
                value=dict(evidence_id=evidence_id,status='already_delivered',
                    fact_ids=sorted(self.measurements.facts),instruction='Values are in read_evidence_pages. Read one fact ID if needed; this is not a complete Trace inventory.')
                self.measurements.verify_refs(list(self.measurements.facts),self.calculations)
            elif evidence_id=='measurement-checks':
                value=dict(evidence_id=evidence_id,calculations=list(self.calculations.values()),scope='Native scalar arithmetic only, not causal evidence.')
                self.measurements.verify_refs(list(self.calculations),self.calculations)
            else:
                if evidence_id not in self.seen:raise ValueError('measurement was not delivered')
                self.measurements.verify_refs([evidence_id],self.calculations)
                value=dict(evidence_id=evidence_id,measurement=(self.measurements.facts.get(evidence_id) or self.calculations[evidence_id]))
            self.seen.add(evidence_id)
            return self.budget.delivery(value)
        if evidence_id not in self.assets:raise ValueError('unknown registered evidence_id: '+str(evidence_id))
        asset = self.assets[evidence_id]
        if sha256(asset['path']) != asset['sha256']:
            raise ValueError('evidence changed during investigation')
        content = Path(asset['path']).read_text('utf-8-sig')
        size = self.budget.limits.page_chars
        pages = max(1, (len(content)+size-1)//size)
        if part >= pages:
            raise ValueError('evidence page out of range')
        if part in self.read_pages.get(evidence_id, set()):
            return self.budget.delivery(dict(status='already_read', evidence_id=evidence_id,
                                            reason='Reuse prior page; repeat reads do not add evidence.'))
        page_id = evidence_id+':page:'+str(part)
        value = dict(evidence_id=evidence_id, page_evidence_id=page_id,
                     part=part, text=content[part*size:(part+1)*size],
                     next_part=part+1 if part+1 < pages else None, coverage=asset.get('coverage', 'saved asset only'))
        self.budget.delivery(value)
        seen = self.read_pages.setdefault(evidence_id, set())
        seen.add(part)
        self.seen.add(page_id)
        self.content_pages[(evidence_id, part)] = value
        if len(seen) == pages:
            self.seen.add(evidence_id)
        return value

    def context(self, source_id, first_line, line_count=80):
        """Verbatim bounded lines of an already physically scoped clip, no parsing."""
        self.budget.tool()
        if type(first_line) is not int or first_line < 1 or type(line_count) is not int or not 1 <= line_count <= self.budget.limits.context_lines:
            raise ValueError('context requires bounded positive line range')
        key = (source_id, first_line, line_count)
        if key in self.context_requests:
            return dict(status='already_read', reason='No repeated context extraction')
        source = self.sources[source_id]
        # At most one bounded context page per source: no pagination into a full Trace.
        if any(sid == source_id for sid, _, _ in self.context_requests):
            raise ValueError('source context allowance exhausted; retain gap or delegate deep investigation')
        if sha256(source['path']) != source['sha256']:
            raise ValueError('clip changed during investigation')
        lines, size = [], 0
        with Path(source['path']).open(encoding='utf8', errors='replace') as stream:
            for number, line in enumerate(stream, 1):
                self.budget.check()
                if number < first_line:
                    continue
                if number >= first_line+line_count:
                    break
                size += len(line.encode('utf8'))
                if size > self.budget.limits.context_bytes:
                    raise ValueError('context page exceeds byte allowance; request narrower range')
                lines.append(line)
        if not lines:
            raise ValueError('context line range has no observed records')
        identity = 'context:' + source_id
        value = dict(evidence_id=identity, source_id=source_id, first_line=first_line,
                     line_count=len(lines), text=''.join(lines),
                     coverage='Verbatim lines of authorized physical clip only; not a call/state measurement')
        self.budget.delivery(value)
        self.context_requests.add(key)
        self.seen.add(identity)
        self.content_pages[(identity, 0)] = value
        return value

    def refs(self, refs):
        if not isinstance(refs, list) or not refs or any(ref not in self.seen for ref in refs):
            raise ValueError('conclusions require fully read registered evidence references')
        expanded=list(refs)
        if 'measurements' in refs:expanded.extend(self.measurements.facts)
        if 'measurement-checks' in refs:expanded.extend(self.calculations)
        self.measurements.verify_refs(expanded,self.calculations)

    def catalogue(self, source_id, thread_id, *, phase_deadline):
        """Use the existing native catalogue request; never implement a scanner."""
        from perfsage import native_unit
        self.budget.tool()
        if source_id in self.catalogues:
            raise ValueError('reuse prior native clip catalogue; no repeated scan')
        if type(thread_id) is not int or thread_id <= 0:
            raise ValueError('native catalogue needs a positive scheduler thread identity')
        config = self.packet.get('native_configuration')
        if not isinstance(config, dict):
            raise ValueError('frozen native detector configuration unavailable; preserve this gap')
        source = self.sources[source_id]
        if sha256(source['path']) != source['sha256']:
            raise ValueError('clip changed before native catalogue query')
        def check():
            self.budget.check()
            if monotonic() >= phase_deadline:
                raise TimeoutError('native catalogue phase deadline exhausted')
            return False
        check()
        self.catalogues.add(source_id)
        result = native_unit.execute(dict(schema='native-summary-frame-scan-request/1',
            source=dict(source, format='text_ftrace'), configuration=config, thread_id=thread_id,
            start_ns=source['start_ns'], end_ns=source['end_ns']), cancelled=check)
        check()
        identity = 'catalogue:'+source_id
        value = dict(evidence_id=identity, result=result,
                     coverage='Existing native catalogue of physical clip only; not full operation population')
        self.budget.delivery(value)
        self.seen.add(identity)
        self.content_pages[(identity, 0)] = value
        return value


def result_schema(phase):
    text = dict(type='string', minLength=1)
    refs = dict(type='array', minItems=1, items=dict(text))
    properties = dict(answer_markdown=dict(text), evidence_refs=refs,
                      unknowns=dict(type='array', items=dict(text)))
    if phase == 'matching':
        properties.update(decision=dict(enum=['retain', 'reference_only', 'no_correspondence', 'insufficient']),
                          candidate_observation_id=text)
    elif phase == 'triage':
        properties.update(needs_deep=dict(type='boolean'), question=dict(type='string'),
                          stop_reason=dict(enum=['sufficient', 'important_unknown', 'data_missing']))
    elif phase == 'screening_review':
        properties.update(approve_filter=dict(type='boolean'), question=dict(type='string'))
    return dict(type='object', properties=properties, required=list(properties), additionalProperties=False)


def phase_context(stages):
    """Deliver conclusions once, leaving runtime provenance in host artifacts.

    Query files remain available by registered evidence ID. Removing execution
    counters/paths does not summarize or replace their original measurements.
    """
    fields = {'answer_markdown', 'evidence_refs', 'unknowns', 'status', 'question',
              'needs_deep', 'stop_reason', 'decision', 'candidate_observation_id',
              'approve_filter', 'findings', 'citations', 'limitations',
              'scope_metadata_paths', 'end_reason', 'evidence_gaps'}
    return {name: {key:value for key,value in stage.items() if key in fields}
            if isinstance(stage, dict) else stage for name,stage in stages.items()}


def phase_guide(guide, phase):
    """Select sections from one maintained source, not independent prompt copies."""
    chunks = guide.split('\n## ')
    selected = [chunks[0]]
    for chunk in chunks[1:]:
        heading = chunk.partition('\n')[0]
        if (heading in ('共同事实规则', '停止与成本') or heading.startswith(phase+'：') or
                (phase == 'triage' and heading.startswith('操作级跨帧'))):
            selected.append('## '+chunk)
    return '\n\n'.join(selected)


def model_options(endpoint, limits, phase=None):
    """Provider parameters through the SDK's supported extra_body hook."""
    extra = {}
    if endpoint.get('thinking'):
        extra['thinking'] = dict(type=endpoint['thinking'])
    cap = limits.review_output_tokens if phase == 'claim_review' else limits.selection_output_tokens if phase == 'selection' else limits.output_tokens
    if endpoint['model'].startswith('deepseek-'):
        # ChatOpenAI rewrites max_tokens to max_completion_tokens. DeepSeek's
        # API declares max_tokens instead; extra_body is merged by the SDK.
        extra['max_tokens'] = cap
        # This layer triages and synthesizes supplied facts; deep investigation
        # retains the Codrax provider configuration. Keep fast-layer policy explicit.
        extra['thinking'] = dict(type='disabled')
        if phase == 'screening_review':
            extra['thinking'] = dict(type='enabled')
            return dict(max_tokens=None, reasoning_effort='low', extra_body=extra)
        return dict(max_tokens=None, reasoning_effort='none', extra_body=extra)
    return dict(max_tokens=cap, **({'extra_body':extra} if extra else {}))


def validate_result(value, phase, evidence):
    from jsonschema import validate
    schema = result_schema(phase)
    from .summary_collaboration_review import enabled, extend_schema, validate_contract
    if enabled(evidence):
        schema = extend_schema(schema, phase)
    validate(value, schema)
    evidence.refs(value['evidence_refs'])
    if phase == 'matching':
        allowed = {row['observation_id'] for row in evidence.packet['comparison'].get('candidates', [])}
        if value['candidate_observation_id'] not in allowed:
            raise ValueError('matching review cannot invent candidates')
    if phase == 'triage':
        if value['needs_deep'] != (value['stop_reason'] == 'important_unknown'):
            raise ValueError('deep decision contradicts stop reason')
        if value['needs_deep'] and not value['question'].strip():
            raise ValueError('deep investigation needs a concrete question')
    if phase == 'screening_review' and not value['approve_filter'] and not value['question'].strip():
        raise ValueError('rejected filtering needs a concrete investigation question')
    if enabled(evidence):
        validate_contract(value, phase, evidence)
    return value


async def langchain_phase(phase, settings, evidence, context, directory):
    """Reuse LangChain agent/tool middleware; each phase has one explicit terminal tool."""
    import httpx
    from langchain.agents import create_agent
    from langchain.agents.middleware import AgentMiddleware,before_model
    from langchain_core.messages import HumanMessage
    from langchain_core.tools import StructuredTool
    from langchain_openai import ChatOpenAI
    from langsmith import tracing_context

    budget = evidence.budget
    from .summary_collaboration_review import enabled, extend_schema, claims
    reviewing = enabled(evidence)
    def terminal_contract():
        schema = result_schema(phase)
        if reviewing:
            schema = extend_schema(schema, phase)
            if phase == 'synthesis':
                amendment_schema=schema['properties'].pop('claim_reviews')
                amendment_schema=dict(amendment_schema,maxItems=8)
                amendment_schema['items']['properties']['conclusion']['description']=(
                    'Withdraw or narrow interpretation only. No digits, numeric placeholders or new measurements. '
                    'Existing typed measurements are retained by the host with their native labels and scopes.')
                amendment_schema['items']['properties'].pop('measurement_refs')
                amendment_schema['items']['required'].remove('measurement_refs')
                amendment_schema['items']['properties']['verdict']['enum']=['corrected','unsupported','scope_limited']
                schema['properties']['review_amendments']=amendment_schema
                schema['properties']['unknown_amendments']=dict(type='array',maxItems=3,
                    items=dict(type='object',additionalProperties=False,required=['index','text'],properties=dict(
                        index=dict(type='integer',minimum=0),text=dict(type='string',minLength=1,maxLength=140,pattern=r'^[^0-9{}]*$'))))
                schema['required'].append('review_amendments')
                schema['required'].remove('claim_reviews')
                schema['properties'].pop('answer_markdown')
                schema['required'].remove('answer_markdown')
                for field in ('unknowns','evidence_refs'):
                    schema['properties'].pop(field)
                    schema['required'].remove(field)
                from .summary_collaboration_review import selectable_claims
                schema['properties']['selected_claim_ids'] = dict(type='array',minItems=1,maxItems=16,
                    uniqueItems=True,items=dict(type='string',enum=selectable_claims(evidence.review_claims)))
                if 'selected_claim_ids' not in schema['required']:
                    schema['required'].append('selected_claim_ids')
            elif phase in ('triage','screening_review') and evidence.seen:
                schema['properties']['task_cards']['items']['properties']['known_evidence']['items']=dict(
                    type='string',enum=sorted(evidence.seen),description='One delivered reference ID only, without descriptions or combined IDs.')
            if phase=='triage':
                schema['properties'].pop('operation_context')
                schema['required'].remove('operation_context')
        return schema
    if not settings.get('enabled') or len(settings.get('endpoints', [])) != 1:
        raise ValueError('collaboration requires one enabled configured model endpoint')
    endpoint = settings['endpoints'][0]
    suffix = '/chat/completions'
    if not endpoint['url'].rstrip('/').endswith(suffix):
        raise ValueError('collaboration needs configured chat/completions endpoint')
    key = endpoint.get('api_key') or os.environ.get(endpoint.get('api_key_env', ''), '')
    if not key:
        raise ValueError('configured model credential unavailable')
    guide = phase_guide(evidence.guide, phase)
    options = model_options(endpoint, budget.limits, phase)
    phase_model_limit = 1 if phase == 'screening_review' else 3 if reviewing and phase == 'synthesis' else 2
    phase_tool_limit = 0 if phase == 'screening_review' else 2
    guide += ('\n本阶段最多%d次模型调用、%d次补查；submit_result不占补查次数。'
              '已有必要事实直接提交，缺口明确则保留未知；matching不调查根因。' % (phase_model_limit, phase_tool_limit))
    output = []
    model_records = []
    started = monotonic()
    phase_models = phase_tools = 0
    review_model = selection_model = None
    request_stage='unstarted'

    def light_query():
        nonlocal phase_tools
        if phase_tools >= phase_tool_limit:
            raise ValueError('phase light-query allowance exhausted; submit existing facts and explicit unknowns')
        phase_tools += 1

    class Guard(AgentMiddleware):
        async def awrap_model_call(self, request, handler):
            nonlocal phase_models,request_stage
            call_started = monotonic()
            if phase_models >= phase_model_limit:
                raise RuntimeError('LangChain phase model-call allowance exhausted')
            phase_models += 1
            active_options = options
            active_cap = budget.limits.output_tokens
            if reviewing and phase == 'synthesis':
                selecting = bool(evidence.review_results)
                request_stage='final' if selecting else 'audit'
                active_options = model_options(endpoint,budget.limits,'selection' if selecting else 'claim_review')
                active_cap = budget.limits.selection_output_tokens if selecting else budget.limits.review_output_tokens
                if budget.output_tokens + active_cap > budget.limits.model_output_tokens:
                    raise RuntimeError('remaining cumulative output budget cannot admit this review call')
                request = request.override(model=selection_model if selecting else review_model)
            # The next turn may cite only evidence already delivered, including
            # a bounded page without claiming the entire query was inspected.
            terminal_schema = terminal_contract()
            if evidence.seen and 'evidence_refs' in terminal_schema['properties']:
                terminal_schema['properties']['evidence_refs']['items'] = dict(
                    type='string', minLength=1, enum=sorted(evidence.seen))
            available_tools = [StructuredTool(name='submit_result', description=tool.description,
                args_schema=terminal_schema, coroutine=submit, return_direct=not (reviewing and phase=='synthesis'))
                if tool.name == 'submit_result' else tool for tool in tools]
            if reviewing and phase == 'synthesis':
                name = 'submit_result' if evidence.review_results else 'submit_claim_reviews'
                if phase_models == phase_model_limit and not evidence.review_results:
                    raise ValueError('review was not submitted before final assembly')
                available_tools = [tool for tool in available_tools if tool.name == name]
                if evidence.review_results:
                    # Selection needs audited text, not the old erroneous body or
                    # the full measurement history. Preserve the real user question.
                    from .summary_collaboration_review import model_measurement_table
                    request = request.override(messages=[HumanMessage(content=encoded(dict(
                        phase='select_reviewed_conclusions',question=evidence.packet['question'],
                        task_kind=evidence.packet['task_kind'],claim_reviews=evidence.review_results,
                        reviewed_unknowns=evidence.review_unknowns,
                        pending_validation_errors=evidence.review_pending_errors,
                        measurement_authority=initial['measurement_authority'],
                        deep_evidence_activity=initial.get('deep_evidence_activity'),
                        immutable_root_conclusions=evidence.measurements.saved_conclusions,
                        measurements=model_measurement_table(evidence),
                        calculations=[{key:value for key,value in calc.items() if key in (
                            'id','label','value_ns','fact_ids')} for calc in evidence.calculations.values()],
                        instruction='你是最后一道独立复核。逐条检查审核后的conclusion，不信任supported标签。'
                        '仅凭数值大小不能排除IO/调度原因，端点距离只是记账分解而非原因，前置工作不能判无关。'
                        '至多八项review_amendments用于撤回越界推断或收窄表述，不添加新机制和新未知。'
                        'pending_validation_errors若非空，必须在此次修正其全部文本错误，否则整个结果仍不接纳。'
                        'unknowns的前提也要复核：可用unknown_amendments按零起始index收窄至多三条已有未知项，不新增问题。'
                        '未知项不能把未证进程归属写成同进程背景，改为进程归属未知并询问实际影响。'
                        'conclusion只写定性解释，不出现阿拉伯数字、fact/calc占位符或数值窗名。'
                        '数值由宿主按原生指标名、TID/TGID和区间显示，修订不能改变这些字段。'
                        '未读取的原查询完整性/枚举/同进程归属不能标已核验。统计窗原指标和doFrame指标都保留，不宣称后者是唯一正确比较。'
                        '原稿body审核用于发现整体矛盾；存在单项finding时只选单项，不重复发布原稿概述。'
                        '选择修正后最重要的至多八项；不重复全稿概述，缺证据须明确降级。')))])
            request = request.override(tools=available_tools)
            if active_options.get('extra_body', {}).get('thinking', {}).get('type') == 'disabled':
                request = request.override(tool_choice='required')
            if reviewing and phase == 'synthesis' and len(available_tools) == 1:
                if active_options.get('extra_body', {}).get('thinking', {}).get('type') == 'disabled':
                    request = request.override(tool_choice=dict(type='function',function=dict(name=available_tools[0].name)))
            elif (phase_models == phase_model_limit or phase_tools >= phase_tool_limit or
                    all(tool.name == 'submit_result' for tool in tools)):
                available_tools = [tool for tool in available_tools if tool.name == 'submit_result']
                overrides = dict(tools=available_tools)
                if active_options.get('extra_body', {}).get('thinking', {}).get('type') == 'disabled':
                    overrides['tool_choice'] = dict(type='function', function=dict(name='submit_result'))
                request = request.override(**overrides)
            if monotonic()-started >= budget.limits.phase_seconds:
                raise TimeoutError('LangChain phase deadline exhausted')
            system = getattr(request, 'system_message', None)
            # Measure model-visible content, not the outer HTTP JSON's escaping.
            message_chars = sum(len(str(m.content)) for m in request.messages)
            schema_chars = len(encoded([dict(name=t.name, description=t.description, args=t.args) for t in available_tools]))
            budget.model(message_chars + schema_chars + len(str(getattr(system, 'content', ''))))
            atomic_json(Path(directory)/'live.json', dict(phase=phase, state='model_running',
                        **budget.receipt()), ensure_ascii=False)
            result = await handler(request)
            budget.check()
            model_records.append([message.model_dump(mode='json') for message in getattr(result, 'result', [])])
            atomic_json(Path(directory)/(phase+'-models.json'), model_records, ensure_ascii=False)
            for message in getattr(result, 'result', []):
                usage = getattr(message, 'usage_metadata', None) or {}
                budget.output_tokens += usage.get('output_tokens',0)
                if usage.get('output_tokens', 0) > active_cap:
                    raise RuntimeError('provider response exceeded requested output-token budget')
            budget.calls.append(dict(phase=phase, event='model_finished',
                                started_seconds=round(call_started-budget.started, 3),
                                elapsed_seconds=round(monotonic()-call_started, 3),
                                usage=[getattr(message, 'usage_metadata', None)
                                       for message in getattr(result, 'result', [])]))
            return result

    async def read_evidence(evidence_id: str, part: int = 0):
        light_query()
        call_started = monotonic()
        try:
            return encoded(evidence.read(evidence_id, part))
        finally:
            budget.calls.append(dict(phase=phase, tool='read_evidence', evidence_id=evidence_id, part=part,
                                     elapsed_seconds=round(monotonic()-call_started, 3)))

    async def read_context(source_id: str, first_line: int, line_count: int = 80):
        light_query()
        call_started = monotonic()
        try:
            return encoded(evidence.context(source_id, first_line, line_count))
        finally:
            budget.calls.append(dict(phase=phase, tool='read_context', source_id=source_id,
                                     first_line=first_line, line_count=line_count,
                                     elapsed_seconds=round(monotonic()-call_started, 3)))

    async def read_clip_catalogue(source_id: str, thread_id: int):
        light_query()
        call_started = monotonic()
        try:
            return encoded(evidence.catalogue(source_id, thread_id, phase_deadline=started+budget.limits.phase_seconds))
        finally:
            budget.calls.append(dict(phase=phase, tool='read_clip_catalogue', source_id=source_id,
                                     thread_id=thread_id, elapsed_seconds=round(monotonic()-call_started, 3)))

    async def submit(**value):
        budget.tool()
        if reviewing and phase in ('triage','screening_review'):
            from .summary_collaboration_review import admit_task_cards,operation_context_status
            declared_cards=value['task_cards']
            value['task_cards']=admit_task_cards(declared_cards,evidence)
            declared_context=value.get('operation_context')
            if phase=='triage':value['operation_context']=operation_context_status(evidence,value.get('evidence_refs',[]))
            atomic_json(Path(directory)/(phase+'-task-admission.json'),dict(declared=declared_cards,
                admitted=value['task_cards'],declared_operation_context=declared_context,
                admitted_operation_context=value.get('operation_context'),
                policy='Only delivered handles are admitted. Operation context availability is host-owned; annotations and model claims are not evidence.'),ensure_ascii=False)
        if reviewing and phase == 'synthesis':
            if request_stage!='final' or not evidence.review_results:
                return encoded(dict(accepted=False,expected_tool='submit_claim_reviews',
                    error='This request is the audit stage. A parallel final call is not an independent review and is not accepted.'))
            from .summary_collaboration_review import assemble
            from .summary_collaboration_review import amend_reviews
            declared_amendments=value.pop('review_amendments')
            evidence.review_results=amend_reviews(evidence.review_results,declared_amendments,evidence)
            atomic_json(Path(directory)/'final-review-admission.json',dict(declared_amendments=declared_amendments,
                admitted_reviews=evidence.review_results,policy='Changed text cannot promote a claim to supported; its declared status may only be lowered.'),ensure_ascii=False)
            from .summary_collaboration_review import amend_unknowns
            evidence.review_unknowns=amend_unknowns(evidence.review_unknowns,value.pop('unknown_amendments',[]))
            evidence.review_pending_errors=[]
            selected=value['selected_claim_ids']
            value['unknowns']=evidence.review_unknowns
            value['evidence_refs']=sorted({ref for row in evidence.review_results
                if row['claim_id'] in selected for ref in row['evidence_refs']})
            value['answer_markdown'] = assemble(selected,value['unknowns'],evidence.review_results,evidence)
            value['claim_reviews'] = evidence.review_results
            atomic_json(Path(directory)/'final-claim-review.json',evidence.review_results,ensure_ascii=False)
            atomic_json(Path(directory)/'final-review-unknowns.json',evidence.review_unknowns,ensure_ascii=False)
        validate_result(value, phase, evidence)
        output.append(value)
        return 'validated terminal result'

    review_draft=[]
    async def submit_claim_reviews(claim_reviews: list[dict],unknowns: list[str]):
        """Finish independent claim audit before the next bounded assembly call."""
        nonlocal review_draft
        budget.tool()
        if request_stage!='audit':
            return encoded(dict(accepted=False,expected_tool='submit_result',error='This request is the final stage; the prior audit cannot be overwritten.'))
        if review_draft:
            changes={row.get('claim_id'):row for row in claim_reviews}
            if len(changes)!=len(claim_reviews) or not set(changes).issubset(row['id'] for row in evidence.review_claims):
                raise ValueError('review repair must identify distinct supplied claims')
            prior_ids={row.get('claim_id') for row in review_draft}
            claim_reviews=[changes.get(row.get('claim_id'),row) for row in review_draft]+[
                row for identity,row in changes.items() if identity not in prior_ids]
        review_draft=claim_reviews
        from .summary_collaboration_review import admit_reviews
        admitted=admit_reviews(claim_reviews)
        atomic_json(Path(directory)/'review-admission.json',dict(declared=claim_reviews,admitted=admitted,
            policy='Only producer-supported references can retain supported. Source-only claims are explicitly scope limited; no causal conclusion is generated.'),ensure_ascii=False)
        claim_reviews=admitted
        from .summary_collaboration_review import review_errors
        errors = review_errors(claim_reviews,evidence)
        from jsonschema import Draft202012Validator
        unknown_schema=extend_schema(result_schema(phase),phase)['properties']['unknowns']
        errors.extend(dict(field='unknowns/'+'/'.join(str(x) for x in error.path),error=error.message)
                      for error in Draft202012Validator(unknown_schema).iter_errors(unknowns))
        for index,text in enumerate(unknowns):
            try:
                from .summary_collaboration_review import qualitative_unknown
                qualitative_unknown(text)
            except ValueError as error:
                errors.append(dict(field='unknowns/'+str(index),error=str(error)))
        if errors:
            atomic_json(Path(directory)/'review-validation-errors.json',errors,ensure_ascii=False)
            from .summary_collaboration_review import final_repairable
            if phase_models==2 and final_repairable(errors):
                evidence.review_results=claim_reviews
                evidence.review_unknowns=unknowns
                evidence.review_pending_errors=errors
                atomic_json(Path(directory)/'claim-review-pending.json',dict(claim_reviews=claim_reviews,
                    unknowns=unknowns,validation_errors=errors,accepted=False),ensure_ascii=False)
                return encoded(dict(accepted=False,proceed_to_final_review=True,validation_errors=errors,
                    instruction='引用与覆盖已通过；仅剩文本错误交最后一次复核。全部修正后才可接纳，不增加模型额度。'))
            return encoded(dict(accepted=False,validation_errors=errors,
                instruction='原审核草稿已保留。只提交需修或missing_claim_ids中缺失的claim_reviews条目，未提交的已有条目原样保留；unknowns提交完整短列表。'
                '一次修完全部错误，不重写其余结论。explanation可说明原错数字；conclusion和unknowns只写定性解释，不含阿拉伯数字或占位符，数字选measurement_refs由宿主按原标签展示。'))
        evidence.review_results = claim_reviews
        evidence.review_unknowns = unknowns
        atomic_json(Path(directory)/'claim-review.json',claim_reviews,ensure_ascii=False)
        atomic_json(Path(directory)/'review-unknowns.json',unknowns,ensure_ascii=False)
        return 'Audit saved. Independently check interpretations; select rows and at most eight qualitative amendments. Measurements are immutable; only narrow existing unknown premises by indexed amendments.'

    tools = [StructuredTool.from_function(coroutine=read_evidence, name='read_evidence',
                description='Read registered evidence. Cite page_evidence_id for this page only; follow every next_part before citing the whole evidence_id.'),
             StructuredTool.from_function(coroutine=read_context, name='read_context',
                description='Read one bounded verbatim page per authorized small clip. No parsing or full-file extraction.'),
             StructuredTool(name='submit_result', description='Finish this phase with evidence-backed result.',
                args_schema=terminal_contract(), coroutine=submit, return_direct=not (reviewing and phase=='synthesis'))]
    if reviewing and phase == 'synthesis':
        review_schema = extend_schema(result_schema(phase),phase)['properties']['claim_reviews']
        review_schema['items']['properties']['evidence_refs']['items']=dict(type='string',enum=sorted(evidence.seen))
        measurement_ids=sorted(set(evidence.measurements.facts)|set(evidence.calculations))
        if measurement_ids:
            review_schema['items']['properties']['measurement_refs']['items']=dict(type='string',enum=measurement_ids)
        else:
            review_schema['items']['properties']['measurement_refs']['maxItems']=0
        unknown_schema=extend_schema(result_schema(phase),phase)['properties']['unknowns']
        tools.insert(0,StructuredTool(coroutine=submit_claim_reviews,name='submit_claim_reviews',
            description='First audit every supplied claim and draft body; do not write the final answer yet.',
            args_schema=dict(type='object',additionalProperties=False,required=['claim_reviews','unknowns'],
                             properties=dict(claim_reviews=review_schema,unknowns=unknown_schema))))
    if phase != 'synthesis' and isinstance(evidence.packet.get('native_configuration'), dict):
        tools.insert(1, StructuredTool.from_function(coroutine=read_clip_catalogue, name='read_clip_catalogue',
            description='Once per source: reuse existing C++ unit catalogue for the declared small clip and scheduler TID. Counts cover clip only, not the operation; no root recalculation.'))
    if phase == 'synthesis':
        tools = [tool for tool in tools if tool.name != 'read_context']
    if phase == 'screening_review':
        tools = [tool for tool in tools if tool.name == 'submit_result']
    if (phase == 'matching' and evidence.packet['comparison'].get('comparison_mode') == 'user_designated_cross_execution'
            and (all(identity in evidence.seen for identity in evidence.assets) or
                 reviewing and bool(evidence.measurements.facts))):
        # More scanning cannot upgrade this explicitly designated reference into
        # an authoritative native match. Review its stated evidence and limits.
        tools = [tool for tool in tools if tool.name == 'submit_result']
        guide += '\n当前是人工指定的跨执行参考对，必要事实已完整预载；直接复核可比依据和限制，不搜索严格配对或帧内根因。'
    (Path(directory)/(phase+'-guide.md')).write_text(guide, encoding='utf8')
    budget.calls.append(dict(phase=phase, event='guide_loaded',
                             sha256=hashlib.sha256(guide.encode('utf8')).hexdigest()))
    question = ('只复核已交付帧对的可比依据、对应关系和限制，简短提交复核意见；不分析耗时根因。'
                if phase == 'matching' else evidence.packet['question'])
    if phase == 'screening_review':
        question = '独立复核快速层的无需深查意见：是否有无证据断言或遗漏影响主要差异的重要未知？不调查根因，决定是否放行筛选。原问题：'+question
    initial = dict(phase=phase, question=question, task_kind=evidence.packet['task_kind'],
                   comparison=evidence.packet['comparison'], context=phase_context(context),
                   assets=[dict(id=identity, bytes=Path(a['path']).stat().st_size,
                                coverage=a.get('coverage', '')[:240]) for identity,a in evidence.assets.items()],
                   already_read=sorted(evidence.seen),
                   budget={k:v for k,v in budget.receipt().items() if k != 'calls'},
                   result_schema=terminal_contract())
    if reviewing and phase=='synthesis' and not evidence.review_results:
        initial['result_schema']=next(tool.args_schema for tool in tools if tool.name=='submit_claim_reviews')
    if reviewing:
        initial['review_contract'] = evidence.packet['review_contract']
        initial['typed_views']=['measurements','measurement-checks']
        initial['operation_context_assets'] = [a['id'] for a in evidence.assets.values() if a.get('role') == 'operation']
        initial['claim_inventory'] = evidence.review_claims if phase == 'synthesis' else []
        initial['deep_unknowns'] = (context.get('deep') or {}).get('unknowns',[]) if phase == 'synthesis' else []
        initial['producer_coverage'] = evidence.measurements.coverage
        if phase=='synthesis':
            deep=context.get('deep') or {}
            activity=deep.get('runtime_usage') or {}
            initial['deep_evidence_activity']=dict(admitted_native_queries=activity.get('native_queries'),
                trace_query_attempts=activity.get('trace_query_attempts'),
                unsuccessful_trace_query_attempts=activity.get('unsuccessful_trace_query_attempts'),
                failed_trace_queries=activity.get('failed_trace_queries',[]),
                native_query_window_limit_ns=activity.get('native_query_window_limit_ns'),
                registered_query_artifacts=len(deep.get('registered_artifacts') or []),
                note='An admitted count of zero does not assert zero attempts. Snapshot omissions and a denied query do not prove the authorized Trace lacks evidence.')
        initial['immutable_root_conclusions']=evidence.measurements.saved_conclusions
        initial['immutable_analysis_facts'] = [f for f in evidence.measurements.facts.values()
            if f.get('producer')=='frozen_analysis_result']
        initial['measurement_authority'] = (
            'fact/calc只提供数值、区间及记账口径；没有提供依赖/唤醒链、业务阶段锚点、完整事件普查或真实丢帧计数。'
            '禁止把Running更多当作为何更多的解释，也不能由小的scheduler io_wait/D桶排除其他IO机制或由函数名认定首次装配/新建Surface。'
            '保留原生统计窗指标，doFrame跨度只是补充标尺；端点距离不能解释窗口生成规则，也不能把前置工作判为无关余量或断言是假慢。'
            '没有frame marker的帧间时间段不等于主线程或CPU空闲；没有对应区间调度事实就不能称空闲gap，也不能认定属于上一帧收尾。'
            'immutable_analysis_facts是原保存分析结果，必须保持原值；supplemental_query是不同方法/分桶的补充证据。'
            'immutable_root_conclusions是原保存准入结论，impact_duration是既有规则准入的影响量，不是完整span墙钟或整窗Running。'
            '不能因影响量小于完整调用跨度就推翻原首因、称原值不成立或改写原排名；只能追加完整调用与影响量口径不同的解释。'
            '补充查询与原值不一致时仅标口径冲突，不得宣称原值应改为补充值，不得把补充值重新命名成原指标。'
            'thread_group_id是原查询调度TGID，缺失就是未提供；同源原生TGID不同不能称同进程，不把marker载荷PID当调度TGID。'
            '同/异进程归属本身都不证明性能影响或无关，仍需依赖、调度或资源影响证据。'
            '深查正文和旧最终稿都是待审意见，不从其中补成已证事实。缺独立机制证据明确降级，不能在解释中承认未证却标supported。')
        if phase == 'synthesis':
            from .summary_collaboration_review import primary_checks
            initial['required_measurement_checks']=[dict(id=identity,label=value['label'])
                for identity,value in primary_checks(evidence).items()]
            initial['required_measurement_instruction']='以上算式由宿主以原指标和区间自动展示，不依赖文本选择。conclusion只写定性解释，数值选择measurement_refs；不手写数字或占位符，不由算式推导因果。'
            # Previous prose is an object to audit, never the fact authority.
            initial['context'] = {k:v for k,v in initial['context'].items() if k not in ('triage','deep','historical_final')}
    profiles = dict(claim_review=model_options(endpoint,budget.limits,'claim_review'),
                    selection=model_options(endpoint,budget.limits,'selection')) if reviewing and phase=='synthesis' else options
    atomic_json(Path(directory)/(phase+'-model-options.json'), profiles, ensure_ascii=False)
    # Preserve verbatim evidence across phases, not only prior model conclusions.
    initial['read_evidence_pages'] = list(evidence.content_pages.values())
    if reviewing:
        from .summary_collaboration_review import model_measurement_table
        initial['immutable_analysis_facts']=[f['id'] for f in evidence.measurements.facts.values()
                                            if f.get('producer')=='frozen_analysis_result']
        initial['read_evidence_pages']=[page for page in initial['read_evidence_pages']
            if page['evidence_id'] not in ('measurements','measurement-checks')]
        initial['read_evidence_pages'].append(dict(evidence_id='measurements',measurements=model_measurement_table(evidence),
            calculations=list(evidence.calculations.values()),
            coverage='Exact admitted scalar values and producer scope; full SHA/JSON-pointer ledger retained by host.'))
    if phase == 'screening_review':
        # This pass checks the decision's own evidence/unknowns and task coverage.
        # It neither repeats Trace investigation nor treats the prior prose as truth.
        initial.pop('read_evidence_pages')
        initial['review_scope'] = 'Audit the triage decision and its explicitly stated unknowns, not new causal evidence.'
    timeout = min(budget.limits.phase_seconds, budget.limits.total_seconds-(monotonic()-budget.started))
    async with httpx.AsyncClient(trust_env=False) as client:
        model = ChatOpenAI(model=endpoint['model'], base_url=endpoint['url'].rstrip('/')[:-len(suffix)],
                           api_key=key, max_retries=0, timeout=timeout, http_async_client=client, **options)
        if reviewing and phase == 'synthesis':
            common=dict(model=endpoint['model'],base_url=endpoint['url'].rstrip('/')[:-len(suffix)],
                        api_key=key,max_retries=0,timeout=timeout,http_async_client=client)
            review_model=ChatOpenAI(**common,**model_options(endpoint,budget.limits,'claim_review'))
            selection_model=ChatOpenAI(**common,**model_options(endpoint,budget.limits,'selection'))
        @before_model(can_jump_to=['end'])
        def finish_validated(state,runtime):
            if output:return dict(jump_to='end')
        middleware=[Guard(),finish_validated] if reviewing and phase=='synthesis' else [Guard()]
        agent = create_agent(model, tools, system_prompt=guide, middleware=middleware)
        from perfsage.codrax_capacity import endpoint_slot
        with endpoint_slot(dict(capacity_key='llm:'+endpoint['url']+'|'+endpoint['model']), 5,
                           lambda: (budget.check() or False)), tracing_context(enabled=False):
            result = await asyncio.wait_for(agent.ainvoke({'messages':[HumanMessage(content=encoded(initial))]},
                                       config={'recursion_limit':40}), timeout)
    atomic_json(Path(directory)/(phase+'-messages.json'),
                [dict(type=m.type, content=m.content, usage=getattr(m, 'usage_metadata', None),
                      tool_calls=getattr(m, 'tool_calls', None)) for m in result['messages']], ensure_ascii=False)
    if not output and result['messages'][-1].type == 'ai' and not getattr(result['messages'][-1], 'tool_calls', None):
        # Some compatible endpoints return the declared JSON as final content.
        # Admit it with exactly the same schema/ref checks; no repair or coercion.
        candidate = json.loads(result['messages'][-1].content)
        output.append(validate_result(candidate, phase, evidence))
    if len(output) != 1:
        raise ValueError('LangChain phase did not submit a unique validated result')
    return output[0]


async def run_collaboration(packet, settings, directory, *, deep, limits=Limits(), cancelled=lambda:False,
                            phase_runner=langchain_phase, direct=False):
    """Opt-in API; ``deep`` is the narrow existing Codrax direct-entry adapter."""
    directory = Path(directory)
    directory.mkdir(parents=True, exist_ok=True)
    budget = Budget(limits, cancelled)
    evidence = Evidence(packet, budget)
    (directory/'guide.md').write_text(evidence.guide, encoding='utf8')
    stages = {}
    status = 'failed'
    current_phase = 'input'
    try:
        if packet['task_kind'] not in ('comparison', 'single_version'):
            raise ValueError('unknown collaboration task kind')
        if not direct:
            current_phase = 'fact_preparation'
            from .summary_collaboration_review import enabled, investigation_question, claims
            if enabled(evidence):
                evidence.prepare_measurements()
            elif sum(Path(a['path']).stat().st_size for a in evidence.assets.values()) <= limits.preload_bytes:
                for identity in list(evidence.assets):
                    part = 0
                    while True:
                        page = evidence.read(identity, part)
                        budget.calls.append(dict(phase='preparation', tool='read_evidence',
                                                 evidence_id=identity, part=part, preloaded=True))
                        if page['next_part'] is None:
                            break
                        part = page['next_part']
            if packet['task_kind'] == 'comparison' and packet.get('matching_review_required', False):
                current_phase = 'matching'
                stages['matching'] = await phase_runner('matching', settings, evidence, {}, directory)
                validate_result(stages['matching'], 'matching', evidence)
                atomic_json(directory/'matching.json', stages['matching'], ensure_ascii=False)
                original = packet['comparison']['candidates'][0]['observation_id']
                selected = stages['matching']['candidate_observation_id']
                if selected != original:
                    measurement = packet.get('comparison_measurements', {}).get(selected)
                    if measurement not in evidence.seen:
                        raise ValueError('changed candidate requires fully read newly computed native pair measurement')
                if stages['matching']['decision'] == 'no_correspondence':
                    stages['comparison_limit'] = 'No reliable correspondence; deep analysis must not claim paired causality.'
            current_phase = 'triage'
            stages['triage'] = await phase_runner('triage', settings, evidence, stages, directory)
            validate_result(stages['triage'], 'triage', evidence)
            atomic_json(directory/'triage.json', stages['triage'], ensure_ascii=False)
            evidence.seen.add('triage-result')
            if not stages['triage']['needs_deep'] and stages['triage']['stop_reason'] == 'sufficient':
                current_phase = 'screening_review'
                try:
                    stages['screening_review'] = await phase_runner('screening_review', settings, evidence, stages, directory)
                    validate_result(stages['screening_review'], 'screening_review', evidence)
                except Exception as error:
                    budget.check()
                    stages['screening_review'] = dict(approve_filter=False, question=packet['question'],
                        answer_markdown='筛选复核未完成，不据此取消重要问题调查。', evidence_refs=['triage-result'],
                        unknowns=[str(error)], status='review_unavailable')
                atomic_json(directory/'screening-review.json', stages['screening_review'], ensure_ascii=False)
        rejected_filter = 'screening_review' in stages and not stages['screening_review']['approve_filter']
        if direct or stages['triage']['needs_deep'] or rejected_filter:
            current_phase = 'deep'
            budget.check()
            question = (packet['question'] if direct else stages['screening_review']['question']
                        if rejected_filter else stages['triage']['question'])
            if not direct and enabled(evidence):
                task_source = stages['screening_review'] if rejected_filter else stages['triage']
                if task_source.get('task_cards'):
                    question = investigation_question(task_source,packet['question'])
            remaining = limits.total_seconds-(monotonic()-budget.started)
            # Reserve synthesis time, rather than spend all remaining time in deep analysis.
            seconds = min(limits.deep_seconds, remaining-(0 if direct else min(limits.phase_seconds, remaining/4)))
            if seconds <= 0:
                raise TimeoutError('no deep budget remains')
            handoff = dict(packet, matching_review=stages.get('matching'),
                           triage=stages.get('triage'), screening_review=stages.get('screening_review'),
                           read_evidence_pages=list(evidence.content_pages.values()))
            if not direct and enabled(evidence):
                from .summary_collaboration_review import handoff_pages
                handoff['read_evidence_pages'] = handoff_pages(evidence,task_source)
            try:
                stages['deep'] = await asyncio.wait_for(deep(handoff, question, directory, seconds, cancelled), seconds)
            except Exception as error:
                budget.check()  # Explicit cancellation/total deadline takes precedence.
                stages['deep'] = dict(status='failed', answer_markdown='深入调查未完成；保留原生事实。',
                                      unknowns=[str(error)], error_type=type(error).__name__)
            budget.check()
            evidence.register_deep(stages['deep'], directory/'deep', project=not direct and enabled(evidence))
            atomic_json(directory/'deep.json', stages['deep'], ensure_ascii=False)
        if direct:
            answer = stages['deep']
        else:
            # Deep returned prose is evidence to examine, not host-validated causal truth.
            current_phase = 'synthesis'
            if enabled(evidence):
                evidence.review_claims = claims(stages)
            stages['synthesis'] = await phase_runner('synthesis', settings, evidence, stages, directory)
            answer = validate_result(stages['synthesis'], 'synthesis', evidence)
            if enabled(evidence):
                atomic_json(directory/'synthesis-review.json', answer, ensure_ascii=False)
        status = 'partial' if answer.get('unknowns') or stages.get('deep', {}).get('status') in ('partial', 'failed', 'inconclusive') else 'completed'
        (directory/'answer.md').write_text(answer['answer_markdown'], encoding='utf8')
        return dict(status=status, answer=answer, stages=stages)
    except BaseException as error:
        atomic_json(directory/'failure.json', dict(step=current_phase,
                    error_type=type(error).__name__, error=str(error),
                    native_results_preserved=True), ensure_ascii=False)
        # A failed enhancement must not erase a validated quick analysis. Explicit
        # cancellation still propagates and is never rewritten as successful work.
        from perfsage.native_unit import NativeUnitCancelled
        if isinstance(error, (NativeUnitCancelled, asyncio.CancelledError, KeyboardInterrupt)):
            status = 'cancelled'
        if isinstance(error, Exception) and not isinstance(error, NativeUnitCancelled) and 'triage' in stages:
            prior = stages['triage']
            answer = dict(answer_markdown='初判保留，尚未完成最终证据核验，不能视为已确认根因。\n\n'+
                          prior['answer_markdown']+'\n\n增强分析未完成：'+str(error),
                          evidence_refs=prior['evidence_refs'],
                          unknowns=prior['unknowns']+['最终复核未完成；不能视为完整原因解释。'])
            (directory/'answer.md').write_text(answer['answer_markdown'], encoding='utf8')
            status = 'partial'
            return dict(status=status, answer=answer, stages=stages, failure_step=current_phase)
        raise
    finally:
        atomic_json(directory/'measurements.json', dict(facts=list(evidence.measurements.facts.values()),
                    calculations=list(evidence.calculations.values())), ensure_ascii=False)
        atomic_json(directory/'receipt.json', dict(schema=SCHEMA, status=status, direct=direct,
                    guide_sha256=evidence.guide_digest, formal_flow_modified=False,
                    **budget.receipt()), ensure_ascii=False)
