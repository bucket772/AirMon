"""Read-only AirMon station feasibility model. No hardware access or service changes."""
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
import csv, json, argparse
from pathlib import Path

MODE_NAMES = {"airband": "AM voice", "acars": "Classic ACARS", "vdl2": "VDL Mode 2"}
# Conservative occupied-channel allowance plus an 80% capture-window guard.
# This is a planning estimate, not a measurement of tuner passband.
GUARD_HZ = {"airband": 12500, "acars": 12500, "vdl2": 12500}
VALIDATED_MODES = {"airband", "acars"}

def hz(value):
    try:
        d = Decimal(str(value)) * 1000000
        if not d.is_finite() or d != d.to_integral_value() or not 118000000 <= d <= 137000000:
            raise ValueError
        return int(d)
    except (InvalidOperation, ValueError, OverflowError):
        raise ValueError(f"Invalid aviation frequency in MHz: {value!r}. Enter 118–137 MHz.") from None

@dataclass(frozen=True)
class Channel:
    mode: str
    frequency: int
    label: str = ""

@dataclass(frozen=True)
class Receiver:
    identity: str
    name: str
    minimum: int
    maximum: int
    rates: tuple
    modes: tuple
    available: bool = True

    def __post_init__(self):
        if not self.identity.strip() or self.minimum >= self.maximum:
            raise ValueError("Receiver needs a unique identity and valid RF range.")
        if not self.rates or any(type(r) is not int or not 0 < r <= 20000000 for r in self.rates):
            raise ValueError("Receiver requires explicit positive sample rates (samples/s).")
        if any(m not in MODE_NAMES for m in self.modes):
            raise ValueError("Unknown receiver decoder mode.")

def read_csv(path):
    with open(path, newline='', encoding='utf-8-sig') as f:
        rows=csv.DictReader(f)
        if not rows.fieldnames or not {'frequency_mhz','mode'}.issubset(rows.fieldnames):
            raise ValueError("CSV needs frequency_mhz and mode columns; label is optional.")
        channels=[]
        for line,row in enumerate(rows,2):
            mode=(row.get('mode') or '').strip().lower()
            if mode not in MODE_NAMES:
                raise ValueError(f"Row {line}: mode must be airband, acars or vdl2.")
            channels.append(Channel(mode,hz(row['frequency_mhz']), (row.get('label') or '').strip()))
    return normalize(channels)

def normalize(channels):
    unique={}
    for c in channels:
        if c.mode not in MODE_NAMES or type(c.frequency) is not int or not 118000000 <= c.frequency <= 137000000:
            raise ValueError("Invalid channel; use a supported mode and aviation frequency in Hz.")
        key=(c.mode,c.frequency)
        if key in unique and unique[key].label != c.label and c.label and unique[key].label:
            raise ValueError(f"Conflicting labels at {c.frequency/1e6:.6f} MHz; resolve duplicate rows.")
        if key not in unique or c.label:
            unique[key]=c
    if len(unique)>64: raise ValueError("Plan up to 64 unique channels at a time.")
    return sorted(unique.values(),key=lambda c:(c.mode,c.frequency))

