"""Deployment preflight: module wiring, systemd hardening, and privacy hygiene."""
from __future__ import annotations

import re
import shutil
import subprocess
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent

DEPLOY_ARTIFACTS = [
    "check_autonomy.py",
    "ready.py",
    "recover.py",
    "napcat_watchdog.py",
    "media_permissions.py",
    "health.sh",
    "systemd/cloudflared-http2.conf",
    "90-gmn-link",
]
SYSTEMD_UNITS = [
    "systemd/gmn-bot.service",
    "systemd/gmn-link-recover.service",
    "systemd/gmn-napcat-watchdog.service",
]
SYSTEMD_TIMERS = ["systemd/gmn-napcat-watchdog.timer"]
SUBMODULES = {
    "projects/gmn_bot": "https://github.com/frostmoon-rui/gmn_bot.git",
    "projects/cm4-mihome-google-home": "https://github.com/frostmoon-rui/cm4-mihome-google-home.git",
}
# The service account is intentionally not the owner's personal username.
ALLOWED_SERVICE_ACCOUNTS = {"gmn", "xiaoai", "nobody", "root"}

PRIVATE_IP = re.compile(
    r"(^|[^\d.])((10\.\d{1,3}|192\.168|172\.(1[6-9]|2\d|3[01]))\.\d{1,3}\.\d{1,3})([^\d.]|$)"
)
USER_ASSIGNMENT = re.compile(r"(?i)^\s*User\s*=\s*([A-Za-z_][A-Za-z0-9_-]*)")
PRIVACY_PATTERNS = [
    (re.compile(r"sk-[A-Za-z0-9_-]{20,}|ghp_[A-Za-z0-9]{20,}|AKIA[0-9A-Z]{16}|eyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\."), "token fingerprint"),
    (re.compile(r"(?i)(api[_-]?key|secret[_-]?key|access[_-]?token|auth[_-]?token|client[_-]?secret)\s*[:=]"), "key-like identifier"),
    (re.compile(r"(?i)password\s*[:=]\s*\S+"), "hardcoded password"),
    (re.compile(r"[A-Za-z]:[\\/]Users[\\/]"), "Windows profile path"),
    (re.compile(r"/home/[A-Za-z0-9._-]+"), "Unix home path"),
    # The public GitHub org is hyphenated; the un-hyphenated host username
    # must never appear in the deployment hub's own files.
    (re.compile(r"frostmoon(?![.-])rui"), "personal host username"),
]


class ModuleWiringTests(unittest.TestCase):
    def test_gitmodules_declares_the_two_pinned_submodules(self):
        text = (ROOT / ".gitmodules").read_text(encoding="utf-8")
        for sub_path, url in SUBMODULES.items():
            self.assertIn("path = " + sub_path, text)
            self.assertIn("url = " + url, text)

    def test_deploy_artifacts_exist_and_are_referenced_by_the_readme(self):
        readme = (ROOT / "README.md").read_text(encoding="utf-8")
        for name in DEPLOY_ARTIFACTS:
            self.assertTrue((ROOT / name).is_file(), name + " is missing from the hub")
            self.assertIn(name, readme, "README does not reference " + name)

    def test_check_autonomy_probes_the_expected_runtime_modules(self):
        text = (ROOT / "check_autonomy.py").read_text(encoding="utf-8")
        self.assertIn("gmn-autonomy", text)
        self.assertIn("gmn_autonomy", text)
        self.assertIn("autonomy.local.sqlite3", text)


