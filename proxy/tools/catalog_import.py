"""Full M3U catalog importer (run on a PC; safe to interrupt and resume)."""
from __future__ import annotations

import argparse
import json
import os
import sys
import time
from pathlib import Path
from typing import Any, Dict, List

# When executed as ``python3 proxy/tools/catalog_import.py`` the proxy directory
# is not on sys.path yet.
PROXY_DIR = Path(__file__).resolve().parent.parent
if str(PROXY_DIR) not in sys.path:
    sys.path.insert(0, str(PROXY_DIR))

from core import catalog_db  # noqa: E402


DEFAULT_SOURCES: List[Dict[str, Any]] = [
    {
        "label": "BRASIL Full",
        "url": "https://gist.githubusercontent.com/BrasilChannel/77d80bf7b68011726d2a34ca9c6ad219/raw/c973a6df2aec707f6f37a1403464e7560d1343d2/Canais%2520Full",
        "priority": 0,
        "kind": "mixed",
    },
    {
        "label": "RAMIC BR1",
        "url": "https://raw.githubusercontent.com/Ramys/Iptv-Brasil-2026/master/CanaisBR01.m3u8",
        "priority": 0,
        "kind": "mixed",
    },
    {
        "label": "RAMIC",
        "url": "https://raw.githubusercontent.com/Ramys/Iptv-Brasil-2026/master/Canais.m3u8",
        "priority": 0,
        "kind": "live",
    },
    {
        "label": "Pluto TV",
        "url": "https://raw.githubusercontent.com/iptv-org/iptv/master/streams/br_pluto.m3u",
        "priority": 0,
        "kind": "live",
    },
    {
        "label": "filmes series",
        "url": "https://raw.githubusercontent.com/Ramys/Iptv-Brasil-2026/master/Filmes-Series.m3u8",
        "priority": 2,
        "kind": "vod",
    },
    {
        "label": "iptv-org (br.m3u)",
        "url": "https://raw.githubusercontent.com/iptv-org/iptv/master/streams/br.m3u",
        "priority": 0,
        "kind": "live",
    },
]

LOCAL_FILES: List[Dict[str, Any]] = [
    {"label": "br_gratis", "file": "br_gratis.m3u", "priority": 1, "kind": "live"},
]


def _load_manifest(path: Path) -> List[Dict[str, Any]]:
    if not path.is_file():
        return []
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except Exception as exc:
        print(f"[import] manifest invalido {path}: {exc}", file=sys.stderr)
        return []
    return [x for x in data if isinstance(x, dict) and (x.get("url") or x.get("file"))]


def _load_sources_json(path: Path) -> List[Dict[str, Any]]:
    if not path.is_file():
        return []
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return []
    out: List[Dict[str, Any]] = []
    if not isinstance(data, list):
        return out
    for item in data:
        if not isinstance(item, dict):
            continue
        url = (item.get("url") or "").strip()
        if not url:
            continue
        label = (item.get("name") or "IPTV").strip()
        low = (label + " " + url).lower()
        priority = 2 if any(tok in low for tok in ("filme", "serie", "série", "vod")) else 0
        out.append(
            {
                "label": label,
                "url": url,
                "priority": priority,
                "kind": "vod" if priority == 2 else "mixed",
            }
        )
    return out


