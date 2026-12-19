"""Conservative offline display hints, not an operational flight-plan decoder."""
import re

# Curated starter list of common operator codes; not a global registry.
AIRLINES = {
    'AA': ('American Airlines','AAL'), 'DL': ('Delta Air Lines','DAL'),
    'UA': ('United Airlines','UAL'), 'WN': ('Southwest Airlines','SWA'),
    'B6': ('JetBlue','JBU'), 'F9': ('Frontier Airlines','FFT'),
    'NK': ('Spirit Airlines','NKS'), 'AS': ('Alaska Airlines','ASA'),
    'G4': ('Allegiant Air','AAY'), 'PT': ('Piedmont Airlines','PDT'),
    'MQ': ('Envoy Air','ENY'), 'OH': ('PSA Airlines','JIA'),
    'YX': ('Republic Airways','RPA'), 'EV': ('ExpressJet (legacy)','ASQ'),
    'LH': ('Lufthansa','DLH'), 'BA': ('British Airways','BAW'),
    'AF': ('Air France','AFR'), 'KL': ('KLM','KLM'),
    'AC': ('Air Canada','ACA'), 'VS': ('Virgin Atlantic','VIR'),
    'FX': ('FedEx Express','FDX'), '5X': ('UPS Airlines','UPS'),
    'CA': ('Air China','CCA'), 'MH': ('Malaysia Airlines','MAS'),
}
AIRPORTS = dict(KPHL='Philadelphia', KACY='Atlantic City', KTTN='Trenton',
    KILG='Wilmington', KEWR='Newark', KJFK='New York JFK', KLGA='New York LaGuardia',
    KBOS='Boston', KDCA='Washington National', KIAD='Washington Dulles', KBWI='Baltimore',
    KDTW='Detroit', KCLT='Charlotte', KATL='Atlanta', KMIA='Miami',
    KFLL='Fort Lauderdale', KRIC='Richmond', KORD='Chicago O Hare',
    KMDW='Chicago Midway', KDFW='Dallas Fort Worth', KDEN='Denver',
    KPHX='Phoenix', KLAX='Los Angeles', KSFO='San Francisco', KSEA='Seattle',
    KLAS='Las Vegas', KMCO='Orlando', KTPA='Tampa', KMSP='Minneapolis',
    KIAH='Houston Intercontinental', KHOU='Houston Hobby', KSLC='Salt Lake City')
LABELS = {'Q0':'Link test','_d':'General response','H1':'Aircraft system message',
          'H2':'Aircraft system message','5Z':'Airline-defined message',
          '1L':'Airline-defined message','22':'Airline-defined message'}

def hints(m):
    text=m.get('text','').strip(); label=m.get('label',''); flight=m.get('flight','').strip().upper()
    err=m.get('error')
    out={'description':LABELS.get(label,'Unclassified message'),'airline':None,
         'operator':None,'routine':not text and label in ('Q0','_d'),
         'details':[], 'quality':'zero' if err==0 else 'reported_error' if err is not None else 'unknown'}
    # Do not infer airline or fields from a record with reported errors or unknown quality.
    if err!=0 or m.get('crc_ok') is False or (m.get('parity_errors') or 0)>0:return out
    if re.fullmatch(r'[A-Z0-9]{2}[0-9]{3,4}[A-Z]?',flight) and re.search(r'[1-9]',flight[2:]) and flight[:2] in AIRLINES:
        out['airline'],out['operator']=AIRLINES[flight[:2]]
    if label!='H1':return out
    def field(name,value):
        if value:out['details'].append({'label':name,'value':value})
    def airport(name,code):field(name,code+(' · '+AIRPORTS[code] if code in AIRPORTS else ''))
    if text.startswith('#DFB'):
        out['description']='Aircraft data report'
        # Recognized /CC record layout, not a general parser for proprietary DFB data.
        match=re.search(r'/CC[^,\n/]+,[A-Z]{3}[0-9]{2},[0-9]{6},([A-Z]{4}),([A-Z]{4}),[0-9]{3,4}(?=/|,|$)',text)
        if match:
            airport('Reported departure',match[1]);airport('Reported destination',match[2])
    elif text.startswith('#M1BFPN'):
        out['description']='Flight-plan message'
        match=re.search(r':DA:([A-Z]{4}):AA:([A-Z]{4})(?=:|/|$)',text)
        if match:
            airport('Reported departure',match[1]);airport('Reported destination',match[2])
    elif text.startswith('#M1BPOS'):
        out['description']='Position report'
        # Extract only the well-formed waypoint/timing sequence seen in POA reports.
        match=re.match(r'^#M1BPOS([NS][0-9]{5}[EW][0-9]{6}),([A-Z0-9]{2,7}),([0-9]{6}),([0-9]{3}),([A-Z0-9]{2,7}),([0-9]{6}),([A-Z0-9]{2,7})(?:,|$)',text)
        if match:
            field('Reported waypoint sequence',' · '.join((match[2],match[5],match[7])))
    elif text.startswith('#M1BREQPWI'):out['description']='FMC PWI request'
    elif text.startswith('#M1BRESPWI'):out['description']='FMC PWI response'
    elif text.startswith('#M1BREJPWI'):out['description']='FMC PWI rejection'
    elif text.startswith(('#M1','#M2')):out['description']='Flight computer message'
    return out

