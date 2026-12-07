"""Best-effort process memory logs; never retain analysis objects or collect GC."""
import logging
import os
from time import perf_counter

LOG = logging.getLogger('perfsage.memory')


class MemoryObservation:
    def __init__(self, operation, unit=None, *, full=True):
        self.enabled = os.environ.get('PERFSAGE_PERFORMANCE_DIAGNOSTICS') == '1'
        self.operation = operation
        self.unit = unit
        self.started = perf_counter()
        self.previous = None
        self.full = full

    def mark(self, stage):
        if not self.enabled:
            return
        # Observability must not turn an otherwise valid analysis into a failure.
        try:
            import psutil
            process = psutil.Process(os.getpid())
            rss = process.memory_info().rss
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
