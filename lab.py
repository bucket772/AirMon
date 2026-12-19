import control_access as access
import asyncio,json,time,urllib.request,threading
from http.server import ThreadingHTTPServer,BaseHTTPRequestHandler
from websockets.asyncio.server import serve
from websockets.http11 import Response
from websockets.datastructures import Headers
from settings import ROOT,load,channels,ports,IDS
from inventory import inventory, save_name, authorized
from history import Collector, report
hardware={}
# None = diagnostic client (all streams); dict = selected deck channels.
clients={}; ready={}; current={}; metrics={}; applied=None
last_audio={}
health={}


def fetch_health(i,serial):
    with urllib.request.urlopen(f'http://127.0.0.1:{ports(i)[1]}/metrics',timeout=1) as r:
        lines=r.read().decode().splitlines()
    values={}
    for line in lines:
        for key in ('samples','read_errors','overflows'):
            if line.startswith('xng_radio_'+key+'_total{') and any('serial='+serial+end in line for end in ('"',',')):
                values[key]=int(float(line.rsplit(None,1)[1]))
    if 'samples' not in values:raise ValueError('IQ counter unavailable')
    return values

def classify_health(previous,values,now):
    if values is None:return {'state':'unavailable','at':now}
    state='checking'
    if previous and 'samples' in previous:
        if values['samples']<previous['samples']:state='recovering'
        elif any(values.get(k,0)>previous.get(k,0) for k in ('read_errors','overflows')):state='degraded'
        elif values['samples']>previous['samples']:state='online'
        else:state='stalled'
    return dict(values,state=state,at=now)

async def health_worker():
    global health,hardware
    while True:
        try:
            c=load()
            results=await asyncio.gather(*(asyncio.to_thread(fetch_health,i,c['receivers'][i]['serial']) if c['receivers'][i]['mode']!='off' else asyncio.sleep(0) for i in IDS),return_exceptions=True)
            now=time.monotonic(); updated={}
            for i,v in zip(IDS,results):
                if c['receivers'][i]['mode']=='off':continue
                r=c['receivers'][i]; identity=(r['serial'],r['active'],r['mode'])
                prev=health.get(i,{})
                h=classify_health(prev if prev.get('identity')==identity else {},None if isinstance(v,Exception) else v,now)
                updated[i]=dict(h,identity=identity,zone=r['active'],mode=r['mode'],channel_count=len(c['zones'][r['active']]['channels']))
            health=updated
            hardware=(await asyncio.to_thread(inventory,load()))["receivers"]

        except Exception:
            health={}
        await asyncio.sleep(2)

def health_snapshot():
    now=time.monotonic(); result={}
    for i,h in health.items():
        state=h['state'] if now-h['at']<6 else 'unavailable'
        if applied and (applied['receivers'][i]['serial'],applied['receivers'][i]['active'],applied['receivers'][i]['mode'])!=h['identity']:state='checking'
        elif state=='online' and h['mode']=='airband' and not any(str(c['rx'])==i and c['id'] in ready for c in current.values()):state='degraded'
        result[i]={'state':state,'zone':h['zone'],'mode':h['mode'],'channel_count':h['channel_count']}
    return result

def activity():
    now=time.monotonic()
    return [p for p,(identity,at) in last_audio.items()
            if ready.get(p)==identity and now-at<.6]
def allowed(q,p,identity):
    selection=clients.get(q)
    return q in clients and (selection is None or selection.get(p)==identity)
def metadata():
    return json.dumps({'channels':list(current.values()),'metrics':metrics,
                       'hardware':hardware,'activity':activity(), 'receiver_health':health_snapshot(), 'rf_windows': {i: {'center_mhz':applied['zones'][applied['receivers'][i]['active']]['center_mhz'], 'sample_rate':applied['receivers'][i]['sample_rate'], 'zone':applied['receivers'][i]['active']} for i in IDS if applied["receivers"][i]["mode"]=="airband"} if applied else {}, 'source_squelch': {i:applied['zones'][applied['receivers'][i]['active']]['squelch'] for i in IDS if applied["receivers"][i]["mode"]=="airband"} if applied else {}})
class Audio(asyncio.DatagramProtocol):
    def __init__(self,p):self.p=p
    def datagram_received(self,data,addr):
        if len(data) not in (640,960) or self.p not in ready:return
        # Per-channel queue entry carries the identity so stale packets can be discarded.
        identity=ready[self.p]
        last_audio[self.p]=(identity,time.monotonic())
        packet=self.p.to_bytes(4,'little')+data
        for q in tuple(clients):
            if not allowed(q,self.p,identity):continue
            if q.full():q.get_nowait()
            q.put_nowait((self.p,identity,packet))
def fetch(i):
    with urllib.request.urlopen(f'http://127.0.0.1:{ports(i)[0]}/api/airband',timeout=2) as r:return json.load(r)['channels']
