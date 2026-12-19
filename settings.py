import json,math,re,os,tempfile
from pathlib import Path
ROOT=Path(__file__).resolve().parent; PATH=ROOT/'config.json'
IDS=('1','2')
def ports(i):return (8088+int(i)-1,9090+int(i)-1,8791+16*(int(i)-1))
def validate(c):
    if set(c)!={'receivers','zones'} or set(c['receivers'])!=set(IDS):raise ValueError('Expected two receivers and zones')
    zones=c['zones']; assert 1<=len(zones)<=30,'Invalid zones'
    for name,z in zones.items():
        assert isinstance(name,str) and 1<=len(name)<=50,'Invalid zone name'
        assert set(z)=={'center_mhz','modulation','squelch','channels'},'Invalid zone fields'
        assert z['modulation'] in ('am','nfm'),'Invalid modulation'
        assert re.fullmatch(r'off|auto:[0-9]+(?:\.[0-9]+)?|manual:-[0-9]+(?:\.[0-9]+)?',z['squelch']),'Invalid squelch'
        assert 24<=z['center_mhz']<=1700 and 1<=len(z['channels'])<=12,'Invalid center or channel count'
        seen=set()
        for ch in z['channels']:
            assert set(ch)=={'mhz','label'} and 24<=ch['mhz']<=1700,'Invalid channel'
            f=round(ch['mhz']*1e6);assert f not in seen,'Duplicate frequency in zone';seen.add(f)
            assert re.fullmatch(r'[A-Za-z0-9 _./+-]{1,50}',ch['label']),'Invalid channel label'
    serials=set()
    for i,r in c['receivers'].items():
        assert set(r)=={'active','serial','sample_rate','gain','mode','driver'},'Invalid receiver fields'
        assert r['mode'] in ('off','airband','acars') and r['driver'] in ('rtlsdr','sdrplay'),'Unsupported receiver mode or driver'
        if r['mode']=='off':
            assert r['serial']=='' and r['active'] in zones,'Invalid disabled slot'
            continue
        assert re.fullmatch(r'[A-Za-z0-9_-]{1,32}',r['serial']) and r['serial'] not in serials,'Invalid or duplicate serial';serials.add(r['serial'])
        assert r['sample_rate'] in (1024000,2048000,2400000) and 0<=r['gain']<=49.6,'Invalid receiver settings'
        assert r['driver']!='sdrplay' or r['sample_rate']==2400000,'RSP1B validated at 2.4 MS/s only'
        assert r['mode']!='acars' or r['sample_rate']%24000==0,'ACARS requires a multiple of 24 kHz'
        z=zones[r['active']]
        assert z['modulation']=='am' and all(118<=ch['mhz']<=137 for ch in z['channels']),'Active aviation zones must use AM and 118–137 MHz'
        assert r['driver']!='sdrplay' or r['mode']=='airband','RSP ACARS is not validated for this release'
        for ch in z['channels']:assert abs(ch['mhz']-z['center_mhz'])*1e6<=r['sample_rate']*.4-12500+1e-6,'Channel outside RF window'
    return c
def load():return validate(json.loads(PATH.read_text()))
def save(c):
    validate(c)
    fd,p=tempfile.mkstemp(dir=ROOT,prefix='.config-')
    with os.fdopen(fd,'w') as f:json.dump(c,f,indent=2);f.write('\n')
    os.replace(p,PATH)
def channels(c,i):
    r=c['receivers'][i]
    if r['mode']!='airband':return []
    z=c['zones'][r['active']];base=ports(i)[2]
    return [{'id':base+j,'f':round(ch['mhz']*1e6),'n':ch['label'],'rx':i,'serial':r['serial'],'zone':r['active'],'modulation':z['modulation']} for j,ch in enumerate(z['channels'])]
