"""AirMon ADS-B sources: local readsb and optional adsb.lol and ADS-B Exchange snapshots."""
import control_access as access
import json, math, os, ipaddress, threading, time, re, gzip
from pathlib import Path
from urllib.parse import urlsplit, quote
from email.utils import parsedate_to_datetime
import urllib.request, urllib.error
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

ROOT=Path(__file__).resolve().parent
CONFIG=ROOT/'adsb-config.json'
LEDGER=ROOT/'adsb-network-budget.json'
EXCHANGE_LEDGER=ROOT/'adsb-exchange-budget.json'
EXCHANGE_HOST='adsbexchange-com1.p.rapidapi.com'
EXCHANGE_BLOCK_MEMORY=''
DEFAULT={'enabled':False,'url':'http://127.0.0.1/tar1090/data/aircraft.json','provider':'local',
         'lat':None,'lon':None,'postal_code':'','country':'US','place':'','radius':100,'tier':'anonymous','api_key':'','exchange_key':'','exchange_limit':120,'exchange_consent':False}
# Conservative budgets below the provider's published quotas.
TIERS={'anonymous':(180,480),'adhoc':(90,960),'feeder':(15,5760)}
LOCK=threading.Lock()
WAKE=threading.Event()
LOOKUP_LOCK=threading.Lock()
LOOKUP_LAST=-10.0
STATE={'status':'checking','aircraft':[],'last_success':None,'source_time':None,'messages':None,'error':None}
REV=0
MAX_BYTES=4*1024*1024

def number(v):
    return v if isinstance(v,(int,float)) and not isinstance(v,bool) and math.isfinite(v) else None

def postal_input(country,code):
    if not isinstance(country,str) or not isinstance(code,str):raise ValueError('Enter a country and postal code.')
    country=country.strip().upper();code=code.strip().upper()
    if not re.fullmatch(r'[A-Z]{2}',country):raise ValueError('Enter a two-letter country code.')
    if country=='US':
        if not re.fullmatch(r'[0-9]{5}',code):raise ValueError('Enter a five-digit US ZIP code.')
    elif not re.fullmatch(r'[A-Z0-9][A-Z0-9 -]{0,14}',code):
        raise ValueError('Enter a valid postal code.')
    return country,code

