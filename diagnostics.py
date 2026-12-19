#!/usr/bin/env python3
import control_access as access
import asyncio, json, math, os, re, shutil, subprocess, threading, time, urllib.request
from collections import defaultdict, deque
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from websockets.asyncio.client import connect

from management import authorized, action, status as service_status
from settings import load, channels as configured_channels, ports, IDS
ROOT=Path(__file__).resolve().parent
lock=threading.Lock(); audio=defaultdict(lambda: {'packets':0,'bytes':0,'last':None,'sizes':set(),'recent':deque()}); state={'connected':False,'error':'Connecting'}
identities={}
async def monitor():
    while True:
        try:
            async with connect('ws://127.0.0.1:8093/audio',compression=None,open_timeout=3) as ws:
                with lock: state.update(connected=True,error='')
                async for msg in ws:
                    if isinstance(msg,str):
                        meta=json.loads(msg).get('channels',[])
                        with lock:
                            new={x['id']:x for x in meta}
                            for f in list(audio):
                                if identities.get(f)!=new.get(f):audio.pop(f,None)
                            identities.clear();identities.update(new)
                        continue
                    if len(msg)<4: continue
                    f=int.from_bytes(msg[:4],'little'); n=len(msg)-4; now=time.monotonic()
                    with lock:
                        a=audio[f]; a['packets']+=1; a['bytes']+=n; a['last']=now; a['sizes'].add(n); a['recent'].append((now,n))
                        while a['recent'] and a['recent'][0][0]<now-5: a['recent'].popleft()
        except Exception as e:
            with lock: state.update(connected=False,error=str(e))
        finally:
            with lock: state['connected']=False
        await asyncio.sleep(2)

def read(path):
    try:return Path(path).read_text().strip()
    except OSError:return ''
def command(*args):
    try:return subprocess.check_output(args,stderr=subprocess.DEVNULL,text=True,timeout=2).strip()
    except (OSError,subprocess.SubprocessError):return 'unavailable'
def cpu():
    x=list(map(int,read('/proc/stat').splitlines()[0].split()[1:9]));return sum(x),x[3]+x[4]
prev=cpu(); snapshot={}
def collect():
    global prev,snapshot
    while True:
        start=time.monotonic(); raw=''; err=''; latency=None; channels={}; counters={}
        errors=[];times=[]
        try:c=load()
        except Exception:c=None
        for i in IDS:
            if c and c['receivers'][i]['mode']=='off':continue
            if c:
                for ch in configured_channels(c,i):channels[str(ch['id'])]={'label':ch['n'],'freq_hz':ch['f'],'rx':i}
            try:
                t=time.monotonic()
                with urllib.request.urlopen(f'http://127.0.0.1:{ports(i)[1]}/metrics',timeout=.6) as r:body=r.read().decode()
                times.append((time.monotonic()-t)*1000);raw+=f'# RX{i}\n'+body+'\n'
                for line in body.splitlines():
                    m=re.match(r'xng_airband_(\w+)\{([^}]*)\}\s+(\S+)',line)
                    if m and c:
                        f=re.search(r'freq="(\d+)"',m[2]);
                        if not f:continue
                        for ch in configured_channels(c,i):
                            if ch['f']!=int(f[1]):continue
                            try:v=float(m[3]);channels[str(ch['id'])][m[1]]=v if math.isfinite(v) else None
                            except ValueError:pass
                    elif line.startswith(('xng_samples_total','xng_frames_total','xng_radio_')):counters['RX'+i+' '+line.rsplit(' ',1)[0]]=line.rsplit(' ',1)[-1]
            except Exception as e:errors.append(f'RX{i}: {e}')
        err='; '.join(errors);latency=round(sum(times)/len(times),2) if times else None
        cur=cpu();dt=cur[0]-prev[0]; usage=round(100*(1-(cur[1]-prev[1])/dt),1) if dt else None;prev=cur
        mem={k:int(v.split()[0]) for k,v in (l.split(':',1) for l in read('/proc/meminfo').splitlines()) if k in ('MemTotal','MemAvailable','SwapTotal','SwapFree')}
        temp=read('/sys/class/thermal/thermal_zone0/temp'); disk=shutil.disk_usage('/')
        ps=command('ps','-eo','pid,pcpu,rss,comm,args');procs=[]
        for line in ps.splitlines()[1:]:
            p=line.split(None,4)
            if len(p)==5 and (p[3]=='xng' or any(x in p[4] for x in ('lab.py','diagnostics.py')) and p[3].startswith('python')):procs.append({'pid':p[0],'cpu':p[1],'rss_kib':p[2],'name':p[3]})
        now=time.monotonic()
        with lock:
            aud={}
            for f,a in audio.items():
                while a['recent'] and a['recent'][0][0]<now-5:a['recent'].popleft()
                aud[str(f)]={'packets':a['packets'],'bytes':a['bytes'],'age':round(now-a['last'],2),'sizes':sorted(a['sizes']),'bytes_sec':round(sum(n for _,n in a['recent'])/5),'freq_hz':identities.get(f,{}).get('f'),'rx':identities.get(f,{}).get('rx')}
            link=dict(state)
        snapshot={'receiver_modes':{i:c['receivers'][i]['mode'] for i in IDS} if c else {},'timestamp':time.strftime('%Y-%m-%d %H:%M:%S %Z'),'metrics_error':err,'latency_ms':latency,'channels':channels,'audio':aud,'link':link,'cpu':usage,'cores':os.cpu_count(),'memory':mem,'temperature_c':float(temp)/1000 if temp else None,'throttled':command('vcgencmd','get_throttled'),'disk_free_gib':round(disk.free/2**30,1),'load':read('/proc/loadavg'),'uptime_s':float(read('/proc/uptime').split()[0]),'processes':procs,'counters':counters,'raw':raw}
        time.sleep(1)
