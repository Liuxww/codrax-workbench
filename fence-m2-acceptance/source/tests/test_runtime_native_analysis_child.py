"""Actual task facade -> native kernel -> referenced artifact delivery."""
from dataclasses import asdict
from io import BytesIO
import json
from pathlib import Path
import sys
import pytest

from perfsage.runtime.artifacts import LocalArtifactStore
from perfsage.runtime.contracts import ResourceDemand,WorkUnit,encode
from perfsage.runtime.database import SQLiteDatabase
from perfsage.runtime.process_executor import ProcessWorkExecutor
from perfsage.runtime.node_workspace import NodeAnalysisCommand,namespace
from perfsage.runtime.repository import DurableTaskRepository
from perfsage.runtime.workflow import PublicationService,WorkerActivity
from perfsage.workbench.processes import ProcessTree
from perfsage.vnext import tasks


TRACE='''# tracer: nop
swapper-0 (    0) [000] d..2 1.000000: sched_switch: prev_comm=swapper prev_pid=0 prev_prio=120 prev_state=R ==> next_comm=com.demo.app next_pid=10 next_prio=120
com.demo.app-10 (   10) [000] .... 1.000001: tracing_mark_write: B|10|Choreographer#doFrame 1234
com.demo.app-10 (   10) [000] .... 1.000002: tracing_mark_write: B|10|expensiveWork
com.demo.app-10 (   10) [000] .... 1.060000: tracing_mark_write: E|10
com.demo.app-10 (   10) [000] .... 1.060001: tracing_mark_write: E|10
com.demo.app-10 (   10) [000] d..2 1.060002: sched_switch: prev_comm=com.demo.app prev_pid=10 prev_prio=120 prev_state=S ==> next_comm=swapper next_pid=0 next_prio=120
'''
