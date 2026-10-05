"""Frequency-only execution counterfactuals; no scheduler or root selection."""
import math

from .network import _union


def valid_frequency(value):
    return isinstance(value,(int,float)) and not isinstance(value,bool) and math.isfinite(value) and value>0


def frequency_scale(current,reference):
    return min(max(float(current)/float(reference),0.0),1.0)


def estimate_savings(running,frequencies,reference,*,bounds=None,binding_cap=None):
    """Borrow Running/frequency intervals. Leave unobserved execution unchanged.

    Linear frequency scaling is an estimate, not a measured benefit or a CPU
    capacity model. A cap is binding only on observed execution at that cap.
    """
    total=covered=0;saved=0.0;intervals=[]
    if not valid_frequency(reference):
        return dict(status='unavailable',saved_ns=None,covered_running_ns=0,total_running_ns=0)
    for run in running:
        a,b=int(run['start_ns']),int(run['end_ns'])
        if bounds is not None:a,b=max(a,bounds[0]),min(b,bounds[1])
        if b<=a:continue
        total+=b-a
        for point in frequencies:
            if point.get('cpu')!=run.get('cpu'):continue
            left,right=max(a,int(point['start_ns'])),min(b,int(point['end_ns']))
            current=point.get('frequency')
            if right<=left or not valid_frequency(current):continue
            # Do not attribute policy's low requested frequency to a ceiling.
            if binding_cap is not None and not binding_cap*.98<=current<=binding_cap*1.02:continue
            duration=right-left;covered+=duration
            gain=duration*(1-frequency_scale(current,reference))
            saved+=gain
            if gain>0:intervals.append(dict(start_ns=left,end_ns=right,cpu=run.get('cpu')))
    return dict(status='estimated' if covered else 'unavailable',
        saved_ns=int(round(saved)) if covered else None,
        covered_running_ns=covered,total_running_ns=total,intervals=intervals,
        reference_frequency=reference,model='linear_frequency_scaling',
        assumptions='同等工作量、频率线性折算；不估算缓存、IPC或核心架构差异；缺频点不折算')


def ramp_effect(context,start,end,reference=None):
    """An observed low-to-high ramp, excluding explicit capped intervals."""
    points=context.get('cpu_frequency_intervals') or []
    runs=context.get('target_running_intervals') or []
    reference=reference or context.get('max_observed_cpu_frequency')
    if not valid_frequency(reference):return None
    eligible=[];rises=[]
    caps=context.get('cpu_frequency_limit_intervals') or []
    for cpu in {row.get('cpu') for row in runs}:
        own=sorted((row for row in points if row.get('cpu')==cpu and row['end_ns']>start and row['start_ns']<end and valid_frequency(row.get('frequency'))),
                   key=lambda row:row['start_ns'])
        if len(own)<2:continue
        peak=max(own,key=lambda row:row['frequency'])
        # Require an actual observed increase inside this analysis window.
        if peak['start_ns']<=start or peak['frequency']<=own[0]['frequency']:continue
        before=estimate_savings([row for row in runs if row.get('cpu')==cpu],own,
            peak['frequency'],bounds=(start,peak['start_ns']))
        if not before.get('saved_ns'):continue
        rises.append(dict(cpu=cpu,time_ns=peak['start_ns'],frequency=peak['frequency']))
        for point in own:
            # Counterfactual is immediate maximum for the whole window, not
            # only until the first observed rise (which may stop below max).
            a,b=max(start,point['start_ns']),min(point['end_ns'],end)
            if b<=a or point['frequency']>=reference:continue
            # Unknown cap semantics do not prove throttling. Explicit reduced
            # ceilings, however, belong to the cap branch, not the ramp branch.
            excluded=[(max(a,cap['start_ns']),min(b,cap['end_ns'])) for cap in caps
                      if cap.get('cpu')==cpu and cap.get('max_frequency',reference)<reference and
                      cap['start_ns']<b and cap['end_ns']>a]
            cursor=a
            for left,right in _union(excluded):
                if left>cursor:eligible.append(dict(point,start_ns=cursor,end_ns=left))
                cursor=max(cursor,right)
            if cursor<b:eligible.append(dict(point,start_ns=cursor,end_ns=b))
    estimate=estimate_savings(runs,eligible,reference,bounds=(start,end))
    if estimate['status']!='estimated' or not estimate.get('saved_ns'):return None
    return dict(estimate,rises=rises)
