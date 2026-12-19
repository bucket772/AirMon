import unittest,copy
from unittest.mock import patch
import management as m,station
from test_release import idle,DEVS,request

class ZoneLibrary(unittest.TestCase):
    def setUp(self):
        self.old=idle()
    def save_zones(self,old,zones,assignments,devices=()):
        state=copy.deepcopy(old);calls=[]
        def save(c):state.clear();state.update(copy.deepcopy(c))
        def ctl(*args,**kw):calls.append(args);return 'active'
        with patch.object(m,'load',side_effect=lambda:copy.deepcopy(state)),patch.object(m,'save',side_effect=save),patch.object(m,'scan',return_value=devices),patch.object(m,'ctl',side_effect=ctl),patch.object(m,'wait_bridge'),patch.object(m,'verify'),patch.object(m,'configuration_event'),patch.object(m.serial_setup,'pending',return_value=False):
            m.action(dict(action='zone_settings',expected=old,zones=zones,assignments=assignments))
        return state,calls
    def test_edit_idle_placeholder(self):
        z=copy.deepcopy(self.old['zones']);z['Example']['channels'][0]['label']='New label'
        state,calls=self.save_zones(self.old,z,{'1':'Example','2':'Example'})
        self.assertEqual(state['zones'],z);self.assertEqual(calls,[])
    def test_rename_or_delete_idle_placeholder(self):
        z={'New bank':self.old['zones']['Example']}
        state,calls=self.save_zones(self.old,z,{'1':'New bank','2':'New bank'})
        self.assertEqual(state['receivers']['1']['mode'],'off');self.assertEqual(calls,[])
    def test_active_acars_protected(self):
        _,old=station.candidate(self.old,request([d['serial'] for d in DEVS],[(124.625,'airband'),(131.725,'acars')]),DEVS)
        az=old['receivers']['1']['active'];z=copy.deepcopy(old['zones']);z[az]['channels'][0]['label']='Changed'
        with self.assertRaisesRegex(ValueError,'not a voice receiver'):
            self.save_zones(old,z,{i:r['active'] for i,r in old['receivers'].items()},DEVS)
    def test_unrelated_zone_save_without_connected_radio(self):
        _,old=station.candidate(self.old,request([DEVS[0]['serial']],[(131.725,'acars')]),DEVS)
        z=copy.deepcopy(old['zones']);z['New bank']=copy.deepcopy(self.old['zones']['Example'])
        state,calls=self.save_zones(old,z,{i:r['active'] for i,r in old['receivers'].items()})
        self.assertEqual(state['receivers'],old['receivers']);self.assertEqual(calls,[])
    def test_voice_edit_only_restarts_voice(self):
        _,old=station.candidate(self.old,request([d['serial'] for d in DEVS],[(124.625,'airband'),(131.725,'acars')]),DEVS)
        z=copy.deepcopy(old['zones']);z[old['receivers']['2']['active']]['channels'][0]['label']='New label'
        state,calls=self.save_zones(old,z,{i:r['active'] for i,r in old['receivers'].items()},DEVS)
        self.assertIn(('stop','airmon050-rx2.service'),calls)
        self.assertNotIn(('stop','airmon050-rx1.service'),calls)
        self.assertEqual(state['receivers'],old['receivers'])
if __name__=='__main__':unittest.main()
