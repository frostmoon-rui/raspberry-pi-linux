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
    if journalctl -u xiaoai-gemini.service --since '1 hour ago' -n 250 --no-pager -o cat 2>/dev/null |
        awk '/^\[voice\] stage=.* reason=login_refresh_failed / { fail=1 } /^\[voice\] stage=.* cooldown=[1-9][0-9]*$/ { cd++ } END { exit !(fail || cd >= 2) }'; then
        echo 'Recent voice bridge refresh failure or repeated cooldown detected.' >&2
    fi
fi
if command -v docker >/dev/null 2>&1 &&
    [ "$(docker inspect -f '{{.State.Running}}' homeassistant 2>/dev/null || true)" = 'true' ] &&
    [ -r /etc/resolv.conf ]; then
    host_dns="$(awk '$1 == "nameserver" && NF >= 2 { print $2 }' /etc/resolv.conf 2>/dev/null | sort -u)"
    ha_dns="$(docker exec homeassistant cat /etc/resolv.conf 2>/dev/null | awk '$1 == "nameserver" && NF >= 2 { print $2 }' | sort -u)"
    if [ -n "$host_dns" ] && [ -n "$ha_dns" ]; then
        if [ "$host_dns" = "$ha_dns" ]; then
            echo 'Home Assistant DNS matches host'
        else
            echo 'Home Assistant DNS differs from host resolv.conf.' >&2
        fi
    fi
fi
if systemctl is-active --quiet cloudflared.service 2>/dev/null; then
    echo 'Cloudflare tunnel active'
    if journalctl -u cloudflared.service --since '1 hour ago' -n 250 --no-pager 2>/dev/null |
        grep -Eiq 'failed to dial to edge with quic|quic.*(time[ -]?out|timed out|deadline exceeded)|(timeout|timed out|deadline exceeded).*quic'; then
        echo 'Recent QUIC failures detected. Consider the optional http2 drop-in.' >&2
    fi
fi
