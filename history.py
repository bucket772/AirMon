"""Bounded hourly metadata; never records audio. All writes in one worker."""
import sqlite3,time,math
from pathlib import Path
DB=Path(__file__).with_name('history.sqlite3')
SCHEMA='''CREATE TABLE IF NOT EXISTS hourly (hour INTEGER, serial TEXT, freq INTEGER, mode TEXT, engine TEXT, label TEXT, rx TEXT, calls INTEGER, airtime REAL, observed REAL, peak REAL, margin_sum REAL, margin_n INTEGER, last_signal REAL, PRIMARY KEY(hour,serial,freq,mode,engine));
CREATE TABLE IF NOT EXISTS events (at REAL, rx TEXT, kind TEXT, detail TEXT);
CREATE INDEX IF NOT EXISTS events_at ON events(at);
CREATE TABLE IF NOT EXISTS receiver (hour INTEGER, rx TEXT, serial TEXT, online REAL, observed REAL, samples INTEGER, errors INTEGER, overflows INTEGER, PRIMARY KEY(hour,rx,serial));'''
def connect():
    c=sqlite3.connect(DB,timeout=3);c.execute('PRAGMA journal_mode=WAL');c.executescript(SCHEMA);return c

def configuration_event(old,new):
    """Record committed appliance changes, not transient collector snapshots."""
    if old==new:return
    rows=[];at=time.time()
    for rx in sorted(new['receivers']):
        a=old['receivers'][rx];b=new['receivers'][rx];parts=[]
        if a['active']!=b['active']:parts.append('Zone: '+a['active']+' → '+b['active'])
        for key,label in [('gain','Gain'),('sample_rate','Sample rate'),('serial','SDR serial')]:
            if a[key]!=b[key]:parts.append(f'{label}: {a[key]} → {b[key]}')
        za=old['zones'][a['active']];zb=new['zones'][b['active']]
        for key,label in [('squelch','SQL'),('center_mhz','Center MHz'),('modulation','Modulation')]:
            if za[key]!=zb[key]:parts.append(f'{label}: {za[key]} → {zb[key]}')
        if za['channels']!=zb['channels']:parts.append('Active channel list changed')
        if parts:rows.append((at,rx,'configuration','; '.join(parts)))
    a=old['zones'];b=new['zones']
    for name in sorted(b.keys()-a.keys()):rows.append((at,'','configuration','Zone created: '+name))
    for name in sorted(a.keys()-b.keys()):rows.append((at,'','configuration','Zone deleted: '+name))
    for name in sorted(a.keys()&b.keys()):
        if a[name]!=b[name]:rows.append((at,'','configuration','Zone edited: '+name))
    if not rows:rows.append((at,'','configuration','Configuration updated'))
    c=connect()
    try:
        with c:c.executemany('INSERT INTO events VALUES(?,?,?,?)',rows)
    finally:c.close()

def number(x):
    return float(x) if isinstance(x,(int,float)) and math.isfinite(x) else None
