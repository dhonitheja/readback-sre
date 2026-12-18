import os
import sqlite3
import tempfile
import time
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient
from verification_api import TOKEN, app
from verification_audit import digest, record_result


class ArchiveTest(unittest.TestCase):
    def setUp(self):
        folder=self.enterContext(tempfile.TemporaryDirectory())
        self.path=os.path.join(folder,'archive.db')
        self.enterContext(patch.dict(os.environ,READBACK_AUDIT_PATH=self.path,
            READBACK_SAVE_INCIDENTS='1',READBACK_LIVE_NAMESPACE='demo'))
        self.client=TestClient(app,base_url='http://127.0.0.1:8767',
            headers={'Authorization':'Bearer '+TOKEN})
        self.url='/v1/incidents'
        self.key=self.inspect()

    def inspect(self,uid='one'):
        data=dict(chain=[dict(name='app',kind='Deployment',uid=uid,namespace='demo')],
                  capture=dict(started_unix=time.time(),finished_unix=time.time()))
        data['results']=[dict(claim_index=0,verdict='OBSERVED',evidence_input_sha256=digest(data))]
        return record_result('/v1/inspect/live',[],data,0.1)['audit']['id']

    def post(self,action,**fields):
        return self.client.post(self.url,json=dict(id=self.key,action=action,**fields))

    def test_persist(self):
        self.assertEqual(self.post('pin').json()['version'],1)
        self.assertEqual(self.post('approve',version=1).status_code,200)
        self.assertEqual(self.post('sample',version=2,sample=self.inspect(),reset=False).status_code,200)
        self.assertEqual(self.post('sample',version=2,sample=self.inspect(),reset=False).status_code,409)
        self.assertEqual(self.post('sample',version=3,sample=self.inspect('other'),reset=False).status_code,409)
        doc=self.post('open').json()
        self.assertTrue(doc['approved'])
        self.assertEqual(len(doc['samples']),1)
        self.assertEqual(doc['before']['audit']['id'],self.key)
        self.assertEqual(self.client.get(self.url).json()['cases'][0]['version'],3)

    def test_scoping(self):
        self.post('pin')
        self.assertEqual(self.client.get(self.url,headers={'Authorization':'invalid'}).status_code,401)
        with patch.dict(os.environ,READBACK_LIVE_NAMESPACE='other'):
            self.assertEqual(self.client.get(self.url).json()['cases'],[])
            self.assertEqual(self.post('open').status_code,409)
        with patch.dict(os.environ,READBACK_SAVE_INCIDENTS='0'):
            self.assertFalse(self.client.get(self.url).json()['enabled'])
            self.assertEqual(self.post('open').status_code,409)
        self.assertEqual(self.post('pin',payload='bogus').status_code,422)

    def test_corrupt_snapshot(self):
        self.post('pin')
        db=sqlite3.connect(self.path)
        with db:
            db.execute("UPDATE captures SET data=replace(data,'app','changed')")
        db.close()
        self.assertEqual(self.post('open').status_code,503)