def validate(d):
    if not isinstance(d,dict) or type(d.get('enabled')) is not bool or not isinstance(d.get('url'),str):
        raise ValueError('Provide enabled setting and local feed URL.')
    url=d['url'].strip()
    p=urlsplit(url)
    if len(url)>512 or p.scheme!='http' or p.username or p.password or p.query or p.fragment or not p.path.startswith('/') or not p.hostname:
        raise ValueError('Use an HTTP LAN IPv4 URL, including the JSON path.')
    try: ip=ipaddress.IPv4Address(p.hostname);port=p.port
    except ValueError:raise ValueError('Use the feeder IPv4 address and a valid port.')
    nets=[ipaddress.IPv4Network(n) for n in ('10.0.0.0/8','172.16.0.0/12','192.168.0.0/16','127.0.0.0/8')]
    if not any(ip in n for n in nets) or port==0 or any(ord(c)<33 or ord(c)>126 for c in url):
        raise ValueError('Only private LAN or loopback HTTP feeds are allowed.')
    provider=d.get('provider','local');tier=d.get('tier','anonymous')
    if provider not in ('local','adsblol','adsbx') or tier not in TIERS:raise ValueError('Invalid source or access tier.')
    lat=number(d.get('lat'));lon=number(d.get('lon'));radius=d.get('radius',100);key=d.get('api_key','')
    if lat is not None and not -90<=lat<=90 or lon is not None and not -180<=lon<=180:raise ValueError('Invalid map center.')
    if provider!='local' and (lat is None or lon is None):raise ValueError('Enter monitoring latitude and longitude.')
    if type(radius) is not int or not 1<=radius<=250:raise ValueError('Radius must be 1–250 NM.')
    if not isinstance(key,str) or len(key)>512 or any(ord(c)<33 or ord(c)>126 for c in key):raise ValueError('Invalid API key.')
    if provider=='adsblol' and tier!='anonymous' and not key:raise ValueError('This tier requires a provider API key.')
    exchange_key=d.get('exchange_key','');exchange_limit=d.get('exchange_limit',120);exchange_consent=d.get('exchange_consent',False)
    if not isinstance(exchange_key,str) or len(exchange_key)>512 or any(ord(c)<33 or ord(c)>126 for c in exchange_key):raise ValueError('Invalid ADS-B Exchange key.')
    if type(exchange_limit) is not int or not 1<=exchange_limit<=288:raise ValueError('ADS-B Exchange daily limit must be 1–288.')
    if type(exchange_consent) is not bool:raise ValueError('Invalid paid API consent.')
    if provider=='adsbx' and d['enabled'] and (not exchange_key or not exchange_consent):raise ValueError('ADS-B Exchange requires its own RapidAPI key and paid API confirmation.')
    if provider!='adsbx' or not d['enabled']:exchange_consent=False
    country=d.get('country','US');postal=d.get('postal_code','');place=d.get('place','')
    if not isinstance(postal,str) or not isinstance(place,str) or len(place)>180 or any(ord(c)<32 for c in place):raise ValueError('Invalid location label.')
    if postal:
        country,postal=postal_input(country,postal)
        if lat is None or lon is None:raise ValueError('Location requires coordinates.')
    else:
        country='US';place=''
    return {'country':country,'postal_code':postal,'place':place,'enabled':d['enabled'],'url':url,'provider':provider,'lat':lat,'lon':lon,'radius':radius,'tier':tier,'api_key':key,'exchange_key':exchange_key,'exchange_limit':exchange_limit,'exchange_consent':exchange_consent}

def load():
    if not CONFIG.exists():return DEFAULT.copy()
    return validate(json.loads(CONFIG.read_text()))

def atomic(path,d):
    tmp=path.with_suffix('.tmp')
    fd=os.open(tmp,os.O_WRONLY|os.O_CREAT|os.O_TRUNC,0o600)
    with os.fdopen(fd,'w') as f:
        os.chmod(tmp,0o600);json.dump(d,f,indent=2);f.flush();os.fsync(f.fileno())
    os.replace(tmp,path)
    fd=os.open(path.parent,os.O_DIRECTORY)
    try:os.fsync(fd)
    finally:os.close(fd)

def public_config(cfg):
    d={k:v for k,v in cfg.items() if k not in ('api_key','exchange_key')}
    d['has_key']=bool(cfg['api_key']);d['has_exchange_key']=bool(cfg['exchange_key'])
    return d

# Global per-instance UTC-day budget; no reset when switching sources or keys.
def ledger_path(cfg):return EXCHANGE_LEDGER if cfg['provider']=='adsbx' else LEDGER

