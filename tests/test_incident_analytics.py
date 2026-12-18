import os
from pathlib import Path
import sqlite3
import tempfile
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient

from demo_replay import scenario
from incident_analytics import read, severity
from verification_api import app, TOKEN
from workload_monitor import Observer


class IncidentAnalytics(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.m = Observer(Path(tmp.name)/"history.db","a")
        self.start = 20000*86400
        self.client = TestClient(app,base_url="http://127.0.0.1:8767")
        self.addCleanup(self.client.close)
        self.enterContext(patch.object(app.state,"observer",self.m,create=True))
        self.enterContext(patch.dict(os.environ,READBACK_WEBHOOKS_FILE=""))
        del os.environ["READBACK_WEBHOOKS_FILE"]
        self.endpoint = "/v1/monitor/analytics"
        self.headers = {"Authorization":"Bearer "+TOKEN}

    def cycle(self, t):
        self.m.sample(scenario(True),t)
        for step in (366,371,376):
            self.m.sample(scenario(False), t+step)

    def test_scope_period_and_open_exclusion(self):
        t = self.start
        self.cycle(t-1)
        self.cycle(t+500)
        self.m.sample(scenario(True),t+900)
        other = Observer(self.m.path,"b")
        other.sample(scenario(True),t+1000)
        with patch("incident_analytics.time.time",return_value=t+6*86400+5):
            week = read(self.m)
            self.assertEqual(week["counts"], [2,0,0,0,0,0,0])
            self.assertEqual(week["mttr"],376)
            self.assertEqual(week["affected"],1)
            self.assertEqual(week["recovered"],1)
            self.assertEqual(read(self.m,30)["opened"],3)
            self.assertIsNone(read(other)["mttr"])
            self.assertIsNone(read(other,key=1))
            self.assertIsNone(read(self.m,key=3)["after"])

    def test_over_fifty(self):
        for i in range(51):
            self.cycle(self.start+i*400)
        self.assertEqual(len(self.m.view["incidents"]),50)
        with patch("incident_analytics.time.time",return_value=self.start+86400):
            self.assertEqual(read(self.m)["recovered"],51)

    def test_access_and_detail(self):
        self.cycle(self.start)
        self.assertEqual(self.client.get(self.endpoint).status_code,401)
        self.client.headers.update(self.headers)
        for q in ("days=2","days=7&id=1","id=0","id=1&id=1","id=-1","scope=b"):
            self.assertEqual(self.client.get(self.endpoint+"?"+q).status_code,422)
        self.assertEqual(self.client.get(self.endpoint+"?id=55").status_code,404)
        res = self.client.get(self.endpoint+"?id=1")
        self.assertEqual(res.headers["cache-control"],"no-store")
        e = res.json()
        self.assertEqual(e["severity"],"Critical")
        self.assertEqual(e["before"]["available"],0)
        self.assertEqual(e["after"]["available"],1)
        self.assertNotIn("command",e["before"])
        with sqlite3.connect(self.m.path) as db:
            db.execute("UPDATE monitor_events SET uid='wrong'")
        db.close()
        self.assertEqual(self.client.get(self.endpoint+"?id=1").status_code,503)

    def test_unknown_is_not_critical(self):
        self.assertEqual(severity(None,1),"Unknown")
        self.assertEqual(severity(0,0),"Unknown")
        self.assertEqual(severity(1,2),"Degraded")
        self.assertEqual(severity(2,2),"Warning")

    def test_changes_survive_reopen_and_keep_identities(self):
        for t, count in [(0,1),(10,1),(15,5),(20,5),(25,5)]:
            self.m.sample(scenario(True,count), t)
        self.m = Observer(self.m.path,"a")
        for t in (30,35,40):
            self.m.sample(scenario(False),t)
        record = read(self.m,key=1)
        points = record["timeline"]
        self.assertEqual([p["stamp"] for p in points],[0,15,20,30,40])
        self.assertEqual(points[0]["counters"],{"pod-1/web":1})
        self.assertEqual(points[1]["counters"],{"pod-1/web":5})
        self.assertEqual(points[-1]["counters"],{"pod-2/web":0})
        self.assertEqual(points[-1]["state"],"Healthy")
        self.assertNotIn("command",str(points))

    def test_history_before_upgrade(self):
        self.cycle(self.start)
        with sqlite3.connect(self.m.path) as db:
            db.execute("DROP TRIGGER prune_monitor_changes")
            db.execute("DROP TABLE monitor_changes")
        db.close()
        self.assertEqual(read(self.m,key=1)["timeline"],[])
        self.m.sample(scenario(False),self.start+385)
        self.assertEqual(read(self.m,key=1)["timeline"],[])

    def test_retention_cascades(self):
        for i in range(60):
            self.m.sample(scenario(True,i),self.start+i)
        record = read(self.m,key=1)
        self.assertEqual(len(record["timeline"]),50)
        self.assertEqual(record["timeline"][0]["ordinal"],11)
        self.assertEqual(record["before"]["counters"],{"pod-1/web":0})
        with sqlite3.connect(self.m.path) as db:
            db.execute("DELETE FROM monitor_events")
            self.assertEqual(db.execute("SELECT count(*) FROM monitor_changes").fetchone()[0],0)
        db.close()
