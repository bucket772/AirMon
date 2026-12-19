AirMon 0.5.0 RC7 — fresh-install test candidate, NOT a public production release.

Start here:
  64-bit Raspberry Pi OS/Debian or Ubuntu (aarch64 or x86_64), normal user,
  working systemd user session, local trusted LAN. Pi 3B with xng 0.35.0
  is the development baseline. Clean installation and actual x86 hardware
  still need validation. No desktop or Docker required.

  Extract this archive into ~/airmon-v050rc7 as your normal Linux user.
  cd ~/airmon-v050rc7
  mkdir -p ~/airmon-benchmarks
  bash -o pipefail -c 'bash install.sh 2>&1 | tee ~/airmon-benchmarks/install.log'

  Installer checks ports and existing services, installs missing Debian packages,
  downloads the official architecture-specific xng 0.35.0 package if absent,
  checks upstream SHA256SUMS, and creates the isolated Python environment.
  Requires network and sudo for package installation. Existing incompatible
  xng versions are not automatically replaced. No vendor SDRplay installation
  is automated. No SDR needs to be connected during installation.

The installer stops if any relevant port or xng process is already in use.
It does NOT stop other software, remove old AirMon versions, import old
databases or copy credentials. Extract into its own directory. On a fresh
Pi the wizard appears at http://PI-IP:8091/setup. To run at boot without
logging in, sudo loginctl enable-linger "$(whoami)" (optional).
Control access (run in the actual AirMon installation directory):
  python3 control_access.py token        # display your existing private token
  python3 control_access.py status       # show current policy
  python3 control_access.py trusted-lan  # optional, no token for routine changes
  python3 control_access.py protected    # require token again
Protected is the default. Trusted LAN allows any client on the supported
private LAN to control routine settings; choose it only on an isolated
network you trust. EEPROM serial operations still require the token.
Refresh the browser after changing mode. No service restart is needed.
Browser token verification is available on each control page. The token
is remembered only for that browser tab and origin (port).
Do not expose the web or UDP services directly to the Internet; use a
trusted LAN or VPN. TLS and multi-user authentication are not implemented.

Station setup:
  1. Connect one or two SDRs. Open Setup > Receivers. Click Change on RX1
     or RX2; select Voice, ACARS or Disabled, a physical radio, and a zone.
     Apply verifies the selected receiver, leaving the other one running.
  2. Create voice banks in Setup > Zone editor / CSV. The editor shows
     current assignments for reference only. Edit, import or export banks,
     then Save / Apply zones. Editing a running voice bank can restart its
     receiver. Active ACARS banks are read-only until released in Setup.
  3. For automatic allocation of custom lists, use Setup > Advanced
     allocation tools; paste/import frequency_mhz,mode,label CSV and preview.
     Apply verifies live telemetry; failures restore the previous configuration
     and attempt to restart prior running receivers. ADS-B is optional.
  4. Start Flight Deck Audio ON with a browser interaction. The ACARS collector
     is available even without an assigned ACARS radio; retention is bounded.

Supported RC matrix:
  RTL-SDR: voice OR classic ACARS, 2.4 MS/s default, maximum 12 frequencies
  per receiver, one contiguous window, conservative 80% usable bandwidth.
  RSP1B: voice only, 2.4 MS/s, installed vendor API + SoapySDRPlay required.
  Vendor API and Soapy module are not bundled or installed automatically.
  Airspy HF+: detected for information only. VDL2: advisory/not enabled.
  Two logical receiver slots maximum. No automatic retuning, time slicing,
  or shared wide capture. Existing dual-voice allocation screen supports
  two voice receivers only; Station Setup is preferred for other cases.
  More modes or channels outside one RF slice require a separate receiver.
  CPU/USB limits may prevent an otherwise valid plan; verify on hardware.
  Save voice zones in Setup > Zone editor / CSV. On the Flight Deck,
  press Change on either receiver status card. Choose the decoder mode, available radio, and saved zone, then Apply. Standard ACARS is a built-in five-frequency bank. Incompatible
  choices are disabled; only the selected receiver is retuned. The other
  receiver and ACARS collection are unaffected. Use Station Setup to change
  receiver roles. An unassigned or ACARS slot uses the same dialog. Selecting Disabled releases only that radio. Setup opens the same two receiver assignments and the same Change dialog. Automatic channel allocation remains available under Advanced allocation tools. Refresh hardware retains the draft receiver selections; Restore running configuration resets them.

Duplicate RTL serials:
  Open Setup > Hardware. Unplug every other RTL, leave only the intended
  device present. Close other SDR apps. Confirm the new unused eight-digit
  serial and the assignment migration if appropriate. The wizard stops the
  relevant receiver and creates a private EEPROM backup before writing.
  During a write do not unplug. When prompted, reconnect the same device to
  the same port, then Verify and finish. Reconnect other devices afterward.
  If a write is uncertain, finish verification; do not repeat the write.
  Friendly names do not require any EEPROM change.

Data and rollback:
  bash rollback.sh stops/disables only RC services. Older versions are
  unaffected. Config/history retained in this RC directory. No migration yet.
  Use journalctl --user -u airmon050-rx1 -n 50 --no-pager and equivalent for rx2.
  python3 preflight.py prints non-identifying environment checks.
  python3 -m unittest discover -q runs offline tests.

Validation:
  RC4 (with serial backup fix) passed a fresh 64-bit Pi OS installation on
  a Raspberry Pi 3B+ Rev 1.3, zero-radio startup, hot-plug, voice+ACARS,
  actual RTL serial change, and reboot recovery with user lingering enabled.
  RC7 consolidates direct receiver controls, optional control access and the read-only zone assignment display. It needs regression
  verification on the real Pi and browsers before a public stable release.
  24 simultaneous voice channels is an architectural ceiling, not a
  benchmarked Pi capacity. RSP1B voice plus RTL ACARS was tested separately.
  Other hardware and x86-64 installations are not field verified.

Persistent audio:
  Start on Flight Deck, click Audio ON, and use its main navigation to
  open other AirMon views without unloading its audio session. Full-page
  browser reloads and mobile OS suspension may interrupt audio. Engineering
  SQL trace is available when opened from the active Flight Deck.
  Radio changes can still interrupt reception. No promise of seamless retuning.

License: GPL-3.0-only for AirMon application source; see COPYING and LICENSE.txt.
AirMon uses external xng 0.35.0 (upstream license applies separately).
RadioReference import/API, VDL2, local ADS-B decoding and third receiver
support are not available in this candidate.
