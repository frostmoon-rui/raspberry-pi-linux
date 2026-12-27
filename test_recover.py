import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
import recover as r

LOST = '12-26 05:01:13 [warn] Bot | [Core] [Login] 账号已离线'
QR = '12-26 05:02:36 [warn] 二维码已保存到 /app/napcat/cache/qrcode.png'


class LinkTests(unittest.TestCase):
    def test_log_classification(self):
        self.assertTrue(r.login_state(LOST + '\n' + QR))
        for lines in (QR, LOST, 'irrelevant', LOST.replace('Bot', '群聊') + '\n' + QR,
                      LOST + '\n12-26 05:01:40 快速登录错误\n' + QR,
                      LOST + '\n' + QR + '\n12-26 05:03:00 Server Started :::3001'):
            self.assertFalse(r.login_state(lines))

    def test_once_and_latch(self):
        calls = []
        def run(*args, **kwargs):
            calls.append(args[1])
            return SimpleNamespace(returncode=0, stdout='true' if args[1]=='inspect' else LOST+'\n'+QR)
        with tempfile.TemporaryDirectory() as d, patch.object(r,'STATE',Path(d)), \
             patch.object(r.time,'sleep'), patch.object(r,'connected',return_value=True), \
             patch.object(r,'online',return_value=False) as check, patch.object(r,'cmd',run):
            r.recover(20)
            r.recover(20)
            self.assertEqual(calls.count('restart'), 1)
            check.return_value = True
            (Path(d)/"down").write_text("20")
            r.recover(40)
            self.assertFalse((Path(d)/"down").exists())
            self.assertFalse((Path(d)/'attempted').exists())
            self.assertEqual(calls.count('restart'), 1)

    def test_long_incident_and_logout_veto(self):
        lines = LOST + '\n' + 'noise\n' * 700 + QR
        with patch.object(r, 'cmd') as command, patch.object(r.time, 'time', return_value=8000):
            command.return_value = SimpleNamespace(returncode=0, stdout=lines)
            self.assertTrue(r.logout_evidence(100))
            self.assertIn('90', command.call_args.args)
            self.assertNotIn('--tail', str(command.call_args))
            command.return_value.stdout += '\n12-26 06:00:00 主动退出'
            self.assertFalse(r.logout_evidence(100))
            command.return_value = SimpleNamespace(returncode=1, stdout=lines)
            self.assertFalse(r.logout_evidence(100))

    def test_recovers(self):
        with tempfile.TemporaryDirectory() as d, patch.object(r,'STATE',Path(d)), \
             patch.object(r.time,'sleep'), patch.object(r,'connected',return_value=True), \
             patch.object(r,'online',side_effect=[False,False,True]), patch.object(r,'cmd') as cmd:
            cmd.side_effect=[SimpleNamespace(returncode=0, stdout=LOST+'\n'+QR),
                             SimpleNamespace(stdout='true'), SimpleNamespace(returncode=0)]
            self.assertIn('verified account online', r.recover(30))
            self.assertFalse((Path(d)/'attempted').exists())
