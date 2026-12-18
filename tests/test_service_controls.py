import hashlib
import json
import os
from pathlib import Path
import sqlite3
import tempfile
import time
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient

import journal_backup
import monitor_delivery as delivery
from benchmark_expanded import fixtures
from demo_replay import scenario
from verification_api import app, TOKEN
from verification_audit import connect, check
from workload_monitor import Observer, publish


class Controls(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name)
        self.users = self.folder/"users"
        self.hooks = self.folder/"hooks"
        self.db = self.folder/"journal"
        self.m = Observer(self.db, "demo")
        env = patch.dict(os.environ, READBACK_USERS_FILE=str(self.users),
                         READBACK_AUDIT_PATH=str(self.db), READBACK_WEBHOOKS_FILE=str(self.hooks))
        env.start()
        self.addCleanup(env.stop)
        self.client = TestClient(app, base_url="http://127.0.0.1:8767")
        self.addCleanup(self.client.close)
        self.key = "x"*43
        self.client.headers["Authorization"] = "Bearer "+self.key
        self.set_role("viewer")
        self.hooks.write_text(json.dumps({"slack":"https://hooks.slack.com/services/test",
            "teams":"https://org.environment.api.powerplatform.com/powerautomate/automations/direct/workflows/a/triggers/b"}))
        connect(self.db).close()

    def set_role(self, role, lifetime=60):
        self.users.write_text(json.dumps({"alice": dict(role=role, expires=int(time.time())+lifetime,
            sha256=hashlib.sha256(self.key.encode()).hexdigest())}))

    def test_expiry_revocation_and_no_fallback(self):
        self.assertEqual(self.client.get("/v1/monitor").status_code, 200)
        self.assertEqual(self.client.get("/v1/monitor",headers={"Authorization":"Bearer "+TOKEN}).status_code, 401)
        self.set_role("operator", -1)
        self.assertEqual(self.client.get("/v1/monitor").status_code, 401)
        self.users.unlink()
        self.assertEqual(self.client.get("/v1/monitor").status_code, 503)

    def test_role_separation_and_actor(self):
        for endpoint in ("verify","inspect/live","ai/preview","incidents"):
            self.assertEqual(self.client.post("/v1/"+endpoint,json={}).status_code, 403)
        self.set_role("analyst")
        doc = {"projection":json.loads(fixtures()[0]), "claims":[
            dict(source="metrics",entity="series_1", timestamp="time_1",unit="percent",expected=80)]}
        self.assertEqual(self.client.post("/v1/verify",json=doc).status_code, 200)
        self.assertEqual(self.client.post("/v1/incidents",json={}).status_code, 403)
        self.set_role("operator")
        self.assertEqual(self.client.post("/v1/ai/generate",json={}).status_code, 403)
        self.set_role("provider")
        self.assertEqual(self.client.post("/v1/incidents",json={}).status_code, 403)
        with self.connection() as db:
            record = db.execute("SELECT record FROM audit").fetchone()[0]
            self.assertEqual(json.loads(record)["actor"], {"user":"alice","role":"analyst"})
            self.assertNotIn(self.key,record)
            self.assertEqual(check(db)[0],1)

    def connection(self):
        from contextlib import closing
        return closing(sqlite3.connect(self.db))

    def transition(self):
        for t in (0, 5, 10, 15):
            self.m.sample(scenario(t==0),t)

    @patch("monitor_delivery.send")
    def test_order_retry_and_no_duplicates(self,send):
        self.transition()
        send.side_effect = TimeoutError()
        delivery.deliver(self.db)
        delivery.deliver(self.db)
        self.assertEqual(send.call_count,2)
        with self.connection() as db:
            db.execute("UPDATE delivery SET due=0")
            db.commit()
        send.side_effect = None
        for _ in range(3):
            delivery.deliver(self.db)
        self.assertEqual(send.call_count,6)
        self.assertEqual([c.args[2].split()[-1] for c in send.call_args_list],
                         ["Opened"]*4+["Recovered"]*2)
        publish(self.m)
        self.assertEqual(self.m.view["pending"],0)

    @patch("monitor_delivery.http.client.HTTPSConnection")
    def test_reject_redirect_and_invalid_url(self,conn):
        conn.return_value.getresponse.return_value.status = 302
        with self.assertRaises(RuntimeError):
            delivery.send("slack",delivery.endpoints()["slack"],"test")
        self.assertEqual(conn.call_count,1)
        self.hooks.write_text('{"slack":"https://hooks.slack.com.invalid/services/test"}')
        with self.assertRaises(ValueError):
            delivery.endpoints()
        with self.assertLogs(level="ERROR"):
            self.m.sample(scenario(True),0)
        publish(self.m)
        self.assertTrue(self.m.view["invalidHooks"])
        self.assertEqual(self.m.view["active"],1)

    def test_verified_backup_retention_and_restore(self):
        self.hooks.write_text("{}")
        self.transition()
        self.m.sample(scenario(True),20)
        backup = journal_backup.maintain(self.db,self.folder/"copies")
        with self.connection() as db:
            self.assertEqual(db.execute("SELECT count(*) FROM monitor_events").fetchone()[0],1)
            self.assertIsNone(db.execute("SELECT recovered FROM monitor_events").fetchone()[0])
        restore = self.folder/"restore"
        journal_backup.snapshot(backup,restore)
        with self.assertRaises(ValueError):
            journal_backup.snapshot(backup,restore)
        with sqlite3.connect(restore) as db:
            self.assertEqual(db.execute("SELECT count(*) FROM monitor_events").fetchone()[0],2)
        db.close()
        with self.connection() as db:
            db.execute("INSERT INTO audit VALUES(1,'{}','broken')")
            db.commit()
        with self.assertRaises((RuntimeError,KeyError)):
            journal_backup.snapshot(self.db,self.folder/"bad")
        self.assertFalse((self.folder/"bad").exists())
