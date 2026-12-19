"""Explicit, isolated RTL EEPROM serial change; never writes other EEPROM fields."""
import copy,json,os,re,shutil,subprocess,time
from pathlib import Path
from settings import ROOT,validate
from inventory import scan,names,save_name
PENDING=ROOT/'rtl-serial-pending.json'

def pending():
    if not PENDING.exists():return None
    return json.loads(PENDING.read_text())

def write_pending(d):
    p=PENDING.with_suffix('.tmp')
    fd=os.open(p,os.O_WRONLY|os.O_CREAT|os.O_TRUNC,0o600)
    with os.fdopen(fd,'w') as f:json.dump(d,f);f.flush();os.fsync(f.fileno())
    os.replace(p,PENDING)

def isolated(devices):
    rtl=[x for x in devices if x['type']=='RTL-SDR']
    if len(rtl)!=1:raise ValueError('Unplug every other RTL-SDR, leaving only the intended RTL connected. RSP/Airspy may stay attached.')
    return rtl[0]

def start(d,load,ctl,units):
    if pending():raise ValueError('Finish the pending serial operation first.')
    if d.get('confirmed') is not True:raise ValueError('Confirm the intended physical RTL and close any other apps using it.')
    new=d.get('new_serial')
    if not isinstance(new,str) or not re.fullmatch(r'[0-9]{8}',new):raise ValueError('Use exactly eight decimal digits.')
    devices=scan();dev=isolated(devices);old=dev['serial']
    if not dev.get('devnum'):raise ValueError('USB device number unavailable; cannot verify reconnect.')
    if d.get('usb_path')!=dev['usb_path'] or d.get('old_serial')!=old:raise ValueError('USB inventory changed. Refresh before proceeding.')
    c=load()
    if new==old or new in {x['serial'] for x in devices} or new in {r['serial'] for r in c['receivers'].values()} or new in names():raise ValueError('Choose a new, unused serial number.')
    # Explicitly confirm which existing logical slot, if any, follows this physical device.
    slots=[i for i,r in c['receivers'].items() if r['mode']!='off' and r['serial']==old]
    if slots and d.get('migrate') is not True:raise ValueError('Confirm this is the configured RTL and its receiver assignment should follow the new serial.')
    exe=shutil.which('rtl_eeprom')
    if not exe:raise ValueError('rtl_eeprom is missing. Install the rtl-sdr package.')
    running=[i for i in slots if ctl('is-active',units['rx'+i],check=False)=='active']
    # Stop just the associated receiver. No global kill or sudo.
    for i in slots:ctl('stop',units['rx'+i])
    backup=ROOT/('rtl-eeprom-'+time.strftime('%Y%m%d-%H%M%S')+'-'+new+'.bin')
    try:
        if isolated(scan())!=dev:raise ValueError('USB inventory changed.')
        # Reserve a new private file so an old backup cannot satisfy validation.
        fd=os.open(backup,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600)
        os.close(fd)
        r=subprocess.run([exe,'-d','0','-r',str(backup)],capture_output=True,text=True,timeout=15)
        # Debian trixie rtl_eeprom 2.0.2 can exit 1 on a successful dump.
        # Accept that code only with the exact success message and full backup.
        output=(r.stdout or '')+'\n'+(r.stderr or '')
        reported_success=f'Dump to {backup} successful.' in output.splitlines()
        if r.returncode not in (0,1) or not reported_success or backup.stat().st_size!=256:
            raise RuntimeError(f'EEPROM backup failed (exit {r.returncode}). No write attempted. Close other SDR software and check access.')
        os.chmod(backup,0o600)
        if isolated(scan())!=dev:raise ValueError('USB inventory changed.')
        state={'old':old,'new':new,'usb_path':dev['usb_path'],'devnum':dev['devnum'],'slots':slots,'running':running,'config':c,'backup':backup.name}
        write_pending(state)
    except Exception:
        for i in running:ctl('start',units['rx'+i],check=False)
        raise
    # A pending record is retained even if the write result is ambiguous.
    try:
        r=subprocess.run([exe,'-d','0','-s',new],input='y\n',capture_output=True,text=True,timeout=20)
        if r.returncode:raise RuntimeError('EEPROM tool reported an error.')
        msg='Write requested. Unplug and reconnect the same RTL in the same USB port, then click Verify and finish.'
    except Exception:
        msg='Write outcome uncertain. Keep other RTL devices unplugged, reconnect the intended RTL to the same USB port and click Verify and finish. Do not repeat the write.'
    return {'message':msg,'pending':True}

def finish(d,load,save,ctl,units,wait_bridge,verify):
    state=pending()
    if not state:raise ValueError('No pending serial operation.')
    if d.get('confirmed') is not True:raise ValueError('Confirm that you reconnected the same RTL in the same port.')
    dev=isolated(scan()); serial=dev['serial']
    if not dev.get('devnum') or dev['devnum']==state['devnum']:raise ValueError('Unplug and reconnect the RTL first; USB device number has not changed.')
    if dev['usb_path']!=state['usb_path'] or serial not in (state['old'],state['new']):raise ValueError('Expected serial not found at the original USB port. Check the same physical RTL.')
    current=load();c=copy.deepcopy(state['config'])
    if serial==state['new']:
        for i in state['slots']:c['receivers'][i]['serial']=serial
        validate(c)
    if current not in (state['config'],c):raise ValueError('Configuration changed during operation. Keep receiver stopped and resolve manually using the saved pending record.')
    if serial==state['new']:
        save(c)
        old_name=names().get(state['old'])
        if old_name:
            try:save_name(serial,old_name,c)
            except Exception:pass
    # Reconnection with original serial recovers assignment if the write did not take.
    try:wait_bridge(c)
    except Exception:pass
    issues=[]
    for i in state['running']:
        try:ctl('start',units['rx'+i]);verify(c,i)
        except Exception:
            ctl('stop',units['rx'+i],check=False);issues.append('RX'+i+' failed verification and remains stopped.')
    PENDING.unlink()
    return {'message':('New serial verified; assignment updated.' if serial==state['new'] else 'Original serial detected; change did not take. Original assignment retained.')+' '+(' '.join(issues) if issues else 'Previously running receivers restored. Keep the EEPROM backup.')}
