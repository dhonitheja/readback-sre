import json
import unittest
from unittest.mock import patch, Mock

from crash_evidence import previous_logs, startup, exit_code, LIMIT
from incident_signals import container_signals, correlate
from verification_console import HTML


class CrashTests(unittest.TestCase):
    def setUp(self):
        self.ref = dict(namespace='demo', name='api', kind='Pod', uid='uid1')
        self.status = dict(name='app', restartCount=3, lastState=dict(
            terminated=dict(containerID='old', exitCode=1, reason='Error')))
        self.pod = dict(metadata=self.ref, spec=dict(containers=[dict(
            name='app',command=['/bin/sh','-c','exit 1'])]),
            status=dict(containerStatuses=[self.status]))

    def test_match(self):
        row = container_signals(self.pod, [])[0]
        self.assertEqual(row['previous_exit'],1)
        self.assertEqual(row['startup']['explicit_exit'],1)
        self.assertIsNone(row['exit_code'])
        self.assertNotIn('/bin/sh', json.dumps(row))

    def test_no_script_inference(self):
        for script in ['exit 1 && echo private', 'exit 256','exit $KEY','exit 1;']:
            result = startup(dict(command=['sh','-c'],args=[script]))
            self.assertNotIn('explicit_exit',result)
            self.assertNotIn(script,json.dumps(result))
        for bad in [True, -1, 256, '1', None]:
            self.assertIsNone(exit_code(dict(exitCode=bad)))
        self.assertEqual(exit_code(dict(exitCode=0)),0)

    def test_probes(self):
        for probe in ('Liveness','Readiness','Startup'):
            data = dict(chain=[self.ref],containers=container_signals(self.pod,[]),timeline=[])
            event = dict(metadata=dict(namespace='demo'), involvedObject=dict(self.ref,fieldPath='spec.containers{app}'),
                         type='Warning',reason='Unhealthy',message=probe+' probe failed: private',
                         lastTimestamp='2026-12-18T10:05:06Z')
            correlate(data,dict(items=[event]))
            self.assertEqual(data['timeline'][0]['probe_failed'],probe)
            self.assertNotIn('private',json.dumps(data))

    def read(self, raw, after):
        with patch('crash_evidence.subprocess.run',side_effect=[Mock(stdout=raw),Mock(stdout=after)]) as call:
            result=previous_logs(['/kubectl','reader','demo','/config'],self.ref,'app',self.pod)
            self.assertIn('--previous',call.call_args_list[0].args[0])
            return result

    def test_logs(self):
        result=self.read(b'private error timeout',json.dumps(self.pod).encode())
        self.assertEqual(result,dict(state='Excerpt checked',matches=['timeout','error']))

    def test_incomplete(self):
        for raw in [b'', b'error'*LIMIT]:
            self.assertNotIn('matches',self.read(raw,json.dumps(self.pod).encode()))

    def test_changed_instance(self):
        for field in ('uid','count','id'):
            after=json.loads(json.dumps(self.pod))
            row=after['status']['containerStatuses'][0]
            if field=='uid':
                after['metadata']['uid']='new'
            elif field=='count':
                row['restartCount']+=1
            else:
                row['lastState']['terminated']['containerID']='new'
            self.assertNotIn('matches',self.read(b'error',json.dumps(after).encode()))

    def test_local_assets(self):
        self.assertIn('Verification activity',HTML)
        self.assertIn('Check previous logs',HTML)
        self.assertNotIn('/* dashboard bundle */',HTML)
        self.assertIn('.metrics span',HTML)
