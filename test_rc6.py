import unittest,copy,tempfile
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
import control_access as a,management as m,station
from test_release import idle,request,DEVS
class Access(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        p=Path(self.tmp.name)
        self.addCleanup(patch.stopall)
        patch.object(a,'MODE',p/'mode').start()
        patch.object(a,'TOKEN',p/'token').start()
        a.TOKEN.write_text('secret')
    def h(self,address='192.168.1.8',host='192.168.1.20:8091',origin=None,token='',site='same-origin'):
        return SimpleNamespace(headers={'Host':host,'Origin':origin or 'http://'+host,'X-AirMon-Token':token,'Content-Type':'application/json','Sec-Fetch-Site':site},server=SimpleNamespace(server_port=8091),client_address=(address,5555))
    def test_modes(self):
        self.assertFalse(a.allowed(self.h()))
        self.assertTrue(a.allowed(self.h(token='secret')))
        a.set_mode('trusted-lan')
        self.assertTrue(a.allowed(self.h()))
        self.assertFalse(a.allowed(self.h(),True))
        self.assertTrue(a.allowed(self.h(token='secret'),True))
        self.assertFalse(a.allowed(self.h(address='8.8.8.8')))
        self.assertFalse(a.allowed(self.h(host='evil.example:8091')))
        self.assertFalse(a.allowed(self.h(origin='http://evil.example')))
        self.assertFalse(a.allowed(self.h(site='cross-site')))
        h=self.h();del h.headers['X-AirMon-Token'];self.assertFalse(a.allowed(h))
        a.set_mode('protected');self.assertFalse(a.allowed(self.h()))
    def test_direct_token_and_missing_secret(self):
        h=self.h(token='secret');del h.headers['Origin'];self.assertTrue(a.allowed(h))
        a.set_mode('trusted-lan');self.assertFalse(a.allowed(self.h(token='bad'),True))
        a.TOKEN.unlink();self.assertFalse(a.allowed(self.h()))
class Zones(unittest.TestCase):
    def test_only_voice_restarts(self):
        _,old=station.candidate(idle(),request([x['serial'] for x in DEVS],[(124.625,'airband'),(131.725,'acars')]),DEVS)
        old['zones']['Center']=dict(center_mhz=125.45,modulation='am',squelch='off',channels=[dict(mhz=125.45,label='Center')])
        state=copy.deepcopy(old);calls=[]
        def save(c):state.clear();state.update(copy.deepcopy(c))
        def ctl(*args,**kw):calls.append(args);return 'active'
        voice=next(i for i,r in old['receivers'].items() if r['mode']=='airband')
        acars=next(i for i,r in old['receivers'].items() if r['mode']=='acars')
        d=dict(action='zone_select',receiver=voice,zone='Center',expected=old)
        with patch.object(m,'load',side_effect=lambda:copy.deepcopy(state)),patch.object(m,'save',side_effect=save),patch.object(m,'scan',return_value=DEVS),patch.object(m,'ctl',side_effect=ctl),patch.object(m,'wait_bridge'),patch.object(m,'verify') as verify,patch.object(m,'configuration_event'):
            m.action(d);verify.assert_called_once()
            self.assertEqual(state['receivers'][voice]['active'],'Center')
            self.assertEqual(state['receivers'][acars],old['receivers'][acars])
            self.assertNotIn(('stop','airmon050-rx'+acars+'.service'),calls)
            with self.assertRaisesRegex(ValueError,'Configuration changed'):m.action(d)
            with self.assertRaisesRegex(ValueError,'reserved'):m.action(dict(d,expected=state,zone=state['receivers'][acars]['active']))
            with self.assertRaisesRegex(ValueError,'voice receiver'):m.action(dict(d,expected=state,receiver=acars))
if __name__=='__main__':unittest.main()
