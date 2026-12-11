"""Thin CLI shim for weekly database maintenance & atomic backup."""

from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from backend.core.database import connect, init_schema
from backend.services.pipeline import execute_maintenance


def main() -> int:
    conn = connect()
    init_schema(conn)
    try:
        res = execute_maintenance(conn)
        print(json.dumps(res, ensure_ascii=False))
        return 0
    finally:
        conn.close()


if __name__ == "__main__":
    raise SystemExit(main())