# Structured fields are a display of the decoder's output, not a second decoder.
# Unknown schemas are left alone; never manufacture coordinates, units or route legs.
def decoder_hints(m, raw):
    out=hints(m)
    if m.get('error')!=0 or m.get('crc_ok') is False or (m.get('parity_errors') or 0)>0:
        return out
    if not isinstance(raw,dict):return out
    a=raw.get('libacars')
    if not isinstance(a,dict) or a.get('crc_ok') is False or a.get('err') or a.get('complete') is False:
        return out
    app=a.get('app')
    details=[]
    def val(v,limit=100):
        if not isinstance(v,str):return ''
        return ''.join(c for c in v if c.isprintable()).strip()[:limit]
    def field(label,v):
        t=val(v)
        if t and len(details)<8:details.append({'label':label,'value':t})
    def airport(label,v):
        if isinstance(v,str) and re.fullmatch(r'[A-Z]{4}',v):
            field(label,v+(' · '+AIRPORTS[v] if v in AIRPORTS else ''))
    def n(v,lo,hi):
        return v if type(v) in (int,float) and lo<=v<=hi else None
    def position(p):
        if not isinstance(p,dict):return
        lat=n(p.get('lat',p.get('latitude')),-90,90)
        lon=n(p.get('lon',p.get('longitude')),-180,180)
        if lat is not None and lon is not None:field('Reported position',f'{lat:.4f}, {lon:.4f}')
    def altitude(p):
        v=n(p.get('alt_ft'),-2000,100000)
        if v is not None:field('Reported altitude',f'{v:,.0f} ft')
    def route(origin,dest):
        airport('Reported departure',origin);airport('Reported destination',dest)
    desc=None;cat='system';fold=False
    if app=='flight_plan':
        desc='Flight-plan message';cat='flight';fold=True
        route(a.get('origin'),a.get('destination'))
        field('Route status',a.get('route_status'))
        field('Reported departure runway',a.get('departure_runway'))
        field('Departure procedure',a.get('departure_procedure'))
        field('Arrival procedure',a.get('arrival_procedure'))
        field('Approach procedure',a.get('approach_procedure'))
    elif app=='maintenance':
        desc='Aircraft maintenance report';cat='maintenance';fold=True
        field('Report',a.get('name') or a.get('report'))
        route(a.get('departure'),a.get('arrival'))
        field('Aircraft type',a.get('aircraft_type'));field('Reported phase',a.get('phase'))
        faults=a.get('faults')
        if isinstance(faults,list) and faults:field('Fault records in message',str(len(faults)))
        part=n(a.get('part'),1,1000);parts=n(a.get('parts'),1,1000)
        if part is not None and parts is not None and part<=parts:field('Report part',f'{part:g} / {parts:g}')
        # A report or fault code is not evidence of an emergency.
    elif app=='weather_obs':
        desc='Aircraft weather observations';cat='weather';fold=True
        route(a.get('departure'),a.get('arrival'))
        obs=a.get('observations')
        if isinstance(obs,list) and obs:
            field('Observation samples',str(len(obs)))
            p=obs[0]
            if isinstance(p,dict):
                position(p)
                t=n(p.get('temperature'),-150,150)
                if t is not None:field('Sample temperature (decoder value)',f'{t:g}')
    elif app=='adsc':
        desc='ADS-C report';cat='position';fold=True
        tags=a.get('tags')
        if isinstance(tags,list):
            p=next((t for t in tags if isinstance(t,dict) and t.get('tag')=='report'),None)
            if p:position(p);altitude(p)
    elif app=='cpdlc':
        desc='CPDLC message';cat='flight';fold=True
        field('Direction',a.get('direction'))
        field('Decoded text',a.get('text'))
    elif app=='fans_text':
        atis=a.get('atis')
        if isinstance(atis,dict):
            desc='ATIS data message';cat='flight';fold=True
            airport('Reported airport',atis.get('airport'))
            field('Message type',atis.get('kind'));field('ATIS type',atis.get('type'));field('Code',atis.get('code'))
    elif app=='media_advisory':
        desc='Communications link advisory';fold=True
        field('Reported link',a.get('current_link_name'))
        if type(a.get('established')) is bool:field('Link established','Yes' if a['established'] else 'No')
    elif app in ('cfb','q_series','airline5z'):
        desc=val(a.get('description')) or None
        route(a.get('origin'),a.get('destination'))
    elif app is None and any(k in a for k in ('depa','dsta','position','eta')):
        desc='Aircraft report';cat='position' if isinstance(a.get('position'),dict) else 'flight';fold=True
        route(a.get('depa'),a.get('dsta'));position(a.get('position'))
        eta=a.get('eta')
        if isinstance(eta,str) and re.fullmatch(r'(?:[01][0-9]|2[0-3])[0-5][0-9]',eta):
            field('Reported ETA (time as transmitted)',eta[:2]+':'+eta[2:])
    if desc:
        out.update(description=desc,category=cat,fold=fold,source='decoder',details=details or out['details'])
    return out

