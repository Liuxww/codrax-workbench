"""Completion-driven compute admission, ordered publication, separate residency."""
from concurrent.futures import ThreadPoolExecutor, wait, Future
from contextlib import contextmanager
from threading import Condition, Thread
import logging
import sys
from time import monotonic
from time import sleep
from .source_lifecycle import SourceCapacityError

LOG=logging.getLogger('perfsage.vnext')


def completion_future(computed):
    """Flatten a transferred writer future without blocking a compute thread."""
    result=Future()
    # Drain owns cleanup even if admission is cancelled after the handoff.
    result.set_running_or_notify_cancel()
    def transfer(source):
        try:
            value=source.result()
            if isinstance(value,Future):value.add_done_callback(transfer)
            else:result.set_result(value)
        except BaseException as error:result.set_exception(error)
    computed.add_done_callback(transfer)
    return result


def _cleanup_failure(errors,phase,action,run_id,job=None):
    """Attempt each owned cleanup, retaining the first cause and all diagnostics."""
    try:
        action()
        return True
    except BaseException as error:
        unit=(job.get('request',{}).get('unit_identity',job.get('id')) if job else None)
        errors.append((phase,unit,error))
        try:
            LOG.error('stage=case_cleanup phase=%s run_id=%s unit=%s error_type=%s reason=%s',
                phase,run_id,unit,type(error).__name__,error,exc_info=True)
        except Exception:pass  # A diagnostic sink must not interrupt other cleanup.
        return False


def _raise_cleanup(errors,primary):
    if not errors:return
    retained=primary if primary is not None and not isinstance(primary,GeneratorExit) else errors[0][2]
    # Keep the caller/compute exception, even on Python 3.8 without add_note.
    try:
        retained.cleanup_failures=tuple(dict(phase=phase,unit=unit,
            error_type=type(error).__name__,reason=str(error)) for phase,unit,error in errors)
    except Exception:pass
    if retained is not primary:raise retained


def resident_batch_bytes(sources, byte_capacity):
    """Check known case residency before any acquisition or inventory pass."""
    owned=[row for row in sources if row.get('acquisition_ref')]
    if byte_capacity is None or not owned:return 0
    # Estimate each unknown Trace at 250 MiB so it does not monopolize the
    # residency window. The download ledger still charges actual byte growth.
    weight=sum(int(row.get('size_bytes') or 250*1024*1024) for row in owned)
    if weight>byte_capacity:raise SourceCapacityError('case raw inputs exceed resident storage budget')
    return weight


