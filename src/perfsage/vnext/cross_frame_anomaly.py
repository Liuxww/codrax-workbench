"""Population-level anomaly discovery independent of single-frame causality."""
from collections import Counter,defaultdict
from statistics import median
from math import comb,erfc,exp,lgamma,sqrt
import re

from perfsage.fact_query_index import FactQueryIndex

from .anomaly import normalize_name
from .contracts import stable_id
from .investigation import normalize_caller_symbol,normalize_thread_name


VERSION='cross-frame-anomaly/2'
_VOLATILE={'do_frame_vsync_id','vsync_id','frame_vsync_id','frame_number',
           'declared_jank_frames','severity_window_ns','detector_window_start_ns',
           'detector_window_end_ns','do_frame_start_ns','do_frame_end_ns','detector',
           'threshold_ms','refresh_hz','missed_refresh_opportunities','equivalent_refresh_periods',
           'analysis_window_basis','startup_phase'}


class _AnomalyFacts:
    """Invocation-owned projections of immutable facts, never cached decisions.

    Position identity preserves distinct records with the same observation ID.
    No cache survives discovery or changes the externally returned evidence.
    """
    def __init__(self):
        self._values={};self._phases={};self._absolute={};self._resources={}
        self._stages={};self._matching={};self._deltas={};self._named_values={}
        self._intervals=FactQueryIndex()

    def function_values(self,row):
        key=id(row)
        if key not in self._values:self._values[key]=_function_values(row)
        return self._values[key]

    def function_phase(self,row,name):
        key=id(row)
        if key not in self._phases:
            start=int(row.get('start_ns') or 0);end=int(row.get('end_ns') or 0)
            duration=max(1,end-start);positions=defaultdict(list)
            for item in (row.get('result') or {}).get('functions') or []:
                left=max(start,int(item.get('start_ns') or start))
                right=min(end,int(item.get('end_ns') or end))
                if right>left:
                    positions[normalize_name(item.get('name') or '')].append(
                        ((left-start)/duration,(right-start)/duration))
            self._phases[key]={name:min(4,max(0,int(median(
                [(left+right)/2 for left,right in spans])*5)))
                for name,spans in positions.items()}
        return self._phases[key].get(name)

    def absolute_resources(self,row):
        key=id(row)
        if key not in self._absolute:self._absolute[key]=_absolute_resource_features(row)
        return self._absolute[key]

    def resource_changes(self,row):
        key=id(row)
        if key not in self._resources:self._resources[key]=_resource_features(row)
        return self._resources[key]

    def function_deltas(self,row,name):
        key=id(row)
        if key not in self._deltas:
            groups=defaultdict(list)
            for item in (row.get('comparison') or {}).get('function_deltas') or []:
                groups[normalize_name(item.get('function') or '')].append(item)
            self._deltas[key]=groups
        return self._deltas[key].get(name,())

    def named_function_values(self,row,name):
        key=id(row)
        if key not in self._named_values:
            groups=defaultdict(list)
            for (function,bucket),value in self.function_values(row).items():
                groups[function].append((bucket,value))
            self._named_values[key]=groups
        return self._named_values[key].get(name,())

    def stage(self,row,timestamp,preferred=None):
        key=(id(row),timestamp,preferred)
        if key not in self._stages:
            self._stages[key]=_stage_at(row,timestamp,preferred,self._intervals)
        return self._stages[key]

    def matching(self,rows,scope):
        if scope not in self._matching:
            self._matching[scope]=[row for row in rows if row.get('side')=='target' and
                _control_scope_matches(row,scope) and
                row.get('metric_kind') in ('jank','jank_control','basic_investigation')]
        return self._matching[scope]


def _scope(row):
    return tuple(sorted((str(key),str(value)) for key,value in (row.get('scope') or {}).items()
                        if key not in _VOLATILE and value not in (None,'')))


def _function_phase(row,name):
    start=int(row.get('start_ns') or 0);end=int(row.get('end_ns') or 0);duration=max(1,end-start)
    positions=[]
    for function in (row.get('result') or {}).get('functions') or []:
        if normalize_name(function.get('name') or '')!=name:continue
        left=max(start,int(function.get('start_ns') or start));right=min(end,int(function.get('end_ns') or end))
        if right>left:positions.append(((left-start)/duration,(right-start)/duration))
    if not positions:return None
    center=median([(left+right)/2 for left,right in positions])
    return min(4,max(0,int(center*5)))


def _phase_label(bucket):
    left=int(bucket*20);right=min(100,left+20)
    return '帧内%d%%～%d%%' % (left,right)