# Additional display formats, based on FAA FMC waypoint reporting (ARINC 702
# example), Airframes research H1/FPN and 80, and observed decoder JSON.
# These are summaries of received data, never clearances or navigation advice.
AIRLINES.update({'CV':('Cargolux','CLX'),'QK':('Jazz Aviation','JZA'),
                 '9E':('Endeavor Air','EDV'),'5Y':('Atlas Air','GTI'),
                 'SQ':('Singapore Airlines','SIA'),'WS':('WestJet','WJA'),
                 'GB':('ABX Air','ABX'),'BW':('Caribbean Airlines','BWA'),
                 'CM':('Copa Airlines','CMP')})
AIRPORTS.update(ELLX='Luxembourg',KBDL='Hartford',KHPN='Westchester County',
                TNCA='Aruba',MDSD='Santo Domingo',CYUL='Montreal',SEGU='Guayaquil')
_base_decoder_hints = decoder_hints

def clock(value):
    if re.fullmatch(r'(?:[01]\d|2[0-3])[0-5]\d(?:[0-5]\d)?',value or ''):
        return ':'.join(value[i:i+2] for i in range(0,len(value),2))+' UTC'
    return None

def arinc_position(value):
    m=re.fullmatch(r'([NS])(\d{2})(\d{3})([EW])(\d{3})(\d{3})',value)
    if not m:return None
    ns,lat,lmin,ew,lon,omin=m.groups()
    lat,lon,lmin,omin=map(int,(lat,lon,lmin,omin))
    if lat>90 or lon>180 or lmin>=600 or omin>=600 or (lat==90 and lmin) or (lon==180 and omin):return None
    return f'{lat:02d}° {lmin/10:04.1f}′ {ns}  {lon:03d}° {omin/10:04.1f}′ {ew}'

