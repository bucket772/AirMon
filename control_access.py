"""Local access policy. Mode changes are deliberately not exposed over HTTP."""
import argparse,hmac,ipaddress,json,os,socket,tempfile
from pathlib import Path
from urllib.parse import urlsplit
ROOT=Path(__file__).resolve().parent
MODE=ROOT/'control-mode'
TOKEN=ROOT/'control-token'
def mode():
    try:return 'trusted-lan' if MODE.read_text().strip()=='trusted-lan' else 'protected'
    except OSError:return 'protected'
def token():
    try:return TOKEN.read_text().strip()
    except OSError:return ''
def private(address):
    try:
        ip=ipaddress.ip_address(address)
        if ip.version==6 and ip.ipv4_mapped:ip=ip.ipv4_mapped
        return ip.is_loopback or (ip.version==4 and any(ip in ipaddress.ip_network(n) for n in ('10.0.0.0/8','172.16.0.0/12','192.168.0.0/16'))) or (ip.version==6 and ip in ipaddress.ip_network('fc00::/7'))
    except ValueError:return False
def local_browser(handler):
    h=handler.headers
    try:
        host=h.get('Host','')
        u=urlsplit('http://'+host)
        name=(u.hostname or '').lower()
        hostname=socket.gethostname().lower()
        if u.username or u.password or u.path or u.query or u.fragment or u.port!=handler.server.server_port:return False
        if not (private(name) or name in ('localhost',hostname,hostname+'.local')):return False
        return private(handler.client_address[0]) and h.get('Origin')=='http://'+host and h.get('Sec-Fetch-Site','same-origin')=='same-origin' and 'X-AirMon-Token' in h and h.get('Content-Type','').split(';')[0]=='application/json'
    except (ValueError,AttributeError):return False
def allowed(handler,require_token=False):
    h=handler.headers
    origin=h.get('Origin')
    if origin is not None and (origin!='http://'+h.get('Host','') or h.get('Sec-Fetch-Site','same-origin')!='same-origin'):return False
    secret=token()
    provided=h.get('X-AirMon-Token','')
    if secret and provided and hmac.compare_digest(provided.encode(),secret.encode()):return True
    return bool(secret and not require_token and mode()=='trusted-lan' and local_browser(handler))
def status():
    return {'mode':mode(),'token_required_for_serial':True}
def reply(handler,obj,code=200):
    b=json.dumps(obj).encode()
    handler.send_response(code);handler.send_header('Content-Type','application/json');handler.send_header('Cache-Control','no-store');handler.send_header('Content-Length',str(len(b)));handler.end_headers();handler.wfile.write(b)
def verify_request(handler):
    try:
        n=int(handler.headers.get('Content-Length','0'))
        if not 0<n<=1024 or handler.headers.get('Content-Type','').split(';')[0]!='application/json':raise ValueError()
        handler.rfile.read(n)
        verified=allowed(handler)
        reply(handler,{**status(),'authorized':verified,'token_valid':allowed(handler,True)},200 if verified else 403)
    except ValueError:reply(handler,{'error':'Invalid request'},400)
def set_mode(value):
    fd,p=tempfile.mkstemp(dir=MODE.parent,prefix='.control-mode-')
    with os.fdopen(fd,'w') as f:f.write(value+'\n')
    os.replace(p,MODE)
def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('command',choices=['status','token','trusted-lan','protected'])
    a=p.parse_args()
    if a.command=='token':
        if not token():raise SystemExit('Token not found.')
        print(token());return
    if a.command in ('trusted-lan','protected'):
        if not token():raise SystemExit('Token not found; complete installation first.')
        set_mode(a.command)
    print('Control mode:',mode())
    if mode()=='trusted-lan':print('Anyone on your trusted LAN can change routine settings. Do not expose AirMon to the internet. EEPROM changes still require the token.')
    else:print('Token required for changes. View it with: python3 control_access.py token')
if __name__=='__main__':main()
