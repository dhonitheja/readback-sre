import unittest
from benchmark_evidence import packages, verify_package

class EvidenceTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.rows=packages()

    def test_packages(self):
        self.assertEqual(len(self.rows),16)
        self.assertEqual(len({r["id"] for r in self.rows}),16)
        for row in self.rows:
            p=verify_package(row)
            self.assertEqual(set(p),{"schema","claim","evidence"})
            self.assertNotIn("verdict",p)
            self.assertNotIn("expected_verdict",p)

    def test_tampering(self):
        row=dict(self.rows[0])
        row["payload"]+=b" "
        with self.assertRaises(ValueError):
            verify_package(row)

    def test_conflicts(self):
        for row in self.rows:
            p=verify_package(row)
            if p["claim"]["predicate"]=="sample_equals":
                values={r["value"] for r in p["evidence"]["metrics"] if r["timestamp"]=="t2"}
                self.assertEqual(values,{"90","95"})
            if p["claim"]["predicate"]=="display_status":
                self.assertEqual({r["status"] for r in p["evidence"]["statuses"]},{"Running","Pending"})

    def test_resource_fields(self):
        for row in self.rows:
            for r in verify_package(row)["evidence"].get("resources",[]):
                self.assertIn(r["kind"],{"Pod","Service","Deployment","ReplicaSet"})
                self.assertEqual(set(r),{"kind","name","namespace","uid","labels","owners","selector"})
                self.assertLessEqual(set(r["labels"]),{"app"})
                self.assertLessEqual(set(r["selector"]),{"app"})
