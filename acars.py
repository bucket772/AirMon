"""AirMon: local-only acarsdec-compatible UDP collector and bounded message history."""
import argparse
from contextlib import closing
from acars_format import hints, decoder_hints

import json
import math
import re
import os
import socket
import sqlite3
import threading
import time
from pathlib import Path
from urllib.parse import urlsplit, parse_qs
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

ROOT = Path(__file__).resolve().parent
DB = ROOT / 'acars-history.sqlite3'
UDP_PORT = 5550
HTTP_PORT = 8095
MAX_ROWS = 10000
MAX_AGE = 7 * 86400
MAX_PACKET = 16384
LOCK = threading.Lock()
SESSION = dict(accepted=0, rejected=0, storage_errors=0, last_message=None, last_test=None, collector_error=None)
TEST = None
STARTED = time.monotonic()

def clean(value, limit):
    if not isinstance(value, str):
        return ''
    return ''.join(ch for ch in value if (32 <= ord(ch) <= 126 or 160 <= ord(ch) <= 0x10ffff and not 0xd800 <= ord(ch) <= 0xdfff) or ch in '\n\t')[:limit]

def number(value):
    return value if type(value) in (int, float) and math.isfinite(value) else None

ASSEMBLY_STATES = {'complete', 'in progress', 'out of sequence', 'duplicate', 'skipped'}

def assembly(raw):
    status = raw.get('assstat') if isinstance(raw, dict) else None
    return status if isinstance(status, str) and status in ASSEMBLY_STATES else None

def normalize(raw, received):
    if not isinstance(raw, dict):
        raise ValueError('Expected one ACARS JSON object.')
    freq = number(raw.get('freq'))
    # acarsdec uses MHz; restrict initial collector to VHF ACARS data.
    if freq is None or not 118 <= freq <= 137:
        raise ValueError('Invalid VHF frequency.')
    label = clean(raw.get('label'), 2)
    mode = clean(raw.get('mode'), 1)
    if len(label) != 2 or not mode:
        raise ValueError('Missing ACARS label or mode.')
    stamp = number(raw.get('timestamp'))
    if stamp is None or not 0 < stamp <= received + 300:
        stamp = None
    app = raw.get('app')
    return dict(received=received, timestamp=stamp, freq=round(freq, 5),
                mode=mode, label=label, tail=clean(raw.get('tail'), 24),
                flight=clean(raw.get('flight'), 24), text=clean(raw.get('text'), 4096),
                station=clean(raw.get('station_id'), 64),
                msgno=clean(raw.get('msgno'), 16), block_id=clean(raw.get('block_id'), 4),
                level=number(raw.get('level')), error=number(raw.get('error')),
                crc_ok=raw.get('crc_ok') if type(raw.get('crc_ok')) is bool else None,
                parity_errors=number(raw.get('parity_errors')),
                decoder=clean(app.get('name'), 32) if isinstance(app, dict) else '',
                assembly=assembly(raw), test=raw.get('airmon_test') is True)

READER_CLASSES = ('complete','incomplete','error')
def parsed_raw(value):
    try:
        d=json.loads(value) if value else None
        return d if isinstance(d,dict) else {}
    except (ValueError,TypeError,RecursionError):
        return {}

def reader_class(m, raw):
    # Zero reported errors is not an independent CRC verification.
    if not isinstance(raw,dict):raw={}
    inner=raw.get('libacars')
    if not isinstance(inner,dict):inner={}
    if (m.get('crc_ok') is False or (m.get('parity_errors') or 0)>0
        or m.get('error') not in (0,None) or inner.get('crc_ok') is False or inner.get('err')):
        return 'error'
    state=assembly(raw) or m.get('assembly')
    if state=='duplicate':return 'hidden'
    if not m.get('text','').strip():return 'hidden'
    if (m.get('error')==0 or m.get('crc_ok') is True) and inner.get('complete') is not False:
        if state=='complete' or (state=='skipped' and raw.get('end') is True):
            return 'complete'
    return 'incomplete'

def connect():
    c=sqlite3.connect(DB, timeout=3)
    c.row_factory=sqlite3.Row
    return c