class Handler(BaseHTTPRequestHandler):
    def do_POST(self):
        if self.path=='/api/access':access.verify_request(self);return
        if self.path!='/api/control':self.send_error(404);return
        try:
            if self.headers.get('Content-Type','').split(';')[0]!='application/json':self.send_error(415);return
            n=int(self.headers.get('Content-Length','0'))
            if not 0<n<=65536:self.send_error(413);return
            d=json.loads(self.rfile.read(n))
            if not access.allowed(self,d.get('action') in ('rtl_serial_start','rtl_serial_finish')):self.json_reply({'error':'Control access denied'},403);return
            result=action(d)
            self.json_reply(result)
        except Exception as e:self.json_reply({'error':str(e)},400)
    def json_reply(self,obj,code=200):
        b=json.dumps(obj,allow_nan=False).encode();self.send_response(code);self.send_header('Content-Type','application/json');self.send_header('Cache-Control','no-store');self.send_header('Content-Length',str(len(b)));self.end_headers();self.wfile.write(b)
    def do_GET(self):self.reply(False)
    def do_HEAD(self):self.reply(True)
    def reply(self,head):
        if self.path=='/api/access':data=json.dumps(access.status()).encode();typ='application/json'
        elif self.path=='/control-ui.js':data=(ROOT/'control-ui.js').read_bytes();typ='application/javascript; charset=utf-8'
        elif self.path=='/api/config':data=json.dumps({'config':load(),'services':service_status()}).encode();typ='application/json'
        elif self.path=='/api/status':data=json.dumps(snapshot,allow_nan=False).encode();typ='application/json'
        elif self.path=='/':data=(ROOT/'index.html').read_bytes();typ='text/html; charset=utf-8'
        else:self.send_error(404);return
        self.send_response(200);self.send_header('Content-Type',typ);self.send_header('Content-Length',str(len(data)));self.send_header('Cache-Control','no-store');self.end_headers()
        if not head:self.wfile.write(data)
    def log_message(self,*args):pass
if __name__=='__main__':
    threading.Thread(target=lambda:asyncio.run(monitor()),daemon=True).start();threading.Thread(target=collect,daemon=True).start()
    print('AirMon diagnostics: http://0.0.0.0:8092',flush=True)
    try:ThreadingHTTPServer(('0.0.0.0',8092),Handler).serve_forever()
    except KeyboardInterrupt:pass
