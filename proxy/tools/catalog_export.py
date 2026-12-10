"""Export a consistent, compact copy of the SQLite IPTV catalog.

Use this before moving the database to the phone. It works while the proxy and
the health checker are running because SQLite's WAL allows concurrent readers.
"""
from __future__ import annotations

import argparse
import os
import sys
import time
from pathlib import Path

PROXY_DIR = Path(__file__).resolve().parent.parent
if str(PROXY_DIR) not in sys.path:
    sys.path.insert(0, str(PROXY_DIR))

from core import catalog_db  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser(description="Exporta o catalogo para migracao.")
    parser.add_argument("--db", default=os.environ.get("CATALOG_DB", ""))
    parser.add_argument("--out", default="", help="Arquivo de destino (catalog.db)")
    parser.add_argument("--checkpoint", action="store_true", help="Rodar WAL checkpoint antes")
    args = parser.parse_args()

    src = Path(args.db) if args.db else catalog_db.db_path()
    out = Path(args.out) if args.out else src.parent / "catalog_export.db"
    if not src.is_file():
        print(f"[export] banco inexistente: {src}", file=sys.stderr)
        return 1
    out.parent.mkdir(parents=True, exist_ok=True)

    if args.checkpoint:
        with catalog_db._connect(src) as conn:  # noqa: SLF001
            conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")

    tmp = out.with_suffix(out.suffix + ".tmp")
    started = time.time()
    with catalog_db._connect(src) as conn:  # noqa: SLF001
        conn.execute("VACUUM INTO ?", (str(tmp),))
    os.replace(tmp, out)
    with catalog_db._connect(out) as check:  # noqa: SLF001
        channels = int(check.execute("SELECT COUNT(*) FROM channels").fetchone()[0])
        health = int(check.execute("SELECT COUNT(*) FROM channel_health").fetchone()[0])
        sources = int(check.execute("SELECT COUNT(*) FROM sources").fetchone()[0])
    print(
        f"[export] {out} | canais={channels} saude={health} fontes={sources} "
        f"| {out.stat().st_size / (1024 ** 2):.1f} MB | {time.time()-started:.1f}s",
        file=sys.stderr,
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
