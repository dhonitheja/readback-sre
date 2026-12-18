import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

from demo_replay import replay, scenario
from verification_api import app, TOKEN
from workload_monitor import Observer, poll


class MonitorTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name) / "test.db"
        self.m = Observer(self.path, "demo")

    def test_persistent_and_deduplicated(self):
        self.m.sample(scenario(True), 0)
        self.m = Observer(self.path, "demo")
        self.m.sample(scenario(True), 5)
        self.assertEqual(self.m.view["active"], 1)
        for stamp in (10, 15, 19):
            self.m.sample(scenario(False), stamp)
            self.assertEqual(self.m.view["active"], 1)
        self.m.sample(scenario(False), 20)
        self.assertEqual(self.m.view["active"], 0)
        self.assertEqual([e["recovered"] for e in self.m.view["incidents"]], [20])

    def test_missing_or_stale_samples_break_recovery(self):
        self.m.sample(scenario(True), 0)
        for t in (5, 10, 45, 50):
            self.m.sample(scenario(False), t)
        self.m.sample([], 55)
        self.m.sample(scenario(False), 60)
        self.m.sample(scenario(False), 65)
        self.assertEqual(self.m.view["active"], 1)
        with patch("workload_monitor.collect", side_effect=ValueError("private")):
            poll(self.m, [])
        self.assertEqual(self.m.view["status"], "Unavailable")
        self.assertEqual(self.m.view["workloads"], [])
        self.m.sample(scenario(False), 70)
        self.assertEqual(self.m.view["active"], 1)

    def test_new_deployment_same_name_does_not_close_incident(self):
        self.m.sample(scenario(True), 0)
        items = scenario(False)
        items[2]["metadata"]["uid"] = "new-uid"
        items[1]["metadata"]["ownerReferences"][0]["uid"] = "new-uid"
        for t in (5, 10, 15):
            self.m.sample(items, t)
        self.assertEqual(self.m.view["active"], 1)

    def test_spike_and_counter_change(self):
        items = scenario(False)
        self.m.sample(items, 0)
        counter = items[0]["status"]["containerStatuses"][0]
        counter["restartCount"] = 2
        self.m.sample(items, 5)
        self.assertEqual(self.m.view["active"], 1)
        self.assertEqual(self.m.view["workloads"][0]["increase"], 2)
        for stamp in (10, 15, 20):
            counter["restartCount"] += 1
            self.m.sample(items, stamp)
        self.assertEqual(self.m.view["active"], 1)

    def test_availability_requires_two_reads(self):
        items = scenario(False)
        items[2]["status"]["availableReplicas"] = 0
        self.m.sample(items, 0)
        self.assertEqual(self.m.view["active"], 0)
        self.m.sample(items, 5)
        self.assertEqual(self.m.view["active"], 1)

    def test_api_authorization_and_stale_view(self):
        client = TestClient(app, base_url="http://127.0.0.1:8767")
        endpoint = "/v1/monitor"
        self.assertEqual(client.get(endpoint).status_code, 401)
        client.headers["Authorization"] = "Bearer " + TOKEN
        self.assertFalse(client.get(endpoint).json()["enabled"])
        self.m.sample(scenario(False), 1)
        with patch.object(app.state, "observer", self.m, create=True):
            response = client.get(endpoint)
            self.assertEqual(response.headers["cache-control"], "no-store")
            self.assertEqual(response.json()["status"], "Stale")
            self.assertEqual(response.json()["workloads"], [])

    def test_offline_demo(self):
        data = replay()
        self.assertEqual([r["verdict"] for r in data["claims"]],
                         ["VERIFIED", "CONTRADICTED", "CONTRADICTED", "NOT_VERIFIABLE"])
        self.assertEqual([r["state"] for r in data["frames"]],
                         ["Failing", "Recovering", "Recovering", "Healthy"])
