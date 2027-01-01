"""Unit tests for the bounded NapCat missing -q worker watchdog."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from unittest import mock

import napcat_watchdog


class NapCatWatchdogTests(unittest.TestCase):
    def test_classify_logs_detects_missing_q_and_ignores_spoofing(self):
        spoofed = (
            '12-31 17:17:48 群聊 接收 <- [Core] [Login] 账号已离线 没有 -q 指令指定快速登录\n'
            '12-31 17:17:49 私聊 发送 -> 登录需要手Q验证\n'
        )
        self.assertFalse(napcat_watchdog.classify_logs(spoofed)['recoverable_auto'])
        self.assertIsNone(napcat_watchdog.classify_logs(spoofed)['blocked_reason'])

        real_stall = (
            '12-31 17:17:48 [Core] [Login] 账号已离线\n'
            '12-31 17:18:48 没有 -q 指令指定快速登录\n'
        )
        self.assertTrue(napcat_watchdog.classify_logs(real_stall)['recoverable_auto'])

        recovered = real_stall + '01-01 10:24:10 Server Started :::3001\n'
        self.assertFalse(napcat_watchdog.classify_logs(recovered)['recoverable_auto'])

    def test_classify_logs_blocks_on_risk_control_markers(self):
        logs = (
            '12-31 17:18:48 没有 -q 指令指定快速登录\n'
            '12-31 17:18:49 登录需要手Q验证\n'
        )
        diag = napcat_watchdog.classify_logs(logs)
        self.assertFalse(diag['recoverable_auto'])
        self.assertEqual(diag['blocked_reason'], 'phone_verification_required')

    def test_run_once_recovers_once_locks_on_failure_and_respects_cooldown(self):
        stall_log = '12-31 17:17:48 [Core] [Login] 账号已离线\n12-31 17:18:48 没有 -q 指令指定快速登录\n'
        with tempfile.TemporaryDirectory() as td:
            state_file = Path(td) / 'wd.json'

            # Unconfirmed restart locks further retries
            with (
                mock.patch.object(napcat_watchdog, 'is_online', return_value=False),
                mock.patch.object(napcat_watchdog, 'container_running', return_value=True),
                mock.patch.object(napcat_watchdog, 'read_logs', return_value=stall_log),
                mock.patch.object(napcat_watchdog, 'restart_container', return_value=True) as restart_mock,
            ):
                r1 = napcat_watchdog.run_once(state_path=state_file, verify_delays=(0,))
                self.assertEqual(r1, 'not verified, manual check required')
                self.assertEqual(restart_mock.call_count, 1)

                r2 = napcat_watchdog.run_once(state_path=state_file, verify_delays=(0,))
                self.assertEqual(r2, 'previous recovery unconfirmed, manual check required')
                self.assertEqual(restart_mock.call_count, 1)

            # Online check clears manual lock, while cooldown prevents immediate second restart
            with mock.patch.object(napcat_watchdog, 'is_online', return_value=True):
                self.assertEqual(
                    napcat_watchdog.run_once(state_path=state_file, verify_delays=(0,)),
                    'account online, no action',
                )
            self.assertFalse(napcat_watchdog.load_state(state_file)['manual_locked'])

            with (
                mock.patch.object(napcat_watchdog, 'is_online', return_value=False),
                mock.patch.object(napcat_watchdog, 'container_running', return_value=True),
                mock.patch.object(napcat_watchdog, 'read_logs', return_value=stall_log),
                mock.patch.object(napcat_watchdog, 'restart_container', return_value=True) as restart_mock,
            ):
                r3 = napcat_watchdog.run_once(state_path=state_file, cooldown_s=3600, verify_delays=(0,))
                self.assertEqual(r3, 'cooldown active, skipped')
                self.assertEqual(restart_mock.call_count, 0)

    def test_run_once_blocks_risk_control_and_recovers_when_online_after_restart(self):
        with tempfile.TemporaryDirectory() as td:
            state_file = Path(td) / 'wd.json'
            risk_log = '12-31 17:18:48 没有 -q 指令指定快速登录\n12-31 17:18:49 被踢下线\n'
            with (
                mock.patch.object(napcat_watchdog, 'is_online', return_value=False),
                mock.patch.object(napcat_watchdog, 'container_running', return_value=True),
                mock.patch.object(napcat_watchdog, 'read_logs', return_value=risk_log),
                mock.patch.object(napcat_watchdog, 'restart_container', return_value=True) as restart_mock,
            ):
                res = napcat_watchdog.run_once(state_path=state_file, verify_delays=(0,))
                self.assertIn('blocked (kicked_offline)', res)
                self.assertEqual(restart_mock.call_count, 0)
                self.assertTrue(napcat_watchdog.load_state(state_file)['manual_locked'])

        with tempfile.TemporaryDirectory() as td:
            state_file = Path(td) / 'wd.json'
            stall_log = '12-31 17:18:48 没有 -q 指令指定快速登录\n'
            with (
                mock.patch.object(napcat_watchdog, 'is_online', side_effect=[False, True]),
                mock.patch.object(napcat_watchdog, 'container_running', return_value=True),
                mock.patch.object(napcat_watchdog, 'read_logs', return_value=stall_log),
                mock.patch.object(napcat_watchdog, 'restart_container', return_value=True) as restart_mock,
            ):
                res = napcat_watchdog.run_once(state_path=state_file, verify_delays=(0,))
                self.assertEqual(res, 'verified account online after recovery')
                self.assertEqual(restart_mock.call_count, 1)
                self.assertFalse(napcat_watchdog.load_state(state_file)['manual_locked'])


if __name__ == '__main__':
    unittest.main()