def initialize():
    # Set restrictive permissions for DB and SQLite sidecars even on first boot.
    os.umask(0o077)
    with closing(connect()) as c, c:
        c.execute('PRAGMA journal_mode=WAL')
        c.execute('PRAGMA synchronous=NORMAL')
        c.execute('PRAGMA wal_autocheckpoint=128')
        c.execute('PRAGMA max_page_count=16384')
        c.execute('CREATE TABLE IF NOT EXISTS messages (id INTEGER PRIMARY KEY AUTOINCREMENT, received REAL NOT NULL, freq REAL NOT NULL, label TEXT NOT NULL, flight TEXT NOT NULL, tail TEXT NOT NULL, body TEXT NOT NULL, payload TEXT NOT NULL)')
        c.execute('CREATE INDEX IF NOT EXISTS messages_received ON messages(received)')
        if 'raw_json' not in {row[1] for row in c.execute('PRAGMA table_info(messages)')}:
            c.execute('ALTER TABLE messages ADD COLUMN raw_json TEXT')
        # Additive cache: old versions continue to use their explicit column lists.
        # Backfill at most 128 rows at once, so old history remains intact.
        if 'reader_class' not in {row[1] for row in c.execute('PRAGMA table_info(messages)')}:
            c.execute('ALTER TABLE messages ADD COLUMN reader_class TEXT')
        while True:
            batch=c.execute('SELECT id,payload,raw_json FROM messages WHERE reader_class IS NULL LIMIT 128').fetchall()
            if not batch:break
            for row in batch:
                try:category=reader_class(json.loads(row['payload']),parsed_raw(row['raw_json']))
                except (ValueError,TypeError,AttributeError,RecursionError):category='incomplete'
                c.execute('UPDATE messages SET reader_class=? WHERE id=?',(category,row['id']))
        c.execute('CREATE INDEX IF NOT EXISTS messages_reader_class_id ON messages(reader_class,id)')

    os.chmod(DB, 0o600)

def prune(c, now):
    c.execute('DELETE FROM messages WHERE received < ?', (now-MAX_AGE,))
    c.execute('DELETE FROM messages WHERE id <= (SELECT id FROM messages ORDER BY id DESC LIMIT 1 OFFSET ?)', (MAX_ROWS,))

def record(c, m, raw):
    c.execute('INSERT INTO messages(received,freq,label,flight,tail,body,payload,raw_json,reader_class) VALUES(?,?,?,?,?,?,?,?,?)',
              (m['received'],m['freq'],m['label'],m['flight'],m['tail'],m['text'],json.dumps(m,ensure_ascii=True,allow_nan=False),raw,reader_class(m,parsed_raw(raw))))
    prune(c, m['received'])
    c.commit()

def ingest(sock):
    global TEST
    with closing(connect()) as c:
        c.execute('PRAGMA synchronous=NORMAL')
        c.execute('PRAGMA wal_autocheckpoint=128')
        c.execute('PRAGMA max_page_count=16384')
        sock.settimeout(1)
        last_prune=0
        while True:
            now=time.time()
            if now-last_prune>=60:
                try:
                    prune(c,now);c.commit()
                    with LOCK:SESSION['collector_error']=None
                except sqlite3.Error:
                    c.rollback()
                    with LOCK:SESSION.update(collector_error='History storage unavailable.')
                last_prune=now
            try: raw,_=sock.recvfrom(MAX_PACKET+1)
            except socket.timeout:continue
            try:
                if len(raw)>MAX_PACKET:raise ValueError('Oversize packet')
                original=raw.decode('utf-8-sig');m=normalize(json.loads(original),time.time())
            except (ValueError,TypeError,UnicodeError,OverflowError,RecursionError):
                with LOCK:SESSION['rejected']+=1
                continue
            if m['test']:
                with LOCK:TEST=m;SESSION['last_test']=m['received']
                continue
            try:
                record(c,m,raw.decode('utf-8'))
                with LOCK:
                    SESSION['accepted']+=1;SESSION['last_message']=m['received'];SESSION['collector_error']=None
            except sqlite3.Error:
                c.rollback()
                with LOCK:
                    SESSION['storage_errors']+=1;SESSION['collector_error']='History storage unavailable.'

