#!/usr/bin/python3
"""Bounded NapCat worker watchdog for transient offline stalls where Wi-Fi stays up.

Restarts the local NapCat container at most once per incident (with a 1-hour cooldown
and manual lockout on unconfirmed recovery) only when container logs show NapCat's
internal worker restart dropped `-q` quick-login, while aborting on risk-control or
phone-verification markers.
"""

from __future__ import annotations

import json
import os
import re
import socket
import subprocess
import time
from pathlib import Path
from typing import Any

DEFAULT_CONTAINER = 'gmn-napcat'
CONTAINER_RE = re.compile(r'^[A-Za-z0-9][A-Za-z0-9_.-]{0,63}$')
DEFAULT_STATE_FILE = Path('/run/gmn-link/napcat-watchdog.json')
DEFAULT_COOLDOWN_S = 3600
VERIFY_DELAYS = (10, 15, 25)

# Upstream NapCat container stdout/stderr protocol markers (verbatim upstream tokens).
_CHAT_IGNORE_TOKENS = ('群聊', '私聊', '接收 <-', '发送 ->')
_OFFLINE_MARKERS = ('[Core] [Login] 账号已离线',)
_MISSING_Q_MARKERS = ('没有 -q 指令指定快速登录',)
_ONLINE_MARKERS = ('Server Started :::3001',)
_BLOCKED_MARKERS = (
    ('快速登录错误', 'quick_login_error'),
    ('登录需要手Q验证', 'phone_verification_required'),
    ('登录态已失效', 'session_expired'),
    ('被踢下线', 'kicked_offline'),
    ('主动退出', 'manual_logout'),
)


def validate_container(name: str) -> str:
    cleaned = (name or '').strip() or DEFAULT_CONTAINER
    if not CONTAINER_RE.fullmatch(cleaned):
        raise ValueError(f'Invalid container name: {name!r}')
    return cleaned


def classify_logs(log_text: str) -> dict[str, Any]:
    """Classify recent NapCat logs while ignoring chat payload lines."""
    offline_seen = False
    missing_q_seen = False
    blocked_reason: str | None = None

    for raw_line in (log_text or '').splitlines():
        line = raw_line.strip()
        if not line:
            continue
        if any(tok in line for tok in _CHAT_IGNORE_TOKENS):
            continue
        if any(tok in line for tok in _ONLINE_MARKERS):
            offline_seen = False
            missing_q_seen = False
            blocked_reason = None
            continue
        for marker, reason in _BLOCKED_MARKERS:
            if marker in line:
                blocked_reason = reason
                missing_q_seen = False
                break
        if any(tok in line for tok in _OFFLINE_MARKERS):
            offline_seen = True
        if any(tok in line for tok in _MISSING_Q_MARKERS):
            missing_q_seen = True

    return {
        'offline_seen': offline_seen,
        'missing_q_seen': missing_q_seen,
        'blocked_reason': blocked_reason,
        'recoverable_auto': bool(missing_q_seen and not blocked_reason),
    }


def cmd(*args: str, timeout: int = 12) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        args,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        timeout=timeout,
        encoding='utf-8',
        errors='replace',
    )


def container_running(container: str) -> bool:
    res = cmd('/usr/bin/docker', 'inspect', '-f', '{{.State.Running}}', container, timeout=10)
    return res.returncode == 0 and res.stdout.strip() == 'true'


def read_logs(container: str, tail: int = 400) -> str:
    res = cmd('/usr/bin/docker', 'logs', '--tail', str(tail), container, timeout=15)
    return res.stdout if res.returncode == 0 else ''


def restart_container(container: str) -> bool:
    res = cmd('/usr/bin/docker', 'restart', container, timeout=70)
    return res.returncode == 0


def is_online() -> bool:
    gmn_user = os.environ.get('GMN_USER', '').strip()
    if gmn_user:
        res = cmd(
            '/usr/sbin/runuser',
            '-u',
            gmn_user,
            '--',
            '/opt/homelab/gmn-venv/bin/python',
            '-I',
            '/opt/homelab/gmn_bot/check_account.py',
            timeout=18,
        )
        return res.returncode == 0
    try:
        with socket.create_connection(('127.0.0.1', 3001), timeout=3.0):
            return True
    except OSError:
        return False