def ledger(cfg):
    path=ledger_path(cfg)
    if not path.exists():return {'day':int(time.time()//86400),'used':0,'last':0,'retry_at':0}
    d=json.loads(path.read_text())
    if not isinstance(d,dict) or type(d.get('day')) is not int or type(d.get('used')) is not int or d['used']<0 or any(number(d.get(k)) is None or d[k]<0 for k in ('last','retry_at')):
        raise ValueError('Request ledger invalid; network requests stopped.')
    if not isinstance(d.get('blocked',''),str):raise ValueError('Invalid block state.')
    today=int(time.time()//86400)
    if d['day']>today:raise ValueError('System clock moved backward; network requests paused.')
    if d['day']<today:d.update(day=today,used=0)
    return d

def budget(cfg):
    interval,limit=(max(300,math.ceil(86400/cfg['exchange_limit'])),cfg['exchange_limit']) if cfg['provider']=='adsbx' else TIERS[cfg['tier']]
    try:
        d=ledger(cfg);now=time.time();next_at=max(d['last']+interval,d['retry_at'])
        if d['used']>=limit:next_at=max(next_at,(d['day']+1)*86400)
        blocked=(EXCHANGE_BLOCK_MEMORY or d.get('blocked','')) if cfg['provider']=='adsbx' else ''
        return {'used':d['used'],'limit':limit,'interval':interval,'next_at':None if blocked else next_at,'error':blocked or None,'blocked':bool(blocked)}
    except Exception:return {'used':None,'limit':limit,'interval':interval,'next_at':None,'error':'Request budget unavailable; network polling paused.'}

def reserve(cfg):
    """Called under LOCK. Count attempts before issuing an external request."""
    b=budget(cfg)
    if b['error'] or b['next_at']>time.time():return False
    d=ledger(cfg);d['used']+=1;d['last']=time.time();atomic(ledger_path(cfg),d)
    return True

def backoff(cfg,seconds):
    d=ledger(cfg);d['retry_at']=max(d['retry_at'],time.time()+seconds);atomic(ledger_path(cfg),d)

def block_exchange(cfg,code):
    global EXCHANGE_BLOCK_MEMORY
    EXCHANGE_BLOCK_MEMORY=f'ADS-B Exchange HTTP {code}: polling paused. Check plan, key or quota, then explicitly resume in settings.'
    d=ledger(cfg);d['blocked']=EXCHANGE_BLOCK_MEMORY;atomic(ledger_path(cfg),d)

class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self,*a,**kw):return None
OPENER=urllib.request.build_opener(urllib.request.ProxyHandler({}),NoRedirect())

def normalize(items,network=False,center=None):
    rows=[]
    for a in items:
        if not isinstance(a,dict):continue
        h=a.get('hex')
        if not isinstance(h,str) or not h or len(h)>16:continue
        row={'hex':h,'flight':str(a.get('flight') or '').strip()[:32],'type':str(a.get('type') or '')[:32]}
        for k in ('lat','lon','gs','track','calc_track','seen','seen_pos','r_dst','r_dir','rssi','alt_geom','alt_baro'):row[k]=number(a.get(k))
        if a.get('alt_baro')=='ground':row['alt_baro']='ground'
        if row['lat'] is None or row['lon'] is None or not(-90<=row['lat']<=90 and -180<=row['lon']<=180):row['lat']=row['lon']=None
        if network:
            # Network RSSI / receiver range are not local measurements.
            row['rssi']=row['r_dst']=row['r_dir']=None
            if row['lat'] is not None:
                a1,a2=math.radians(center[0]),math.radians(row['lat'])
                dlat=a2-a1;dlon=math.radians(row['lon']-center[1])
                q=math.sin(dlat/2)**2+math.cos(a1)*math.cos(a2)*math.sin(dlon/2)**2
                row['r_dst']=3440.065*2*math.asin(math.sqrt(max(0,min(1,q))))
        rows.append(row)
    return rows

def fetch_json(req,timeout):
    with OPENER.open(req,timeout=timeout) as r:
        if r.headers.get('Content-Encoding','').lower()=='gzip':
            with gzip.GzipFile(fileobj=r) as stream:raw=stream.read(MAX_BYTES+1)
        else:raw=r.read(MAX_BYTES+1)
    if len(raw)>MAX_BYTES:raise ValueError('Feed exceeds size limit.')
    d=json.loads(raw)
    if not isinstance(d,dict):raise ValueError('Invalid aircraft JSON.')
    return d

def lookup_postal(country,code):
    # Explicit authenticated lookup only; independent from ADS-B polling and its budget.
    global LOOKUP_LAST
    country,code=postal_input(country,code)
    if not LOOKUP_LOCK.acquire(blocking=False):raise RuntimeError('Another lookup is in progress; try again.')
    try:
        now=time.monotonic()
        if now-LOOKUP_LAST<3:raise RuntimeError('Wait a few seconds before retrying.')
        LOOKUP_LAST=now
        url='https://api.zippopotam.us/'+country.lower()+'/'+quote(code,safe='')
        req=urllib.request.Request(url,headers={'Accept':'application/json','User-Agent':'AirMon/0.4.0e'})
        d=fetch_json(req,5)
        places=d.get('places')
        if not isinstance(places,list):raise ValueError('No matching postal code.')
        results=[]
        for row in places[:25]:
            if not isinstance(row,dict):continue
            try:lat=float(row['latitude']);lon=float(row['longitude'])
            except (KeyError,TypeError,ValueError):continue
            if not (-90<=lat<=90 and -180<=lon<=180):continue
            label=', '.join(str(row.get(k) or '').strip() for k in ('place name','state abbreviation') if row.get(k))
            label=''.join(c for c in label if ord(c)>=32)[:180] or code
            results.append({'lat':lat,'lon':lon,'place':label})
        if not results:raise ValueError('No matching postal code.')
        return {'country':country,'postal_code':code,'places':results}
    finally:LOOKUP_LOCK.release()

def read_feed(cfg):
    network=cfg['provider']!='local'
    h={'Accept':'application/json','User-Agent':'AirMon/0.4.0e'}
    if cfg['provider']=='adsbx':
        url=f"https://{EXCHANGE_HOST}/v2/lat/{cfg['lat']:.6f}/lon/{cfg['lon']:.6f}/dist/{cfg['radius']}/"
        h['X-RapidAPI-Host']=EXCHANGE_HOST;h['X-RapidAPI-Key']=cfg['exchange_key'];h['Accept-Encoding']='gzip'
    elif network:
        url=f"https://api.adsb.lol/v2/point/{cfg['lat']:.6f}/{cfg['lon']:.6f}/{cfg['radius']}"
        if cfg['api_key']:h['x-api-key']=cfg['api_key']
    else:url=cfg['url'];h['Cache-Control']='no-cache'
    d=fetch_json(urllib.request.Request(url,headers=h),5 if network else 3)
    items=d.get('ac' if network else 'aircraft');stamp=number(d.get('now'))
    if not isinstance(items,list) or stamp is None:raise ValueError('Invalid aircraft JSON.')
    if network:
        stamp=stamp/1000 if stamp>100000000000 else stamp
        if d.get('msg') not in (None,'No error'):raise ValueError('Provider returned an error.')
    if not 0<stamp<time.time()+86400:raise ValueError('Invalid feed timestamp.')
    return normalize(items,network,(cfg['lat'],cfg['lon'])),stamp,number(d.get('messages'))

FEED_PATHS=('/tar1090/data/aircraft.json','/data/aircraft.json','/dump1090-fa/data/aircraft.json','/aircraft.json')
FEED_TEST_LOCK=threading.Lock()
def test_local_feed(host='',url=''):
    # No discovery beyond the explicitly entered LAN IP and fixed JSON paths.
    if url:
        if not isinstance(url,str):raise ValueError('Invalid URL.')
        candidates=[url]
    else:
        if not isinstance(host,str) or not re.fullmatch(r'[0-9.]+(?::[0-9]{1,5})?',host.strip()):raise ValueError('Enter a LAN IPv4 address, optionally with :port.')
        candidates=['http://'+host.strip()+path for path in FEED_PATHS]
    if not FEED_TEST_LOCK.acquire(blocking=False):raise ValueError('Another feeder test is running.')
    errors=[]
    try:
        for candidate in candidates:
            cfg=validate(dict(DEFAULT,url=candidate,enabled=True))
            try:
                rows,stamp,_=read_feed(cfg)
                age=round(time.time()-stamp,1)
                if age>60 or age< -30:raise ValueError('Feed timestamp is stale or clock differs; check feeder time.')
                return {'url':candidate,'aircraft':len(rows),'age':age}
            except Exception as e:errors.append(str(e)[:140])
        raise ValueError('No current aircraft JSON found. Check IP, port, feeder service and path. '+('; '.join(errors))[:400])
    finally:FEED_TEST_LOCK.release()

def snapshot():
    with LOCK:
        d=STATE.copy();cfg=CFG.copy();d['config']=public_config(cfg)
        b=budget(cfg) if cfg['provider']!='local' else None
    t=time.time()
    d['budget']=b;d['poll_interval']=b['interval'] if b else 2
    d['age']=None if d['source_time'] is None else round(t-d['source_time'],1)
    d['last_success_age']=None if d['last_success'] is None else round(max(0,t-d['last_success']),1)
    fresh=max(10,d['poll_interval']+15) if b else 10
    expire=max(30,d['poll_interval']+60) if b else 30
    if not cfg['enabled']:d['status']='disabled'
    elif d['source_time'] is not None and (abs(d['age'])>expire or d['last_success_age']>expire):d['status']='unavailable'
    elif d['source_time'] is not None and (d['age']>fresh or d['age']< -5 or d['last_success_age']>fresh):d['status']='stale'
    if cfg['enabled'] and b and b['error']:d['error']=b['error'];d['status']='stale' if d['last_success'] and d['status']!='unavailable' else 'unavailable'
    d['tracked']=len(d['aircraft']);d['positioned']=sum(a['lat'] is not None for a in d['aircraft'])
    return d

def retry_seconds(exc):
    retry=exc.headers.get('Retry-After') if exc.headers else None
    try:return max(60,int(retry))
    except (ValueError,TypeError):
        try:return max(60,parsedate_to_datetime(retry).timestamp()-time.time())
        except Exception:return 900

def worker():
    while True:
        network=False;do_fetch=False
        with LOCK:
            cfg=CFG.copy();revision=REV;network=cfg['provider']!='local'
            if cfg['enabled']:
                try:do_fetch=reserve(cfg) if network else True
                except Exception:STATE.update(status='unavailable',error='Cannot save request budget; network polling paused.')
                if network and not do_fetch:
                    b=budget(cfg)
                    if b['error']:STATE.update(error=b['error'])
                    elif b['used']>=b['limit']:STATE.update(error='AirMon daily network request budget exhausted.')
        if do_fetch:
            try:
                rows,stamp,msg=read_feed(cfg)
                result={'status':'online','aircraft':rows,'last_success':time.time(),'source_time':stamp,'messages':msg,'error':None}
                if stamp>time.time()+5:result['error']='Feed clock is ahead of AirMon.'
            except Exception as e:
                with LOCK:
                    old=STATE.copy()
                    if network and isinstance(e,urllib.error.HTTPError):
                        if cfg['provider']=='adsbx' and e.code in (401,402,403,429):
                            try:block_exchange(cfg,e.code)
                            except Exception:pass
                        elif e.code==429:
                            try:backoff(cfg,retry_seconds(e))
                            except Exception:pass
                        elif e.code in (401,403):
                            try:backoff(cfg,900)
                            except Exception:pass
                error='Network feed unavailable'
                if network and isinstance(e,urllib.error.HTTPError):error=f'Network provider HTTP {e.code}'
                elif not network:error=str(e)[:200]
                result=dict(old,status='stale' if old['last_success'] is not None else 'unavailable',error=error)
            with LOCK:
                if REV==revision:STATE.update(result)
        # Local polling stays at 2 sec; network checks budget each 2 sec without issuing requests.
        WAKE.wait(2);WAKE.clear()

class Handler(BaseHTTPRequestHandler):
    def setup(self):
        super().setup();self.connection.settimeout(5)
    def send(self,code,obj,mime='application/json'):
        b=json.dumps(obj,allow_nan=False).encode() if mime=='application/json' else obj
        self.send_response(code);self.send_header('Content-Type',mime);self.send_header('Content-Length',str(len(b)));self.send_header('Cache-Control','no-store');self.send_header('X-Content-Type-Options','nosniff');self.end_headers();self.wfile.write(b)
    def do_GET(self):
        path=urlsplit(self.path).path
        if path in ('/','/settings'):self.send(200,(ROOT/'adsb.html').read_bytes(),'text/html; charset=utf-8')
        elif path=='/api/access':self.send(200,access.status())
        elif path=='/control-ui.js':self.send(200,(ROOT/'control-ui.js').read_bytes(),'application/javascript; charset=utf-8')
        elif path=='/api/adsb':self.send(200,snapshot())
        else:self.send(404,{'error':'Not found'})
    def do_POST(self):
        global CFG,REV,EXCHANGE_BLOCK_MEMORY
        if self.path=='/api/access':access.verify_request(self);return
        if self.path not in ('/api/settings','/api/location','/api/feed-test'):self.send(404,{'error':'Not found'});return
        try:
            if not access.allowed(self):self.send(403,{'error':'Control access denied'});return
            n=int(self.headers.get('Content-Length','0'))
            if not 0<n<=4096 or self.headers.get_content_type()!='application/json':raise ValueError('Invalid settings request.')
            patch=json.loads(self.rfile.read(n))
            if not isinstance(patch,dict):raise ValueError('Invalid settings request.')
            if self.path=='/api/feed-test':
                try:self.send(200,test_local_feed(patch.get('host',''),patch.get('url','')))
                except ValueError as e:self.send(400,{'error':str(e)})
                return
            if self.path=='/api/location':
                try:self.send(200,lookup_postal(patch.get('country','US'),patch.get('postal_code','')))
                except ValueError as e:self.send(400,{'error':str(e)})
                except urllib.error.HTTPError as e:self.send(404 if e.code==404 else 502,{'error':'Postal code not found.' if e.code==404 else 'Location service unavailable. Enter coordinates manually.'})
                except RuntimeError as e:self.send(429,{'error':str(e)})
                except Exception:self.send(502,{'error':'Location service unavailable. Enter coordinates manually.'})
                return
            with LOCK:
                d=dict(CFG,**patch)
                if ('lat' in patch or 'lon' in patch) and 'postal_code' not in patch and (d['lat'],d['lon'])!=(CFG['lat'],CFG['lon']):
                    d.update(postal_code='',place='',country='US')
                if patch.get('clear_key') is True:d['api_key']=''
                elif not patch.get('api_key'):d['api_key']=CFG['api_key']
                if patch.get('clear_exchange_key') is True:d['exchange_key']=''
                elif not patch.get('exchange_key'):d['exchange_key']=CFG['exchange_key']
                # A new paid source, re-enable, or changed key requires explicit authorization.
                if d.get('provider')=='adsbx' and d.get('enabled') and (CFG['provider']!='adsbx' or not CFG['enabled'] or d['exchange_key']!=CFG['exchange_key']) and patch.get('exchange_consent') is not True:
                    raise ValueError('Paid API confirmation is required.')
                new=validate(d)
                if new['enabled'] and new['provider']=='local' and (not CFG['enabled'] or CFG['provider']!='local' or new['url']!=CFG['url']):
                    try:test_local_feed(url=new['url'])
                    except ValueError as e:self.send(400,{'error':str(e)});return
                if patch.get('resume_exchange') is True:
                    if new['provider']!='adsbx' or not new['enabled'] or patch.get('exchange_consent') is not True:raise ValueError('Select and confirm paid API access before resuming.')
                    dledger=ledger(new);dledger.pop('blocked',None);atomic(EXCHANGE_LEDGER,dledger);EXCHANGE_BLOCK_MEMORY=''
                atomic(CONFIG,new);CFG=new;REV+=1
                STATE.update(status='checking',aircraft=[],last_success=None,source_time=None,messages=None,error=None)
            WAKE.set();self.send(200,{'ok':True})
        except (ValueError,TypeError):self.send(400,{'error':'Invalid source settings. Check URL, coordinates, radius, key, paid API confirmation and daily limit.'})
        except Exception:self.send(500,{'error':'Settings could not be saved.'})
    def log_message(self,*args):pass

if __name__=='__main__':
    CFG=load()
    server=ThreadingHTTPServer(('0.0.0.0',8094),Handler)
    threading.Thread(target=worker,daemon=True).start()
    server.serve_forever()
