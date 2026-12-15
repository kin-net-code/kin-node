import os
import hashlib
import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from trial_store import Trial

OWNER='synthetic-owner'
JOB='11111111-2222-4333-8444-555555555555'
ID='evt_'+hashlib.sha256(json.dumps(['kin.job.finished',JOB],separators=(',',':')).encode()).hexdigest()
BODY=json.dumps({'eventId':ID,'name':'kin.job.finished','timestamp':'2026-01-01T00:00:00Z','cursor':None,'data':{'job_id':JOB,'state':'completed'}}).encode()


class TrialTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path=Path(self.tmp.name)/'private'
        self.t=100
        self.access=True
        self.sub=SimpleNamespace(principal=OWNER,job_id=JOB,id='sub_fixture',url='https://callback.example.com/event',key=b'x'*32)
        self.trial=self.open()
        self.calls=[]

    def open(self):
        return Trial(self.path,OWNER,JOB,lambda p,j:self.access,lambda:self.t)

    def activate(self):
        self.assertEqual(self.trial.subscribe(OWNER,self.sub,lambda s:True),1000)

    def queue(self):
        self.assertTrue(self.trial.queue(JOB,ID,BODY))

    def send(self,*args):
        self.calls.append(args)
        return 'acknowledged'

    def test_unverified_or_wrong_owner(self):
        self.assertIsNone(self.trial.subscribe('other',self.sub,lambda s:True))
        self.assertIsNone(self.trial.subscribe(OWNER,self.sub,lambda s:False))
        self.assertFalse(self.trial.queue(JOB,ID,BODY))

    def test_refresh_is_bounded_and_identity_pinned(self):
        self.activate();self.t=150
        self.assertEqual(self.trial.subscribe(OWNER,self.sub,lambda s:True),1000)
        self.sub.id='other'
        self.assertIsNone(self.trial.subscribe(OWNER,self.sub,lambda s:True))

    def test_restart_and_dedup(self):
        self.activate();self.queue();self.trial=self.open();self.queue()
        self.assertFalse(self.trial.queue(JOB,ID,BODY.replace(b'completed',b'failed')))
        self.assertFalse(self.trial.queue('other',ID,BODY))
        self.assertEqual(self.trial.deliver(self.send),'acknowledged')
        self.trial=self.open();self.assertEqual(self.trial.deliver(self.send),'idle')
        self.assertEqual(len(self.calls),1)

    def test_payload_minimization(self):
        self.activate()
        for body in (BODY.replace(b'completed',b'running'),BODY.replace(b'"cursor": null',b'"cursor": null, "prompt": "x"'),BODY.replace(b'"state":',b'"state": "failed", "state":'),BODY.replace(b'00Z',b'00')):
            self.assertFalse(self.trial.queue(JOB,ID,body))
        self.assertFalse(self.trial.queue(JOB,'wrong-id',BODY))
        self.queue()

    def test_retry_and_restart(self):
        self.activate();self.queue()
        def fail(*a):self.calls.append(a);return 'retry'
        self.assertEqual(self.trial.deliver(fail),'pending')
        self.trial=self.open();self.assertEqual(self.trial.deliver(fail),'idle')
        self.t+=5;self.assertEqual(self.trial.deliver(fail),'pending')
        self.t+=15;self.assertEqual(self.trial.deliver(fail),'exhausted')
        self.t+=100;self.assertEqual(self.trial.deliver(fail),'idle')
        self.assertEqual(len(self.calls),3)
        self.assertTrue(all(a==self.calls[0] for a in self.calls))

    def test_crash_consumes_attempt(self):
        self.activate();self.queue()
        def crash(*a):raise KeyboardInterrupt
        with self.assertRaises(KeyboardInterrupt):self.trial.deliver(crash)
        self.trial=self.open();self.assertEqual(self.trial.deliver(self.send),'idle')
        self.t+=5;self.assertEqual(self.trial.deliver(self.send),'acknowledged')
        with self.trial.tx() as db:self.assertEqual(self.trial.row(db)['attempts'],2)

    def test_revocation(self):
        self.activate();self.queue()
        self.assertFalse(self.trial.unsubscribe('other',self.sub.id))
        self.assertTrue(self.trial.unsubscribe(OWNER,self.sub.id))
        self.trial=self.open();self.assertEqual(self.trial.deliver(self.send),'idle')
        self.assertIsNone(self.trial.subscribe(OWNER,self.sub,lambda s:True))
        with self.trial.tx() as db:self.assertIsNone(self.trial.row(db)['key'])

    def test_access_loss(self):
        self.activate();self.queue();self.access=False
        self.assertEqual(self.trial.deliver(self.send),'idle')
        self.access=True;self.assertEqual(self.trial.deliver(self.send),'idle')
        self.assertEqual(self.calls,[])

    def test_expiry(self):
        self.activate();self.queue();self.t=1000
        self.assertEqual(self.trial.deliver(self.send),'idle')
        self.assertEqual(self.calls,[])

    def test_gone(self):
        self.activate();self.queue()
        self.assertEqual(self.trial.deliver(lambda *a:'revoke'),'revoked')
        self.assertEqual(self.trial.deliver(self.send),'idle')

    def test_file_modes(self):
        self.assertEqual(self.path.stat().st_mode & 0o777,0o700)
        self.assertEqual(self.trial.path.stat().st_mode & 0o777,0o600)
        os.chmod(self.path,0o755)
        with self.assertRaises(PermissionError):self.open()

    def test_identity_on_reopen(self):
        with self.assertRaises(PermissionError):
            Trial(self.path,'different',JOB,lambda p,j:True,lambda:self.t)


if __name__=='__main__':unittest.main()
