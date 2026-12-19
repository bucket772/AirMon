"""Conservative station planning from passive USB inventory. No device is opened."""
import copy,re
from collections import Counter
from station_planner import Channel,Receiver,hz,plan
from inventory import scan,names
from settings import validate
def profiles(devices=None):
    devices=scan() if devices is None else devices
    counts=Counter(d['serial'] for d in devices)
    result=[]
    for d in devices:
        s=d['serial'];t=d['type']
        if not re.fullmatch(r'[A-Za-z0-9_-]{1,32}',s) or counts[s]!=1:continue
        if t not in ('RTL-SDR','SDRplay RSP1B'):continue
        result.append(Receiver(s,names().get(s) or t,118000000-12500,137000000+12500,(2400000,),('airband','acars') if t=='RTL-SDR' else ('airband',)))
    return result
def candidate(old,request,devices=None):
    devices=scan() if devices is None else devices
    chosen=request['devices']
    if not chosen and not devices:raise ValueError('No receivers connected. Connect a supported SDR and refresh hardware.')
    if not isinstance(chosen,list) or not 1<=len(chosen)<=2 or len(set(chosen))!=len(chosen):raise ValueError('Select one or two distinct physical receivers.')
    options={r.identity:r for r in profiles(devices)}
    if any(s not in options for s in chosen):raise ValueError('A receiver is missing, unsupported, or has a duplicate/blank serial. Resolve this before assigning it.')
    rows=request['channels']
    if not isinstance(rows,list) or len(rows)>64:raise ValueError('Choose at most 64 channels.')
    channels=[]
    for row in rows:
        f=hz(row['frequency_mhz']);mode=row['mode'];label=row.get('label') or f'{f/1e6:g} MHz'
        if not re.fullmatch(r'[A-Za-z0-9 _./+-]{1,50}',label):raise ValueError('Labels must be 1–50 letters, numbers, spaces or _./+-')
        channels.append(Channel(mode,f,label))
    existing={r['serial']:i for i,r in old['receivers'].items() if r['mode']!='off'}
    preferred={s:old['receivers'][i]['mode'] for s,i in existing.items()}
    result=plan(channels,[options[s] for s in chosen],preferred=preferred)
    if result['status']!='needs_live_test':return result,None
    c=copy.deepcopy(old)
    idle=next(iter(c['zones']))
    for i in ('1','2'):
        c['receivers'][i]=dict(active=idle,serial='',mode='off',driver='rtlsdr',sample_rate=2400000,gain=38)
    slots={s:i for s,i in existing.items() if s in chosen}
    for s in chosen:
        if s not in slots:slots[s]=next(i for i in ('1','2') if i not in slots.values())
    for a in result['assignments']:
        i=slots[a['receiver']];a['slot']=i
        d=next(d for d in devices if d['serial']==a['receiver'])
        driver='rtlsdr' if d['type']=='RTL-SDR' else 'sdrplay'
        zone=dict(center_mhz=a['center_hz']/1e6,modulation='am',squelch='off',channels=[dict(mhz=x['frequency_hz']/1e6,label=x['label']) for x in a['channels']])
        prior=old['receivers'][i];prior_zone=old['zones'][prior['active']]
        def channel_keys(z):return sorted((round(x['mhz']*1e6),x['label']) for x in z['channels'])
        if prior['serial']==a['receiver'] and prior['mode']==a['mode'] and prior['driver']==driver and channel_keys(prior_zone)==channel_keys(zone):
            c['receivers'][i]=copy.deepcopy(prior)
            a['center_hz']=round(prior_zone['center_mhz']*1e6);a['sample_rate']=prior['sample_rate'];a['usable_hz']=prior['sample_rate']*4//5
            continue
        name=next((k for k,v in c['zones'].items() if v==zone),None)
        if name is None:
            base='Station RX'+i+' '+a['mode'];name=base;j=2
            while name in c['zones']:name=base+' '+str(j);j+=1
            if len(c['zones'])>=30:raise ValueError('Zone library full; remove an unused zone first.')
            c['zones'][name]=zone
        c['receivers'][i]=dict(active=name,serial=a['receiver'],mode=a['mode'],driver=driver,sample_rate=a['sample_rate'],gain=38)
    return result,validate(c)

# Direct single-slot assignment: no partitioning and no changes to the other slot.
CLASSIC_ACARS = dict(center_mhz=130.875,modulation='am',squelch='off',
                     channels=[dict(mhz=f,label='ACARS') for f in (130.025,130.450,131.125,131.550,131.725)])
def acars_zone(c,name):
    return bool(re.match(r'^Station RX[12] acars(?: |$)',name) or
                any(r['mode']=='acars' and r['active']==name for r in c['receivers'].values()))
def direct_candidate(old,d,devices=None):
    i=d.get('receiver');mode=d.get('mode');serial=d.get('serial');name=d.get('zone')
    if i not in ('1','2') or mode not in ('off','airband','acars'):
        raise ValueError('Choose RX1 or RX2 and a supported decoder mode.')
    c=copy.deepcopy(old);prior=old['receivers'][i]
    if mode=='off':
        c['receivers'][i]=dict(prior,serial='',mode='off')
        return validate(c)
    devices=scan() if devices is None else devices
    if not isinstance(serial,str) or not serial:raise ValueError('Select a connected radio.')
    if any(j!=i and r['mode']!='off' and r['serial']==serial for j,r in old['receivers'].items()):
        raise ValueError('That radio is assigned to the other receiver. Disable that slot before moving its radio.')
    options={r.identity:r for r in profiles(devices)}
    if serial not in options or mode not in options[serial].modes:
        raise ValueError('Selected radio is missing, ambiguous, or does not support this mode.')
    driver='rtlsdr' if next(x for x in devices if x['serial']==serial)['type']=='RTL-SDR' else 'sdrplay'
    if mode=='acars' and name=='':
        name=next((k for k,v in c['zones'].items() if acars_zone(c,k) and v==CLASSIC_ACARS),None)
        if name is None:
            base='Station RX'+i+' acars';name=base;j=2
            while name in c['zones']:name=base+' '+str(j);j+=1
            if len(c['zones'])>=30:raise ValueError('Zone library full. Delete an unused bank in Zone Editor.')
            c['zones'][name]=copy.deepcopy(CLASSIC_ACARS)
    else:
        if not isinstance(name,str) or name not in old['zones']:raise ValueError('Select a saved zone.')
        if (mode=='acars')!=acars_zone(old,name):raise ValueError('Choose a saved zone for the selected mode.')
    same=prior['serial']==serial and prior['mode']==mode and prior['driver']==driver
    rate=prior['sample_rate'] if same else 2400000
    gain=prior['gain'] if prior['serial']==serial and prior['driver']==driver else 38
    c['receivers'][i]=dict(active=name,serial=serial,mode=mode,driver=driver,sample_rate=rate,gain=gain)
    try:return validate(c)
    except AssertionError as e:raise ValueError('Selected zone does not fit this receiver: '+str(e)) from None
