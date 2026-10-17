import json
import unittest



def row(frame, app, test, atom, cause, impact, source="codrax_validated"):
    return {
        "trace_path_id": "trace-1",
        "function_name": frame,
        "matched_trace_path_id": "base-1",
        "matched_function_name": "base-" + frame,
        "app_name": app,
        "test_scene_name": test,
        "atom_scene_operation": atom,
        "function_cost": 30,
        "matched_function_cost": 15,
        "matched_status": "基线未丢帧",
        "codrax_cause_1": cause,
        "root_cause_id_1": "ROOT-IO",
        "perfsage_category_1": "io_blocking",
        "evidence_1": "频繁IO打断（影响时差%sms）" % impact,
        "codrax_impact_ms_1": impact,
        "cause_source_1": source,
    }




if __name__ == "__main__":
    unittest.main()
