"""Bounded pure root calculations; publication and budgets remain in the parent."""
from collections import OrderedDict
from concurrent.futures import ThreadPoolExecutor, wait, FIRST_COMPLETED
from dataclasses import dataclass
from contextlib import contextmanager
from pathlib import Path
from threading import Lock, local


def window_input(observation):
    """Exclude presentation/resume payloads, retain every analytical fact."""
    result=observation.get('result') or {}
    return dict(observation,result={key:value for key,value in result.items()
                                   if key not in ('frame_trace','frame_trace_window','frame_timeline','continuation')})


def evaluate(kind,observation,baseline,constraints,policy):
    if kind=='pair':
        from ..analysis.paired import investigate_pair
        return investigate_pair(observation,baseline,constraints=constraints,policy=policy)
    from ..analysis.pipeline import observation_hypotheses
    return observation_hypotheses(observation,constraints,policy)


@dataclass
class InvestigationJob:
    observation: dict
    constraints: dict
    policy: dict
    baseline: object = None
    kind: str = 'root'
    compute: object = None

    def __call__(self):
        return self.compute() if self.compute is not None else evaluate(
            self.kind,self.observation,self.baseline,self.constraints,self.policy)

    def payload(self):
        return (self.kind,window_input(self.observation),
                window_input(self.baseline) if self.baseline is not None else None,
                self.constraints,self.policy)


def evaluate_source(payloads,cancel_path):
    def check():
        if cancel_path and Path(cancel_path).exists():
            raise RuntimeError('root investigation cancellation requested')
    if payloads and all(payload[0]=='root' for payload in payloads):
        from ..analysis.pipeline import observation_hypotheses_many
        return observation_hypotheses_many(
            [(observation,constraints,policy) for _,observation,_,constraints,policy in payloads],check)
    if payloads and all(payload[0]=='pair' for payload in payloads):
        first=payloads[0]
        if all(payload[3]==first[3] and payload[4]==first[4] for payload in payloads):
            from ..analysis.paired import investigate_pairs
            return investigate_pairs([(observation,baseline) for _,observation,baseline,_,_ in payloads],
                constraints=first[3],policy=first[4],check=check)
    results=[]
    for payload in payloads:
        check()
        results.append(evaluate(*payload))
    return results


class InvestigationRuntime:
    def __init__(self,workers,check=lambda:None,cancel_path=None,executor=None):
        self.workers=max(1,int(workers));self.check=check;self.cancel_path=cancel_path;self.pool=executor
        self.owns_pool=executor is None
        # Case executions borrow one run-owned pool concurrently, so the slot
        # budget belongs to each borrowing execution, not to the shared
        # instance.  Pool creation is claimed once for the same reason.
        self._capacity_state=local()
        self._pool_lock=Lock()

    @property
    def _capacity(self):
        return getattr(self._capacity_state,'value',self.workers)

    @contextmanager
    def capacity(self,workers):
        """Reuse the run-owned pool without exceeding this execution's slots."""
        previous=self._capacity
        self._capacity_state.value=min(self.workers,max(1,int(workers)))
        try:yield self
        finally:self._capacity_state.value=previous

    def _ensure_pool(self):
        pool=self.pool
        if pool is not None:return pool
        with self._pool_lock:
            if self.pool is None:
                self.pool=ThreadPoolExecutor(max_workers=self.workers,thread_name_prefix='root-investigation')
            return self.pool

    def __enter__(self):return self

    def __exit__(self,*_):
        if self.pool is not None and self.owns_pool:self.pool.shutdown(wait=True)

    def compute_many(self,jobs):
        jobs=list(jobs);groups=OrderedDict()
        for position,job in enumerate(jobs):
            groups.setdefault(job.observation['source_id'],[]).append((position,job))
        # Borrow bounded, immutable facts in this process. Native calculations
        # release the GIL; publication and investigation budgets stay here.
        # Each invocation owns its derived caches, not another Trace copy.
        batches=[members[offset:offset+8] for members in groups.values()
                 for offset in range(0,len(members),8)]
        if self._capacity==1 or len(batches)<2:
            if any(job.compute is not None for job in jobs):
                for job in jobs:
                    self.check();yield job()
                return
            results=[None]*len(jobs)
            for members in batches:
                for _,job in members:self.check()
                values=evaluate_source([job.payload() for _,job in members],self.cancel_path)
                self.check()
                for (position,_),value in zip(members,values):results[position]=value
            yield from results
            return
        pool=self._ensure_pool()
        pending=[];iterator=iter(batches);results=[None]*len(jobs)
        def submit():
            self.check()
            try:members=next(iterator)
            except StopIteration:return False
            future=pool.submit(evaluate_source,[job.payload() for _,job in members],self.cancel_path)
            pending.append((members,future));return True
        try:
            for _ in range(self._capacity):
                if not submit():break
            while pending:
                self.check()
                done,_=wait([future for _,future in pending],timeout=.1,return_when=FIRST_COMPLETED)
                if not done:continue
                completed=[item for item in pending if item[1] in done]
                pending=[item for item in pending if item[1] not in done]
                for members,future in completed:
                    try:values=future.result()
                    except Exception:
                        self.check()
                        raise
                    if len(values)!=len(members):raise ValueError('root calculation result count mismatch')
                    for (position,_),value in zip(members,values):results[position]=value
                    submit()
            self.check()
            yield from results
        finally:
            for _,future in pending:future.cancel()

    def pairs(self,pairs,constraints,policy):
        return self.compute_many(InvestigationJob(target,constraints,policy,baseline,'pair')
                                 for target,baseline in pairs)
