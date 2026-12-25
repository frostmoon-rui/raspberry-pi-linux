import json
import unittest
from unittest.mock import AsyncMock
from ready import verified


class BootTests(unittest.IsolatedAsyncioTestCase):
    async def test_guard(self):
        for expected, online, result in [('1', True, True), ('2', True, False),
                                          ('1', False, False), ('1', 'true', False),
                                          ('', True, False)]:
            ws = AsyncMock()
            ws.recv.side_effect = [
                '{}',
                json.dumps(dict(echo='get_login_info', retcode=0, status='ok', data=dict(user_id=1))),
                json.dumps(dict(echo='get_status', retcode=0, status='ok', data=dict(online=online))),
            ]
            self.assertEqual(await verified(ws, expected), result)
            for call in ws.send.await_args_list:
                self.assertIn(json.loads(call.args[0])['action'], ('get_login_info', 'get_status'))

    async def test_late_login(self):
        from unittest.mock import patch
        import ready
        with patch.dict('os.environ', BOT_ACCOUNT='1'), patch('ready.main', side_effect=[1, 1, 0]) as probe:
            await ready.wait_for_login()
            self.assertEqual(probe.await_count, 3)

    async def test_missing_configuration(self):
        from unittest.mock import patch
        import ready
        with patch.dict('os.environ', BOT_ACCOUNT=''), self.assertRaises(SystemExit):
            await ready.wait_for_login()
