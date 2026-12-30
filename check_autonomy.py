"""Read-only Raspberry Pi CM4 health check for the autonomy SQLite store and runtime imports.

Prints only anonymous schema/version/counter diagnostics — never chat text, tokens, or IDs.
"""
from contextlib import closing
import importlib.metadata
import json
from pathlib import Path
import sqlite3
import sys


def inspect_autonomy_runtime(runtime_dir: Path | str) -> dict:
    root = Path(runtime_dir)
    info = {
        "autonomy_pkg": "missing",
        "db_exists": False,
        "journal_mode": "unknown",
        "user_version": None,
        "has_proposals_table": False,
        "has_telemetry_table": False,
        "desire_rows": 0,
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
        with closing(sqlite3.connect(f"file:{db_path.resolve()}?mode=ro", uri=True, timeout=5)) as db:
            info["journal_mode"] = str(db.execute("PRAGMA journal_mode").fetchone()[0]).lower()
            info["user_version"] = int(db.execute("PRAGMA user_version").fetchone()[0])
            if info["user_version"] > 3:
                info["ok"] = False
                info["warnings"].append(f"unsupported user_version={info['user_version']}")
            tables = {row[0] for row in db.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()}
            info["has_proposals_table"] = "autonomy_desire_proposals" in tables
            info["has_telemetry_table"] = "autonomy_telemetry_daily" in tables
            if "autonomy_desires" in tables:
                info["desire_rows"] = int(db.execute("SELECT COUNT(*) FROM autonomy_desires").fetchone()[0])
    except sqlite3.Error as err:
        info["ok"] = False
        info["warnings"].append(f"sqlite_error:{type(err).__name__}")
    return info


def main(argv=None) -> int:
    args = sys.argv[1:] if argv is None else argv
    target = Path(args[0]) if args else Path("/opt/homelab/gmn_bot")
    report = inspect_autonomy_runtime(target)
    print(json.dumps(report, sort_keys=True))
    return 0 if report["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