class SystemdHardeningTests(unittest.TestCase):
    def test_http2_drop_in(self):
        self.assertEqual((ROOT / "systemd/cloudflared-http2.conf").read_bytes(),
                         b'[Service]\nEnvironment="TUNNEL_TRANSPORT_PROTOCOL=http2"\n')

    @unittest.skipUnless(shutil.which("sh"), "sh unavailable")
    def test_optional_health_checks(self):
        subprocess.run([shutil.which("sh"), "-n", "health.sh"], cwd=ROOT, check=True)
        mocks = """
systemctl() {
    case "$*" in
        *gmn-bot.service) return 0 ;;
        *is-active*xiaoai*) [ "$mode" != broken ] ;;
        *) [ "$mode" != missing ] ;;
    esac
}
curl() { case "$*" in *8790*) echo panel-probe ;; esac; }
ss() { echo 127.0.0.1:3001; }
journalctl() {
    case "$*" in
        *xiaoai-gemini.service*)
            if [ "$voice_mode" = fail ]; then
                echo '[voice] stage=cloud reason=login_refresh_failed cooldown=0'
            elif [ "$voice_mode" = cooldown ]; then
                echo '[voice] stage=model reason=timeout cooldown=15'
                echo '[voice] stage=model reason=timeout cooldown=30'
            fi
            ;;
        *) echo 'hidden QUIC timeout' ;;
    esac
}
docker() {
    case "$1" in
        inspect) [ "$ha_dns_mode" != off ] && echo true || echo false ;;
        exec)
            if [ "$ha_dns_mode" = drift ]; then
                echo 'nameserver 198.51.100.9'
            else
                echo 'nameserver 192.0.2.1'
            fi
            ;;
    esac
}
"""
        import tempfile
        with tempfile.NamedTemporaryFile("w", encoding="utf-8", delete=False) as tf:
            tf.write("nameserver 192.0.2.1\n")
            fake_resolv = tf.name
        try:
            script = (
                (ROOT / "health.sh")
                .read_text(encoding="utf-8")
                .replace("/opt/homelab/", "/nonexistent/")
                .replace("/etc/resolv.conf", fake_resolv.replace("\\", "/"))
            )
            for mode in ("missing", "active", "broken"):
                run = subprocess.run(
                    [shutil.which("sh")],
                    input=mocks + f"mode={mode}\nvoice_mode=ok\nha_dns_mode=match\n" + script,
                    text=True, capture_output=True,
                )
                self.assertEqual(run.returncode, int(mode == "broken"), run.stderr)
                self.assertEqual("panel-probe" in run.stdout, mode != "missing")
                self.assertEqual("http2" in run.stderr, mode == "active")
                self.assertNotIn("hidden", run.stderr + run.stdout)
                self.assertNotIn("192.0.2.1", run.stderr + run.stdout)
                if mode != "broken":
                    self.assertIn("Home Assistant DNS matches host", run.stdout)
                    self.assertNotIn("voice bridge refresh failure", run.stderr)

            # Voice refresh failure & repeated cooldown advisories are non-fatal and anonymous
            for vmode in ("fail", "cooldown"):
                run = subprocess.run(
                    [shutil.which("sh")],
                    input=mocks + f"mode=active\nvoice_mode={vmode}\nha_dns_mode=drift\n" + script,
                    text=True, capture_output=True,
                )
                self.assertEqual(run.returncode, 0, run.stderr)
                self.assertIn("Recent voice bridge refresh failure or repeated cooldown detected.", run.stderr)
                self.assertIn("Home Assistant DNS differs from host resolv.conf.", run.stderr)
                self.assertNotIn("192.0.2.1", run.stderr + run.stdout)
                self.assertNotIn("198.51.100.9", run.stderr + run.stdout)
        finally:
            Path(fake_resolv).unlink(missing_ok=True)

    def test_both_units_sandbox_privileges(self):
        for rel in SYSTEMD_UNITS:
            text = (ROOT / rel).read_text(encoding="utf-8")
            self.assertIn("ProtectSystem=strict", text, rel + " missing ProtectSystem=strict")
            self.assertIn("ProtectHome=yes", text, rel + " missing ProtectHome")
            self.assertIn("PrivateTmp=yes", text, rel + " missing PrivateTmp")

    def test_bot_service_runs_unprivileged(self):
        text = (ROOT / "systemd/gmn-bot.service").read_text(encoding="utf-8")
        self.assertIn("User=gmn", text)
        self.assertIn("NoNewPrivileges=yes", text)
        self.assertIn("UMask=0077", text)
        self.assertIn("Restart=on-failure", text)

    def test_recover_service_is_bounded_and_oneshot(self):
        text = (ROOT / "systemd/gmn-link-recover.service").read_text(encoding="utf-8")
        self.assertIn("Type=oneshot", text)
        self.assertIn("TimeoutStartSec=420", text)
        self.assertIn("ReadWritePaths=/run/gmn-link", text)

    def test_napcat_watchdog_service_and_timer_are_bounded(self):
        svc = (ROOT / "systemd/gmn-napcat-watchdog.service").read_text(encoding="utf-8")
        self.assertIn("Type=oneshot", svc)
        self.assertIn("TimeoutStartSec=180", svc)
        self.assertIn("ReadWritePaths=/run/gmn-link", svc)
        tmr = (ROOT / "systemd/gmn-napcat-watchdog.timer").read_text(encoding="utf-8")
        self.assertIn("OnUnitActiveSec=5min", tmr)
        self.assertIn("Persistent=false", tmr)

    def test_service_accounts_never_equal_the_owner(self):
        for rel in SYSTEMD_UNITS:
            for lineno, line in enumerate((ROOT / rel).read_text(encoding="utf-8").splitlines(), 1):
                match = USER_ASSIGNMENT.match(line)
                if not match:
                    continue
                self.assertIn(match.group(1), ALLOWED_SERVICE_ACCOUNTS,
                              rel + ":" + str(lineno) + " unexpected User=" + match.group(1))

    def test_readme_documents_loopback_binding(self):
        text = (ROOT / "README.md").read_text(encoding="utf-8")
        self.assertIn("127.0.0.1:3001", text)

    def test_check_autonomy_paid_billing_cycle_summary_and_fallbacks(self):
        import json
        import sqlite3
        import tempfile
        import check_autonomy

        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            # Missing DB degrades gracefully without errors
            missing = check_autonomy.inspect_paid_billing_cycle(root, today_iso="2027-01-02")
            self.assertFalse(missing["available"])
            self.assertEqual(missing["billing_day"], 13)
            self.assertEqual(missing["cycle_start"], "2026-12-13")
            self.assertEqual(missing["cycle_end"], "2027-01-13")
            self.assertEqual(missing["today_points"], 0.0)
            self.assertEqual(missing["cycle_points"], 0.0)

            # Seed paid_gemini_usage.sqlite3 spanning year boundary (2026-12-13..2027-01-02)
            db_path = root / "paid_gemini_usage.sqlite3"
            con = sqlite3.connect(db_path)
            con.execute("CREATE TABLE daily_calls(day TEXT PRIMARY KEY, calls REAL)")
            con.executemany(
                "INSERT INTO daily_calls(day, calls) VALUES (?, ?)",
                [
                    ("2026-12-12", 50.0),         # prior cycle -> excluded
                    ("2026-12-13", 12.5),         # cycle start -> included
                    ("2026-12-31", 20.0),         # year end -> included
                    ("2027-01-02", 7.25),         # today -> included
                    ("2027-01-02/vision", 99.0),  # suffixed key -> excluded
                    ("2027-01-13", 10.0),         # next cycle -> excluded
                ],
            )
            con.commit()
            con.close()

            # Invalid GEMINI_PAID_BILLING_DAY values fall back cleanly to 13
            for bad in (0, 29, True, "bad", -5):
                (root / "local_settings.json").write_text(
                    json.dumps({"GEMINI_PAID_BILLING_DAY": bad}),
                    encoding="utf-8",
                )
                res = check_autonomy.inspect_paid_billing_cycle(root, today_iso="2027-01-02")
                self.assertTrue(res["available"])
                self.assertEqual(res["billing_day"], 13)
                self.assertEqual(res["cycle_start"], "2026-12-13")
                self.assertEqual(res["cycle_end"], "2027-01-13")
                self.assertEqual(res["today_points"], 7.25)
                self.assertEqual(res["cycle_points"], 39.75)


