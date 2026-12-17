import copy
import hashlib
import json
import unittest
from fastapi.testclient import TestClient
from benchmark_expanded import fixtures, run
from benchmark_projection import checked_payload
from verification_api import app,TOKEN

class VerificationAPI(unittest.TestCase):
    def setUp(self):
        self.client=TestClient(app,base_url="http://127.0.0.1:8767")
        self.headers={"Authorization":"Bearer "+TOKEN}
        self.doc={"projection":json.loads(fixtures()[0]),"claims":[
            {"source":"metrics","entity":"series_1","timestamp":"time_1","unit":"percent","expected":80}]}

    def post(self,doc=None,headers=None):
        return self.client.post("/v1/verify",json=self.doc if doc is None else doc,
                                headers=self.headers if headers is None else headers)

    def test_batch(self):
        self.doc["claims"].append(dict(self.doc["claims"][0],expected=81))
        self.doc["claims"].append(dict(self.doc["claims"][0],timestamp="time_9"))
        response=self.post()
        self.assertEqual(response.status_code,200,response.text)
        self.assertEqual([r["verdict"] for r in response.json()["results"]],
                         ["VERIFIED","CONTRADICTED","INSUFFICIENT_TELEMETRY"])

    def test_auth(self):
        self.assertEqual(self.post(headers={}).status_code,401)

    def test_host(self):
        self.assertEqual(self.post(headers=dict(self.headers,Host="evil.example")).status_code,403)

    def test_content_type(self):
        self.assertEqual(self.client.post("/v1/verify",content="{}",headers=self.headers).status_code,415)

    def test_duplicate_json(self):
        self.assertEqual(self.client.post("/v1/verify",content='{"claims":[],"claims":[]}',
            headers=dict(self.headers,**{"Content-Type":"application/json"})).status_code,422)

    def test_batch_limit(self):
        self.doc["claims"]*=51
        self.assertEqual(self.post().status_code,422)

    def test_size(self):
        self.assertEqual(self.client.post("/v1/verify",content=" "*200001,
            headers=dict(self.headers,**{"Content-Type":"application/json"})).status_code,413)

    def test_schema_rejection(self):
        for field,value in [("secret","raw secret"),("value",True),("series","raw-name"),("unit","unknown")]:
            with self.subTest(field=field):
                doc=copy.deepcopy(self.doc)
                doc["projection"]["sources"]["metrics"]["data"][0][field]=value
                self.assertEqual(self.post(doc).status_code,422)
                raw=json.dumps(doc["projection"]).encode()
                with self.assertRaises(ValueError):
                    checked_payload(raw,hashlib.sha256(raw).hexdigest())

    def test_invalid_claim(self):
        self.doc["claims"][0]["expected"]=True
        self.assertEqual(self.post().status_code,422)

    def test_missing_source(self):
        self.doc["projection"]["sources"]["metrics"]={"coverage":"missing","data":None}
        response=self.post()
        self.assertEqual(response.status_code,200)
        self.assertEqual(response.json()["results"][0]["verdict"],"INSUFFICIENT_TELEMETRY")

    def test_expanded_regression(self):
        report=run()
        self.assertEqual(report["total"],50)
        self.assertEqual(report["passed"],50)