def load_state(path: Path) -> dict[str, Any]:
    state: dict[str, Any] = {
        'manual_locked': False,
        'attempts_since_online': 0,
        'last_restart_ts': 0.0,
        'last_outcome': 'idle',
    }
    try:
        if path.is_file():
            data = json.loads(path.read_text(encoding='utf-8'))
            if isinstance(data, dict):
                for key in state:
                    if key in data:
                        state[key] = data[key]
    except Exception:
        pass
    return state


def save_state(path: Path, state: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + '.tmp')
    tmp.write_text(json.dumps(state, ensure_ascii=True, indent=2) + '\n', encoding='utf-8')
    try:
        os.chmod(tmp, 0o600)
    except OSError:
        pass
    os.replace(tmp, path)
    try:
        os.chmod(path, 0o600)
    except OSError:
        pass


def run_once(
    *,
    container: str = DEFAULT_CONTAINER,
    state_path: Path = DEFAULT_STATE_FILE,
    cooldown_s: int = DEFAULT_COOLDOWN_S,
    verify_delays: tuple[int, ...] = VERIFY_DELAYS,
) -> str:
    target = validate_container(container)
    now = time.time()
    state = load_state(state_path)

    if is_online():
        state['manual_locked'] = False
        state['attempts_since_online'] = 0
        state['last_outcome'] = 'online'
        save_state(state_path, state)
        return 'account online, no action'

    if not container_running(target):
        state['last_outcome'] = 'container_stopped'
        save_state(state_path, state)
        return 'container stopped, skipped'

    diag = classify_logs(read_logs(target))
    if diag['blocked_reason']:
        state['manual_locked'] = True
        state['last_outcome'] = 'blocked_risk_control'
        save_state(state_path, state)
        return f"blocked ({diag['blocked_reason']}), manual check required"

    if not diag['recoverable_auto']:
        state['last_outcome'] = 'offline_waiting_manual'
        save_state(state_path, state)
        return 'no missing -q worker stall detected, skipped'

    if state.get('manual_locked'):
        state['last_outcome'] = 'manual_locked'
        save_state(state_path, state)
        return 'previous recovery unconfirmed, manual check required'

    last_restart = float(state.get('last_restart_ts') or 0.0)
    if last_restart > 0 and (now - last_restart) < cooldown_s:
        state['last_outcome'] = 'cooldown_active'
        save_state(state_path, state)
        return 'cooldown active, skipped'

    state['attempts_since_online'] = int(state.get('attempts_since_online', 0)) + 1
    state['last_restart_ts'] = now
    state['last_outcome'] = 'restarting'
    save_state(state_path, state)

    if not restart_container(target):
        state['manual_locked'] = True
        state['last_outcome'] = 'restart_failed'
        save_state(state_path, state)
        return 'restart failed, manual check required'

    for delay in verify_delays:
        if delay > 0:
            time.sleep(delay)
        if is_online():
            state['manual_locked'] = False
            state['attempts_since_online'] = 0
            state['last_outcome'] = 'recovered'
            save_state(state_path, state)
            return 'verified account online after recovery'

    state['manual_locked'] = True
    state['last_outcome'] = 'restart_unconfirmed'
    save_state(state_path, state)
    return 'not verified, manual check required'


def main() -> None:
    container = os.environ.get('GMN_NAPCAT_CONTAINER', DEFAULT_CONTAINER)
    state_path = Path(os.environ.get('GMN_WATCHDOG_STATE', str(DEFAULT_STATE_FILE)))
    cooldown = int(os.environ.get('GMN_WATCHDOG_COOLDOWN_S', str(DEFAULT_COOLDOWN_S)))
    print(run_once(container=container, state_path=state_path, cooldown_s=cooldown), flush=True)


if __name__ == '__main__':
    main()
