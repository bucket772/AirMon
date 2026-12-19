#!/usr/bin/env python3
"""Read-only host report for AirMon release testing, no secrets or unique serials."""
import argparse, importlib.metadata, json, os, platform, re, shutil, subprocess
from pathlib import Path

def command(args, timeout=5):
    try:
        p=subprocess.run(args, text=True,capture_output=True,timeout=timeout)
        return {"exit":p.returncode,"output":(p.stdout or p.stderr).strip()[:1000]}
    except (OSError,subprocess.TimeoutExpired) as e:
        return {"exit":None,"output":str(e)[:150]}

def meminfo():
    try:
        x=dict((k,v.strip()) for k,v in (line.split(":",1) for line in Path("/proc/meminfo").read_text().splitlines()))
        return {k:x.get(k) for k in ("MemTotal","MemAvailable","SwapTotal","SwapFree")}
    except (OSError,ValueError): return {}

def usb():
    counts={}
    ids={"0bda:2838":"RTL-SDR","0bda:2832":"RTL-SDR","1df7:3050":"RSP1B","03eb:800c":"Airspy HF+"}
    for p in Path("/sys/bus/usb/devices").glob("*"):
        try:
            vid=(p/"idVendor").read_text().strip();pid=(p/"idProduct").read_text().strip()
        except OSError:continue
        if vid+":"+pid in ids:counts[ids[vid+":"+pid]]=counts.get(ids[vid+":"+pid],0)+1
    return counts

def main():
    p=argparse.ArgumentParser(description=__doc__);p.parse_args()
    try: osinfo=platform.freedesktop_os_release()
    except (OSError,AttributeError):osinfo={}
    info={"os":osinfo.get("PRETTY_NAME","Unknown"),"arch":platform.machine(),"cpu_count":os.cpu_count(),
          "python":platform.python_version(),"memory":meminfo(),"disk_free_mib":shutil.disk_usage(Path.home()).free//1048576,
          "usb_device_counts":usb(),"xng":None,"websockets_version":None,"systemd_user":None,
          "notes":[]}
    xng=shutil.which("xng")
    if xng:info["xng"]=command([xng,"--version"])
    else:info["notes"].append("xng is not installed or not on PATH.")
    try:info["websockets_version"]=importlib.metadata.version("websockets")
    except importlib.metadata.PackageNotFoundError:info["notes"].append("websockets missing in this Python environment; may exist in AirMon venv.")
    if shutil.which("systemctl"):
        # Don't return process environment or device arguments.
        info["systemd_user"]=command(["systemctl","--user","is-system-running"])
    if shutil.which("vcgencmd"):
        info["pi_temperature"]=command(["vcgencmd","measure_temp"])
        info["pi_throttled"]=command(["vcgencmd","get_throttled"])
    info["dependency_paths"]={c:bool(shutil.which(c)) for c in ["xng","python3","SoapySDRUtil","rtl_eeprom","lsusb","ss","systemctl"]}
    print(json.dumps(info,indent=2))
if __name__=="__main__":main()
