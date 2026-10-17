import json
import unittest
import tempfile
import threading
import time
from pathlib import Path
from unittest.mock import patch



def frame(function_name, app, impact=10.0, source="codrax_validated"):
    return {
        "trace_path_id": "trace-" + app,
        "function_name": function_name,
        "matched_trace_path_id": "base-" + app,
        "matched_function_name": "base-" + function_name,
        "app_name": app,
        "test_scene_name": "滑动",
        "atom_scene_operation": "列表滑动",
        "function_cost": 20.0,
        "matched_function_cost": 12.0,
        "matched_status": "基线未丢帧",
        "codrax_cause_1": "RenderThread线程IO阻塞",
        "root_cause_id_1": "ROOT-IO",
        "perfsage_category_1": "io_blocking",
        "evidence_1": "RenderThread频繁IO打断（影响时差10ms）",
        "codrax_impact_ms_1": impact,
        "cause_source_1": source,
    }




if __name__ == "__main__":
    unittest.main()
