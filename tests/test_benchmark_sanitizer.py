import unittest
import json
from benchmark_sanitizer import project_metrics

HEADER="namespace,series,timestamp,value,unit\n"

class SanitizerTests(unittest.TestCase):
    def test_aliases_and_conflicts(self):
        rows,mapping=project_metrics(HEADER+"private_ns,secret_series,private_time,90,percent\nprivate_ns,secret_series,private_time,95,percent\n")
        self.assertEqual(len(rows),2)
        self.assertEqual({r["value"] for r in rows},{90,95})
        self.assertEqual(rows[0]["series"],rows[1]["series"])
        self.assertEqual(rows[0]["timestamp"],rows[1]["timestamp"])
        for secret in ("private_ns","secret_series","private_time"):
            self.assertNotIn(secret,json.dumps(rows))
        self.assertIn(("private_ns","secret_series"),mapping["series"])

    def test_distinct_series(self):
        rows,_=project_metrics(HEADER+"a,cpu,t1,1,cores\nb,cpu,t1,2,cores\n")
        self.assertNotEqual(rows[0]["series"],rows[1]["series"])

    def test_invalid_values(self):
        for value in ("NaN","inf","-inf","credential","1e999"):
            with self.subTest(value=value),self.assertRaises(ValueError):
                project_metrics(HEADER+f"a,b,t,{value},percent\n")

    def test_invalid_units(self):
        with self.assertRaises(ValueError):
            project_metrics(HEADER+"a,b,t,1,secret_token\n")

    def test_invalid_schema(self):
        for raw in ("",HEADER.replace("unit","password"),HEADER+"a,b,t,1,percent,extra\n",HEADER+"a,b,t,1\n"):
            with self.subTest(raw=raw),self.assertRaises(ValueError):
                project_metrics(raw)

    def test_size_limit(self):
        with self.assertRaises(ValueError):
            project_metrics("x"*2000001)

    def test_row_limit(self):
        with self.assertRaises(ValueError):
            project_metrics(HEADER+"a,b,t,1,count\n"*10001)
