import unittest
from synthetic_benchmark import run

class SyntheticBenchmarkTests(unittest.TestCase):
    def test_end_to_end(self):
        result = run()
        self.assertEqual(result["total"], 16)
        self.assertEqual(result["passed"], 16, result["rows"])

    def test_reproducible(self):
        self.assertEqual(run(), run())
