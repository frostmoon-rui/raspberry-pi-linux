"""Check OneBot account ownership at startup without sending messages."""
import asyncio
import json
import os
import sys


async def verified(ws, expected):
    if not expected.isascii() or not expected.isdecimal() or int(expected) <= 0:
        return False
    for action in ('get_login_info', 'get_status'):
        await ws.send(json.dumps(dict(action=action, params={}, echo=action)))
        while True:
            reply = json.loads(await ws.recv())
            if reply.get('echo') == action:
                break
        if reply.get('retcode') != 0 or reply.get('status') != 'ok':
            return False
        data = reply.get('data') or {}
        if action == 'get_login_info' and str(data.get('user_id')) != expected:
            return False
        if action == 'get_status' and data.get('online') is not True:
            return False
    return True


async def main():
    import websockets
    expected = os.environ.get('BOT_ACCOUNT', '')
    if not expected.isascii() or not expected.isdecimal() or int(expected) <= 0:
        return 1
    for _ in range(12):
        try:
            async with asyncio.timeout(10):
                async with websockets.connect('ws://127.0.0.1:3001', close_timeout=1) as ws:
                    if await verified(ws, expected):
                        return 0
        except (TimeoutError, OSError, ValueError, websockets.WebSocketException):
            pass
        await asyncio.sleep(5)
    return 1


async def wait_for_login():
    expected = os.environ.get('BOT_ACCOUNT', '')
    if not expected.isascii() or not expected.isdecimal() or int(expected) <= 0:
        raise SystemExit("Set a numeric BOT_ACCOUNT before starting")
    while await main():
        print("Waiting for local OneBot login", flush=True)


if __name__ == '__main__':
    if sys.argv[1:] == ['--launch']:
        asyncio.run(wait_for_login())
        os.execv(sys.executable, [sys.executable, '-u', 'gemini_bot.py'])
    else:
        raise SystemExit(asyncio.run(main()))
