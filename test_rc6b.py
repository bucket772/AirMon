import unittest,copy
from unittest.mock import patch
import management as m,station
from test_release import idle
DEV=[dict(serial='00000251',type='RTL-SDR'),dict(serial='00000252',type='RTL-SDR'),dict(serial='RSP',type='SDRplay RSP1B')]
class Direct(unittest.TestCase):
    def setUp(self):
        self.old=idle();self.old['receivers']['2'].update(serial='00000251',mode='airband',gain=27)
        self.req=dict(action='receiver_assign',receiver='1',mode='acars',serial='00000252',zone='',expected=self.old)
    def test_assign_acars_and_voice(self):
        c=station.direct_candidate(self.old,self.req,DEV)
        self.assertEqual(c['receivers']['2'],self.old['receivers']['2'])
        self.assertEqual(c['zones'][c['receivers']['1']['active']],station.CLASSIC_ACARS)
        v=station.direct_candidate(self.old,dict(self.req,mode='airband',zone='Example'),DEV)
        self.assertEqual(v['receivers']['1']['active'],'Example')
        self.assertEqual(v['receivers']['2'],self.old['receivers']['2'])
    def test_disable_target(self):
        c=station.direct_candidate(self.old,dict(self.req,receiver='2',mode='off'),[])
        self.assertEqual(c['receivers']['2']['serial'],'');self.assertEqual(c['receivers']['1'],self.old['receivers']['1'])
    def test_reject_bad_radio_and_zone(self):
        for kw in (dict(serial='00000251'),dict(serial='MISSING'),dict(serial='RSP'),dict(zone='Example')):
            with self.assertRaises(ValueError):station.direct_candidate(self.old,dict(self.req,**kw),DEV)
        with self.assertRaises(ValueError):station.direct_candidate(self.old,self.req,DEV+DEV[1:2])
    def run_transaction(self,fail=False):
        state=copy.deepcopy(self.old);calls=[];running={'airmon050-rx1.service':False,'airmon050-rx2.service':True}
        def save(c):state.clear();state.update(copy.deepcopy(c))
        def ctl(op,u,**kwargs):
            calls.append((op,u))
            if op=='is-active':return 'active' if running[u] else 'inactive'
            if op=='start':running[u]=True
            if op=='stop':running[u]=False
        with patch.object(m,'load',side_effect=lambda:copy.deepcopy(state)),patch.object(m,'save',side_effect=save),patch.object(m,'scan',return_value=DEV),patch.object(m,'ctl',side_effect=ctl),patch.object(m,'wait_bridge'),patch.object(m,'configuration_event'),patch.object(m,'verify',side_effect=RuntimeError('bad start') if fail else None) as verify:
            if fail:
                with self.assertRaises(RuntimeError):m.action(self.req)
                self.assertEqual(state,self.old);self.assertFalse(running['airmon050-rx1.service'])
            else:
                m.action(self.req);self.assertEqual(state['receivers']['1']['mode'],'acars');verify.assert_called_once()
            self.assertEqual(state['receivers']['2'],self.old['receivers']['2'])
        self.assertFalse(any(u=='airmon050-rx2.service' for op,u in calls))
        return calls
    def test_transaction(self):self.run_transaction()
    def test_rollback(self):self.run_transaction(True)
    def test_stale_config(self):
        with patch.object(m,'load',return_value=self.old):
            with self.assertRaisesRegex(ValueError,'Configuration changed'):m.action(dict(self.req,expected=idle()))
if __name__=='__main__':unittest.main()