@contextmanager
def prepared_batches(jobs, capacity, prepare, release, check, *, parallel=True,
                     byte_capacity=None, can_admit=None, max_job_slots=None,
                     ready=lambda job:True,retire=lambda job:None,run_id=None,ready_bypass=True,
                     completion_slots=None,slot_limit=None,memory_status=lambda:{},ordered=True,
                     minimum_slots=None,deferred_completion=False,ordered_followup=False,ready_slots=False,
                     input_prepare=None,input_workers=8,completion_slot_limit=8,
                     prepared_weight=None, discard_input=None, share_pending=False,
                     prepared_savings=None):
    """Bound compute/completion overlap; retain raw bytes until ordered release.

    Phased callers receive an idempotent callback after native computation.
    Completion retains its own CPU allowance and a bounded residency window.
    Ordered follow-up callers reserve execution room for an unready head even
    when already-ready later units are allowed to compute first.
    input_prepare(job) optionally runs on a separately bounded IO pool before
    a compute grant; prepare then receives its completed value as a fourth
    argument. prepared_savings returns the unused part of the input reservation
    after preparation. The compute callback returns the remaining weight once the
    input is consumed. Downloaded files retain their disk charge until retirement.
    can_admit may return a decision with the memory sample used for diagnostics.
    """
    capacity = max(1, capacity)
    def weight_for(job):
        return (prepared_weight(job) if prepared_weight is not None else
                resident_batch_bytes(job['batch']['sources'],byte_capacity))
    if input_prepare is not None and (not callable(input_prepare) or completion_slots is None):
        raise ValueError('input_prepare requires a callable and phased completion')
    if type(input_workers) is not int or input_workers<1:
        raise ValueError('input_workers must be positive')
    if max_job_slots is not None and (type(max_job_slots) is not int or max_job_slots<1):
        raise ValueError('max_job_slots must be a positive integer')
    if completion_slots is not None and (type(completion_slots) is not int or completion_slots<1):
        raise ValueError('completion_slots must be a positive integer')
    if type(completion_slot_limit) is not int or not 1<=completion_slot_limit<=8:
        raise ValueError('completion_slot_limit must be an integer in 1..8')
    job_limit=capacity if max_job_slots is None else min(capacity,max_job_slots)
    if slot_limit is not None and not callable(slot_limit):
        raise ValueError('slot_limit must be callable')
    if minimum_slots is not None and not callable(minimum_slots):
        raise ValueError('minimum_slots must be callable')
    limits={};minimums={}
    largest=unassigned=unassigned_sources=shared=cases=0
    for job in jobs:
        requested=job_limit if slot_limit is None else slot_limit(job)
        if type(requested) is not int or requested<1:
            raise ValueError('slot_limit must return a positive integer')
        limits[id(job)]=min(job_limit,requested)
        minimum=1 if minimum_slots is None else minimum_slots(job)
        if type(minimum) is not int or minimum<1 or minimum>requested:
            raise ValueError('minimum_slots must return a positive integer within slot_limit')
        width=len(job['batch']['sources'])
        minimums[id(job)]=min(limits[id(job)],minimum,max(1,width))
        largest=max(largest,width)
        ownership=job['batch'].get('ownership')
        if ownership=='unassigned':
            unassigned+=1
            unassigned_sources+=width
        elif ownership=='shared_cases':shared+=1
        elif ownership=='case':cases+=1
    cleanup_errors=[]
    stop_admission=lambda:None
    def cleanup(phase,action,job=None):
        return _cleanup_failure(cleanup_errors,phase,action,run_id,job)
    def release_result(job,result):
        first=len(cleanup_errors)
        if not cleanup('release',lambda:release(result),job):stop_admission()
        if not cleanup('retire',lambda:retire(job),job):stop_admission()
        return cleanup_errors[first:]
    ceiling=min(capacity,sum(limits.values())) if parallel else max(limits.values(),default=0)
    LOG.warning('stage=case_admission status=started run_id=%s capacity=%d parallel=%s max_job_slots=%d jobs=%d '
                'resident_limit=%s input_workers=%d max_sources=%d case_groups=%d shared_groups=%d unassigned_groups=%d '
                'unassigned_sources=%d main_ceiling=%d',
                run_id,capacity,parallel,job_limit,len(jobs),byte_capacity,
                input_workers if input_prepare is not None else 0,largest,cases,shared,unassigned,unassigned_sources,ceiling)
    if not parallel or (capacity == 1 and not deferred_completion):
        def serial():
            remaining=list(jobs)
            while remaining:
                check()
                while True:
                    job=(next((item for item in remaining if ready(item)),None)
                         if not ordered and ready_bypass else remaining[0] if ready(remaining[0]) else None)
                    if job is not None:break
                    check();sleep(.05)
                remaining.remove(job)
                weight_for(job)
                result=(prepare(job,limits[id(job)],lambda:None,input_prepare(job)) if input_prepare is not None else
                        prepare(job,limits[id(job)],lambda:None) if completion_slots is not None else
                        prepare(job,limits[id(job)]))
                if isinstance(result,Future):
                    future=result
                    try:
                        while not future.done():wait([future],timeout=.1);check()
                        result=future.result()
                    except BaseException:
                        primary=sys.exc_info()[1]
                        def drain():
                            value=future.result();release_result(job,value)
                        cleanup('writer_drain',drain,job)
                        _raise_cleanup(cleanup_errors,primary)
                        raise
                try:
                    check();yield job,result
                finally:
                    _raise_cleanup(release_result(job,result),sys.exc_info()[1])
        iterator=serial()
        try:yield iterator
        finally:
            primary=sys.exc_info()[1]
            cleanup('iterator_close',iterator.close)
            _raise_cleanup(cleanup_errors,primary)
        return
    pool=ThreadPoolExecutor(max_workers=capacity,thread_name_prefix='case-prepare')
    input_pool=(ThreadPoolExecutor(max_workers=input_workers,thread_name_prefix='source-prepare')
                if input_prepare is not None else None)
    inputs={};input_submitted=set()
    guard=Condition();pending=[];active={};preparing=set();cursor=0;reserved=0;resident_bytes=0;pending_slots=0
    submitted=set();order={id(job):index for index,job in enumerate(jobs)}
    stopped=False;admission_error=None;failed=False;waiting_completions=0
    def input_completed(_):
        # Never park an IO worker on notification; the owner also polls.
        if guard.acquire(False):
            try:guard.notify_all()
            finally:guard.release()
    def stop_admission():
        nonlocal stopped
        with guard:stopped=True;guard.notify_all()
    peak_slots=0;peak_units=0
    wait_reason=None;wait_started=0.;wait_logged=0.

    def record_wait(reason,observed=None):
        nonlocal wait_reason,wait_started,wait_logged
        now=monotonic()
        if reason==wait_reason:
            if reason is not None and now-wait_logged>=60:
                wait_reserved,wait_resident=reserved,resident_bytes
                if observed is None:
                    guard.release()
                    try:observed=memory_status()
                    finally:guard.acquire()
                LOG.warning('stage=case_admission_wait status=waiting reason=%s elapsed_s=%.6f run_id=%s '
                    'capacity=%d reserved_slots=%d uss_bytes=%s budget_bytes=%s resident_bytes=%d '
                    'available_bytes=%s memory_sample_complete=%s unmeasured_processes=%s root_pid=%s',
                    reason,now-wait_started,run_id,capacity,wait_reserved,observed.get('uss_bytes'),
                    observed.get('budget_bytes'),wait_resident,observed.get('available_bytes'),
                    observed.get('memory_sample_complete'),observed.get('unmeasured_processes'),observed.get('root_pid'))
                wait_logged=now
            return
        if wait_reason is not None:
            LOG.warning('stage=case_admission_wait status=ended reason=%s elapsed_s=%.6f run_id=%s '
                'capacity=%d reserved_slots=%d resident_bytes=%d',wait_reason,now-wait_started,run_id,
                capacity,reserved,resident_bytes)
        wait_reason=reason;wait_started=now;wait_logged=now
        if reason is not None:
            detail=''
            if observed:
                detail=''.join(' %s=%s'%(key,observed.get(key)) for key in
                    ('uss_bytes','budget_bytes','available_bytes','memory_sample_complete','unmeasured_processes','root_pid'))
            LOG.warning('stage=case_admission_wait status=waiting reason=%s run_id=%s '
                'capacity=%d reserved_slots=%d resident_bytes=%d resident_limit=%s%s',
                reason,run_id,capacity,reserved,resident_bytes,byte_capacity,detail)

    def coordinate():
        nonlocal cursor,reserved,resident_bytes,pending_slots,admission_error,peak_slots,peak_units,failed
        try:
            with guard:
                while not stopped:
                    # Flattened completion may still be writing after its
                    # prepare callable has returned. Count the original pool
                    # futures, so queued work cannot reserve the permits a
                    # running callable needs to re-enter frame finalization.
                    preparing.difference_update([future for future in preparing if future.done()])
                    for future in list(active):
                        if future.done():
                            lease=active.pop(future);reserved-=lease['held'];lease['held']=0
                            if not ordered and (future.cancelled() or future.exception() is not None):
                                failed=True
                    input_budget_blocked=False
                    if input_pool is not None and not failed:
                        for index,(future,_) in inputs.items():
                            if future.done() and (future.cancelled() or future.exception() is not None):
                                future.result()  # Surface preparation failure before ordered tool waits.
                        # A ready unit is blocked on tree USS. Retry its grant
                        # before starting reads that would consume more headroom.
                        waiting=([] if wait_reason=='memory_headroom' else
                                 [i for i in range(cursor,len(jobs)) if i not in input_submitted])
                        raw_ready=[i for i in waiting if ready(jobs[i])]
                        # With bypass disabled, ready successors cannot run to
                        # free this window: the delayed head needs a place too.
                        protect_input=bool(waiting and waiting[0] not in raw_ready and (not ready_bypass or ordered or ordered_followup))
                        room_units=2*input_workers-len(inputs)-int(protect_input)
                        room_threads=input_workers-sum(not f.done() for f,_ in inputs.values())-int(protect_input)
                        # Don't buffer another full Trace batch behind a full
                        # compute lease. Ordered callers need the head reservation
                        # above, even when later reads have already filled the pool.
                        pace_buffers=prepared_weight is not None and ready_slots and ready_bypass and not (ordered or ordered_followup)
                        read_slots=capacity-reserved-sum(limits[id(jobs[i])] for i,(_,w) in inputs.items() if w)
                        for index in raw_ready:
                            if room_units<=0 or room_threads<=0:break
                            weight=weight_for(jobs[index])
                            if pace_buffers and weight:
                                if read_slots<=0:break
                                read_slots-=limits[id(jobs[index])]
                            head_weight=(weight_for(jobs[waiting[0]])
                                         if protect_input else 0)
                            if byte_capacity is not None and resident_bytes+weight+head_weight>byte_capacity:
                                input_budget_blocked=True
                                break
                            future=input_pool.submit(input_prepare,jobs[index])
                            inputs[index]=(future,weight);input_submitted.add(index)
                            future.add_done_callback(input_completed)
                            resident_bytes+=weight;room_units-=1;room_threads-=1
                    while cursor<len(jobs) and reserved<capacity and len(preparing)<capacity and not stopped and not failed:
                        # Completed tool turns re-enter the same CPU budget.
                        # They hold no permits while waiting for ordered tools.
                        if waiting_completions:
                            record_wait('completion_priority');break
                        check()
                        # Ready later units may compute while an earlier raw
                        # transfer is slow. Leave enough room for that earlier
                        # unit: ordered tool admission can otherwise deadlock
                        # when all slots belong to later units waiting for it.
                        # Downloads can finish while can_admit samples memory.
                        # Use one readiness snapshot for selection and grants:
                        # a newly ready predecessor must not consume the chosen
                        # successor's grant midway through this admission.
                        def compute_ready(index):
                            return (index in inputs and inputs[index][0].done()) if input_pool is not None else ready(jobs[index])
                        ready_indices=([index for index in range(cursor,len(jobs))
                                        if index not in submitted and compute_ready(index)]
                                       if ready_slots else None)
                        head_ready=(cursor in ready_indices if ready_slots else compute_ready(cursor))
                        protect_head=not head_ready and (ordered or ordered_followup)
                        if protect_head and len(preparing)>=capacity-1:
                            record_wait('ordered_head');break
                        head_slots=(0 if not protect_head else
                                    minimums[id(jobs[cursor])] if ready_slots else
                                    min(limits[id(jobs[cursor])],max(1,len(jobs[cursor]['batch']['sources']))))
                        room=capacity-reserved-head_slots
                        candidate=(next(iter(ready_indices),None) if ready_slots and ready_bypass else
                                   next((index for index in range(cursor,len(jobs))
                                        if index not in submitted and compute_ready(index)),None)
                                   if ready_bypass else cursor if head_ready else None)
                        if candidate is None:
                            if input_budget_blocked and not inputs:
                                record_wait('resident_storage');break
                            record_wait('source_prepare' if input_pool is not None and
                                        any(ready(jobs[i]) for i in range(cursor,len(jobs)) if i not in submitted)
                                        else 'source_prefetch');break
                        if room<1:
                            record_wait('ordered_head' if protect_head else 'compute_slots');break
                        job=jobs[candidate]
                        # A completed computation can still occupy its prepare
                        # thread while waiting for ordered tools/callbacks.
                        # Compute permits alone cannot protect the missing head.
                        if protect_head and ordered_followup and len(active)>=capacity-1:
                            record_wait('ordered_head');break
                        if completion_slots is not None and not deferred_completion:
                            room=min(room,capacity+job_limit-pending_slots-head_slots)
                            if room<1:
                                record_wait('completion_backpressure');break
                        if room<minimums[id(job)]:
                            record_wait('ordered_head' if protect_head else 'compute_slots');break
                        if can_admit is not None:
                            guard.release()
                            try:admission=can_admit()
                            finally:guard.acquire()
                            if not ordered:
                                failed=failed or any(f.done() and (f.cancelled() or f.exception() is not None) for f in active)
                            if stopped or failed or waiting_completions:break
                            check()
                            allowed,observed=admission if isinstance(admission,tuple) else (admission,None)
                            if not allowed:
                                record_wait('memory_headroom',observed);break
                            # Keep the readiness snapshot. Completion may have
                            # reclaimed or reacquired slots during sampling.
                            room=capacity-reserved-head_slots
                            if completion_slots is not None and not deferred_completion:
                                room=min(room,capacity+job_limit-pending_slots-head_slots)
                            if room<minimums[id(job)]:
                                record_wait('ordered_head' if protect_head else 'compute_slots');break
                        weight=(inputs[candidate][1] if input_pool is not None else
                                weight_for(job))
                        if byte_capacity is not None and input_pool is None:
                            head_weight=(weight_for(jobs[cursor])
                                         if protect_head else 0)
                            if resident_bytes+weight+head_weight>byte_capacity:
                                record_wait('ordered_head' if protect_head else 'resident_storage');break
                        # The final private batch cannot widen its native load
                        # after a prior projection returns its temporary slots.
                        if (input_pool is not None and pace_buffers and share_pending and weight
                                and len(submitted)+1==len(jobs) and not preparing and room<limits[id(job)]):
                            record_wait('completion_backpressure');break
                        record_wait(None)
                        slots=min(room,limits[id(job)],max(1,len(job['batch']['sources'])))
                        if ready_slots:
                            # Guarantee ready units their source-weighted base
                            # before sharing spare permits. Grants are immutable
                            # after admission and never exceed the task lease.
                            grants={};ceilings={};left=room
                            for index in ready_indices:
                                other=jobs[index];key=id(other)
                                base=minimums[key]
                                if base>left:break
                                grants[key]=base;left-=base
                                ceilings[key]=min(limits[key],max(1,len(other['batch']['sources'])))
                            while left:
                                progressed=False
                                for key in grants:
                                    if grants[key]<ceilings[key]:
                                        grants[key]+=1;left-=1;progressed=True
                                        if not left:break
                                if not progressed:break
                            slots=grants[id(job)]
                        if weight and prepared_savings is not None:
                            unused=prepared_savings(inputs[candidate][0].result())
                            resident_bytes-=unused
                            weight-=unused
                        lease={'held':slots,'bytes':weight}
                        def complete_compute(lease=lease,retained=0 if deferred_completion else min(slots,completion_slots or slots)):
                            nonlocal reserved,resident_bytes
                            with guard:
                                returned=max(0,lease['held']-retained)
                                lease['held']-=returned;reserved-=returned
                                if prepared_weight is not None:
                                    resident_bytes-=lease['bytes']
                                    lease['bytes']=0
                                guard.notify_all()
                        @contextmanager
                        def completion_compute(lease=lease,maximum=None,initial=slots,
                                               limit=min(limits[id(job)],completion_slot_limit,max(1,len(job['batch']['sources'])))):
                            nonlocal reserved,waiting_completions,peak_slots
                            granted=0;waiting=True
                            with guard:
                                waiting_completions+=1;guard.notify_all()
                            try:
                                while True:
                                    check()  # Never call authority/DB checks under this lock.
                                    with guard:
                                        # A peer failure stops new admissions. Admitted predecessors
                                        # still need permits to finish before consume can surface it.
                                        if stopped:
                                            raise RuntimeError('completion compute admission stopped')
                                        room=capacity-reserved
                                        if room:
                                            # Once all inputs have been admitted, share returned
                                            # slots on new leases without widening running calls.
                                            ceiling=initial if maximum is None else maximum
                                            if maximum is None and share_pending and cursor==len(jobs):
                                                # consume() can retire a result before the producer
                                                # removes its completed future from active.
                                                live=sum(not peer.done() for peer in active)
                                                ceiling=min(limit,max(initial,capacity//live))
                                            granted=min(ceiling,completion_slot_limit,8,room)
                                            lease['held']+=granted;reserved+=granted
                                            peak_slots=max(peak_slots,reserved)
                                            waiting_completions-=1;waiting=False
                                            guard.notify_all();break
                                        guard.wait(.05)
                                yield granted
                            finally:
                                with guard:
                                    if waiting:waiting_completions-=1
                                    lease['held']-=granted;reserved-=granted
                                    guard.notify_all()
                        complete_compute.reacquire=completion_compute
                        future=(pool.submit(prepare,job,slots,complete_compute,inputs[candidate][0].result())
                                if input_pool is not None else
                                pool.submit(prepare,job,slots,complete_compute) if completion_slots is not None else
                                pool.submit(prepare,job,slots))
                        if input_pool is not None:inputs.pop(candidate)
                        preparing.add(future)
                        if deferred_completion:future=completion_future(future)
                        active[future]=lease;reserved+=slots;pending_slots+=slots
                        if input_pool is None:resident_bytes+=weight
                        peak_slots=max(peak_slots,reserved);peak_units=max(peak_units,len(active))
                        pending.append((job,future,lease,slots));pending.sort(key=lambda item:order[id(item[0])])
                        submitted.add(candidate)
                        while cursor in submitted:cursor+=1
                        guard.notify_all()
                    if cursor<len(jobs) and reserved>=capacity:record_wait('compute_slots')
                    elif cursor<len(jobs) and len(preparing)>=capacity:record_wait('prepare_workers')
                    if (cursor==len(jobs) or failed) and not active:return
                    guard.wait(.05)
        except BaseException as exc:
            with guard:
                admission_error=exc;guard.notify_all()
        finally:record_wait(None)

    owner=Thread(target=coordinate,name='case-admission',daemon=True);owner.start()
    def consume():
        nonlocal resident_bytes,pending_slots,failed
        expected=0
        while True:
            with guard:
                while True:
                    if admission_error is not None:raise admission_error
                    if cursor==len(jobs) and not pending:return
                    if not ordered:
                        failed=failed or any(f.done() and (f.cancelled() or f.exception() is not None)
                                             for _,f,_,_ in pending)
                    if ordered_followup and failed:
                        # An earlier successor can be waiting for a tool turn
                        # owned by the failed/unsubmitted head. Surface a real
                        # completed failure so the caller can abort and drain.
                        selected=next((item for item in pending if item[1].done() and
                                       (item[1].cancelled() or item[1].exception() is not None)),None)
                    elif ordered:
                        selected=(pending[0] if pending and order[id(pending[0][0])]==expected else None)
                    else:
                        # Once a failure is visible, stop admission and drain
                        # predecessors in input order to retain error priority.
                        selected=(pending[0] if failed and pending else
                                  next((item for item in pending if item[1].done()),None))
                    if selected is not None:break
                    guard.wait(.05);check()
                job,future,lease,slots=selected
            while not future.done():
                wait([future],timeout=.1);check()
            result=future.result()
            with guard:pending.remove(selected);expected+=1
            try:
                check();yield job,result
            finally:
                primary=sys.exc_info()[1]
                failures=release_result(job,result)
                if not failures:
                    with guard:
                        resident_bytes-=lease['bytes'];pending_slots-=slots;guard.notify_all()
                _raise_cleanup(failures,primary)
    iterator=consume()
    try:yield iterator
    finally:
        primary=sys.exc_info()[1]
        # Stop admission before closing the suspended consumer: its release may
        # fail, but neither that failure nor a later tail failure can skip drain.
        with guard:stopped=True;guard.notify_all()
        cleanup('iterator_close',iterator.close)
        cleanup('admission_join',owner.join)
        for job,future,_,_ in pending:cleanup('future_cancel',future.cancel,job)
        if input_pool is not None:
            for future,_ in inputs.values():cleanup('input_cancel',future.cancel)
            cleanup('input_shutdown',lambda:input_pool.shutdown(wait=True))
        cleanup('pool_shutdown',lambda:pool.shutdown(wait=True))
        for job,future,_,_ in pending:
            def release_pending(future=future):
                if not future.cancelled() and future.exception() is None:release(future.result())
            cleanup('release',release_pending,job)
            cleanup('retire',lambda job=job:retire(job),job)
        for index in inputs:
            future,_=inputs[index]
            if discard_input is not None and not future.cancelled() and future.exception() is None:
                cleanup('discard_prepared',lambda future=future:discard_input(future.result()),jobs[index])
            cleanup('retire_prepared',lambda index=index:retire(jobs[index]),jobs[index])
        inputs.clear()
        try:
            LOG.warning('stage=case_admission status=finished run_id=%s capacity=%d parallel=%s admitted=%d peak_units=%d peak_reserved_slots=%d',
                        run_id,capacity,parallel,len(submitted),peak_units,peak_slots)
        except Exception:pass
        _raise_cleanup(cleanup_errors,primary)