def decoder_hints(m,raw):
    out=_base_decoder_hints(m,raw)
    if m.get('error')!=0 or m.get('crc_ok') is False or (m.get('parity_errors') or 0)>0:return out
    raw=raw if isinstance(raw,dict) else {}
    a=raw.get('libacars')
    a=a if isinstance(a,dict) else {}
    if a.get('crc_ok') is False or a.get('err') or a.get('complete') is False:return out
    state=raw.get('assstat') or m.get('assembly')
    if not (state=='complete' or state=='skipped' and raw.get('end') is True):return out
    t=m.get('text','').strip();label=m.get('label')
    def add(name,value):
        if value and not any(f['label']==name for f in out['details']):
            out['details'].append({'label':name,'value':str(value)[:160]})
    def airport(name,code):
        if re.fullmatch('[A-Z]{4}',code or ''):add(name,code+(' · '+AIRPORTS[code] if code in AIRPORTS else ''))
    def kind(desc,category='system',fold=True):
        out.update(description=desc,category=category,fold=fold)
        out.setdefault('source','format hint')
    # Keep structured decoder values first. A known text prefix can refine a
    # generic description but should not overrule a specific decoder result.
    generic=out['description'] in ('Unclassified message','Flight computer message','Aircraft system message','Aircraft data report','Crew Flight Bag message','Airline-defined message')
    if a.get('app')=='gate' and isinstance(a.get('gate'),str) and re.fullmatch('[A-Z0-9-]{1,8}',a['gate']):
        kind('Gate information','flight');add('Reported gate',a['gate'])
    if label=='H1':
        # The standard POS fields permit a blank last fix and coordinates as the next fix.
        pos=re.match(r'^#M1[AB](?:/[A-Z0-9]{0,12}\.)?POS([NS]\d{5}[EW]\d{6}),([A-Z0-9-]{0,10}),(\d{6}),(\d{3}),([A-Z0-9]{0,13}),(\d{6}),([A-Z0-9]{0,13})(?:,|/|$)',t)
        if pos and (generic or out['description']=='Position report'):
            coord,last,stamp,fl,nxt,eta,after=pos.groups()
            coord=arinc_position(coord)
            if coord and clock(stamp) and int(fl)<=650:
                kind('Position report','position')
                out['details']=[]
                add('Reported position',coord);add('Position time',clock(stamp));add('Reported flight level','FL'+fl)
                add('Last waypoint',last);add('Next waypoint',arinc_position(nxt) or nxt);add('Next waypoint ETA',clock(eta));add('Following waypoint',arinc_position(after) or after)
        if t.startswith('#CFB/BLVBOCR'):
            p=re.search(r'^\s*A\s+RPT(\d{1,3})\s+PG(\d{1,2})\s+([A-Z0-9 /-]{4,70})\s*$',t,re.M)
            if p:
                kind('Aircraft system report','maintenance');add('Report title',p[3].strip());add('Report / page',p[1]+' / '+p[2])
                q=re.search(r'^\s*B\s+([A-Z0-9-]+)\s+\d{2}[A-Z]{3}\d{2}\s+\d{4}\s+([A-Z0-9]+)\s+([A-Z]{4})/([A-Z]{4})\b',t,re.M)
                if q and q[1]==m.get('tail','').lstrip('.'):
                    airport('Reported departure',q[3]);airport('Reported destination',q[4])
        elif t.startswith('#CFBPAGE') and 'LRU DIAGNOSTIC DATA' in t:
            kind('Equipment diagnostic report','maintenance')
            q=re.search(r'Equation ID:\s*([A-Z0-9-]+)',t)
            if q:add('Equation ID',q[1])
        elif t.startswith(('#CFBFLR','#CFBWRN','#CFBFDE')):
            if generic:kind('Aircraft fault / warning report','maintenance')
            out['fold']=True
        elif t.startswith('#DFB'):
            out['fold']=True
            if generic:
                for prefix,desc in (('#DFBCRZ','Cruise performance report'),('#DFBTKO','Takeoff performance report'),('#DFB*TKO','Takeoff performance report'),('#DFBENG','Engine data report'),('#DFBEDA','Engine data report'),('#DFBWOB','Weather observation report'),('#DFB/PIREP','Pilot report')):
                    if t.startswith(prefix):kind(desc,'maintenance' if 'weather' not in desc.lower() else 'weather');break
        elif generic:
            tag=re.match(r'^#M1[AB](?:/[A-Z0-9]{0,12}\.)?(RESREQ|RESPOS|PER|PRG)(?=/|$)',t)
            if tag:
                # Do not interpret proprietary positional parameters.
                kind({'RESREQ':'FMC response (RESREQ)','RESPOS':'FMC position response','PER':'FMC message (PER)','PRG':'FMC message (PRG)'}[tag[1]],'flight')
    # Documented label 80 tagged format; validate identity before interpreting routes.
    if label in ('80','10'):
        q=re.match(r'^\s*[A-Z0-9]{4}\s+(POSRPT|DEPMSG|INRANG)\s+(\d{3,4})/\d{2}\s+([A-Z]{4})/([A-Z]{4})\s+\.*([A-Z0-9-]+)(?=\s|/|$)',t)
        if q and q[5]==m.get('tail','').lstrip('.') and q[2].lstrip('0')==m.get('flight','')[2:].lstrip('0'):
            kind({'POSRPT':'Position report','DEPMSG':'Departure message','INRANG':'In-range message'}[q[1]],'flight')
            airport('Reported departure',q[3]);airport('Reported destination',q[4])
            for tag,n in [('ETA','Reported ETA'),('WYP','Reported waypoint'),('NWYP','Next waypoint')]:
                v=re.search('/'+tag+r'\s+([A-Z0-9:]{3,7})(?=\s|/|\.|$)',t)
                if v:
                    value=clock(v[1].replace(':','')) if tag=='ETA' else v[1]
                    if tag=='ETA':
                        if any(f['label'].startswith('Reported ETA') for f in out['details']):continue
                        value=value.removesuffix(' UTC') if value else None
                        n='Reported ETA (time as transmitted)'
                    add(n,value)
    out['details']=out['details'][:10]
    return out