def query(params):
    search=params.get('q',[''])[0][:100].strip()
    label=params.get('label',[''])[0][:2].strip().upper()
    freq=params.get('freq',[''])[0].strip()
    before=params.get('before',[''])[0]
    minutes=params.get('minutes',[''])[0]
    if minutes and minutes not in ('1','3','5','10'):
        raise ValueError('Invalid active window.')
    limit=300 if minutes else 100
    args=[];conditions=['received >= ?'];args.append(time.time()-MAX_AGE)
    if minutes:
        conditions.append('received >= ?');args.append(time.time()-int(minutes)*60)
    # SQL parameters, literal search (no wildcard semantics).
    if search:
        conditions.append("instr(lower(flight||' '||tail||' '||body), lower(?)) > 0")
        args.append(search)
    if params.get('hide_routine',['0'])[0]=='1':conditions.append("NOT (trim(body)='' AND label IN ('Q0','_d'))")
    if label:conditions.append('upper(label)=?');args.append(label)
    if freq:
        try:n=float(freq)
        except ValueError:raise ValueError('Invalid frequency.')
        if not math.isfinite(n) or not 118<=n<=137:raise ValueError('Invalid frequency.')
        conditions.append('abs(freq-?)<0.00005');args.append(n)
    if before:
        try:n=int(before)
        except ValueError:raise ValueError('Invalid history cursor.')
        if not 0<n<2**63:raise ValueError('Invalid history cursor.')
        conditions.append('id<?');args.append(n)
    with closing(connect()) as c, c:
        rows=c.execute('SELECT id,payload,raw_json FROM messages WHERE '+' AND '.join(conditions)+' ORDER BY id DESC LIMIT ?',args+[limit+1]).fetchall()
        total=c.execute('SELECT count(*),max(received) FROM messages WHERE received >= ?',(time.time()-MAX_AGE,)).fetchone()
        recent=c.execute('SELECT count(*) FROM messages WHERE received>=?', (time.time()-3600,)).fetchone()[0]
        counts=[dict(freq=r[0],count=r[1]) for r in c.execute('SELECT freq,count(*) FROM messages WHERE received>=? GROUP BY freq ORDER BY count(*) DESC LIMIT 16',(time.time()-MAX_AGE,))]
    messages=[]
    for row in rows[:limit]:
        m=dict(json.loads(row['payload']),id=row['id'],has_raw=row['raw_json'] is not None)
        # Older v0.4.1b captures retained the decoder JSON but not the assembly status.
        raw=None
        if row['raw_json'] is not None:
            try:
                raw=json.loads(row['raw_json'])
                m['assembly']=assembly(raw)
                m['end']=raw.get('end') if isinstance(raw,dict) and type(raw.get('end')) is bool else None
            except (ValueError, TypeError, RecursionError):m['assembly']=None
        else:m['assembly']=None
        m['display']=decoder_hints(m,raw);messages.append(m)
    with LOCK:
        session=SESSION.copy()
        demo=TEST.copy() if TEST and time.time()-TEST['received']<600 else None
    last=session['last_message']
    status='storage_error' if session['collector_error'] else 'receiving' if last and time.time()-last<300 else 'listening'
    if demo:demo['display']=hints(demo);demo['has_raw']=False
    return dict(format_version='0.5.0-rc7',status=status, retained=total[0], last_received=total[1], last_hour=recent,
                counts=counts, session=session, test=demo, messages=messages,
                next_before=messages[-1]['id'] if not minutes and len(rows)>limit else None,
                active_truncated=bool(minutes and len(rows)>limit),
                retention_days=7,max_rows=MAX_ROWS,udp_port=UDP_PORT)

def flight_identity(flight,tail):
    # Do not match blank, placeholder or obviously damaged identifiers.
    return (isinstance(flight,str) and isinstance(tail,str)
            and re.fullmatch(r'[A-Z0-9]{2}[0-9]{3,4}[A-Z]?',flight)
            and any(ch in '123456789' for ch in flight[2:])
            and flight not in ('GS0001','XA0001')
            and re.fullmatch(r'\.?[A-Z0-9][A-Z0-9-]{3,8}',tail))

def report_name(label,body):
    if label=='H1':
        match=re.search(r'^\s*A\s+RPT\d{1,3}\s+PG\d{1,2}\s+([A-Z0-9 /-]{4,70})\s*$',body,re.M)
        if body.startswith('#CFB/BLVBOCR') and match:return match[1].strip()
        for pattern,name in (('#M1BFPN','Flight plan'),('#M1BPOS','Position report'),
                             ('#CFBPAGE','Diagnostic report'),('#DFB','Aircraft data'),
                             ('#CFB','Aircraft system'),('#M1BRESREQ','FMC response')):
            if body.startswith(pattern):return name
    for tag,desc in (('POSRPT','Position report'),('DEPMSG','Departure'),('INRANG','In-range')):
        if label in ('80','10') and re.match(r'^\s*[A-Z0-9]{4}\s+'+tag+r'\s',body):return desc
    return 'Label '+label

