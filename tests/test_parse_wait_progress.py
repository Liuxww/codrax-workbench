"""A slow parser stays observable without pretending another source completed."""
from concurrent.futures import Future
from time import perf_counter
import json

from perfsage.vnext import engine, tasks
from perfsage.vnext.run_pipeline import AnalysisContext
