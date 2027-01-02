"""Read-only Raspberry Pi CM4 health check for the autonomy SQLite store and runtime imports.

Prints only anonymous schema/version/counter diagnostics — never chat text, tokens, or IDs.
"""
import argparse
from contextlib import closing
from datetime import datetime, timedelta, timezone
import importlib.metadata
import json
import math
from pathlib import Path
import re
import sqlite3

BEIJING = timezone(timedelta(hours=8))
DEFAULT_BILLING_DAY = 13


_LABEL = re.compile(r"[A-Za-z0-9_:-]{1,48}")
# Syntax alone also accepts names and account numbers. Export only diagnostic codes.
_METRICS = frozenset("""
    observe_accepted observe_dropped review_attempted review_succeeded review_failed
    review_skipped review_degraded memory_filtered desire_candidate desire_accepted
    desire_filtered desire_merged desire_rejected desire_resolved privacy_audit_passed
    privacy_audit_rejected github_sync_ok github_sync_failed role_call role_error dev_stage
""".split())
_DETAILS = frozenset("""
    group private no_episode sensitive topic group_context ungrounded ownership disabled
    capacity unknown opt_out single_turn_casual partial_fields empty_response timeout
    invalid_json non_object_json missing_fields TimeoutError OperationalError ValueError
    transport_error network_error privacy_or_invalid open open_rejected semantic friction
    curiosity social decision_1 hydrogen neon transcribe nano_banana edge_tts sqlite vision
""".split())


def _details(db):
    cols = {r[1] for r in db.execute("PRAGMA table_info(autonomy_telemetry_daily)")}
    if not {"metric", "detail", "count"} <= cols:
        return {}
    query = """SELECT CAST(metric AS BLOB), CAST(detail AS BLOB), count FROM autonomy_telemetry_daily
               WHERE typeof(count)='integer' AND count>0
               AND typeof(metric)='text' AND typeof(detail)='text'
               AND length(metric) BETWEEN 1 AND 48 AND length(detail) BETWEEN 1 AND 48"""
    if "day" in cols:
        query += """ AND day IN (SELECT DISTINCT day FROM autonomy_telemetry_daily
                    WHERE date(day)=day ORDER BY day DESC LIMIT 7)"""
    result = {}
    for metric, detail, count in db.execute(query):
        if not metric.isascii() or not detail.isascii():
            continue
        metric, detail = metric.decode("ascii"), detail.decode("ascii")
        if (_LABEL.fullmatch(metric) and _LABEL.fullmatch(detail)
                and metric in _METRICS and detail in _DETAILS):
            bucket = result.setdefault(metric, {})
            bucket[detail] = bucket.get(detail, 0) + count
    return result


def _parse_billing_day(raw, default: int = DEFAULT_BILLING_DAY) -> int:
    if isinstance(raw, bool) or raw is None:
        return default
    try:
        day = int(raw)
    except (TypeError, ValueError):
        return default
    return day if 1 <= day <= 28 else default


def billing_cycle_bounds(day_iso: str, billing_day: int = DEFAULT_BILLING_DAY) -> tuple[str, str]:
    bday = _parse_billing_day(billing_day, DEFAULT_BILLING_DAY)
    year, month, day = (int(part) for part in day_iso.split("-"))
    if day >= bday:
        start_y, start_m = year, month
        end_y, end_m = (year + 1, 1) if month == 12 else (year, month + 1)
    else:
        end_y, end_m = year, month
        start_y, start_m = (year - 1, 12) if month == 1 else (year, month - 1)
    return f"{start_y:04d}-{start_m:02d}-{bday:02d}", f"{end_y:04d}-{end_m:02d}-{bday:02d}"


