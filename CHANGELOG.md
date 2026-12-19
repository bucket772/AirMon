# AirMon changelog

## 0.5.0 RC7 — 2026-12-19

- Consolidated RC6–RC6c receiver assignment and trusted-LAN changes into one install.
- Zone Editor displays actual receiver modes and assignments without assignment dropdowns; assign receivers in Flight Deck or Setup only.
- Protect active ACARS banks from accidental editing, while allowing saved bank copies and exports.
- Disabled slots no longer block edits or removal of unused banks; saving an unused bank does not require a radio or restart.
- Standardized release labels and bundled fresh installer, tests and documentation.


## 0.5.0 RC6c — 2026-12-19

- Setup displays the actual configured RX1/RX2 state using the same direct receiver dialog and API as Flight Deck.
- Automatic channel planning is an explicitly advanced option, not a second independent receiver setup.
- Returning to Flight Deck reloads receiver assignment state.

## 0.5.0 RC6b — 2026-12-19

- Both receiver health cards open the same direct configuration dialog: mode, physical radio and bank.
- Standard classic ACARS five-frequency bank available without manual entry.
- Direct assignment is transactional, slot-scoped, and rejects duplicate or incompatible radios and stale configurations.
- Keep station allocation as an advanced workflow. No automatic assignment occurs when simply selecting a radio.

## 0.5.0 RC6a — 2026-12-19

- Station hardware refresh retains selected serials, including deliberate deselection; Restore running configuration explicitly resets the draft.
- Voice zone switching moved into the existing receiver health cards, with a stable Change zone button and modal.
- Unassigned slots link to Station Setup; ACARS slots link there for assignment changes.
- Frontend-only update; no decoder or audio bridge restart.

## 0.5.0 RC6 — 2026-12-19

- Flight Deck saved voice zone selector for each assigned receiver; incompatible and ACARS banks excluded from switching.
- Zone switches reuse verified configuration/rollback and leave unaffected receivers running.
- Optional local Trusted LAN control mode; protected remains default. Token verification and tab-local reuse. EEPROM operations still require a token.
- Trusted LAN browser requests require same-origin, private client and local host checks.
- Existing receiver services, data and configuration retained by the RC5 upgrade.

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
