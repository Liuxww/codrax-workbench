import tempfile
import unittest
from pathlib import Path

from perfsage.solution_cache import SolutionCache


class SolutionCacheTest(unittest.TestCase):
    def test_round_trip_is_keyed_by_canonical_payload(self):
        with tempfile.TemporaryDirectory() as directory:
            cache = SolutionCache(Path(directory) / "cache.json")
            key = cache.fingerprint({"b": 2, "a": 1})
            self.assertEqual(key, cache.fingerprint({"a": 1, "b": 2}))
            cache.put(key, {"status": "READY"})
            self.assertEqual("READY", cache.get(key)["status"])


if __name__ == "__main__":
    unittest.main()
