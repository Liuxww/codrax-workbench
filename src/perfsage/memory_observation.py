"""Best-effort process memory logs; never retain analysis objects or collect GC."""
import logging
import os
from time import perf_counter, thread_time

LOG = logging.getLogger('perfsage.memory')


class MemoryObservation:
    def __init__(self, operation, unit=None, *, full=True, timing=False):
        self.enabled = timing or os.environ.get('PERFSAGE_PERFORMANCE_DIAGNOSTICS') == '1'
        self.operation = operation
        self.unit = unit
        self.started = perf_counter()
        self.previous = None
        self.full = full
        self.timing = timing
        if timing:
            self.last_wall = self.started
            self.last_cpu = thread_time()
            self.last_io = None
            self.process = None

    def mark(self, stage):
        if not self.enabled:
            return
        # Observability must not turn an otherwise valid analysis into a failure.
        try:
            import psutil
            if self.timing:
                if self.process is None:
                    self.process = psutil.Process(os.getpid())
                process = self.process
            else:
                process = psutil.Process(os.getpid())
            rss = process.memory_info().rss
            if self.timing:
                # Same-thread phase boundaries. Concurrent workers share RSS and
                # process IO, so neither metric is additive across workers.
                now, cpu = perf_counter(), thread_time()
                io = None
                if hasattr(process, 'io_counters'):
                    try:
                        io = process.io_counters()
                    except (psutil.Error, OSError, NotImplementedError):
                        pass
                read = written = None
                if io is not None and self.last_io is not None:
                    read = io.read_bytes - self.last_io.read_bytes
                    written = io.write_bytes - self.last_io.write_bytes
                LOG.warning('stage_resource operation=%s unit=%s phase=%s pid=%s wall_s=%.6f '
                            'thread_cpu_s=%.6f rss_bytes=%d rss_delta_bytes=%s '
                            'process_read_bytes=%s process_write_bytes=%s',
                            self.operation, self.unit, stage, process.pid, now - self.last_wall,
                            cpu - self.last_cpu, rss, None if self.previous is None else rss - self.previous,
                            read, written)
                self.last_wall, self.last_cpu, self.last_io, self.previous = now, cpu, io, rss
                return
            uss = None
            if self.full:
                try:
                    uss = process.memory_full_info().uss
                except (psutil.Error, AttributeError, NotImplementedError):
                    pass
            delta = None if self.previous is None else rss - self.previous
            self.previous = rss
            LOG.warning('memory_stage operation=%s unit=%s stage=%s pid=%s '
                        'scope=process elapsed_ms=%.3f rss_bytes=%s rss_delta_bytes=%s uss_bytes=%s uss_sampling=%s',
                        self.operation, self.unit, stage, process.pid,
                        (perf_counter() - self.started) * 1000, rss, delta, uss,
                        'full' if self.full else 'rss_only')
        except Exception:
            # An unavailable measurement is never reported as zero occupancy.
            try:
                LOG.warning('memory_stage operation=%s unit=%s stage=%s pid=%s '
                            'scope=process memory_sample=unavailable',
                            self.operation, self.unit, stage, os.getpid())
            except Exception:
                pass
