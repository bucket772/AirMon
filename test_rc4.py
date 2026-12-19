import copy,tempfile,time,unittest
from pathlib import Path
from unittest.mock import patch,Mock
import adsb,serial_setup
from test_release import idle
class Feed(unittest.TestCase):
    def test_lan_candidates(self):
        with patch.object(adsb,'read_feed',side_effect=[OSError('404'),([{'hex':'abc'}],time.time(),10)]) as read:
            out=adsb.test_local_feed('192.168.1.20:8080')
        self.assertEqual(out['url'],'http://192.168.1.20:8080/data/aircraft.json');self.assertEqual(out['aircraft'],1)
        self.assertEqual(read.call_count,2)
    def test_public_ip_rejected(self):
        with patch.object(adsb,'read_feed') as read:
            with self.assertRaises(ValueError):adsb.test_local_feed('8.8.8.8')
            read.assert_not_called()
    def test_stale_not_accepted(self):
        with patch.object(adsb,'read_feed',return_value=([],time.time()-300,0)):
            with self.assertRaises(ValueError):adsb.test_local_feed(url='http://192.168.1.2/data/aircraft.json')
    def test_zero_aircraft_current_ok(self):
        with patch.object(adsb,'read_feed',return_value=([],time.time(),0)):
            self.assertEqual(adsb.test_local_feed(url='http://192.168.1.2/data/aircraft.json')['aircraft'],0)
class Serial(unittest.TestCase):
    def setUp(self):
        t=tempfile.TemporaryDirectory();self.addCleanup(t.cleanup);self.root=Path(t.name)
        for key,val in [('ROOT',self.root),('PENDING',self.root/'pending.json')]:
            p=patch.object(serial_setup,key,val);p.start();self.addCleanup(p.stop)
        self.dev={'type':'RTL-SDR','serial':'00000251','usb_path':'1-1.2','devnum':'16'}
        self.c=idle();self.c['receivers']['1'].update(mode='airband',serial='00000251')
        self.req=dict(new_serial='00000253',old_serial='00000251',usb_path='1-1.2',confirmed=True,migrate=True)
        self.ctl=Mock(return_value='active');self.units={'rx1':'rx1','rx2':'rx2'}
    def test_requires_single_rtl(self):
        with patch.object(serial_setup,'scan',return_value=[self.dev,self.dev]),patch.object(serial_setup.subprocess,'run') as run:
            with self.assertRaises(ValueError):serial_setup.start(self.req,lambda:self.c,self.ctl,self.units)
            run.assert_not_called();self.ctl.assert_not_called()
    def test_confirm_before_write(self):
        with patch.object(serial_setup.subprocess,'run') as run:
            with self.assertRaises(ValueError):serial_setup.start(dict(self.req,confirmed=False),lambda:self.c,self.ctl,self.units)
            run.assert_not_called()
    def test_existing_serial_rejected(self):
        with patch.object(serial_setup,'scan',return_value=[self.dev]),patch.object(serial_setup.subprocess,'run') as run:
            with self.assertRaises(ValueError):serial_setup.start(dict(self.req,new_serial='00000251'),lambda:self.c,self.ctl,self.units)
            run.assert_not_called()
    def test_backup_write_verify(self):
        def fake_run(args,**kw):
            if '-r' in args:
                Path(args[-1]).write_bytes(bytes(256))
                return Mock(returncode=1,stdout='',stderr=f'Dump to {args[-1]} successful.')
            return Mock(returncode=0,stdout='',stderr='')
        with patch.object(serial_setup,'scan',return_value=[self.dev]),patch.object(serial_setup,'names',return_value={}),patch.object(serial_setup.shutil,'which',return_value='/usr/bin/rtl_eeprom'),patch.object(serial_setup.subprocess,'run',side_effect=fake_run) as run:
            out=serial_setup.start(self.req,lambda:self.c,self.ctl,self.units)
            self.assertTrue(out['pending']);self.assertEqual(run.call_count,2);self.assertEqual(run.call_args.args[0][-2:],['-s','00000253']);self.assertEqual(self.c['receivers']['1']['serial'],'00000251')
        saved=Mock();verify=Mock()
        with patch.object(serial_setup,'scan',return_value=[dict(self.dev,serial='00000253',devnum='17')]),patch.object(serial_setup,'names',return_value={}):
            serial_setup.finish({'confirmed':True},lambda:self.c,saved,self.ctl,self.units,Mock(),verify)
        self.assertEqual(saved.call_args.args[0]['receivers']['1']['serial'],'00000253');verify.assert_called_once();self.assertIsNone(serial_setup.pending())
    def test_backup_failure_prevents_write(self):
        with patch.object(serial_setup,'scan',return_value=[self.dev]),patch.object(serial_setup,'names',return_value={}),patch.object(serial_setup.shutil,'which',return_value='/usr/bin/rtl_eeprom'),patch.object(serial_setup.subprocess,'run',return_value=Mock(returncode=1,stdout='',stderr='Failed to read EEPROM')) as run:
            with self.assertRaises(RuntimeError):serial_setup.start(self.req,lambda:self.c,self.ctl,self.units)
            self.assertEqual(run.call_count,1);self.assertIsNone(serial_setup.pending())
if __name__=='__main__':unittest.main()