def fit(receiver, channels):
    if not channels: return None
    mode=channels[0].mode
    if not receiver.available or mode not in receiver.modes or any(c.mode!=mode for c in channels):
        return None
    if len(channels)>12: return None  # current bridge limit, not a hardware limit
    lo=min(c.frequency for c in channels); hi=max(c.frequency for c in channels)
    guard=GUARD_HZ[mode]
    if lo-guard<receiver.minimum or hi+guard>receiver.maximum: return None
    center=(lo+hi)//2
    needed=hi-lo+2*guard+1  # integer midpoint rounding allowance
    for rate in sorted(set(receiver.rates)):
        if mode=="acars" and rate%24000: continue
        if needed*5<=rate*4:
            return {"sample_rate":rate,"center_hz":center,"span_hz":hi-lo,
                    "usable_hz":rate*4//5,"mode":mode}
    return None

def partition(channels, receivers, budget=100000, preferred=None):
    """Try assigning each input channel to a single-mode receiver. Bounded search."""
    preferred=preferred or {}
    bins=[[] for _ in receivers]
    nodes=0; exhausted=False
    # Most constrained channels first; within mode sort by frequency.
    ordered=sorted(channels,key=lambda c:(sum(fit(r,[c]) is not None for r in receivers),c.mode,c.frequency))
    def search(k):
        nonlocal nodes,exhausted
        if k==len(ordered): return True
        if nodes>=budget:
            exhausted=True
            return False
        nodes+=1
        c=ordered[k]
        seen=set()
        # Fill existing bins first to prefer fewer receivers.
        for i in sorted(range(len(receivers)),key=lambda i:(0 if preferred.get(receivers[i].identity)==c.mode else 1 if receivers[i].identity not in preferred else 2,not bins[i])):
            r=receivers[i]
            key=(r.minimum,r.maximum,r.rates,r.modes,r.available,preferred.get(r.identity),tuple(bins[i]))
            if key in seen: continue
            seen.add(key)
            if not fit(r,bins[i]+[c]): continue
            bins[i].append(c)
            if search(k+1):return True
            bins[i].pop()
            if exhausted:return False
        return False
    ok=search(0)
    return (bins if ok else None), exhausted

def plan(channels, receivers, preferred=None):
    channels=normalize(channels)
    if len(receivers)>8: raise ValueError("Planner currently supports up to eight receiver profiles.")
    if len({r.identity for r in receivers})!=len(receivers):
        raise ValueError("Duplicate receiver IDs. Identify devices separately before assignment.")
    result={"status":"unassigned","channels":len(channels),"assignments":[],"issues":[],
            "notes":["Read-only plan. No radio or running service has been changed.",
                     "One mode per receiver for this release; shared capture is experimental.",
                     "RF compatibility does not guarantee CPU, USB or decoder performance. Run a live verification before applying."]}
    if not channels:
        result.update(status="empty")
        result["issues"].append("Choose at least one frequency to plan reception.")
        return result
    if any(c.mode not in VALIDATED_MODES for c in channels):
        result["issues"].append("VDL Mode 2 is not yet validated or supported in this AirMon release. Adding a receiver will not enable it.")
        return result
    if not any(r.available for r in receivers):
        result["issues"].append("No available receivers selected. Connect and select a supported receiver.")
        return result
    for c in channels:
        if not any(fit(r,[c]) for r in receivers):
            result["issues"].append(f"No available configured receiver can monitor {c.frequency/1e6:.6f} MHz in {MODE_NAMES[c.mode]} mode at a compatible rate. Check device availability, RF range, mode and rate or add a suitable receiver.")
    if result["issues"]: return result
    bins,exhausted=partition(channels,receivers,preferred=preferred)
    if bins is None:
        modes={c.mode for c in channels}
        available=[r for r in receivers if r.available]
        if exhausted:
            result["issues"].append("Allocation search limit reached. Try fewer channels.")
        elif len(modes)>len(available):
            result["issues"].append(f"You selected {len(modes)} reception modes but only {len(available)} receiver(s). This release needs a separate receiver for each mode. Select another compatible receiver or choose one mode.")
        else:
            result["issues"].append("The selected channels cannot all fit into the available receiver windows at the same time. Choose closer frequencies, create separate zones, or add another compatible receiver.")
        for mode in sorted(modes):
            selected=[c.frequency for c in channels if c.mode==mode]
            candidates=[r for r in available if mode in r.modes]
            max_rate=max((rate for r in candidates for rate in r.rates if mode!='acars' or rate%24000==0),default=0)
            span=(max(selected)-min(selected))/1e6
            usable=max(0,(max_rate*.8-2*GUARD_HZ[mode]-1)/1e6)
            result["issues"].append(f"{MODE_NAMES[mode]}: {len(selected)} channel(s), span {span:.3f} MHz. One compatible receiver handles up to {usable:.3f} MHz of frequency span and 12 channels in this build.")
        # Test individual boundary channels only, with a bounded search; never promise an unverified remedy.
        if not exhausted:
            candidates=[]
            for mode in sorted(modes):
                group=[c for c in channels if c.mode==mode]
                if len(group)>1:candidates.extend((group[0],group[-1]))
            remedies=[]
            for c in candidates:
                reduced=[x for x in channels if x!=c]
                trial,_=partition(reduced,receivers,budget=3000,preferred=preferred)
                if trial is not None:remedies.append(f"{c.frequency/1e6:.3f} MHz ({MODE_NAMES[c.mode]})")
            if remedies:result["issues"].append("A feasible plan exists if you remove ONE of: "+"; ".join(remedies)+". Preview again before applying.")
        return result
    result["status"]="needs_live_test"
    for r,group in zip(receivers,bins):
        if not group:continue
        result["assignments"].append(dict(receiver=r.identity,name=r.name,**fit(r,group),
            channels=[dict(frequency_hz=c.frequency,label=c.label) for c in sorted(group,key=lambda c:c.frequency)]))
    if any(c.mode not in VALIDATED_MODES for c in channels):
        result["issues"].append("VDL2 is not yet validated in AirMon. RF allocation is advisory only; data integration and mode-specific rate must be verified before enabling it.")
    return result

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("channels_csv")
    p.add_argument("receivers_json",help="Explicit capability profiles, not auto-discovered hardware")
    args=p.parse_args()
    try:
        channels=read_csv(args.channels_csv)
        data=json.loads(Path(args.receivers_json).read_text())
        receivers=[Receiver(**{**r,"rates":tuple(r["rates"]),"modes":tuple(r["modes"])}) for r in data]
        result=plan(channels,receivers)
    except (ValueError,TypeError,KeyError,OSError) as e:
        p.error(str(e))
    print(json.dumps(result,indent=2))
    return 0 if result["status"]=="needs_live_test" else 2

if __name__=="__main__": raise SystemExit(main())
