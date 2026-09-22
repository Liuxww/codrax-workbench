"""Observe long-running tasks without pretending a thread can be terminated."""
import logging
import os
import sys
import threading
import time

from .provider_progress import locations, current_frames

LOGGER = logging.getLogger('perfsage.pipeline')


class TaskWatchdog:
    def __init__(self, task_id, interval=15, stall_seconds=120):
        self.task_id, self.interval, self.stall_seconds = task_id, interval, stall_seconds
        self.lock = threading.Lock()
        self.stop = threading.Event()
        self.started = self.changed = time.monotonic()
        self.phase = 'loading_context'
        self.last_checkpoint = 'none'
        self.last_warning = self.started

    def update(self, phase, *, checkpoint=None):
        with self.lock:
            self.phase = phase
            if checkpoint is not None:
                self.last_checkpoint = checkpoint
            self.changed = time.monotonic()

    def emit(self):
        now = time.monotonic()
        with self.lock:
            phase, checkpoint = self.phase, self.last_checkpoint
            idle = now-self.changed
            stalled = idle >= self.stall_seconds and now-self.last_warning >= self.stall_seconds
            if stalled:
                self.last_warning = now
        frames = current_frames()
        owner_stack = locations(frames.get(self.owner))
        LOGGER.info('stage=case_task event=heartbeat task_id=%s phase=%s elapsed_s=%.1f '
                    'since_last_progress_s=%.1f last_checkpoint=%s waiting_at=%s meaning=alive_not_proof_of_progress',
                    self.task_id, phase, now-self.started, idle, checkpoint, owner_stack)
        if stalled:
            # No locals, arguments, source lines or payloads are dumped.
            stacks = {thread.name+':'+str(thread.ident): locations(frames.get(thread.ident))
                      for thread in threading.enumerate()
                      if thread.ident == self.owner or thread.name.startswith('perfsage-')}
            LOGGER.warning('stage=case_task status=stalled task_id=%s pid=%d phase=%s '
                           'since_last_progress_s=%.1f thread_stacks=%s '
                           'action=inspect_blocked_call_or_computation_not_automatically_terminated',
                           self.task_id, os.getpid(), phase, idle, stacks)
        del frames

    def __enter__(self):
        self.owner = threading.get_ident()
        def run():
            while not self.stop.wait(self.interval):
                self.emit()
        self.worker = threading.Thread(target=run, daemon=True, name='perfsage-task-watchdog')
        self.worker.start()
        return self

    def __exit__(self, *exc):
        self.stop.set()
        self.worker.join(timeout=1)
