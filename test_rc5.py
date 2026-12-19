import unittest, station, station_planner as sp
from test_release import idle, request
from test_station_planner import rtl,ch,VOICE,ACARS
class RC5(unittest.TestCase):
    def test_second_receiver_does_not_reassign_voice(self):
        devs=[dict(serial='00000252',type='RTL-SDR'),dict(serial='00000253',type='RTL-SDR')]
        _,old=station.candidate(idle(),request(['00000252'],[(124.625,'airband'),(125.450,'airband')]),devs)
        old['receivers']['1']['gain']=30
        _,new=station.candidate(old,request(['00000253','00000252'],[(124.625,'airband'),(125.450,'airband'),(131.725,'acars')]),devs)
        self.assertEqual(new['receivers']['1'],old['receivers']['1'])
        self.assertEqual(new['receivers']['2']['serial'],'00000253')
    def test_keep_rx2_slot(self):
        devs=[dict(serial='00000252',type='RTL-SDR'),dict(serial='00000253',type='RTL-SDR')]
        _,old=station.candidate(idle(),request(['00000252','00000253'],[(124.625,'airband'),(131.725,'acars')]),devs)
        r=old['receivers']['2'];f=old['zones'][r['active']]['channels'][0]['mhz']
        _,new=station.candidate(old,request([r['serial']],[(f,r['mode'])]),devs)
        self.assertEqual(new['receivers']['2'],r)
    def test_outlier_suggestion(self):
        p=sp.plan(VOICE+ACARS+[ch('acars',129.125)],[rtl(1),rtl(2)])
        self.assertEqual(p['status'],'unassigned')
        self.assertTrue(any('remove ONE of: 129.125 MHz' in x for x in p['issues']))
    def test_no_receiver_message(self):
        with self.assertRaisesRegex(ValueError,'No receivers connected'):
            station.candidate(idle(),request([],[(123.8,'airband')]),[])