def reader_query(params):
    category=params.get('category',['complete'])[0]
    if category not in READER_CLASSES:raise ValueError('Invalid message category.')
    pin=params.get('id',[''])[0]
    if pin:
        pin=int(pin)
        if not 0<pin<2**63:raise ValueError('Invalid message ID.')
    compact=params.get('compact',['0'])[0]
    if compact not in ('0','1','2'):raise ValueError('Invalid view.')
    flight=params.get('flight',[''])[0]; tail=params.get('tail',[''])[0]
    scoped='flight' in params or 'tail' in params
    if scoped and (category!='complete' or not flight_identity(flight,tail)):
        raise ValueError('Invalid flight selection.')
    include_flights=params.get('flights',['0'])[0]=='1'
    cutoff=time.time()-MAX_AGE
    active_cutoff=max(cutoff,time.time()-7200)
    row=None;older=None;newer=None;unread=0; flight_reports=[]; recent_flights=[]
    with closing(connect()) as c, c:
        c.execute('BEGIN')
        counts={key:0 for key in READER_CLASSES}
        for r in c.execute('SELECT reader_class,count(*) AS n FROM messages WHERE received>=? GROUP BY reader_class',(cutoff,)):
            if r['reader_class'] in counts:counts[r['reader_class']]=r['n']
        where='reader_class=? AND received>=?'
        args=(category,cutoff)
        if scoped:
            where+=' AND flight=? AND tail=? AND received>=?'
            args+=(flight,tail,active_cutoff)
        latest=c.execute('SELECT max(id) AS id FROM messages WHERE '+where,args).fetchone()['id']
        if pin:
            row=c.execute('SELECT id,payload,raw_json FROM messages WHERE '+where+' AND id=?',args+(pin,)).fetchone()
        elif latest is not None:
            row=c.execute('SELECT id,payload,raw_json FROM messages WHERE '+where+' AND id=?',args+(latest,)).fetchone()
        if row:
            ident=row['id']
            older=c.execute('SELECT max(id) AS id FROM messages WHERE '+where+' AND id<?',args+(ident,)).fetchone()['id']
            newer=c.execute('SELECT min(id) AS id FROM messages WHERE '+where+' AND id>?',args+(ident,)).fetchone()['id']
            unread=c.execute('SELECT count(*) FROM messages WHERE '+where+' AND id>?',args+(ident,)).fetchone()[0]
        # Only the full reader needs this context. The compact Flight Deck
        # request remains unchanged and does not incur extra grouping work.
        if category=='complete' and compact=='0' and not scoped:
            if row:
                chosen=json.loads(row['payload'])
                if flight_identity(chosen.get('flight'),chosen.get('tail')):
                    # Exact tail + transmitted flight identifier, bounded to a
                    # two-hour neighborhood to avoid linking later rotations.
                    flight_reports=[dict(id=r['id'],received=r['received'],label=r['label'],msgno=r['msgno'],title=report_name(r['label'],r['preview']))
                        for r in c.execute("""SELECT id,received,label,json_extract(payload,'$.msgno') AS msgno,substr(body,1,200) AS preview
                            FROM messages WHERE reader_class='complete' AND flight=? AND tail=?
                            AND received>=? AND received<=? ORDER BY id DESC LIMIT 100""",
                            (chosen['flight'],chosen['tail'],max(cutoff,chosen['received']-7200),chosen['received']+7200))]
                    if not any(r['id']==row['id'] for r in flight_reports):
                        flight_reports.append(dict(id=row['id'],received=chosen['received'],label=chosen['label'],msgno=chosen.get('msgno')))
        if category=='complete' and (include_flights or compact=='0'):
            for r in c.execute("""SELECT flight,tail,max(id) AS id,count(*) AS n,max(received) AS received
                    FROM messages WHERE reader_class='complete' AND received>=?
                    GROUP BY flight,tail ORDER BY id DESC LIMIT 100""",(active_cutoff,)):
                if flight_identity(r['flight'],r['tail']):
                    recent_flights.append(dict(r))
                    if len(recent_flights)>=50:break
    message=None
    if row:
        raw=parsed_raw(row['raw_json'])
        message=dict(json.loads(row['payload']),id=row['id'],has_raw=row['raw_json'] is not None)
        message['assembly']=assembly(raw) or message.get('assembly')
        message['end']=raw.get('end') if type(raw.get('end')) is bool else None
        message['display']=decoder_hints(message,raw)
        if compact=='1':
            # Retain only the fields used by Flight Deck, not raw text or JSON.
            display=message['display']
            summary=dict(description=display.get('description'),airline=display.get('airline'),
                         details=display.get('details',[])[:2])
            text=message.get('text','')
            preview=text[:160] if not display.get('details') and not display.get('fold') and len(text)<=160 else ''
            message={k:message.get(k) for k in ('id','received','flight','tail','freq','label','station')}
            message.update(display=summary,preview=preview)
    with LOCK:
        session=SESSION.copy()
        demo=TEST.copy() if TEST and time.time()-TEST['received']<600 else None
    last=session['last_message']
    status='storage_error' if session['collector_error'] else 'receiving' if last and time.time()-last<300 else 'listening'
    return dict(version='0.5.0-rc7',category=category,counts=counts,message=message,latest_id=latest,
                older_id=older,newer_id=newer,newer_count=unread,expired=bool(pin and row is None),
                status=status,last_received=last,test=demo is not None,flight_reports=flight_reports,recent_flights=recent_flights)

