# AirMon changelog

## 0.5.0 RC5 — 2026-12-19
- Consolidated fresh installation: missing Debian packages, pinned/checksummed xng and Python venv.
- Keep Flight Deck audio active during in-app navigation.
- Place ACARS under channel list; only display when configured and enabled.
- Engineering controls for the active Flight Deck SQL trace.
- Clear serial-change warnings and reconnect instructions; narrowly accept a confirmed full EEPROM dump with rtl_eeprom exit 1.
- Prefer existing radio roles and keep unchanged assignments, gains, and zones.
- Offer verified single-channel removal suggestions for otherwise infeasible allocations.
- B50 Pi 3B+ clean-install/RTL serial/reboot validation completed on RC4 plus EEPROM fix; RC5 field regression pending.

## 0.5.0 RC4
- Setup overview and consistent navigation, ADS-B LAN feed test, guided RTL-SDR EEPROM serial change.
- Distinct audio off/on indicators; Engineering mode-aware links.
## 0.5.0 RC3
- Flight Deck ACARS grouped by flight and complete-message navigation; receiver-state timer fixes.
## 0.5.0 RC2
- More actionable station allocation diagnostics and read-only preview.
## 0.5.0 RC1
- Fresh installation, systemd user services, hardware inventory, aliases, station assignment and conservative RF planning.
## 0.4.x development series
- Classic ACARS ingestion, SQLite history, fragment assembly, duplicate grouping, message formatting; bounded collector resources.
- Independent voice and ACARS decoders, external ADS-B source, engineering diagnostics and RF coverage.
## 0.3.x development series
- Simultaneous voice monitoring, WebSocket audio, zones, receiver controls and Flight Deck.