_SEMANTIC_PHASES=(
    ('submit_present','提交/送显阶段',re.compile(r'queue.?buffer|swap.?buffers?|egl.?swap|present|surfaceflinger')),
    ('render_thread','RenderThread阶段',re.compile(r'render.?thread|sync.?and.?draw.?frame|draw.?frame.?task|canvas.?context')),
    ('input','输入处理阶段',re.compile(r'input.?event|deliver.?input|consume.?batched.?input|process.?input|input.?stage')),
    ('animation','动画阶段',re.compile(r'animation|animator|animate')),
    ('measure','Measure阶段',re.compile(r'measure')),
    ('layout','Layout阶段',re.compile(r'layout')),
    ('draw','Draw阶段',re.compile(r'dispatch.?draw|draw|recording.?canvas')),
)


def _semantic_phase(name):
    value=normalize_name(name)
    for identity,label,pattern in _SEMANTIC_PHASES:
        if pattern.search(value):return identity,label
    return None


def _stage_at(row,timestamp_ns,preferred_function=None,function_index=None):
    functions=(row.get('result') or {}).get('functions') or []
    # Timestamps and bounds are integer nanoseconds. Querying [t,t+1) keeps
    # exactly start <= t < end, including nesting, ties and input-order ties.
    containing=(function_index.span_rows(('anomaly_functions',id(row)),functions,0,
        timestamp_ns,timestamp_ns+1,threads=lambda item:(0,),
        bounds=lambda item:(int(item.get('start_ns') or 0),int(item.get('end_ns') or 0)))
        if function_index else
        [item for item in functions if int(item.get('start_ns') or 0)<=timestamp_ns< int(item.get('end_ns') or 0)])
    containing.sort(key=lambda item:(int(item.get('end_ns') or 0)-int(item.get('start_ns') or 0),
                                     str(item.get('name') or '')))
    if preferred_function:
        preferred=[item for item in containing if normalize_name(item.get('name'))==preferred_function]
        containing=preferred+containing
    for item in containing:
        phase=_semantic_phase(item.get('name'))
        if phase:return dict(kind='semantic',id=phase[0],label=phase[1],source_function=item.get('name'))
    start=int(row.get('start_ns') or 0);end=int(row.get('end_ns') or 0);duration=max(1,end-start)
    bucket=min(4,max(0,int(((timestamp_ns-start)/duration)*5)))
    return dict(kind='relative',id='relative_%d' % bucket,label=_phase_label(bucket),bucket=bucket)


