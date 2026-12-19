import json,tempfile,time,unittest
from pathlib import Path
from contextlib import closing
from unittest.mock import patch
import acars
class Reader(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        p=patch.object(acars,'DB',Path(self.tmp.name)/'history.sqlite3');p.start();self.addCleanup(p.stop)
        acars.initialize();self.now=time.time()
        self.add('AA2902','N123AB',age=10000)
        self.add('AA2902','N123AB')
        self.add('AA2902','N123AB',state='in progress')
        self.add('AA2902','N456CD')
        self.add('AA2902','N123AB',error=1)
        self.add('AA2902','N123AB')
        self.add('UA2237','N123AB')
        self.add('UA9999','N999AA',state='in progress')
    def add(self,flight,tail,age=1,state='complete',error=0):
        raw=dict(freq=131.725,label='H1',mode='2',flight=flight,tail=tail,
                 text='Example aircraft data '+flight,assstat=state,error=error)
        with closing(acars.connect()) as c:acars.record(c,acars.normalize(raw,self.now-age),json.dumps(raw))
    def query(self,**kw):return acars.reader_query({k:[str(v)] for k,v in kw.items()})
    def test_compact_flights(self):
        d=self.query(compact=1,flights=1)
        self.assertEqual(d['message']['id'],7)
        self.assertNotIn('text',d['message'])
        self.assertEqual({(f['flight'],f['tail']):f['n'] for f in d['recent_flights']},
                         {('AA2902','N123AB'):2,('AA2902','N456CD'):1,('UA2237','N123AB'):1})
    def test_scope(self):
        d=self.query(compact=2,flight='AA2902',tail='N123AB',flights=1)
        self.assertEqual((d['message']['id'],d['older_id'],d['newer_id']),(6,2,None))
        self.assertIn('Example',d['message']['text'])
        older=self.query(compact=2,flight='AA2902',tail='N123AB',id=2)
        self.assertEqual((older['older_id'],older['newer_id'],older['newer_count']),(None,6,1))
    def test_wrong_id(self):
        for ident in (1,3,4,5,7,8):
            d=self.query(compact=2,flight='AA2902',tail='N123AB',id=ident)
            self.assertIsNone(d['message']);self.assertTrue(d['expired'])
    def test_invalid_scope(self):
        for params in ({'flight':'AA2902'},{'flight':'','tail':''},{'flight':'AA2902','tail':'N123AB','category':'error'}):
            with self.assertRaises(ValueError):self.query(**params)
    def test_global_pages(self):
        d=self.query(compact=1,id=6)
        self.assertEqual((d['older_id'],d['newer_id']),(4,7))
        self.assertEqual(self.query(category='incomplete')['message']['id'],8)
    def test_default_full_reader(self):
        d=self.query(id=6)
        self.assertEqual({x['id'] for x in d['flight_reports']},{2,6})
    def test_pinned_new_message(self):
        self.add('AA2902','N123AB')
        d=self.query(compact=2,flight='AA2902',tail='N123AB',id=6)
        self.assertEqual((d['message']['id'],d['newer_id'],d['newer_count']),(6,9,1))
if __name__=='__main__':unittest.main()
