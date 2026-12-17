import hashlib
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from fastapi.testclient import TestClient
from benchmark_expanded import fixtures
from trusted_evidence import retrieve
from verification_api import app,TOKEN

class TrustedEvidenceTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path=Path(self.tmp.name)/"projection.json"
        self.payload,self.digest=fixtures()
        self.path.write_bytes(self.payload)
        env=patch.dict(os.environ,{"READBACK_TRUSTED_PROJECTION":str(self.path),
                                   "READBACK_TRUSTED_SHA256":self.digest})
        env.start()
        os.environ.pop("READBACK_TRUSTED_CAPTURED_AT",None)
        os.environ.pop("READBACK_TRUSTED_MAX_AGE_SECONDS",None)
        self.addCleanup(env.stop)
        self.client=TestClient(app,base_url="http://127.0.0.1:8767")
        self.headers={"Authorization":"Bearer "+TOKEN}
        self.doc={"claims":[{"source":"metrics","entity":"series_1","timestamp":"time_1","unit":"percent","expected":80}]}

    def post(self):
        return self.client.post("/v1/verify/trusted",json=self.doc,headers=self.headers)

    def test_retrieve(self):
        self.assertEqual(retrieve(),(self.payload,self.digest))

    def test_claims_only(self):
        r=self.post()
        self.assertEqual(r.status_code,200,r.text)
        self.assertEqual(r.json()["results"][0]["verdict"],"VERIFIED")
        self.assertEqual(r.json()["projection_sha256"],self.digest)

    def test_injected_projection(self):
        self.doc["projection"]=json.loads(self.payload)
        self.assertEqual(self.post().status_code,422)

    def test_injected_path(self):
        self.doc["path"]=str(self.path)
        self.assertEqual(self.post().status_code,422)

    def test_tampered_snapshot(self):
        self.path.write_bytes(self.payload+b" ")
        self.assertEqual(self.post().status_code,503)

    def test_missing_snapshot(self):
        self.path.unlink()
        self.assertEqual(self.post().status_code,503)

    def test_unconfigured(self):
        with patch.dict(os.environ,{"READBACK_TRUSTED_PROJECTION":""}):
            self.assertEqual(self.post().status_code,503)

    def test_invalid_schema_even_with_matching_hash(self):
        raw=b'{"schema":"restricted-multisource-v1","sources":{}}'
        self.path.write_bytes(raw)
        with patch.dict(os.environ,{"READBACK_TRUSTED_SHA256":hashlib.sha256(raw).hexdigest()}):
            self.assertEqual(self.post().status_code,503)

    def test_oversized(self):
        self.path.write_bytes(b" "*200001)
        self.assertEqual(self.post().status_code,503)

    def test_relative_path(self):
        with patch.dict(os.environ,{"READBACK_TRUSTED_PROJECTION":"projection.json"}):
            self.assertEqual(self.post().status_code,503)

    def test_stale_capture(self):
        with patch.dict(os.environ,{"READBACK_TRUSTED_CAPTURED_AT":"1","READBACK_TRUSTED_MAX_AGE_SECONDS":"300"}):
            self.assertEqual(self.post().status_code,503)

    def test_incomplete_freshness(self):
        with patch.dict(os.environ,{"READBACK_TRUSTED_MAX_AGE_SECONDS":"300"}):
            self.assertEqual(self.post().status_code,503)