def inspect_paid_billing_cycle(
    runtime_dir: Path | str,
    paid_db_path: Path | str | None = None,
    *,
    today_iso: str | None = None,
) -> dict:
    root = Path(runtime_dir)
    today = today_iso or datetime.now(BEIJING).strftime("%Y-%m-%d")
    billing_day = DEFAULT_BILLING_DAY
    settings_path = root / "local_settings.json"
    if settings_path.is_file():
        try:
            raw_settings = json.loads(settings_path.read_text(encoding="utf-8-sig"))
            if isinstance(raw_settings, dict):
                billing_day = _parse_billing_day(raw_settings.get("GEMINI_PAID_BILLING_DAY"), DEFAULT_BILLING_DAY)
        except (OSError, ValueError):
            pass
    cycle_start, cycle_end = billing_cycle_bounds(today, billing_day)
    summary = {
        "available": False,
        "billing_day": billing_day,
        "cycle_start": cycle_start,
        "cycle_end": cycle_end,
        "today_points": 0.0,
        "cycle_points": 0.0,
    }
    db_path = Path(paid_db_path) if paid_db_path is not None else (root / "paid_gemini_usage.sqlite3")
    if not db_path.is_file():
        return summary
    try:
        with closing(sqlite3.connect(db_path.resolve().as_uri() + "?mode=ro", uri=True, timeout=5)) as db:
            tables = {row[0] for row in db.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()}
            if "daily_calls" not in tables:
                return summary
            trow = db.execute(
                "SELECT COALESCE(SUM(calls), 0) FROM daily_calls WHERE length(day)=10 AND day = ?",
                (today,),
            ).fetchone()
            crow = db.execute(
                "SELECT COALESCE(SUM(calls), 0) FROM daily_calls "
                "WHERE length(day)=10 AND day >= ? AND day < ?",
                (cycle_start, cycle_end),
            ).fetchone()
            summary["available"] = True
            summary["today_points"] = round(float(trow[0] or 0.0), 2) if trow else 0.0
            summary["cycle_points"] = round(float(crow[0] or 0.0), 2) if crow else 0.0
    except sqlite3.Error:
        pass
    return summary


def inspect_autonomy_runtime(runtime_dir: Path | str, paid_db: Path | str | None = None) -> dict:
    root = Path(runtime_dir)
    info = {
        "autonomy_pkg": "missing",
        "db_exists": False,
        "journal_mode": "unknown",
        "user_version": None,
        "has_proposals_table": False,
        "has_telemetry_table": False,
        "desire_rows": 0,
        "social_reviews": 0,
        "social_memories_v3": 0,
        "wal_bytes": 0,
        "telemetry_details": {},
        "billing_cycle": inspect_paid_billing_cycle(root, paid_db),
        "ok": True,
        "warnings": [],
    }
    try:
        info["autonomy_pkg"] = importlib.metadata.version("gmn-autonomy")
    except importlib.metadata.PackageNotFoundError:
        try:
            import gmn_autonomy  # noqa: F401
            info["autonomy_pkg"] = "importable"
        except ImportError:
            info["autonomy_pkg"] = "missing"
            info["warnings"].append("gmn-autonomy package not installed")

    db_path = root / "autonomy.local.sqlite3"
    if not db_path.is_file():
        return info

    info["db_exists"] = True
    try:
        try:
            info["wal_bytes"] = Path(str(db_path) + "-wal").stat().st_size
        except FileNotFoundError:
            pass
        except OSError:
            info["warnings"].append("wal_stat_unavailable")
        with closing(sqlite3.connect(db_path.resolve().as_uri() + "?mode=ro", uri=True, timeout=5)) as db:
            info["journal_mode"] = str(db.execute("PRAGMA journal_mode").fetchone()[0]).lower()
            info["user_version"] = int(db.execute("PRAGMA user_version").fetchone()[0])
            if info["user_version"] > 3:
                info["ok"] = False
                info["warnings"].append(f"unsupported user_version={info['user_version']}")
            tables = {row[0] for row in db.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()}
            info["has_proposals_table"] = "autonomy_desire_proposals" in tables
            info["has_telemetry_table"] = "autonomy_telemetry_daily" in tables
            for table in ("social_reviews", "social_memories_v3"):
                if table in tables:
                    info[table] = db.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
            if info["has_telemetry_table"]:
                info["telemetry_details"] = _details(db)
            if "autonomy_desires" in tables:
                info["desire_rows"] = int(db.execute("SELECT COUNT(*) FROM autonomy_desires").fetchone()[0])
    except sqlite3.Error as err:
        info["ok"] = False
        info["warnings"].append(f"sqlite_error:{type(err).__name__}")
    return info


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("runtime_dir", type=Path, nargs="?", default=Path("/opt/homelab/gmn_bot"))
    parser.add_argument("--paid-db", type=Path, default=None, help="Optional path to paid_gemini_usage.sqlite3")
    parser.add_argument("--warn-wal-mb", type=float, metavar="N")
    args = parser.parse_args(argv)
    threshold = args.warn_wal_mb
    if threshold is not None and (not math.isfinite(threshold) or threshold < 0):
        parser.error("WAL threshold must be finite and nonnegative")
    report = inspect_autonomy_runtime(args.runtime_dir, paid_db=args.paid_db)
    if threshold is not None and report["wal_bytes"] > threshold * 1024 ** 2:
        report["warnings"].append("wal_above_threshold")
    print(json.dumps(report, sort_keys=True))
    return 0 if report["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