async def telemetry_worker():
    global current,ready,metrics,applied
    while True:
        try:c=load()
        except Exception:await asyncio.sleep(.25);continue
        results=await asyncio.gather(*(asyncio.to_thread(fetch,i) if c['receivers'][i]['mode']=='airband' else asyncio.sleep(0) for i in IDS),return_exceptions=True)
        new={};m={};rdy={}
        for i,res in zip(IDS,results):
            chs=channels(c,i)
            if not chs:continue
            for ch in chs:new[ch['id']]=ch
            if isinstance(res,Exception):
                print(f"RX{i} API error: {res!r}", flush=True)
                continue
            by={(x.get('sdr'),x['freq_hz']):x for x in res}
            # Verify complete bank identity before admitting any audio.
            if set(by)!={(ch['serial'],ch['f']) for ch in chs}:
                print(f"RX{i} identity mismatch: {list(by)}", flush=True)
                continue
            if any(by[(ch['serial'],ch['f'])].get('modulation')!=ch['modulation'] or by[(ch['serial'],ch['f'])].get('label')!=ch['n'] for ch in chs):continue
            for ch in chs:
                p=ch['id'];x=by[(ch['serial'],ch['f'])];m[p]={**(x.get('status') or {}),'label':ch['n'],'rx':i,'freq_hz':ch['f']};rdy[p]=tuple(ch.items())
        current,ready,metrics=new,rdy,m
        applied=c
        payload=metadata()
        for q in tuple(clients):
            if q.full():q.get_nowait()
            q.put_nowait((None,None,payload))
        await asyncio.sleep(.25)
async def telemetry():
    global ready, metrics
    while True:
        try:
            await telemetry_worker()
        except Exception as e:
            ready = {}
            metrics = {}
            print(f"Telemetry recovery: {e!r}", flush=True)
            import traceback
            traceback.print_exc()
            await asyncio.sleep(1)

async def handler(ws):
    selective=ws.request.path=='/deck-audio'
    q=asyncio.Queue(maxsize=128);clients[q]={} if selective else None
    q.put_nowait((None,None,metadata()))
    async def receive():
        async for raw in ws:
            if not selective:continue
            if not isinstance(raw,str) or len(raw)>4096:continue
            try:
                msg=json.loads(raw)
                requested=msg.get('subscribe')
                if not isinstance(requested,list) or len(requested)>6:continue
                selected={}
                for ch in requested:
                    if not isinstance(ch,dict) or type(ch.get('id')) is not int:continue
                    p=ch['id']
                    if current.get(p)==ch:selected[p]=tuple(current[p].items())
                clients[q]=selected
            except (ValueError,TypeError,AttributeError):continue
    async def send():
        advertised=None
        while True:
            p,identity,data=await q.get()
            if p is not None and (ready.get(p)!=identity or not allowed(q,p,identity)):continue
            # Metadata must precede any audio for a new mapping, even if a
            # slow client's queue dropped an earlier metadata update.
            config=list(current.values())
            if p is None or config!=advertised:
                await asyncio.wait_for(ws.send(metadata()),1)
                advertised=config
            if p is not None and ready.get(p)==identity and allowed(q,p,identity):await asyncio.wait_for(ws.send(data),1)
    tasks=[asyncio.create_task(send()),asyncio.create_task(receive())]
    try:await asyncio.wait(tasks,return_when=asyncio.FIRST_COMPLETED)
    finally:
        clients.pop(q,None)
        for t in tasks:t.cancel()
        await asyncio.gather(*tasks,return_exceptions=True)
async def http(conn,req):
    if req.path in ('/audio','/deck-audio'):return None
    return Response(404,'Not Found',Headers([('Content-Length','0')]),b'')
async def history_worker():
    collector=Collector()
    while True:
        try:
            if applied:
                await asyncio.to_thread(collector.record,list(current.values()),dict(metrics),applied,health_snapshot(),dict(health))
        except Exception as e:print(f"History error: {e!r}",flush=True)
        await asyncio.sleep(1)

async def main():
    loop=asyncio.get_running_loop();transports=[]
    for i in IDS:
        for p in range(ports(i)[2],ports(i)[2]+12):
            t,_=await loop.create_datagram_endpoint(lambda p=p:Audio(p),local_addr=('127.0.0.1',p));transports.append(t)
    task=asyncio.create_task(telemetry())
    health_task=asyncio.create_task(health_worker())
    history_task=asyncio.create_task(history_worker())
    try:
        async with serve(handler,'0.0.0.0',8093,process_request=http,compression=None):await asyncio.Future()
    finally:
        task.cancel();health_task.cancel();history_task.cancel()
        await asyncio.gather(task,health_task,history_task,return_exceptions=True)
        for t in transports:t.close()
