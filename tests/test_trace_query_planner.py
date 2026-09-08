import unittest

from perfsage.frame_data import CauseAggregate
from perfsage.trace_query_planner import TraceQueryPlanner


def candidate(category, context):
    return CauseAggregate("trace::frame", "ROOT", 1, "cause", category, ["rule_confirmed"], "frame", "trace::frame", 1, 1, 1, 1, 3.0, 3.0, ["trace::frame"], [], context)


class TraceQueryPlannerTest(unittest.TestCase):
    def test_plans_only_missing_facts(self):
        planned = TraceQueryPlanner().plan([candidate("io_blocking", {})])
        self.assertEqual("io_file", planned[0].fact_type)
        self.assertEqual("aggregate", planned[0].operation)

    def test_does_not_requery_existing_fact(self):
        planned = TraceQueryPlanner().plan([candidate("io_blocking", {"io_top_file": {"path": "x"}})])
        self.assertEqual("io_file", planned[0].fact_type)

    def test_measure_inspection_plans_function_aggregate(self):
        planned = TraceQueryPlanner().plan([
            candidate("phase_high_load", {"phase_names": ["UI_Measure"]})
        ], capabilities=["function_aggregate"])
        self.assertEqual(1, len(planned))
        self.assertEqual("function_aggregate", planned[0].fact_type)
        self.assertEqual("measure", planned[0].parameters["within_phase"])

    def test_capability_gate_prevents_unsupported_query(self):
        planned = TraceQueryPlanner().plan(
            [candidate("phase_high_load", {"phase_names": ["UI_Measure"]})],
            capabilities=["io_file"],
        )
        self.assertEqual([], planned)


if __name__ == "__main__":
    unittest.main()