def collector_health():
    info={}
    try:
        for line in Path('/proc/self/status').read_text().splitlines():
            key,_,value=line.partition(':')
            if key in ('VmRSS','RssAnon','Threads'):
                info[key]=int(value.split()[0])
    except (OSError,ValueError,IndexError):pass
    fd_count=db_handles=None
    try:
        fds=list(Path('/proc/self/fd').iterdir())
        fd_count=db_handles=0
        for fd in fds:
            try: target=os.readlink(fd)
            except OSError:continue
            fd_count+=1
            if target in tuple(str(DB)+suffix for suffix in ('','-wal','-shm')):db_handles+=1
    except OSError:pass
    sizes={}
    for suffix,name in (('','database_bytes'),('-wal','wal_bytes')):
        try:sizes[name]=Path(str(DB)+suffix).stat().st_size
        except OSError:sizes[name]=None
    with LOCK:session=SESSION.copy()
    return dict(version='0.5.0-rc7', uptime_seconds=int(time.monotonic()-STARTED),
                rss_kib=info.get('VmRSS'),anon_kib=info.get('RssAnon'),
                threads=info.get('Threads'),fd_count=fd_count,db_handles=db_handles,
                session=session,**sizes)

class Handler(BaseHTTPRequestHandler):
    def setup(self):
        super().setup();self.connection.settimeout(5)
    def handle(self):
        # A browser closing a request is not a collector failure.
        try:
            super().handle()
        except (BrokenPipeError, ConnectionResetError):
            pass
    def respond(self, code, obj, mime='application/json', cors=0):
        b=json.dumps(obj,allow_nan=False).encode() if mime=='application/json' else obj
        self.send_response(code);self.send_header('Content-Type',mime);self.send_header('Content-Length',str(len(b)))
        self.send_header('Cache-Control','no-store');self.send_header('X-Content-Type-Options','nosniff')
        self.send_header('Referrer-Policy','no-referrer')
        if cors:
            # Read-only reader/health endpoint for the designated same-host AirMon page.
            self.send_header('Vary','Origin')
            try:
                origin=urlsplit(self.headers.get('Origin',''))
                local=urlsplit('//'+self.headers.get('Host',''))
                if origin.scheme=='http' and origin.port==cors and origin.hostname and origin.hostname==local.hostname:
                    self.send_header('Access-Control-Allow-Origin',self.headers['Origin'])
            except ValueError:pass
        self.end_headers();self.wfile.write(b)
    def do_GET(self):
        u=urlsplit(self.path)
        if u.path=='/':self.respond(200,(ROOT/'acars.html').read_bytes(),'text/html; charset=utf-8')
        elif u.path=='/history':self.respond(200,(ROOT/'acars_history.html').read_bytes(),'text/html; charset=utf-8')
        elif u.path=='/api/acars/reader':
            try:
                if len(u.query)>256:raise ValueError('Query too long.')
                self.respond(200,reader_query(parse_qs(u.query,keep_blank_values=True,max_num_fields=6)),cors=8091)
            except (ValueError,OverflowError):self.respond(400,{'error':'Invalid reader request.'})
            except sqlite3.Error:self.respond(503,{'error':'History storage unavailable.'})
        elif u.path=='/api/acars/health':self.respond(200,collector_health(),cors=8092)
        elif u.path=='/api/acars/export':
            c=None
            try:
                c=connect()
                rows=c.execute('SELECT payload,raw_json FROM messages WHERE received>=? ORDER BY id',(time.time()-MAX_AGE,))
            except sqlite3.Error:
                if c:c.close()
                self.respond(503,{'error':'History storage unavailable.'});return
            try:
                self.send_response(200)
                self.send_header('Content-Type','application/json')
                self.send_header('Content-Disposition','attachment; filename="AirMon-ACARS-'+time.strftime('%Y%m%d-%H%M%S')+'.json"')
                self.send_header('Cache-Control','no-store')
                self.send_header('X-Content-Type-Options','nosniff')
                self.end_headers()
                self.wfile.write(b'[')
                first=True
                for payload,raw in rows:
                    self.wfile.write((('' if first else ',')+json.dumps({'message':json.loads(payload),'raw_json':raw},ensure_ascii=True)).encode('utf-8'))
                    first=False
                self.wfile.write(b']')
            except (OSError,sqlite3.Error,ValueError):pass
            finally:c.close()
        elif u.path=='/api/acars/raw':
            try:
                ident=int(parse_qs(u.query,max_num_fields=2).get('id',['0'])[0])
                if not 0<ident<2**63:raise ValueError()
                with closing(connect()) as c, c:
                    r=c.execute('SELECT raw_json FROM messages WHERE id=? AND received>=?',(ident,time.time()-MAX_AGE)).fetchone()
                if r is None:self.respond(404,{'error':'Message no longer retained.'})
                else:self.respond(200,{'raw':r[0]})
            except (ValueError,OverflowError):self.respond(400,{'error':'Invalid message ID.'})
            except sqlite3.Error:self.respond(503,{'error':'History storage unavailable.'})
        elif u.path=='/api/acars':
            try:
                if len(u.query)>1024:raise ValueError('Query too long.')
                self.respond(200,query(parse_qs(u.query,max_num_fields=8)))
            except (ValueError,OverflowError):
                self.respond(400,{'error':'Invalid search.'})
            except sqlite3.Error:
                self.respond(503,{'error':'History storage unavailable.'})
        else:self.respond(404,{'error':'Not found'})
    def log_message(self,*args):pass

