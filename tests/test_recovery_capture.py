import unittest
from incident_signals import replicas, observations


class RecoveryCaptureTests(unittest.TestCase):
    def test_confirmed_generation_and_updates(self):
        deployment = dict(metadata=dict(generation=3),spec=dict(replicas=1),
                          status=dict(observedGeneration=3,replicas=1,readyReplicas=1,availableReplicas=1))
        self.assertIsNone(replicas(deployment)['updated'])
        deployment['status']['updatedReplicas'] = 1
        self.assertEqual(replicas(deployment)['updated'],1)
        self.assertEqual(replicas(deployment)['generation'],3)
        deployment['metadata']['generation'] = 4
        self.assertNotIn('generation',replicas(deployment))

    def test_deleting_controller(self):
        ref=dict(kind='Pod',namespace='demo',name='pod',uid='p')
        pod=dict(kind='Pod',metadata=dict(ref,ownerReferences=[
            dict(name='owner',kind='ReplicaSet',uid='rs',controller=True)]),spec=dict(containers=[]))
        owner=dict(kind='ReplicaSet',metadata=dict(namespace='demo',name='owner',uid='rs'))
        self.assertFalse(observations([pod,owner],ref)['terminating'])
        owner['metadata']['deletionTimestamp']='2026-12-18T10:00:00Z'
        self.assertTrue(observations([pod,owner],ref)['terminating'])
