import os,sys
from settings import load,channels,ports
c=load();i=sys.argv[1];r=c['receivers'][i]
if r['mode']=='off':sys.exit(0)
sdr='driver='+r['driver']+',serial='+r['serial']+(',set.biasT_ctrl=false' if r['driver']=='sdrplay' else '')
z=c['zones'][r['active']];chs=channels(c,i);http,met,_=ports(i)
freq=lambda f:f'{f/1e6:.6f}'.rstrip('0').rstrip('.')
if r['mode']=='acars':
    a=['/usr/bin/xng','listen','--sdr',sdr,'--mode','acars','--sample-rate',str(r['sample_rate']),'--center-freq',str(z['center_mhz'])+'M','--channels',','.join(str(ch['mhz']) for ch in z['channels']),'--udp','127.0.0.1:5550','--station-id','AIRMON-RX'+i,'--metrics',f'127.0.0.1:{met}']
    if r['driver']=='rtlsdr':a+=['--gain',str(r['gain'])]
    os.execv(a[0],a)
a=['/usr/bin/xng','listen','--sdr',sdr,'--mode','airband','--modulation',z['modulation'],'--sample-rate',str(r['sample_rate']),'--center-freq',str(z['center_mhz'])+'M','--channels',','.join(freq(ch['f']) for ch in chs),'--squelch',z['squelch'],'--hang-ms','300','--labels',','.join(freq(ch['f'])+'='+ch['n'] for ch in chs),'--metrics',f'127.0.0.1:{met}','--http',f'0.0.0.0:{http}']
if r['driver']=='rtlsdr':a+=['--gain',str(r['gain'])]
for ch in chs:a+=['--audio-udp',f"127.0.0.1:{ch['id']},stream={freq(ch['f'])},raw"]
os.execv(a[0],a)