def _dedupe_targets(targets: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    seen: set = set()
    out: List[Dict[str, Any]] = []
    for item in targets:
        key = (item.get("url") or item.get("file") or "").strip()
        if not key or key in seen:
            continue
        seen.add(key)
        out.append(item)
    return out


def _progress(label: str):
    last = [0]

    def report(count: int) -> None:
        if count - last[0] >= 20000:
            last[0] = count
            print(f"[import] {label}: {count} entradas...", file=sys.stderr, flush=True)

    return report


def main() -> int:
    parser = argparse.ArgumentParser(description="Importa M3U completos para o catalogo SQLite.")
    parser.add_argument("--db", default=os.environ.get("CATALOG_DB", ""), help="Caminho do catalog.db")
    parser.add_argument("--manifest", default="", help="JSON extra de fontes")
    parser.add_argument("--sources", default="", help="sources.json do app")
    parser.add_argument("--playlists-dir", default="", help="Diretorio das listas locais")
    parser.add_argument("--include-defaults", action="store_true", help="Inclui as fontes conhecidas")
    parser.add_argument("--only", default="", help="Filtra por trecho do label/url")
    parser.add_argument("--skip", default="", help="Pula fontes cujo label/url contenha algum trecho (separe por virgula)")
    parser.add_argument("--skip-local", action="store_true")
    parser.add_argument("--analyze", action="store_true", help="Roda ANALYZE/VACUUM ao final")
    parser.add_argument("--timeout", type=float, default=120.0, help="Timeout de leitura por request")
    args = parser.parse_args()

    db = Path(args.db) if args.db else catalog_db.db_path()
    playlists = Path(args.playlists_dir) if args.playlists_dir else PROXY_DIR.parent / "playlists"
    targets: List[Dict[str, Any]] = []
    if args.include_defaults:
        targets.extend(DEFAULT_SOURCES)
    if args.sources:
        targets.extend(_load_sources_json(Path(args.sources)))
    if args.manifest:
        targets.extend(_load_manifest(Path(args.manifest)))
    if not args.skip_local:
        for item in LOCAL_FILES:
            path = playlists / item["file"]
            if path.is_file():
                targets.append({**item, "file": str(path)})
    targets = _dedupe_targets(targets)

    only = (args.only or "").strip().lower()
    if only:
        targets = [
            t for t in targets
            if only in (t.get("label") or "").lower() or only in (t.get("url") or t.get("file") or "").lower()
        ]
    skip_terms = [t.strip().lower() for t in (args.skip or "").split(",") if t.strip()]
    if skip_terms:
        targets = [
            t for t in targets
            if not any(
                term in (t.get("label") or "").lower()
                or term in (t.get("url") or t.get("file") or "").lower()
                for term in skip_terms
            )
        ]
    if not targets:
        print("[import] nenhuma fonte para importar", file=sys.stderr)
        return 1

    catalog_db.ensure_schema(db)
    print(f"[import] banco: {db}", file=sys.stderr)
    print(f"[import] fontes: {len(targets)}", file=sys.stderr)

    started = time.time()
    totals = {"raw_count": 0, "imported": 0, "owned": 0, "invalid": 0}
    failures = 0
    for idx, target in enumerate(targets, 1):
        label = (target.get("label") or "IPTV").strip()
        priority = int(target.get("priority") or 0)
        kind = (target.get("kind") or "mixed").strip()
        url = (target.get("url") or "").strip()
        file_path = (target.get("file") or "").strip()
        print(f"[import] ({idx}/{len(targets)}) {label}", file=sys.stderr, flush=True)
        t0 = time.time()
        try:
            if url:
                result = catalog_db.import_url(
                    url,
                    label,
                    priority=priority,
                    kind_hint=kind,
                    path=db,
                    timeout=args.timeout,
                    progress=_progress(label),
                )
            else:
                result = catalog_db.import_file(
                    file_path,
                    label,
                    priority=priority,
                    kind_hint=kind,
                    path=db,
                    progress=_progress(label),
                )
        except Exception as exc:
            failures += 1
            print(f"[import] ERRO {label}: {exc}", file=sys.stderr, flush=True)
            try:
                with catalog_db._connect(db) as conn:  # noqa: SLF001
                    conn.execute(
                        "UPDATE sources SET last_error=? WHERE label=?",
                        (str(exc)[:300], label),
                    )
                    conn.commit()
            except Exception:
                pass
            continue
        for key in totals:
            totals[key] += int(result.get(key) or 0)
        elapsed = time.time() - t0
        print(
            f"[import] ok {label}: {result['raw_count']} entradas, "
            f"{result['owned']} no catalogo, {elapsed:.1f}s",
            file=sys.stderr,
            flush=True,
        )

    elapsed = time.time() - started
    counts = catalog_db.stats(db)
    print(
        f"[import] concluido em {elapsed/60:.1f} min | "
        f"catalogo={counts['raw_total']} | falhas={failures} | "
        f"fontes={len(catalog_db.list_sources(db))}",
        file=sys.stderr,
    )
    if args.analyze:
        with catalog_db._connect(db) as conn:  # noqa: SLF001
            conn.execute("ANALYZE")
            conn.execute("PRAGMA optimize")
            conn.commit()
        print("[import] ANALYZE/optimize concluido", file=sys.stderr)
    return 0 if failures == 0 else 2


if __name__ == "__main__":
    raise SystemExit(main())
