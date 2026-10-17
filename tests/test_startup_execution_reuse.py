"""Source-owned indexes, bounded concurrency and ordered startup projection."""
from pathlib import Path
from copy import deepcopy
from threading import Barrier, Lock,Event
from types import SimpleNamespace

from test_startup_wait_analysis import fixture