def send_test():
    d={'airmon_test':True,'timestamp':time.time(),'freq':131.55,'mode':'2','label':'H1',
       'tail':'TEST','flight':'DEMO','text':'AIRMON TEST MESSAGE — simulated input, not received over the air.',
       'station_id':'AIRMON-TEST','app':{'name':'AirMon self-test'},'error':0}
    with socket.socket(socket.AF_INET,socket.SOCK_DGRAM) as s:s.sendto(json.dumps(d).encode(),('127.0.0.1',UDP_PORT))
    print('Sent synthetic test to UDP 127.0.0.1:5550. Open ACARS to verify.')

def main():
    parser=argparse.ArgumentParser();parser.add_argument('--test',action='store_true');parser.add_argument('--export',action='store_true',help='Export retained normalized and original JSON to stdout');args=parser.parse_args()
    if args.test:send_test();return
    if args.export:
        # Read only; old rows have no original decoder payload.
        with closing(sqlite3.connect(DB.as_uri()+'?mode=ro',uri=True)) as c:
            data=[{'message':json.loads(payload),'raw_json':raw} for payload,raw in c.execute('SELECT payload,raw_json FROM messages WHERE received>=? ORDER BY id',(time.time()-MAX_AGE,))]
        print(json.dumps(data,indent=2,ensure_ascii=True));return
    initialize()
    with socket.socket(socket.AF_INET,socket.SOCK_DGRAM) as udp:
        udp.bind(('127.0.0.1',UDP_PORT))
        with ThreadingHTTPServer(('0.0.0.0',HTTP_PORT),Handler) as http:
            worker=threading.Thread(target=ingest,args=(udp,),daemon=True)
            worker.start();http.timeout=1
            while worker.is_alive():http.handle_request()
            raise RuntimeError('ACARS collector stopped unexpectedly.')

if __name__=='__main__':main()
