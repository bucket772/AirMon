import copy,unittest
from unittest.mock import patch
import management,station,settings
def idle():
    return {'zones':{'Example':{'center_mhz':123.8,'modulation':'am','squelch':'off','channels':[{'mhz':123.8,'label':'Example'}]}},'receivers':{i:dict(active='Example',serial='',driver='rtlsdr',mode='off',gain=38,sample_rate=2400000) for i in ('1','2')}}
DEVS=[dict(serial='00000252',type='RTL-SDR'),dict(serial='12345ABCDE',type='SDRplay RSP1B')]
def request(devices,rows):
    return dict(devices=devices,channels=[dict(frequency_mhz=f,mode=m,label='Test') for f,m in rows])
class Integration(unittest.TestCase):
    def test_default(self):
        c=settings.validate(idle());self.assertEqual(settings.channels(c,'2'),[])
    def test_one(self):
        p,c=station.candidate(idle(),request(['00000252'],[(123.8,'airband')]),DEVS)
        self.assertEqual(c['receivers']['2']['mode'],'off')
        self.assertEqual(len(settings.channels(c,'1')),1)
    def test_rsp_voice_rtl_acars(self):
        p,c=station.candidate(idle(),request(['00000252','12345ABCDE'],[(123.8,'airband'),(130.025,'acars')]),DEVS)
        self.assertEqual(c['receivers']['1']['mode'],'acars')
        self.assertEqual(c['receivers']['2']['mode'],'airband')
        self.assertEqual(settings.channels(c,'1'),[])
    def test_missing_and_duplicate(self):
        with self.assertRaises(ValueError):station.candidate(idle(),request(['99999999'],[(123.8,'airband')]),DEVS)
        with self.assertRaises(ValueError):station.candidate(idle(),request(['00000252'],[(123.8,'airband')]),DEVS+DEVS[:1])
    def test_impossible(self):
        for rows in [[(123.8,'airband'),(130.025,'acars')],[(118,'airband'),(137,'airband')],[(136.975,'vdl2')]]:
            p,c=station.candidate(idle(),request(['00000252'],rows),DEVS);self.assertIsNone(c);self.assertTrue(p['issues'])
    def test_preview_no_write(self):
        with patch.object(management,'load',return_value=idle()),patch.object(station,'scan',return_value=DEVS),patch.object(management,'save') as save:
            p=management.action(dict(request(['00000252'],[(123.8,'airband')]),action='station_plan'))
            self.assertEqual(p['status'],'needs_live_test');save.assert_not_called()
    def test_failed_verification_rolls_back(self):
        old=idle();state=copy.deepcopy(old);calls=[]
        def save(c):state.clear();state.update(copy.deepcopy(c))
        def ctl(*a,**kw):calls.append(a);return 'inactive'
        with patch.object(management,'load',side_effect=lambda:copy.deepcopy(state)),patch.object(management,'save',side_effect=save),patch.object(management,'ctl',side_effect=ctl),patch.object(management,'wait_bridge'),patch.object(management,'scan',return_value=DEVS),patch.object(station,'scan',return_value=DEVS),patch.object(management,'verify',side_effect=RuntimeError('simulated failed startup')):
            with self.assertRaises(RuntimeError):management.action(dict(request(['00000252'],[(123.8,'airband')]),action='station_apply',expected=old))
        self.assertEqual(state,old);self.assertIn(('stop','airmon050-rx1.service'),calls)
    def test_disabled_reassignment(self):
        old=idle()
        with patch.object(management,'load',return_value=old):
            with self.assertRaises(ValueError):management.action({'action':'start','service':'rx2'})
if __name__=='__main__':unittest.main()
