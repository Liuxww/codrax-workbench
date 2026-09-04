import unittest

from perfsage.trace_context import TraceQuery, TraceQueryResult, execute_deduplicated_batch


class Provider:
    def __init__(self):
        self.calls = []

    def capabilities(self):
        return ["io"]

    def query_batch(self, queries):
        self.calls.append(list(queries))
        return [TraceQueryResult(item.query_id, "empty") for item in queries]


class TraceContextTest(unittest.TestCase):
    def test_deduplicates_one_batch_and_restores_query_ids(self):
        provider = Provider()
        first = TraceQuery("q1", {"trace_path_id": "t", "function_name": "f"}, "io", "aggregate", {"by": "path"})
        second = TraceQuery("q2", {"trace_path_id": "t", "function_name": "f"}, "io", "aggregate", {"by": "path"})
        result = execute_deduplicated_batch(provider, [first, second])
        self.assertEqual(1, len(provider.calls[0]))
        self.assertEqual(["q1", "q2"], [item.query_id for item in result])
        self.assertTrue(all(item.status == "empty" for item in result))

    def test_rejects_executable_query(self):
        with self.assertRaises(ValueError):
            TraceQuery("q", {"trace_path_id": "t", "function_name": "f"}, "io", "filter", {"where": "eval(x)"})


if __name__ == "__main__":
    unittest.main()
