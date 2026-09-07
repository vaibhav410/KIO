"""Read-only snapshot of the KIO database: tables, row counts and the Alembic revision.

Run it before and after every migration and diff the two files. It never writes to the
database - the only statements it issues are SELECTs against the catalog and COUNT(*).

    python scripts/db_snapshot.py before.json
    python -m alembic upgrade head
    python scripts/db_snapshot.py after.json
    python scripts/db_snapshot.py --diff before.json after.json
"""

from __future__ import annotations

import json
import re
import sys
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from sqlalchemy import create_engine, inspect, text

from app.core.config import get_settings

_SAFE_IDENT = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")


def snapshot() -> dict[str, Any]:
    settings = get_settings()
    engine = create_engine(settings.database_url, pool_pre_ping=True)
    out: dict[str, Any] = {
        "taken_at": datetime.now(UTC).isoformat(),
        "database": settings.database_url.rsplit("/", 1)[-1].split("?")[0],
        "tables": {},
    }
    with engine.connect() as conn:
        inspector = inspect(conn)
        for table in sorted(inspector.get_table_names()):
            if not _SAFE_IDENT.fullmatch(table):
                print(f"skipping table with an unexpected name: {table!r}")
                continue

            # _SAFE_IDENT above; identifiers cannot be passed as bind parameters.
            count = conn.execute(text(f'SELECT COUNT(*) FROM "{table}"')).scalar_one()  # noqa: S608
            out["tables"][table] = {
                "rows": int(count),
                "columns": sorted(c["name"] for c in inspector.get_columns(table)),
            }
        try:
            out["alembic_version"] = conn.execute(
                text("SELECT version_num FROM alembic_version")
            ).scalar_one()
        except Exception:
            out["alembic_version"] = None
    engine.dispose()
    return out


def diff(before: dict[str, Any], after: dict[str, Any]) -> int:
    b, a = before["tables"], after["tables"]
    added = sorted(set(a) - set(b))
    removed = sorted(set(b) - set(a))
    print(f"revision: {before.get('alembic_version')} -> {after.get('alembic_version')}")
    print(f"tables added:   {added or 'none'}")
    print(f"tables REMOVED: {removed or 'none'}")
    problems = list(removed)
    for name in sorted(set(b) & set(a)):
        lost_rows = b[name]["rows"] - a[name]["rows"]
        lost_cols = sorted(set(b[name]["columns"]) - set(a[name]["columns"]))
        if lost_rows > 0 or lost_cols:
            problems.append(name)
            print(f"  ! {name}: {lost_rows} row(s) lost, columns dropped: {lost_cols or 'none'}")
        elif b[name]["rows"] != a[name]["rows"]:
            print(f"    {name}: {b[name]['rows']} -> {a[name]['rows']} rows (grew)")
    print("\nRESULT:", "DATA LOSS DETECTED" if problems else "no data lost - additive only")
    return 1 if problems else 0


def main() -> int:
    args = sys.argv[1:]
    if args and args[0] == "--diff":
        before = json.loads(Path(args[1]).read_text(encoding="utf-8"))
        after = json.loads(Path(args[2]).read_text(encoding="utf-8"))
        return diff(before, after)
    data = snapshot()
    target = Path(args[0]) if args else None
    text_out = json.dumps(data, indent=2)
    if target:
        target.write_text(text_out, encoding="utf-8")
        print(f"wrote {target} - {len(data['tables'])} tables, revision {data['alembic_version']}")
    else:
        print(text_out)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
