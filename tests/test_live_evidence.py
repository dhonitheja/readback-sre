import os
import time
import unittest
from unittest.mock import patch
from fastapi.testclient import TestClient
from benchmark_expanded import fixtures
from verification_api import app,TOKEN
from live_evidence import retrieve_live

class LiveEvidenceTests(unittest.TestCase):
    def setUp(self):
        self.client=TestClient(app,base_url="http://127.0.0.1:8767")
        self.headers={"Authorization":"Bearer "+TOKEN}
        self.doc={"claims":[{"source":"metrics","entity":"series_1","timestamp":"time_1","unit":"percent","expected":80}]}

    def test_live_success(self):
        payload,digest=fixtures()
        now=time.time()
        with patch("verification_api.retrieve_live",return_value=(payload,digest,now,now)) as collect:
            response=self.client.post("/v1/verify/live",json=self.doc,headers=self.headers)
        self.assertEqual(response.status_code,200,response.text)
        self.assertEqual(response.json()["results"][0]["verdict"],"VERIFIED")
        self.assertEqual(response.json()["capture"]["started_unix"],now)
        collect.assert_called_once()

    def test_unauthorized_no_collection(self):
        with patch("verification_api.retrieve_live") as collect:
            self.assertEqual(self.client.post("/v1/verify/live",json=self.doc).status_code,401)
        collect.assert_not_called()

    def test_injected_config(self):
        self.doc["namespace"]="kube-system"
        with patch("verification_api.retrieve_live") as collect:
            self.assertEqual(self.client.post("/v1/verify/live",json=self.doc,headers=self.headers).status_code,422)
        collect.assert_not_called()

    def test_collection_failure(self):
        with patch("verification_api.retrieve_live",side_effect=RuntimeError("private detail")):
            response=self.client.post("/v1/verify/live",json=self.doc,headers=self.headers)
        self.assertEqual(response.status_code,503)
        self.assertNotIn("private detail",response.text)

    def test_missing_configuration(self):
        with patch.dict(os.environ,{},clear=True), patch("live_evidence.collect") as collect:
            with self.assertRaises(RuntimeError):
                retrieve_live()
        collect.assert_not_called()
