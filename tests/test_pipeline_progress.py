import logging
import threading
import unittest

from perfsage.diagnostics import PipelineDiagnostics, LOGGER_NAME


class ProgressTest(unittest.TestCase):
    def test_heartbeat_is_visible_and_stops_after_exception(self):
        received = threading.Event()
        messages = []

        class Handler(logging.Handler):
            def emit(self, record):
                messages.append(record.getMessage())
                if 'heartbeat' in record.getMessage():
                    received.set()

        diag = PipelineDiagnostics()
        logger = logging.getLogger(LOGGER_NAME)
        handler = Handler()
        logger.addHandler(handler)
        try:
            with self.assertRaises(ValueError):
                with diag.monitor(0.01):
                    diag.event('llm_call', 'started', frame_key='SECRET_FRAME')
                    self.assertTrue(received.wait(1))
                    raise ValueError('SECRET_ERROR')
            self.assertFalse(any('SECRET' in message for message in messages))
            self.assertEqual('failed', diag.events[-1]['status'])
            self.assertFalse(any(t.name == 'perfsage-progress' for t in threading.enumerate()))
        finally:
            logger.removeHandler(handler)