class Collector:
    def __init__(self):self.prev={};self.hp={};self.config=None;self.at=None;self.pruned=0
    def record(self,channels,metrics,config,health,raw_health,now=None):
        now=time.time() if now is None else now;hour=int(now//3600)*3600
        dt=0 if self.at is None else max(0,min(2.5,now-self.at));new={};nh={}
        with connect() as c:
            def event(rx,kind,detail):c.execute('INSERT INTO events VALUES(?,?,?,?)',(now,rx,kind,detail))
            if self.at is None:event('','collector','Statistics collector started')
            for ch in channels:
                m=metrics.get(ch['id']);rx=str(ch['rx']);r=config['receivers'][rx];z=config['zones'][r['active']];engine='airmon' if z['squelch']=='off' else 'native';key=(ch['serial'],ch['f'],ch['modulation'],engine)
                if not m:continue
                level=number(m.get('level_dbfs'));noise=number(m.get('noise_dbfs'));margin=level-noise if level is not None and noise is not None else None
                active=bool(m.get('open')) if engine=='native' else margin is not None and margin>=6
                count=number(m.get('transmissions'));air=number(m.get('airtime_s'));old=self.prev.get(key);calls=0;airtime=0;observed=dt if old else 0
                if old:
                    if engine=='native' and count is not None and old[1] is not None and count>=old[1]:calls=int(count-old[1])
                    elif engine=='airmon':calls=int(active and not old[0])
                    if engine=='native' and air is not None and old[2] is not None and air>=old[2]:airtime=air-old[2]
                    elif engine=='airmon':airtime=dt if active and old[0] else 0
                new[key]=(active,count,air)
                c.execute('''INSERT INTO hourly VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?) ON CONFLICT(hour,serial,freq,mode,engine) DO UPDATE SET label=excluded.label,rx=excluded.rx,calls=calls+excluded.calls,airtime=airtime+excluded.airtime,observed=observed+excluded.observed,peak=CASE WHEN excluded.peak IS NULL THEN peak WHEN peak IS NULL THEN excluded.peak ELSE max(peak,excluded.peak) END,margin_sum=margin_sum+excluded.margin_sum,margin_n=margin_n+excluded.margin_n,last_signal=max(last_signal,excluded.last_signal)''',(hour,*key,ch['n'],rx,calls,airtime,observed,level if active else None,margin if active and margin is not None else 0,int(active and margin is not None),now if active or calls else 0))
            for rx,h in health.items():
                raw=raw_health.get(rx,{});serial=config['receivers'][rx]['serial'];state=h['state'];old=self.hp.get(rx);identity=(serial,h['zone'],h.get('mode','airband'));vals=[raw.get(k) for k in ('samples','read_errors','overflows')];deltas=[0,0,0]
                if old and old[0]==identity:
                    if old[1]!=state:event(rx,'health',old[1]+' → '+state)
                    for i,(a,b) in enumerate(zip(old[2],vals)):
                        if isinstance(a,int) and isinstance(b,int) and b>=a:deltas[i]=b-a
                else:event(rx,'health',state+' · '+h['zone'])
                nh[rx]=(identity,state,vals)
                c.execute('''INSERT INTO receiver VALUES(?,?,?,?,?,?,?,?) ON CONFLICT(hour,rx,serial) DO UPDATE SET online=online+excluded.online,observed=observed+excluded.observed,samples=samples+excluded.samples,errors=errors+excluded.errors,overflows=overflows+excluded.overflows''',(hour,rx,serial,dt if state=='online' else 0,dt,*deltas))
            if now-self.pruned>3600:
                cutoff=now-30*86400
                for table,col in [('hourly','hour'),('receiver','hour'),('events','at')]:c.execute(f'DELETE FROM {table} WHERE {col}<?',(cutoff,))
                self.pruned=now
        self.prev=new;self.hp=nh;self.config=config;self.at=now

def report(hours=24):
    cutoff=int((time.time()-hours*3600)//3600)*3600
    with connect() as c:
        c.row_factory=sqlite3.Row
        channels=[dict(r) for r in c.execute('''SELECT serial,freq,mode,engine,max(label) label,max(rx) rx,sum(calls) calls,round(sum(airtime),1) airtime,round(sum(observed),1) observed,max(peak) peak,round(sum(margin_sum)/nullif(sum(margin_n),0),1) margin,max(last_signal) last_signal FROM hourly WHERE hour>=? GROUP BY serial,freq,mode,engine ORDER BY calls DESC LIMIT 500''',(cutoff,))]
        receivers=[dict(r) for r in c.execute('SELECT rx,serial,sum(online) online,sum(observed) observed,sum(samples) samples,sum(errors) errors,sum(overflows) overflows FROM receiver WHERE hour>=? GROUP BY rx,serial',(cutoff,))]
        events=[dict(r) for r in c.execute('SELECT * FROM events WHERE at>=? ORDER BY at DESC LIMIT 100',(cutoff,))]
    return dict(channels=channels,receivers=receivers,events=events)
