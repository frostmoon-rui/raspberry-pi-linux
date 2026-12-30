#!/bin/sh
# Read-only. Never print response bodies, tokens or account numbers.
set -eu
systemctl is-active gmn-bot.service
curl --fail --silent --show-error --max-time 5 --output /dev/null http://127.0.0.1:8123/
echo 'Home Assistant HTTP reachable'
if ss -Htn state established '( dport = :3001 )' | grep -q '127.0.0.1:3001'; then
    echo 'Local OneBot TCP connection established'
else
    echo 'Missing local OneBot connection' >&2
    exit 1
fi
if [ -x /opt/homelab/gmn-venv/bin/python ] && [ -f /usr/local/lib/gmn/check_autonomy.py ]; then
    /opt/homelab/gmn-venv/bin/python /usr/local/lib/gmn/check_autonomy.py /opt/homelab/gmn_bot
fi
