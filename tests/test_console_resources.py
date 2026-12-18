import os
import time
import unittest
from unittest.mock import patch
from fastapi.testclient import TestClient
from verification_api import app, TOKEN


class ConsoleResources(unittest.TestCase):
    def setUp(self):
        self.client = TestClient(app, base_url="http://127.0.0.1:8767")
        self.headers = {"Authorization": "Bearer " + TOKEN}
        env = {"READBACK_LIVE_" + k: v for k, v in zip(
            ("KUBECTL", "CONTEXT", "NAMESPACE", "KUBECONFIG"),
            ("/bin/kubectl", "reader", "demo", "/config"))}
        config = patch.dict(os.environ, env)
        config.start()
        self.addCleanup(config.stop)
        collector = patch("live_evidence.collect")
        self.collect = collector.start()
        self.addCleanup(collector.stop)
        self.item = {"kind": "Pod", "metadata": {"namespace": "demo", "name": "api",
                     "uid": "abc", "annotations": {"private": "secret"}},
                     "spec": {"containers": [{"name": "web", "env": ["private"]}]}}
        self.collect.return_value = ([self.item], time.time(), time.time())

    def test_authorization_before_collection(self):
        self.assertEqual(self.client.get("/v1/resources").status_code, 401)
        self.assertEqual(self.client.get("/v1/resources", headers={**self.headers, "host": "invalid"}).status_code, 403)
        self.assertEqual(self.client.get("/v1/resources?context=admin", headers=self.headers).status_code, 422)
        self.collect.assert_not_called()

    def test_minimal_fields(self):
        response = self.client.get("/v1/resources", headers=self.headers)
        self.assertEqual(response.headers["cache-control"], "no-store")
        self.assertEqual(response.json()["resources"], [{"resource": {"kind": "Pod",
            "name": "api", "uid": "abc", "namespace": "demo"}, "containers": ["web"]}])
        self.collect.assert_called_once_with("/bin/kubectl", "reader", "demo", "/config", structured_only=True)

    def test_namespace_and_uid(self):
        for key in ("namespace", "uid"):
            with patch.dict(self.item["metadata"], {key: "wrong" if key == "namespace" else None}):
                self.assertEqual(self.client.get("/v1/resources", headers=self.headers).status_code, 503)

    def test_redacted_failure_and_recovery(self):
        self.collect.side_effect = RuntimeError("private")
        response = self.client.get("/v1/resources", headers=self.headers)
        self.assertEqual(response.status_code, 503)
        self.assertNotIn("private", response.text)
        self.collect.side_effect = None
        self.assertEqual(self.client.get("/v1/resources", headers=self.headers).status_code, 200)

    def test_console(self):
        response = self.client.get("/")
        self.assertEqual(response.status_code, 200)
        self.assertIn("Preview MCP prompt", response.text)
        self.assertNotIn(TOKEN, response.text)


class LoginTests(unittest.TestCase):
    def setUp(self):
        import verification_api
        self.login = verification_api.ConsoleLogin()
        self.enterContext(patch("verification_api.login", self.login))
        self.client = TestClient(app, base_url="http://127.0.0.1:8767")
        self.path = "/v1/console/login"
        self.headers = {"Origin": "http://127.0.0.1:8767"}

    def test_code_lifecycle(self):
        code = self.login.issue()
        self.assertNotIn(code, self.client.get("/console").text)
        headers = dict(self.headers, **{"X-Readback-Code": code})
        self.assertEqual(self.client.post(self.path,headers={"X-Readback-Code":code}).status_code,403)
        response = self.client.post(self.path,headers=headers)
        self.assertEqual(response.headers["cache-control"], "no-store")
        token = response.json()["token"]
        self.assertNotIn(token, (TOKEN, code))
        self.assertEqual(self.client.post(self.path,headers=headers).status_code,401)
        auth = {"Authorization":"Bearer "+token}
        with patch("verification_api.discover_resources",return_value={"resources":[]}):
            self.assertEqual(self.client.get("/v1/resources",headers=auth).status_code,200)
            self.assertEqual(self.client.post("/v1/console/logout",headers=auth).status_code,200)
            self.assertEqual(self.client.get("/v1/resources",headers=auth).status_code,401)
            self.assertEqual(self.client.get("/v1/resources",headers={"Authorization":"Bearer "+TOKEN}).status_code,200)

    def test_expiry_and_disabled(self):
        headers = dict(self.headers, **{"X-Readback-Code":"invalid"})
        self.assertEqual(self.client.post(self.path,headers=headers).status_code,401)
        headers["X-Readback-Code"] = self.login.issue()
        self.login.deadline = 0
        self.assertEqual(self.client.post(self.path,headers=headers).status_code,401)
        self.login.redeem(self.login.issue())
        self.login.expires = 0
        self.assertFalse(self.login.accepts(self.login.session.encode()))
