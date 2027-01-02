#!/bin/sh
# Read-only. Never print response bodies, tokens or account numbers.
set -eu
systemctl is-active gmn-bot.service
curl -q --noproxy "*" --fail --silent --max-time 5 --output /dev/null http://127.0.0.1:8123/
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

if systemctl is-active --quiet gmn-panel.service 2>/dev/null; then
    curl -q --noproxy '*' --fail --silent --max-time 5 --output /dev/null http://127.0.0.1:8790/
    echo 'Panel HTTP reachable'
fi
if systemctl is-enabled --quiet xiaoai-gemini.service 2>/dev/null; then
    systemctl is-active --quiet xiaoai-gemini.service || {
        echo 'Enabled voice bridge is inactive' >&2
        exit 1
    }
    echo 'Voice bridge active'
fi
if systemctl is-active --quiet cloudflared.service 2>/dev/null; then
    echo 'Cloudflare tunnel active'
    if journalctl -u cloudflared.service --since '1 hour ago' -n 250 --no-pager 2>/dev/null |
        grep -Eiq 'failed to dial to edge with quic|quic.*(time[ -]?out|timed out|deadline exceeded)|(timeout|timed out|deadline exceeded).*quic'; then
        echo 'Recent QUIC failures detected. Consider the optional http2 drop-in.' >&2
    fi
fi
