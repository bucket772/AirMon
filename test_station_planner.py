import unittest, tempfile
from pathlib import Path
from station_planner import Channel,Receiver,fit,hz,normalize,plan,read_csv
def rtl(i,available=True):
    return Receiver(str(i),"RTL "+str(i),24000000,1700000000,(2400000,),("airband","acars","vdl2"),available)
def ch(mode,f): return Channel(mode,hz(f))
VOICE=[ch("airband",f) for f in (123.8,124.35,124.6,124.625,125.325,125.4,125.45)]
ACARS=[ch("acars",f) for f in (130.025,130.45,131.125,131.55,131.725)]
VDL=[ch("vdl2",136.975)]
class Planner(unittest.TestCase):
    def test_voice(self): self.assertEqual(plan(VOICE,[rtl(1)])["assignments"][0]["span_hz"],1650000)
    def test_acars(self): self.assertEqual(plan(ACARS,[rtl(1)])["assignments"][0]["sample_rate"],2400000)
    def test_single_mixed(self): self.assertEqual(plan(VOICE+ACARS,[rtl(1)])["status"],"unassigned")
    def test_two(self): self.assertEqual(len(plan(VOICE+ACARS,[rtl(1),rtl(2)])["assignments"]),2)
    def test_vdl(self):
        self.assertEqual(plan(VOICE+ACARS+VDL,[rtl(1),rtl(2)])["status"],"unassigned")
        self.assertIn("not yet validated",plan(VOICE+ACARS+VDL,[rtl(1),rtl(2),rtl(3)])["issues"][0])
    def test_mode_explanation(self):
        result=plan(VOICE+ACARS,[rtl(1)])
        self.assertIn("2 reception modes",result["issues"][0])
    def test_bandwidth_explanation(self):
        result=plan([ch("airband",118.1),ch("airband",135.9)],[rtl(1)])
        self.assertIn("17.800 MHz",result["issues"][1])
        self.assertIn("1.895 MHz",result["issues"][1])
    def test_vdl2_cannot_be_applied_even_if_profile_supports_it(self):
        result=plan(VDL,[rtl(1)])
        self.assertEqual(result["status"],"unassigned")
        self.assertIn("Adding a receiver will not enable",result["issues"][0])
    def test_outside(self): self.assertIsNone(fit(rtl(1),[ch("airband",118.5),ch("airband",135.1)]))
    def test_split(self): self.assertEqual(len(plan([ch("airband",118.5),ch("airband",135.1)],[rtl(1),rtl(2)])["assignments"]),2)
    def test_absent(self): self.assertEqual(plan(VOICE,[rtl(1,False)])["status"],"unassigned")
    def test_no_hardware(self): self.assertEqual(plan(VOICE,[])["status"],"unassigned")
    def test_empty(self): self.assertEqual(plan([],[rtl(1)])["status"],"empty")
    def test_duplicate_identifiers(self):
        with self.assertRaises(ValueError):plan(VOICE,[rtl(1),rtl(1)])
    def test_duplicate_channels(self): self.assertEqual(len(normalize(VOICE+VOICE)),7)
    def test_labels(self):
        with self.assertRaises(ValueError):normalize([Channel("airband",123800000,"A"),Channel("airband",123800000,"B")])
    def test_wrong_rate(self):
        r=Receiver("1","test",24000000,1700000000,(1024000,),("acars",))
        self.assertIsNone(fit(r,ACARS[:1]))
    def test_hf(self):
        r=Receiver("1","HF profile",60000,31000000,(768000,),("airband",))
        self.assertIsNone(fit(r,VOICE))
    def test_channel_limit(self):
        c=[ch("airband",123+i*.025) for i in range(13)]
        self.assertEqual(plan(c,[rtl(1)])["status"],"unassigned")
    def test_bad_number(self):
        for f in ("NaN","Infinity",1090,"123.8000001"):
            with self.assertRaises(ValueError):hz(f)
    def test_csv(self):
        with tempfile.TemporaryDirectory() as d:
            f=Path(d)/"test.csv"; f.write_text("frequency_mhz,mode,label\n123.8,airband,Approach\n")
            self.assertEqual(read_csv(f),[Channel("airband",123800000,"Approach")])
if __name__=="__main__":unittest.main()
