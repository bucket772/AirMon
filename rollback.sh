#!/bin/bash
set -euo pipefail
systemctl --user disable --now airmon050-{rx1,rx2,deck,engineering,adsb,acars}.service
echo 'RC services stopped and disabled. Configuration and message databases retained. Older AirMon services untouched.'
