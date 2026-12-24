"""Check OneBot account ownership at startup without sending messages."""
import asyncio
import json
import os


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
    if not expected:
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


if __name__ == '__main__':
    raise SystemExit(asyncio.run(main()))
