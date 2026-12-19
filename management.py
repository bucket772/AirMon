import copy,math,re,hmac,json,subprocess,threading,time,urllib.request
from history import configuration_event
from station import candidate, direct_candidate
from inventory import scan
import serial_setup
from settings import ROOT,load,save,validate,channels,ports,IDS
TOKEN=ROOT/'control-token'; UNITS={k:f'airmon050-{k}.service' for k in ('rx1','rx2','deck','engineering')}; LOCK=threading.Lock()
def ctl(*args,check=True):
    p=subprocess.run(['systemctl','--user',*args],text=True,capture_output=True,timeout=20)
    if check and p.returncode:raise RuntimeError((p.stderr or p.stdout).strip() or 'systemctl failed')
    return p.stdout.strip()
def status():return {k:ctl('is-active',v,check=False) for k,v in UNITS.items()}
def authorized(token):return bool(token) and hmac.compare_digest(token,TOKEN.read_text().strip())
def get(url):
    with urllib.request.urlopen(url,timeout=.8) as r:return json.load(r)
def wait_bridge(c):
    if ctl('is-active',UNITS['deck'],check=False)!='active':return
    end=time.monotonic()+8
    while time.monotonic()<end:
        try:
            if get('http://127.0.0.1:8091/api/bridge')['config']==c:return
        except Exception:pass
        time.sleep(.15)
    raise RuntimeError('Audio bridge did not acknowledge configuration')
def verify(c,i):
    r=c['receivers'][i]
    if r['mode']=='off':return
    if r['mode']=='acars':
        previous=None;end=time.monotonic()+12
        while time.monotonic()<end:
            try:
                with urllib.request.urlopen(f'http://127.0.0.1:{ports(i)[1]}/metrics',timeout=.8) as response:
                    lines=response.read().decode().splitlines()
                line=next(l for l in lines if l.startswith('xng_radio_samples_total{') and any('serial='+r['serial']+e in l for e in ('"',',')))
                samples=int(float(line.rsplit(None,1)[1]))
                if previous is not None and samples>previous:return
                previous=samples
            except Exception:pass
            time.sleep(.5)
        raise RuntimeError(f'RX{i} ACARS sample counter did not advance.')
    expected={(x['serial'],x['f'],x['modulation'],x['n']) for x in channels(c,i)};end=time.monotonic()+12
    while time.monotonic()<end:
        try:
            data=get(f'http://127.0.0.1:{ports(i)[0]}/api/airband')
            if {(x['sdr'],x['freq_hz'],x['modulation'],x['label']) for x in data['channels']}==expected:return
        except Exception:pass
        time.sleep(.25)
    raise RuntimeError(f'RX{i} did not report requested channels; check logs')
def bank(c,i):
    r=c['receivers'][i]
    return ('off',) if r['mode']=='off' else (r,c['zones'][r['active']])
