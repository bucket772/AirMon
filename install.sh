#!/bin/bash
# Fresh install only. No existing AirMon directories or services are modified.
set -euo pipefail
cd "$(dirname "$0")"
[[ "$EUID" != 0 ]] || { echo 'Run as your normal Linux user, not root.'; exit 1; }
[[ "$PWD" == "$HOME/airmon-v050rc7" ]] || { echo 'Extract into ~/airmon-v050rc7 first.'; exit 1; }
[[ $(uname -m) =~ ^(aarch64|x86_64)$ ]] || { echo 'Use a 64-bit ARM or x86 Linux OS.'; exit 1; }
command -v systemctl >/dev/null && systemctl --user show-environment >/dev/null
[[ ! -e .installed ]] || { echo 'Already installed. Use systemctl --user to manage services.'; exit 1; }
if compgen -G "$HOME/.config/systemd/user/airmon050-*.service" >/dev/null; then echo 'Existing RC services found. Stop and remove them explicitly before reinstalling.';exit 1;fi
if pgrep -x xng >/dev/null; then echo 'STOP: an xng receiver is already running. Stop only the conflicting radio service yourself.';exit 1;fi
command -v python3 >/dev/null || { echo "Install python3 first: sudo apt-get install python3";exit 1; }
python3 - <<'PY'
import socket,time
ports=[8088,8089,8091,8092,8093,8094,8095,9090,9091]
for kind,nums in [(socket.SOCK_STREAM,ports),(socket.SOCK_DGRAM,[5550,*range(8791,8803),*range(8807,8819)])]:
    for port in nums:
        for attempt in range(3):
            with socket.socket(socket.AF_INET,kind) as s:
                if kind==socket.SOCK_STREAM:s.setsockopt(socket.SOL_SOCKET,socket.SO_REUSEADDR,1)
                try:
                    s.bind(('0.0.0.0',port))
                    if kind==socket.SOCK_STREAM:s.listen(1)
                    break
                except OSError as e:
                    if attempt==2:raise SystemExit(f'STOP: port {port} unavailable ({e}). No services changed.')
            print(f'Port {port} unavailable; retrying in 2 seconds.',flush=True)
            time.sleep(2)
PY
# Install exactly the tested dependency set. Existing installations are not upgraded.
packages=(python3 python3-venv curl usbutils rtl-sdr soapysdr-tools soapysdr-module-rtlsdr)
missing=()
for pkg in "${packages[@]}"; do
  [[ $(dpkg-query -W -f='${db:Status-Status}' "$pkg" 2>/dev/null || true) == installed ]] || missing+=("$pkg")
done
if [[ -x /usr/bin/xng ]] && ! /usr/bin/xng --version | grep -Eq '^xng 0\.35\.0$'; then
  echo 'STOP: installed xng differs from pinned 0.35.0; no automatic replacement.';exit 1
fi
if (( ${#missing[@]} )); then
  echo "Installing missing dependencies: ${missing[*]}"
  sudo apt-get update
  sudo apt-get install -y "${missing[@]}"
fi
if [[ ! -x /usr/bin/xng ]]; then
  case "$(dpkg --print-architecture)" in arm64|amd64) arch=$(dpkg --print-architecture);; *) echo 'Unsupported Debian package architecture.';exit 1;; esac
  tmp=$(mktemp -d)
  trap 'rm -rf -- "$tmp"' EXIT
  pkg="xng-0.35.0-$arch.deb"
  base=https://github.com/airframesio/xng/releases/download/v0.35.0
  echo "Downloading official pinned xng package: $pkg"
  curl -fsSL --retry 3 "$base/$pkg" -o "$tmp/$pkg"
  curl -fsSL --retry 3 "$base/SHA256SUMS" -o "$tmp/SHA256SUMS"
  (cd "$tmp" && awk -v p="$pkg" '$2==p || $2=="*"p {print; n++} END {if(n!=1)exit 1}' SHA256SUMS > selected.sha256 && sha256sum -c selected.sha256)
  chmod 755 "$tmp";chmod 644 "$tmp/$pkg"
  sudo apt-get install -y "$tmp/$pkg"
  rm -rf -- "$tmp";trap - EXIT
fi
/usr/bin/xng --version | grep -Eq '^xng 0\.35\.0$' || { echo 'STOP: xng version verification failed.';exit 1; }
if ! python3 -m venv --help >/dev/null; then echo 'Run sudo apt install python3-venv';exit 1;fi
umask 077
python3 -m venv .venv
.venv/bin/python -m pip install 'websockets==15.0.1'
.venv/bin/python - <<'PY'
from pathlib import Path
import secrets
from settings import save,load
if not Path('config.json').exists():
    save({'zones':{'Example airport':{'center_mhz':123.8,'modulation':'am','squelch':'off','channels':[{'mhz':123.8,'label':'Example voice channel'}]}},'receivers':{i:dict(active='Example airport',serial='',driver='rtlsdr',mode='off',gain=38,sample_rate=2400000) for i in ('1','2')}})
load()
if not Path('control-token').exists():Path('control-token').write_text(secrets.token_hex(16)+'\n')
Path('control-token').chmod(0o600)
PY
mkdir -p "$HOME/.config/systemd/user"
for spec in 'rx1 receiver.py 1' 'rx2 receiver.py 2' 'deck lab.py' 'engineering diagnostics.py' 'adsb adsb.py' 'acars acars.py'; do
 read -r name script arg <<< "$spec"
 cat > "$HOME/.config/systemd/user/airmon050-$name.service" <<UNIT
[Unit]
Description=AirMon 0.5.0 RC7 $name
[Service]
Type=simple
WorkingDirectory=%h/airmon-v050rc7
ExecStart=%h/airmon-v050rc7/.venv/bin/python %h/airmon-v050rc7/$script $arg
Restart=on-failure
RestartSec=5
KillSignal=SIGINT
[Install]
WantedBy=default.target
UNIT
done
systemctl --user daemon-reload
# Disabled receivers exit successfully when started. They can be assigned later.
systemctl --user enable airmon050-{rx1,rx2,deck,engineering,adsb,acars}.service
systemctl --user start airmon050-{deck,engineering,adsb,acars}.service
sleep 2
for port in 8091 8092 8094 8095; do
 if ! curl -fsS --max-time 3 "http://127.0.0.1:$port/" >/dev/null; then
  echo "Startup failed on $port. Inspect journalctl --user -u airmon050-*.service; use ./rollback.sh."
  exit 1
 fi
done
touch .installed
echo "Open Station Setup using a reachable address:"
for addr in $(hostname -I); do
  if [[ "$addr" != *:* ]]; then echo "  http://$addr:8091/setup"; fi
done
echo 'View token: python3 control_access.py token'
echo 'Optional token-free mode on an isolated LAN: python3 control_access.py trusted-lan' 
echo 'For startup without login: sudo loginctl enable-linger "$(whoami)"'
