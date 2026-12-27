#!/usr/bin/python3
"""One bounded recovery per network incident. No polling daemon or scheduled jobs."""
import os
from pathlib import Path
import re
import subprocess
import time

STATE = Path('/run/gmn-link')
CONTAINER = 'gmn-napcat'


def login_state(lines):
    lost = qr = False
    for line in lines.splitlines():
        if not re.match(r'^\d\d-\d\d \d\d:\d\d:\d\d ', line):
            continue
        if any(x in line for x in ('群聊', '私聊', '接收 <-', '发送 ->')):
            continue
        if '[Core] [Login] 账号已离线' in line:
            lost, qr = True, False
        if any(x in line for x in ('快速登录错误', '登录需要手Q验证', '登录态已失效',
                                  '被踢下线', '主动退出', 'Server Started :::3001')):
            lost = qr = False
        if lost and ('没有 -q 指令指定快速登录' in line or '二维码已保存到 /app/napcat/cache/' in line):
            qr = True
    return lost and qr


def cmd(*args, timeout=12):
    return subprocess.run(args, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                          timeout=timeout, encoding='utf8', errors='replace')


def online():
    return cmd('/usr/sbin/runuser', '-u', os.environ['GMN_USER'], '--',
               '/opt/homelab/gmn-venv/bin/python', '-I',
               '/opt/homelab/gmn_bot/check_account.py', timeout=18).returncode == 0


def connected():
    return cmd('/usr/bin/nmcli', '-g', 'GENERAL.STATE', 'device', 'show', 'wlan0').stdout.startswith('100')


def logout_evidence(since):
    # Repeated QR refreshes can bury the logout beyond the last 500 lines.
    start = max(since - 10, int(time.time()) - 86400)
    result = cmd('/bin/bash', '-o', 'pipefail', '-c',
                 '/usr/bin/docker logs --since "$1" "$2" 2>&1 | /usr/bin/grep -E "Login|3001|二维码|登录|下线|退出"',
                 'gmn-log-filter', str(start), CONTAINER)
    return result.returncode == 0 and login_state(result.stdout)


def clear_incident():
    (STATE / 'attempted').unlink(missing_ok=True)
    (STATE / 'down').unlink(missing_ok=True)


def recover(since):
    attempted = STATE / 'attempted'
    for delay in (12, 25, 45, 45):
        time.sleep(delay)
        if not connected():
            return 'link changed'
        if online():
            clear_incident()
            return 'account online, no action'
        if attempted.exists():
            return 'previous recovery unconfirmed, manual check required'
        if not logout_evidence(since):
            continue
        running = cmd('/usr/bin/docker', 'inspect', '-f', '{{.State.Running}}', CONTAINER)
        if running.stdout.strip() != 'true' or not connected() or online():
            return 'state changed, skipped'
        attempted.touch(exist_ok=False)
        print('Offline after link loss and waiting for QR, retrying configured login once', flush=True)
        if cmd('/usr/bin/docker', 'restart', CONTAINER, timeout=70).returncode:
            return 'restart failed, manual check required'
        for wait in (10, 15, 30, 45):
            time.sleep(wait)
            if online():
                clear_incident()
                return 'verified account online after recovery'
        return 'not verified, manual check required'
    return 'no confirmed network logout, skipped'


if __name__ == '__main__':
    marker = STATE / 'down'
    if marker.exists():
        print(recover(int(marker.read_text())))