class Deck(BaseHTTPRequestHandler):
    def do_GET(self):
        if self.path=='/api/access':access.reply(self,access.status());return
        if self.path in ('/control-ui.js','/zone-switch.js'):b=(ROOT/self.path[1:]).read_bytes();typ='application/javascript; charset=utf-8'
        elif self.path=='/api/bridge':b=json.dumps({'config':applied,'ready':list(ready),'clients':[{'mode':'diagnostics' if sel is None else 'deck','subscribed':list(ready) if sel is None else [p for p,identity in sel.items() if ready.get(p)==identity]} for sel in list(clients.values())]}).encode();typ='application/json'
        elif self.path=='/api/receiver-settings':b=json.dumps(load()).encode();typ='application/json'
        elif self.path=='/api/hardware':
            import serial_setup
            data=inventory(load());pending=serial_setup.pending()
            data['serial_pending']={k:pending[k] for k in ('old','new','usb_path','devnum')} if pending else None
            b=json.dumps(data).encode();typ='application/json'
        elif self.path in ('/api/history','/api/history?hours=168'):
            try:b=json.dumps(report(168 if '?' in self.path else 24)).encode();typ='application/json'
            except Exception:self.send_error(503,'Statistics unavailable');return
        elif self.path=='/statistics':b=(ROOT/'statistics.html').read_bytes();typ='text/html; charset=utf-8'
        elif self.path=='/allocation':b=(ROOT/'allocation.html').read_bytes();typ='text/html; charset=utf-8'
        elif self.path=='/zones':b=(ROOT/'zones.html').read_bytes();typ='text/html; charset=utf-8'
        elif self.path=='/station':b=(ROOT/'station.html').read_bytes();typ='text/html; charset=utf-8'
        elif self.path=='/hardware':b=(ROOT/'setup.html').read_bytes();typ='text/html; charset=utf-8'
        elif self.path=='/setup':b=(ROOT/'setup_home.html').read_bytes();typ='text/html; charset=utf-8'
        elif self.path=='/':b=(ROOT/'deck.html').read_bytes();typ='text/html; charset=utf-8'
        else:self.send_error(404);return
        self.send_response(200);self.send_header('Content-Type',typ);self.send_header('Cache-Control','no-store');self.send_header('Content-Length',str(len(b)));self.end_headers();self.wfile.write(b)
    def do_POST(self):
        if self.path=='/api/access':access.verify_request(self);return
        if self.path in ('/api/receiver-settings','/api/zones','/api/station','/api/hardware/serial','/api/zone-select','/api/receiver-assign'):
            try:
                if not access.allowed(self,self.path=='/api/hardware/serial'):access.reply(self,{'error':'Control access denied; check token or local access mode.'},403);return
                token=access.token()
                n=int(self.headers.get('Content-Length','0'))
                if not 0<n<=65536:self.send_error(400);return
                d=json.loads(self.rfile.read(n));d['action']={'/api/zones':'zone_settings','/api/zone-select':'zone_select','/api/receiver-assign':'receiver_assign','/api/receiver-settings':'receiver_settings','/api/station':d.get('action'),'/api/hardware/serial':d.get('action')}[self.path]
                if self.path=='/api/station' and d['action'] not in ('station_plan','station_apply'):raise ValueError('Invalid station action')
                if self.path=='/api/hardware/serial' and d['action'] not in ('rtl_serial_start','rtl_serial_finish'):raise ValueError('Invalid serial action')
                req=urllib.request.Request('http://127.0.0.1:8092/api/control',data=json.dumps(d).encode(),headers={'Content-Type':'application/json','X-AirMon-Token':token})
                try:
                    with urllib.request.urlopen(req,timeout=100) as r:b=r.read();code=r.status
                except urllib.error.HTTPError as e:b=e.read();code=e.code
            except Exception as e:b=json.dumps({'error':str(e)}).encode();code=400
            self.send_response(code);self.send_header('Content-Type','application/json');self.send_header('Content-Length',str(len(b)));self.end_headers();self.wfile.write(b);return
        if self.path!='/api/hardware/name':self.send_error(404);return
        try:
            if not access.allowed(self):access.reply(self,{'error':'Control access denied'},403);return
            n=int(self.headers.get('Content-Length','0'))
            if not 0<n<=2048:self.send_error(400);return
            d=json.loads(self.rfile.read(n));save_name(d['serial'],d['name'],load())
            b=b'{"ok":true}'
        except (ValueError,KeyError,TypeError):self.send_error(400,'Invalid name or serial');return
        except Exception:self.send_error(500);return
        self.send_response(200);self.send_header('Content-Type','application/json');self.send_header('Content-Length',str(len(b)));self.end_headers();self.wfile.write(b)
    def log_message(self,*a):pass
if __name__=='__main__':
    server=ThreadingHTTPServer(('0.0.0.0',8091),Deck);threading.Thread(target=server.serve_forever,daemon=True).start()
    try:asyncio.run(main())
    except KeyboardInterrupt:pass
