import os
import unittest
from unittest.mock import patch

from incident_history import History, MAX_SAMPLES, MAX_KEYS
from incident_signals import correlate, observations
from live_report_verifier import verify_report

REF = dict(kind="Pod", namespace="demo", name="api", uid="p-1")
CONFIG = ("kubectl", "reader", "demo", "config")
RECENT = "The pod container nginx was in CrashLoopBackOff in the last 5 minutes."
CURRENT = "The pod container nginx is in CrashLoopBackOff."


def pod(state, restarts):
    return dict(kind="Pod", metadata=REF, spec=dict(containers=[dict(name="nginx")]),
                status=dict(containerStatuses=[dict(name="nginx", restartCount=restarts, state=state)]))


class TemporalTests(unittest.TestCase):
    def setUp(self):
        self.history = History()
        self.enterContext(patch("incident_signals.history", self.history))
        self.enterContext(patch.dict(os.environ, {"READBACK_LIVE_"+k:v for k,v in zip(
            ("KUBECTL","CONTEXT","NAMESPACE","KUBECONFIG"),CONFIG)}))

    def sample(self, t, state, count, uid="p-1", config=CONFIG, name="nginx"):
        c = dict(group="containers",name=name,state=state,restarts=count)
        self.history.record(dict(chain=[dict(REF,uid=uid)],containers=[c],timeline=[]),config,t,t)
        return c["history"]

    def report(self, t, current):
        with patch("time.time", return_value=t), patch("live_evidence.collect",return_value=([current],t,t)):
            return verify_report(dict(resource=REF,report=CURRENT+" "+RECENT))

    def test_replay_current_error_with_recent_backoff(self):
        self.sample(100,"CrashLoopBackOff",3)
        self.sample(120,"running",4)
        result = self.report(130,pod({"terminated":{"reason":"Error"}},4))
        current, recent = result["results"]
        self.assertEqual((current["verdict"],current["observed"]),("CONTRADICTED","Error"))
        self.assertTrue(current["recurring_failure"])
        self.assertEqual(recent["verdict"],"VERIFIED")
        self.assertEqual(recent["backoff_unix"],100)
        self.assertEqual(recent["sample_count"],3)
        self.assertIn("CrashLoopBackOff sampled at",result["corrected_report"])
        self.assertIn("Current container state: Error",result["corrected_report"])

    def test_expired_history_is_not_negative_evidence(self):
        self.sample(100,"CrashLoopBackOff",3)
        result=self.report(401,pod({"running":{}},4))
        self.assertEqual(result["results"][1]["verdict"],"INSUFFICIENT_TELEMETRY")
        self.assertNotIn("CrashLoopBackOff sampled",result["corrected_report"])

    def test_current_waiting_counts_once(self):
        result=self.report(100,pod({"waiting":{"reason":"CrashLoopBackOff"}},4))
        for row in result["results"]:
            self.assertEqual(row["sample_count"],1)
            self.assertEqual(row["verdict"],"VERIFIED")
            self.assertFalse(row["recurring_failure"])

    def test_isolation(self):
        self.sample(100,"CrashLoopBackOff",1)
        for options in [dict(uid="p-2"),dict(name="sidecar"),dict(config=("other",))]:
            self.assertIsNone(self.sample(110,"Error",2,**options)["backoff_unix"])

    def test_rate_and_reset(self):
        self.sample(100,"CrashLoopBackOff",3)
        self.assertFalse(self.sample(101,"CrashLoopBackOff",3)["recurring_failure"])
        h = self.sample(130,"Error",4)
        self.assertEqual((h["restart_delta"],h["restarts_per_minute"]),(1,2))
        self.assertTrue(h["recurring_failure"])
        self.assertIsNone(self.sample(140,"unknown",None)["restart_delta"])
        reset = self.sample(150,"running",0)
        self.assertIsNone(reset["backoff_unix"])
        self.assertIsNone(reset["restarts_per_minute"])

    def test_bounds(self):
        for i in range(100):
            h=self.sample(i,"running",0)
        self.assertEqual(len(h["samples"]),MAX_SAMPLES)
        for i in range(MAX_KEYS+1):
            self.sample(100,"running",0,uid=str(i))
        self.assertEqual(len(self.history.series),MAX_KEYS)

    def test_event_scope_and_no_inference(self):
        data = observations([pod({"running":{}},1)],REF)
        def event(path, stamp):
            return dict(metadata={"namespace":"demo"},type="Warning",reason="BackOff",
                        lastTimestamp=stamp,involvedObject=dict(REF,fieldPath=path))
        correlate(data,dict(items=[event("spec.containers{nginx}","1970-01-01T00:06:30Z"),
                                   event("spec.containers{nginx}","1970-01-01T00:00:01Z"),
                                   event("spec.containers{other}","1970-01-01T00:06:31Z")]))
        self.history.record(data,CONFIG,400,400)
        h=data["containers"][0]["history"]
        self.assertEqual(h["backoff_event_utc"],["1970-01-01T00:06:30.000000Z"])
        self.assertIsNone(h["backoff_unix"])
        self.assertFalse(h["recurring_failure"])
