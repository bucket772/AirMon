"""Passive USB inventory; never claims a radio interface."""
import json, hmac, os, tempfile, threading
from pathlib import Path
from settings import ROOT
PATH=ROOT/'hardware-names.json'
LOCK=threading.Lock()
def authorized(token):
    return bool(token) and hmac.compare_digest(token.encode(),(ROOT/'control-token').read_text().strip().encode())
def names():
    try:
        d=json.loads(PATH.read_text());return {k:v for k,v in d.items() if isinstance(v,str)} if isinstance(d,dict) else {}
    except (OSError,ValueError):return {}
def read(p,k):
    try:return (p/k).read_text().strip()
    except OSError:return ''
def scan(root=Path('/sys/bus/usb/devices')):
    result=[]
    for p in sorted(root.glob('*')):
        vid,pid=read(p,'idVendor'),read(p,'idProduct')
        if (vid,pid) not in {('0bda','2838'),('0bda','2832'),('1df7','3050'),('03eb','800c')}:continue
        typ={('1df7','3050'):'SDRplay RSP1B',('03eb','800c'):'Airspy HF+',}.get((vid,pid),'RTL-SDR')
        result.append(dict(serial=read(p,'serial'),type=typ,usb_id=vid+':'+pid,usb_path=p.name,devnum=read(p,'devnum'),manufacturer=read(p,'manufacturer'),product=read(p,'product'),speed=read(p,'speed'),power=read(p,'power/control')))
    return result
def inventory(c,root=Path('/sys/bus/usb/devices')):
    devices=scan(root); aliases=names(); receivers={}
    for i,r in c['receivers'].items():
        serial=r['serial'];matches=[d for d in devices if d['serial']==serial]; d=matches[0] if len(matches)==1 else {}
        receivers[i]=dict(d,serial=serial,name=aliases.get(serial,''),type=d.get('type','RTL-SDR (configured)'),presence='disabled' if r['mode']=='off' else 'detected' if len(matches)==1 else 'ambiguous' if matches else 'not detected',zone=r['active'],mode=r['mode'])
    return {'receivers':receivers,'devices':[dict(d,name=aliases.get(d['serial'],'')) for d in devices]}
def save_name(serial,name,c):
    if not isinstance(serial,str) or not isinstance(name,str) or len(name)>40 or any(ord(x)<32 for x in name):raise ValueError('invalid name')
    devices=scan()
    if not serial or sum(d['serial']==serial for d in devices)!=1:raise ValueError('unknown or ambiguous serial')
    with LOCK:
        d=names();name=name.strip()
        if name:d[serial]=name
        else:d.pop(serial,None)
        fd,tmp=tempfile.mkstemp(dir=ROOT,prefix='.hardware-')
        try:
            with os.fdopen(fd,'w') as f:json.dump(d,f,indent=2);f.write('\n')
            os.replace(tmp,PATH)
        finally:
            if os.path.exists(tmp):os.unlink(tmp)