class PrivacyHygieneTests(unittest.TestCase):
    SCAN = [*DEPLOY_ARTIFACTS, *SYSTEMD_UNITS, *SYSTEMD_TIMERS, "README.md", ".gitmodules"]

    def test_own_files_contain_no_private_literals(self):
        for rel in self.SCAN:
            path = ROOT / rel
            if not path.is_file():
                continue
            for lineno, line in enumerate(path.read_text(encoding="utf-8", errors="ignore").splitlines(), 1):
                self.assertIsNone(PRIVATE_IP.search(line), rel + ":" + str(lineno) + " private LAN address: " + line)
                for pattern, label in PRIVACY_PATTERNS:
                    self.assertIsNone(pattern.search(line), rel + ":" + str(lineno) + " " + label + ": " + line)

    def test_committed_blobs_are_pure_lf(self):
        # The working tree can carry CRLF after a legacy checkout; the tracked
        # blobs are what CI and the zero-CR audit inspect, so check those.
        git = shutil.which("git")
        if git is None:
            self.skipTest("git is not available to inspect committed blobs")
        for rel in self.SCAN:
            result = subprocess.run(
                [git, "-C", str(ROOT), "cat-file", "blob", "HEAD:" + rel],
                capture_output=True, check=True,
            )
            self.assertNotIn(b"\r", result.stdout, rel + " committed blob contains CR bytes")


if __name__ == "__main__":
    unittest.main()