def action(d):
    with LOCK:
        op=d.get('action');service=d.get('service')
        if op=='rtl_serial_start':return serial_setup.start(d,load,ctl,UNITS)
        if op=='rtl_serial_finish':return serial_setup.finish(d,load,save,ctl,UNITS,wait_bridge,verify)
        if serial_setup.pending() and op not in ('logs','discover','station_plan'):
            raise ValueError('Finish the pending RTL serial operation in Hardware first.')
        station_apply=op=='station_apply'; zone_save=op=='zone_settings'; direct_slot=None
        if op=='receiver_assign':
            old=load()
            if d.get('expected')!=old:raise ValueError('Configuration changed; close and reopen receiver settings.')
            direct_slot=d.get('receiver');c=direct_candidate(old,d,scan())
            d={'action':'apply','config':c};op='apply'
        if op in ('station_apply','station_plan'):
            old=load();result,c=candidate(old,d)
            if op=='station_plan':return result
            if d.get('expected')!=old:raise ValueError('Configuration changed; reload and preview again.')
            if c is None:raise ValueError(' '.join(result['issues']))
            d={'action':'apply','config':c};op='apply'
        if op=='zone_select':
            old=load();i=d.get('receiver');name=d.get('zone')
            if d.get('expected')!=old:raise ValueError('Configuration changed; refresh Flight Deck and select again.')
            if i not in IDS or old['receivers'][i]['mode']!='airband':raise ValueError('Select a configured voice receiver.')
            if name not in old['zones']:raise ValueError('Unknown saved zone.')
            if any(r['mode']=='acars' and r['active']==name for r in old['receivers'].values()) or re.match(r'^Station RX[12] acars(?: |$)',name):raise ValueError('This zone is reserved for ACARS.')
            c=copy.deepcopy(old);c['receivers'][i]['active']=name;validate(c)
            d={'action':'apply','config':c};op='apply'
        if op=='zone_settings':
            old=load()
            if d.get('expected')!=old:raise ValueError('Configuration changed; reload Zone Editor first')
            c=copy.deepcopy(old)
            c['zones']=d['zones']
            assignments=d['assignments']
            if set(assignments)!=set(IDS):raise ValueError('Invalid receiver assignments')
            for i in IDS:
                r=c['receivers'][i]
                if r['mode']=='acars' and (assignments[i]!=r['active'] or c['zones'].get(r['active'])!=old['zones'][r['active']]):
                    raise ValueError('RX'+i+' is not a voice receiver; use Station Setup to configure it.')
                r['active']=assignments[i]
            validate(c)
            for name,z in c['zones'].items():
                if any(abs(ch['mhz']-z['center_mhz'])>1.080000001 for ch in z['channels']):raise ValueError(f'{name}: channel outside maximum RF window')
            d={'action':'apply','config':c};op='apply'
        if op=='receiver_settings':
            c=load(); i=d.get('receiver')
            if i not in IDS:raise ValueError('Unknown receiver')
            r=c['receivers'][i]
            if r['mode']!='airband':raise ValueError('This receiver is not assigned to voice.')
            if r['driver']!='rtlsdr':raise ValueError('RSP uses driver defaults in this beta.')
            z=c['zones'][r['active']]
            if d.get('expected') != {'receiver':r,'zone':z}:raise ValueError('Configuration changed; refresh Setup first')
            gain=d.get('gain'); rate=d.get('sample_rate'); sql=d.get('squelch')
            if type(gain) not in (int,float) or not math.isfinite(gain) or not 0<=gain<=49.6:raise ValueError('Gain must be 0–49.6 dB')
            if type(rate) is not int or rate not in (1024000,2048000,2400000):raise ValueError('Unsupported sample rate')
            if not isinstance(sql,str) or not re.fullmatch(r'off|auto:[0-9]+(?:\.[0-9]+)?|manual:-[0-9]+(?:\.[0-9]+)?',sql):raise ValueError('Invalid squelch')
            if sql.startswith('auto:') and not 2<=float(sql[5:])<=20:raise ValueError('AUTO margin must be 2–20 dB')
            if sql.startswith('manual:') and not -100<=float(sql[7:])<=-20:raise ValueError('Manual threshold must be -100 to -20 dBFS')
            if sql!=z['squelch']:
                # Preserve saved zones and isolate other receivers. Reuse an identical variant if present.
                base=r['active']; base=re.sub(r' - SW SQL$| - RX[12] (?:AIRMON|NATIVE)(?: [0-9]+)?$','',base)
                new=copy.deepcopy(z);new['squelch']=sql
                if c['zones'].get(base)==new:name=base
                elif any(v==new for k,v in c['zones'].items() if k.startswith(base+' - ')):
                    name=next(k for k,v in c['zones'].items() if k.startswith(base+' - ') and v==new)
                else:
                    suffix=' - RX'+i+(' AIRMON' if sql=='off' else ' NATIVE'); name=base[:50-len(suffix)]+suffix
                    j=2
                    while name in c['zones'] and c['zones'][name]!=new:
                        tail=suffix+' '+str(j);name=base[:50-len(tail)]+tail;j+=1
                    c['zones'][name]=new
                r['active']=name
            r['gain']=gain;r['sample_rate']=rate
            d={'action':'apply','config':c};op='apply'
        if op=='apply':
            old=load();c=validate(d['config'])
            if not station_apply and direct_slot is None and any({k:r[k] for k in ('serial','mode','driver')}!={k:old['receivers'][i][k] for k in ('serial','mode','driver')} or (r['mode']!='airband' and bank(c,i)!=bank(old,i)) for i,r in c['receivers'].items()):
                raise ValueError('Use Station Setup to assign physical receivers.')
            changed=[i for i in IDS if bank(old,i)!=bank(c,i)]
            devices=scan() if not zone_save or changed else []
            for i,r in c['receivers'].items():
                if (not zone_save or i in changed) and (direct_slot is None or i==direct_slot) and r['mode']!='off' and sum(x['serial']==r['serial'] for x in devices)!=1:raise ValueError('RX'+i+' missing or ambiguous hardware.')
            running=[i for i in changed if ctl('is-active',UNITS['rx'+i],check=False)=='active']
            started=[]
            try:
                for i in changed:ctl('stop',UNITS['rx'+i])
                save(c);wait_bridge(c)
                targets=IDS if station_apply else (direct_slot,) if direct_slot is not None else ()
                start_slots=set(running)|{i for i in targets if c['receivers'][i]['mode']!='off' and ctl('is-active',UNITS['rx'+i],check=False)!='active'}
                for i in start_slots:
                    if c['receivers'][i]['mode']!='off':
                        started.append(i);ctl('start',UNITS['rx'+i]);verify(c,i)
            except Exception:
                for i in set(changed)|set(started):ctl('stop',UNITS['rx'+i],check=False)
                save(old)
                try:wait_bridge(old)
                except Exception:pass
                for i in running:ctl('start',UNITS['rx'+i],check=False)
                raise
            message='Saved and receiver startup checks passed. '+(', '.join('RX'+i for i in changed)+' reconfigured; unaffected receivers left running.' if changed else 'No receiver restart required.')
            try:configuration_event(old,c)
            except Exception as e:
                print(f'Configuration history write failed: {e!r}',flush=True)
                message+=' WARNING: configuration saved but event history write failed.'
            return {'message':message}
        if op in ('start','stop','restart') and service in ('rx1','rx2','deck'):
            if service.startswith('rx') and op!='stop' and load()['receivers'][service[-1]]['mode']=='off':raise ValueError('Receiver is disabled; assign hardware in Station Setup.')
            ctl(op,UNITS[service]);
            if op!='stop' and service.startswith('rx'):verify(load(),service[-1])
            return {'message':f'{service}: {op} completed'}
        if op=='logs' and service in UNITS:
            p=subprocess.run(['journalctl','--user-unit',UNITS[service],'-n','60','--no-pager'],capture_output=True,text=True,timeout=5)
            return {'message':p.stdout or p.stderr or 'No journal entries available'}
        if op=='discover':
            p=subprocess.run(['/usr/bin/xng','devices'],capture_output=True,text=True,timeout=15)
            return {'message':p.stdout+'\n'+p.stderr}
        raise ValueError('Unsupported action')