def _function_stage_samples(row,name,facts=None):
    output=[]
    for item in (row.get('result') or {}).get('functions') or []:
        if normalize_name(item.get('name'))!=name:continue
        left=int(item.get('start_ns') or row.get('start_ns') or 0)
        right=int(item.get('end_ns') or row.get('end_ns') or left+1)
        output.append(facts.stage(row,(left+right)//2,name) if facts else
                      _stage_at(row,(left+right)//2,name))
    return output


def _resource_stage_centers(row,kind,name):
    result=row.get('result') or {};resource=result.get('resource_context') or {}
    waits=result.get('kernel_wait_context') or {};intervals=[]
    if kind in ('io_duration','io_file_count'):
        intervals=waits.get('io_intervals') or []
    elif kind=='blocked_caller':
        intervals=[item for item in waits.get('blocked_reasons') or []
                   if normalize_caller_symbol(item.get('caller'))==name]
    elif kind=='interrupt':
        intervals=[item for item in resource.get('interrupt_intervals') or []
                   if str(item.get('name') or item.get('event') or item.get('type') or '')==name]
    elif kind in ('competing_thread','priority_duration'):
        intervals=resource.get('target_runnable_intervals') or []
    elif kind=='cpu_supply_ratio':
        intervals=resource.get('target_running_intervals') or []
    elif kind=='sleep_blocker':
        for hypothesis in row.get('hypotheses') or []:
            detail=hypothesis.get('sleep_detail') or {}
            blocker=normalize_name(normalize_thread_name(detail.get('blocker_thread_name')))
            if hypothesis.get('mechanism')=='sleep_dependency' and blocker==name:
                intervals.extend(detail.get('intervals') or [])
    centers=[]
    for item in intervals:
        left=item.get('start_ns',item.get('wait_start_ns',item.get('timestamp_ns')))
        right=item.get('end_ns',item.get('wait_end_ns',left))
        if left is None:continue
        left=int(left);right=int(right if right is not None else left)
        centers.append((left+max(left,right))//2)
    return centers


def _aggregate_stage(rows,kind,name,facts=None):
    samples=[]
    for row in rows:
        if kind=='function':samples.extend(_function_stage_samples(row,name,facts))
        else:samples.extend(facts.stage(row,center) if facts else _stage_at(row,center)
                            for center in _resource_stage_centers(row,kind,name))
    if not samples:return dict(kind='window',id='analysis_window',label='丢帧分析窗口',support=0,total=0)
    counts=Counter((item['kind'],item['id'],item['label']) for item in samples)
    key,count=counts.most_common(1)[0];kind_value,identity,label=key
    representative=next(item for item in samples
                        if (item['kind'],item['id'],item['label'])==key)
    output=dict(kind=kind_value,id=identity,label=label,support=count,total=len(samples),
                consistency_ratio=round(count/len(samples),4))
    if representative.get('source_function'):
        output['source_function']=representative['source_function']
    return output


def _paired_function_patterns(scope,rows,facts=None):
    comparable=[row for row in rows if (row.get('comparison') or {}).get('status')=='paired']
    if len(comparable)<2:return []
    features=defaultdict(dict)
    for row in comparable:
        deltas={normalize_name(item.get('function') or ''):item
                for item in (row.get('comparison') or {}).get('function_deltas') or []
                if normalize_name(item.get('function') or '')}
        for name,item in deltas.items():
            bucket=facts.function_phase(row,name) if facts else _function_phase(row,name)
            if bucket is None:continue
            features[(name,bucket)][row['observation_id']]=dict(
                display_name=str(item.get('function') or name),
                call_delta=float(item.get('call_delta') or 0),
                running_delta_ns=float(item.get('exclusive_running_delta_ns',
                                                item.get('running_delta_ns',0)) or 0),
                target_calls=float(item.get('target_calls') or 0),
                baseline_calls=float(item.get('baseline_calls') or 0),
                target_running_ns=float(item.get('target_exclusive_running_ns',
                                                  item.get('target_running_ns',0)) or 0),
                baseline_running_ns=float(item.get('baseline_exclusive_running_ns',
                                                    item.get('baseline_running_ns',0)) or 0))
    output=[];population=len(comparable)
    for (name,bucket),by_frame in sorted(features.items()):
        display_name=sorted({item['display_name'] for item in by_frame.values()},key=lambda value:(len(value),value))[0]
        for metric,field,title_suffix,unit in (
                ('function_call_count','call_delta','调用次数增加','次/帧'),
                ('function_running','running_delta_ns','Running增加','ms/帧')):
            affected=[identity for identity,item in by_frame.items() if item[field]>0]
            if len(affected)<2 or len(affected)/population<.6:continue
            deltas=[by_frame[identity][field] for identity in affected]
            typical=median(deltas)
            if typical<=0:continue
            target_field='target_calls' if metric=='function_call_count' else 'target_running_ns'
            baseline_field='baseline_calls' if metric=='function_call_count' else 'baseline_running_ns'
            target_typical=median([by_frame[identity][target_field] for identity in affected])
            baseline_typical=median([by_frame[identity][baseline_field] for identity in affected])
            scale=1 if metric=='function_call_count' else 1_000_000
            identity=stable_id('cross-frame-function-anomaly',[
                VERSION,scope,name,bucket,metric,sorted(affected)])
            output.append(dict(id=identity,analysis_purpose='cross_frame_anomaly_discovery',
                kind='function_change_pattern',title=display_name+title_suffix,status='confirmed',scope=dict(scope),
                affected_observation_ids=sorted(affected),affected_frames=len(affected),
                population_frames=population,coverage_ratio=round(len(affected)/population,4),
                target={'median_value':target_typical/scale,'unit':unit},
                baseline={'median_value':baseline_typical/scale,'unit':unit},
                delta={'metric':metric,'median_value':typical/scale,'unit':unit},
                evidence={'function':display_name,'normalized_function':name,
                          'characteristic_range':_phase_label(bucket),
                          'positive_frames':len(affected),'comparable_frames':population,
                          'consistency_ratio':round(len(affected)/population,4)},
                representative_observation_ids=sorted(affected)[:3],
                explanation={'type':'population_anomaly','root_cause_required':False,
                             'observation_ids':sorted(affected)}))
    return output


def _resource_features(row):
    delta=(row.get('comparison') or {}).get('resource_delta') or {};output={}
    def add(kind,name,value,title,unit='ms/帧',scale=1_000_000):
        if value is not None and float(value)>0:
            output[(kind,str(name))]=dict(value=float(value)/scale,title=title,unit=unit)
    frequency=delta.get('median_cpu_frequency_delta')
    if frequency is not None:add('cpu_frequency','median',-float(frequency),'CPU中位频率降低','Trace频率单位',1)
    limit=delta.get('median_cpu_max_limit_delta')
    if limit is not None:add('cpu_limit','maximum',-float(limit),'CPU最高频率约束降低','Trace频率单位',1)
    add('io_duration','io',delta.get('io_duration_delta_ns'),'IO等待时长增加')
    for name,value in (delta.get('competing_running_delta_ns') or {}).items():
        normalized=normalize_thread_name(name) or str(name)
        add('competing_thread',normalized,value,'%s线程CPU占用增加' % normalized)
    for name,value in (delta.get('interrupt_delta_ns') or {}).items():
        add('interrupt',name,value,'%s中断占用增加' % name)
    for name,value in (delta.get('blocked_caller_delta') or {}).items():
        normalized=normalize_caller_symbol(name) or str(name)
        add('blocked_caller',normalized,value,'%s阻塞出现次数增加' % normalized,'次/帧',1)
    return output


def _paired_resource_patterns(scope,rows,facts=None):
    comparable=[row for row in rows if (row.get('comparison') or {}).get('status')=='paired']
    if len(comparable)<2:return []
    features=defaultdict(dict)
    for row in comparable:
        values=facts.resource_changes(row) if facts else _resource_features(row)
        for identity,value in values.items():features[identity][row['observation_id']]=value
    output=[];population=len(comparable)
    for (kind,name),by_frame in sorted(features.items()):
        affected=sorted(by_frame)
        if len(affected)<2 or len(affected)/population<.6:continue
        values=[by_frame[identity]['value'] for identity in affected];typical=median(values)
        if typical<=0:continue
        example=by_frame[affected[0]];identity=stable_id('cross-frame-resource-anomaly',[
            VERSION,scope,kind,name,affected])
        output.append(dict(id=identity,analysis_purpose='cross_frame_anomaly_discovery',
            kind='resource_change_pattern',title=example['title'],status='confirmed',scope=dict(scope),
            affected_observation_ids=affected,affected_frames=len(affected),population_frames=population,
            coverage_ratio=round(len(affected)/population,4),
            target=None,baseline=None,delta={'metric':kind,'median_value':typical,'unit':example['unit']},
            evidence={'resource':name,'characteristic_range':'丢帧分析窗口',
                      'positive_frames':len(affected),'comparable_frames':population,
                      'consistency_ratio':round(len(affected)/population,4)},
            representative_observation_ids=affected[:3],
            explanation={'type':'population_anomaly','root_cause_required':False,
                         'observation_ids':affected}))
    return output


def _function_values(row):
    functions=(row.get('result') or {}).get('functions') or []
    parents={item.get('parent_id') for item in functions if item.get('parent_id') is not None}
    output=defaultdict(lambda:{'calls':0.0,'running_ns':0.0,'display_names':set()})
    start=int(row.get('start_ns') or 0);end=int(row.get('end_ns') or 0);duration=max(1,end-start)
    for item in functions:
        name=normalize_name(item.get('name') or '')
        if not name:continue
        left=max(start,int(item.get('start_ns') or start));right=min(end,int(item.get('end_ns') or end))
        if right<=left:continue
        bucket=min(4,max(0,int((((left+right)/2-start)/duration)*5)))
        value=output[(name,bucket)];value['calls']+=1
        value['display_names'].add(str(item.get('name') or name))
        if item.get('id') not in parents:
            value['running_ns']+=float((item.get('states_ns') or {}).get('running') or 0)
    return output


def _nested_hypotheses(row):
    for hypothesis in row.get('hypotheses') or []:
        yield hypothesis
        if hypothesis.get('mechanism')=='sleep_dependency':
            nested=(hypothesis.get('sleep_detail') or {}).get('root_cause') or {}
            if nested:yield nested


def _absolute_resource_features(row):
    """Return specific resource values plus families that were observable."""
    result=row.get('result') or {};resource=result.get('resource_context') or {}
    waits=result.get('kernel_wait_context') or {};values={};available=set()
    def add(kind,name,value,title,unit='ms/帧',direction='high'):
        identity=(kind,str(name));number=float(value or 0)
        current=values.get(identity)
        if current is None or (direction=='high' and number>current['value']) or (
                direction=='low' and number<current['value']):
            values[identity]=dict(value=number,title=title,unit=unit,direction=direction)
        available.add(kind)
    competitors=resource.get('runnable_running_threads') or resource.get('top_running_threads') or []
    available.add('competing_thread')
    for item in competitors:
        raw_name=normalize_thread_name(item.get('thread_name')) or '线程%s' % item.get('thread_id')
        name=normalize_name(raw_name) or raw_name
        add('competing_thread',name,float(item.get('running_ns') or 0)/1e6,
            '%s线程CPU竞争时长分布' % raw_name)
    available.update(('io_duration','blocked_caller','interrupt','priority_duration'))
    io_ms=sum(max(0,int(item.get('end_ns') or 0)-int(item.get('start_ns') or 0))
              for item in waits.get('io_intervals') or [])/1e6
    if io_ms:add('io_duration','io',io_ms,'IO等待时长分布')
    callers=defaultdict(float)
    for item in waits.get('blocked_reasons') or []:
        if str(item.get('resolved_wait_state') or '').lower()!='d':continue
        caller=normalize_caller_symbol(item.get('caller')) or str(item.get('caller') or '')
        if caller:callers[caller]+=float(item.get('wait_duration_ns') or 0)/1e6
    for caller,value in callers.items():
        add('blocked_caller',caller,value,'%s锁等待时长分布' % caller)
    for name,value in (resource.get('interrupt_totals_ns') or {}).items():
        normalized=str(name);add('interrupt',normalized,float(value or 0)/1e6,
                                 '%s中断占用时长分布' % normalized)
    for item in resource.get('target_runnable_priority_durations') or []:
        priority=str(item.get('priority'))
        add('priority_duration',priority,float(item.get('duration_ns') or 0)/1e6,
            '优先级%s的Runnable时长分布' % priority)
    for hypothesis in _nested_hypotheses(row):
        mechanism=hypothesis.get('mechanism')
        if mechanism=='cpu_supply':
            supply=(hypothesis.get('supply_counterfactual') or {}).get('supply_ratio')
            if supply is not None:add('cpu_supply_ratio','supply',float(supply),'供给比例分布','比例','low')
        if mechanism=='io_blocking':
            detail=hypothesis.get('io_detail') or {};file_name=str(detail.get('file') or '')
            if file_name:add('io_file_count',file_name,float(detail.get('count') or 0),
                             '%s IO次数分布' % file_name,'次/帧')
    for hypothesis in row.get('hypotheses') or []:
        if hypothesis.get('mechanism')!='sleep_dependency':continue
        detail=hypothesis.get('sleep_detail') or {}
        raw_blocker=normalize_thread_name(detail.get('blocker_thread_name'))
        blocker=normalize_name(raw_blocker) if raw_blocker else None
        if blocker:add('sleep_blocker',blocker,float(detail.get('contribution_ns') or 0)/1e6,
                       '%s阻塞贡献时长分布' % raw_blocker)
    return values,available


def _robust_resource_patterns(scope,rows,facts=None):
    if len(rows)<3:return []
    extracted={row['observation_id']:(facts.absolute_resources(row) if facts else
               _absolute_resource_features(row)) for row in rows}
    identities=sorted(extracted);keys=sorted({key for values,_ in extracted.values() for key in values})
    output=[]
    for kind,name in keys:
        observed=[identity for identity in identities if kind in extracted[identity][1]]
        if len(observed)<3:continue
        example=next(extracted[identity][0][(kind,name)] for identity in observed
                     if (kind,name) in extracted[identity][0])
        values=[extracted[identity][0].get((kind,name),{}).get('value',0.0) for identity in observed]
        center=median(values);mad=median([abs(value-center) for value in values])
        floor=.05 if example['unit']=='比例' else 1 if example['unit']=='次/帧' else .1
        spread=max(3*1.4826*mad,floor)
        direction=example['direction'];limit=center+spread if direction=='high' else center-spread
        affected=([identity for identity,value in zip(observed,values) if value>limit]
                  if direction=='high' else
                  [identity for identity,value in zip(observed,values) if value<limit])
        if len(affected)<2:continue
        typical=median([extracted[identity][0].get((kind,name),{}).get('value',0.0) for identity in affected])
        delta=typical-center if direction=='high' else center-typical
        pattern_id=stable_id('cross-frame-resource-concentration',[VERSION,scope,kind,name,direction,affected])
        output.append(dict(id=pattern_id,analysis_purpose='cross_frame_anomaly_discovery',
            kind='resource_concentration_pattern',title=example['title'],status='confirmed',scope=dict(scope),
            affected_observation_ids=affected,affected_frames=len(affected),population_frames=len(rows),
            coverage_ratio=round(len(affected)/len(rows),4),
            target={'median_value':typical,'unit':example['unit']},baseline=None,
            delta={'metric':kind,'median_value':delta,'unit':example['unit'],
                   'reference':'within_scope_robust_center'},
            evidence={'resource':name,'resource_kind':kind,'direction':direction,
                      'characteristic_range':'丢帧分析窗口','cohort_median':center,
                      'robust_limit':limit,'observed_frames':len(observed),'outlier_frames':len(affected)},
            representative_observation_ids=affected[:3],
            explanation={'type':'within_population_resource_anomaly','root_cause_required':False,
                         'observation_ids':affected}))
    return output


def _robust_high_patterns(scope,rows,facts=None):
    if len(rows)<3:return []
    by_frame={row['observation_id']:(facts.function_values(row) if facts else
              _function_values(row)) for row in rows}
    identities=sorted(by_frame);keys=sorted({key for values in by_frame.values() for key in values})
    output=[]
    for name,bucket in keys:
        display_names={display for values in by_frame.values()
                       for display in values.get((name,bucket),{}).get('display_names',set())}
        display_name=sorted(display_names,key=lambda value:(len(value),value))[0]
        for metric,field,title_suffix,unit,scale,floor in (
                ('function_call_count','calls','调用次数分布','次/帧',1,1),
                ('function_running','running_ns','Running时长分布','ms/帧',1_000_000,1_000_000)):
            values=[by_frame[identity].get((name,bucket),{}).get(field,0.0) for identity in identities]
            center=median(values);mad=median([abs(value-center) for value in values])
            limit=center+max(3*1.4826*mad,floor)
            affected=[identity for identity,value in zip(identities,values) if value>limit]
            if len(affected)<2:continue
            typical=median([by_frame[identity][(name,bucket)][field] for identity in affected])
            pattern_id=stable_id('cross-frame-function-concentration',[
                VERSION,scope,name,bucket,metric,affected])
            output.append(dict(id=pattern_id,analysis_purpose='cross_frame_anomaly_discovery',
                kind='function_concentration_pattern',title=display_name+title_suffix,
                status='confirmed',scope=dict(scope),affected_observation_ids=affected,
                affected_frames=len(affected),population_frames=len(rows),
                coverage_ratio=round(len(affected)/len(rows),4),
                target={'median_value':typical/scale,'unit':unit},baseline=None,
                delta={'metric':metric,'median_value':(typical-center)/scale,'unit':unit,
                       'reference':'within_scope_robust_center'},
                evidence={'function':display_name,'normalized_function':name,
                          'characteristic_range':_phase_label(bucket),
                          'cohort_median':center/scale,'robust_high_limit':limit/scale,
                          'outlier_frames':len(affected),'population_frames':len(rows)},
                representative_observation_ids=affected[:3],
                explanation={'type':'within_population_anomaly','root_cause_required':False,
                             'observation_ids':affected}))
    return output


def _function_change_hit(row,pattern,facts=None):
    evidence=pattern.get('evidence') or {}
    wanted=evidence.get('normalized_function')
    wanted_range=evidence.get('phase_bucket_range') or evidence.get('characteristic_range')
    metric=(pattern.get('delta') or {}).get('metric')
    deltas=(facts.function_deltas(row,wanted) if facts else
            (row.get('comparison') or {}).get('function_deltas') or [])
    for item in deltas:
        name=normalize_name(item.get('function') or '')
        if name!=wanted:continue
        bucket=facts.function_phase(row,name) if facts else _function_phase(row,name)
        if bucket is None or _phase_label(bucket)!=wanted_range:continue
        value=(item.get('call_delta') if metric=='function_call_count' else
               item.get('exclusive_running_delta_ns',item.get('running_delta_ns')))
        return value is not None and float(value)>0
    # A lightweight normal control need not have its own baseline pair.  In
    # that case compare its absolute value with the midpoint of the observed
    # target/baseline change instead of treating missing comparison as a miss.
    field='calls' if metric=='function_call_count' else 'running_ns'
    scale=1 if metric=='function_call_count' else 1_000_000
    baseline=float((pattern.get('baseline') or {}).get('median_value') or 0)*scale
    delta=float((pattern.get('delta') or {}).get('median_value') or 0)*scale
    threshold=baseline+max(0,delta)*.5
    values=(facts.named_function_values(row,wanted) if facts else
            [(bucket,item) for (name,bucket),item in _function_values(row).items() if name==wanted])
    for bucket,item in values:
        if _phase_label(bucket)==wanted_range:
            return float(item.get(field) or 0)>threshold
    return False


def _resource_change_hit(row,pattern,facts=None):
    evidence=pattern.get('evidence') or {};wanted=evidence.get('resource')
    metric=(pattern.get('delta') or {}).get('metric')
    comparison=row.get('comparison') or {}
    if comparison.get('status')!='paired':return None
    return (metric,str(wanted)) in (facts.resource_changes(row) if facts else _resource_features(row))


def _concentration_hit(row,pattern,facts=None):
    evidence=pattern.get('evidence') or {}
    wanted=evidence.get('normalized_function')
    wanted_range=evidence.get('phase_bucket_range') or evidence.get('characteristic_range')
    metric=(pattern.get('delta') or {}).get('metric')
    field='calls' if metric=='function_call_count' else 'running_ns'
    scale=1 if metric=='function_call_count' else 1_000_000
    limit=float(evidence.get('robust_high_limit') or 0)*scale
    extracted=(facts.named_function_values(row,wanted) if facts else
               [(bucket,value) for (name,bucket),value in _function_values(row).items() if name==wanted])
    for bucket,values in extracted:
        if _phase_label(bucket)==wanted_range:
            return float(values.get(field) or 0)>limit
    return False


def _resource_concentration_hit(row,pattern,facts=None):
    evidence=pattern.get('evidence') or {};kind=evidence.get('resource_kind');name=str(evidence.get('resource'))
    values,available=facts.absolute_resources(row) if facts else _absolute_resource_features(row)
    if kind not in available:return None
    value=float(values.get((kind,name),{}).get('value',0.0));limit=float(evidence.get('robust_limit') or 0)
    return value>limit if evidence.get('direction')!='low' else value<limit


def _pattern_hit(row,pattern,facts=None):
    kind=pattern.get('kind')
    if kind=='function_change_pattern':return _function_change_hit(row,pattern,facts)
    if kind=='resource_change_pattern':return _resource_change_hit(row,pattern,facts)
    if kind=='function_concentration_pattern':return _concentration_hit(row,pattern,facts)
    if kind=='resource_concentration_pattern':return _resource_concentration_hit(row,pattern,facts)
    return False


def _control_scope_matches(row,scope):
    expected=dict(scope);actual=dict(_scope(row))
    app_keys=('application','app_name','application_name','process_name')
    granular_keys=('test_case','test_case_id','operation','operation_name','operation_id')
    shared_app=[key for key in app_keys if key in expected and key in actual]
    if not shared_app or any(expected[key]!=actual[key] for key in shared_app):return False
    # Never validate an operation/case clue with an app-wide control whose
    # operation/case is unknown; that would turn unrelated work into false
    # counterexamples.
    for key in granular_keys:
        if key in expected and (key not in actual or expected[key]!=actual[key]):return False
    return True


def _validate_counterexamples(pattern,scope,all_rows,config,facts=None):
    """Check a jank-derived clue against normal frames in the same scope.

    A beta(0.5, 0.5) correction keeps relative risk finite for zero-hit
    controls without pretending that an unobserved event has probability zero.
    """
    matching=facts.matching(all_rows,scope) if facts else [row for row in all_rows if row.get('side')=='target' and
              _control_scope_matches(row,scope) and
              row.get('metric_kind') in ('jank','jank_control','basic_investigation')]
    controls=[row for row in matching if not (row.get('selection') or {}).get('selected')]
    evaluated=[(row,hit) for row in controls
               for hit in [_pattern_hit(row,pattern,facts)] if hit is not None]
    control_hits=sum(hit for _,hit in evaluated)
    jank_hits=int(pattern.get('affected_frames') or 0)
    jank_total=max(jank_hits,int(pattern.get('population_frames') or 0))
    control_total=len(evaluated)
    jank_rate=jank_hits/max(1,jank_total)
    control_rate=control_hits/max(1,control_total) if control_total else None
    smoothed_jank_rate=(jank_hits+.5)/(jank_total+1)
    smoothed_control_rate=(control_hits+.5)/(control_total+1)
    lift=smoothed_jank_rate/smoothed_control_rate
    min_controls=max(1,int(config.get('min_control_frames',5)))
    min_lift=max(1.0,float(config.get('min_relative_risk',2.0)))
    max_false_positive=float(config.get('max_normal_hit_rate',.2))
    enough=control_total>=min_controls
    discriminative=enough and lift>=min_lift and control_rate<=max_false_positive
    def source_key(row):
        return str(row.get('source_id') or row.get('observation_id'))
    jank_rows=[row for row in matching if row.get('metric_kind')=='jank' and
               (row.get('selection') or {}).get('selected')]
    jank_evaluated=[(row,hit) for row in jank_rows
                    for hit in [_pattern_hit(row,pattern,facts)] if hit is not None]
    jank_sources={};normal_sources={}
    for row,hit in jank_evaluated:
        key=source_key(row);jank_sources[key]=jank_sources.get(key,False) or bool(hit)
    for row,hit in evaluated:
        key=source_key(row);normal_sources[key]=normal_sources.get(key,False) or bool(hit)
    common=set(jank_sources)&set(normal_sources)
    if common:
        jank_only=sum(jank_sources[key] and not normal_sources[key] for key in common)
        normal_only=sum(normal_sources[key] and not jank_sources[key] for key in common)
        p_value=_paired_source_p_value(jank_only,normal_only)
        test='one_sided_mcnemar_exact' if jank_only+normal_only<=1000 else 'one_sided_mcnemar_normal'
        test_unit='paired_source'
    else:
        p_value=_association_p_value(sum(jank_sources.values()),len(jank_sources),
                                     sum(normal_sources.values()),len(normal_sources))
        test=_association_test_name(sum(jank_sources.values()),len(jank_sources),
                                    sum(normal_sources.values()),len(normal_sources))
        test_unit='independent_source'
    return dict(method='same_scope_normal_frame_relative_risk',
        status='confirmed' if discriminative else 'insufficient_control' if not enough else 'rejected_normal_feature',
        reportable=bool(discriminative),jank_hits=jank_hits,jank_total=jank_total,
        jank_hit_rate=round(jank_rate,4),normal_hits=control_hits,normal_total=control_total,
        normal_hit_rate=(round(control_rate,4) if control_rate is not None else None),
        relative_risk=round(lift,4),min_control_frames=min_controls,
        min_relative_risk=min_lift,max_normal_hit_rate=max_false_positive,
        p_value=p_value,significance_test=test,significance_unit=test_unit,
        jank_sources=len(jank_sources),normal_sources=len(normal_sources),
        paired_sources=len(common),jank_only_sources=(jank_only if common else None),
        normal_only_sources=(normal_only if common else None))


def _paired_source_p_value(jank_only,normal_only):
    discordant=jank_only+normal_only
    if not discordant:return 1.0
    if discordant>1000:
        return min(1.0,max(0.0,erfc((jank_only-normal_only-1)/sqrt(discordant*2))/2))
    return min(1.0,sum(comb(discordant,x) for x in range(jank_only,discordant+1))/2**discordant)


def _association_p_value(jank_hits,jank_total,normal_hits,normal_total):
    """One-sided Fisher test for sparse tables; pooled proportion test otherwise."""
    if not jank_total or not normal_total:return 1.0
    successes=jank_hits+normal_hits;total=jank_total+normal_total
    expected=(jank_total*successes/total,normal_total*successes/total,
              jank_total*(total-successes)/total,normal_total*(total-successes)/total)
    if min(expected)>=5:
        pooled=successes/total
        variance=pooled*(1-pooled)*(1/jank_total+1/normal_total)
        if variance<=0:return 1.0
        z=(jank_hits/jank_total-normal_hits/normal_total)/sqrt(variance)
        return min(1.0,max(0.0,erfc(z/sqrt(2))/2))
    def log_choose(n,k):
        return lgamma(n+1)-lgamma(k+1)-lgamma(n-k+1)
    upper=min(successes,jank_total)
    denominator=log_choose(total,jank_total)
    return min(1.0,sum(exp(log_choose(successes,x)+
                           log_choose(total-successes,jank_total-x)-denominator)
                       for x in range(jank_hits,upper+1)
                       if 0<=jank_total-x<=total-successes))


def _association_test_name(jank_hits,jank_total,normal_hits,normal_total):
    total=jank_total+normal_total
    if not total:return 'not_testable'
    successes=jank_hits+normal_hits
    expected=(jank_total*successes/total,normal_total*successes/total,
              jank_total*(total-successes)/total,normal_total*(total-successes)/total)
    return 'one_sided_two_proportion_z' if min(expected)>=5 else 'one_sided_fisher_exact'


def discover(findings,has_baseline=False,config=None):
    """Find reproducible data changes; never attempt to explain one frame."""
    targets=[row for row in findings if row.get('side')=='target' and row.get('metric_kind')=='jank'
             and (row.get('selection') or {}).get('selected')]
    grouped=defaultdict(list)
    for row in targets:grouped[_scope(row)].append(row)
    all_targets=[row for row in findings if row.get('side')=='target']
    facts=_AnomalyFacts()
    patterns=[]
    for scope,rows in sorted(grouped.items(),key=lambda item:str(item[0])):
        if has_baseline:
            patterns.extend(_paired_function_patterns(scope,rows,facts))
            patterns.extend(_paired_resource_patterns(scope,rows,facts))
        else:
            patterns.extend(_robust_high_patterns(scope,rows,facts))
            patterns.extend(_robust_resource_patterns(scope,rows,facts))
    validation_config=config or {}
    by_id={str(row.get('observation_id')):row for row in all_targets}
    for pattern in patterns:
        evidence=pattern.get('evidence') or {};kind=pattern.get('kind')
        affected_rows=[by_id[identity] for identity in pattern.get('affected_observation_ids') or []
                       if identity in by_id]
        if kind in ('function_change_pattern','function_concentration_pattern'):
            evidence['phase_bucket_range']=evidence.get('characteristic_range')
            stage=_aggregate_stage(affected_rows,'function',evidence.get('normalized_function'),facts)
        else:
            stage=_aggregate_stage(affected_rows,evidence.get('resource_kind') or
                                   (pattern.get('delta') or {}).get('metric'),str(evidence.get('resource') or ''),facts)
        evidence['stage']=stage;evidence['characteristic_range']=stage['label']
        scope=tuple(sorted((str(key),str(value)) for key,value in (pattern.get('scope') or {}).items()))
        validation=_validate_counterexamples(pattern,scope,all_targets,validation_config,facts)
        pattern['counterexample_validation']=validation
        (pattern.get('evidence') or {}).update(
            normal_frames=validation['normal_total'],normal_hits=validation['normal_hits'],
            normal_hit_rate=validation['normal_hit_rate'],relative_risk=validation['relative_risk'])
    # Benjamini-Hochberg controls false discoveries across all examined patterns.
    ranked=sorted(patterns,key=lambda row:row['counterexample_validation']['p_value'])
    alpha=float(validation_config.get('max_false_discovery_rate',.05))
    if not 0<alpha<=1:raise ValueError('max_false_discovery_rate must be in (0, 1]')
    minimum=1.0
    for rank in range(len(ranked),0,-1):
        pattern=ranked[rank-1];validation=pattern['counterexample_validation']
        minimum=min(minimum,validation['p_value']*len(ranked)/rank)
        validation['q_value']=round(minimum,8)
        validation['multiple_testing']='benjamini_hochberg'
        validation['max_false_discovery_rate']=alpha
        effect_gate_passed=validation['reportable']
        validation['effect_gate_passed']=effect_gate_passed
        reportable=effect_gate_passed and minimum<=alpha
        validation['reportable']=reportable
        pattern['reportable']=reportable
        pattern['status']=('significant_association' if reportable else
                           validation['status'] if not effect_gate_passed else 'not_significant')
        validation['status']=pattern['status']
    patterns.sort(key=lambda row:(-row['affected_frames'],-row['coverage_ratio'],row['title'],row['id']))
    return patterns
