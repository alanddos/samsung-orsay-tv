"""OTA UI bundle compiler & deterministic version tracker for Samsung Orsay TV."""
from __future__ import annotations

import hashlib
import os
import re
import subprocess
import threading
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

KEYWORD_BEFORE_REGEX = (
    "return",
    "typeof",
    "instanceof",
    "case",
    "delete",
    "void",
    "new",
    "in",
    "of",
    "do",
    "else",
    "yield",
)

_CORE_FILES = (
    "index.html",
    "boot.js",
    "app.js",
    "ui.js",
    "css/style.css",
    "css/meutv.css",
)

_BODY_BLOCK_RE = re.compile(
    r"<!--\s*APP_ROOT_START\s*-->(.*?)<!--\s*APP_ROOT_END\s*-->",
    re.S,
)
_SPRITE_BLOCK_RE = re.compile(
    r"<!--\s*APP_SPRITE_START\s*-->(.*?)<!--\s*APP_SPRITE_END\s*-->",
    re.S,
)

_CACHE_LOCK = threading.Lock()
_BUNDLE_CACHE: Dict[str, Any] = {}


def strip_js_comments(src: str) -> str:
    """Strip JS comments conservatively without touching strings or regex literals."""
    out: List[str] = []
    i, n = 0, len(src)
    quote = ""
    while i < n:
        c = src[i]
        nxt = src[i + 1] if i + 1 < n else ""
        if quote:
            out.append(c)
            if c == "\\" and i + 1 < n:
                out.append(src[i + 1])
                i += 2
                continue
            if c == quote:
                quote = ""
            i += 1
            continue
        if c in ("'", '"', "`"):
            quote = c
            out.append(c)
            i += 1
            continue
        if c == "/" and nxt == "/":
            while i < n and src[i] != "\n":
                i += 1
            continue
        if c == "/" and nxt == "*":
            i += 2
            while i < n and not (src[i] == "*" and i + 1 < n and src[i + 1] == "/"):
                if src[i] == "\n":
                    out.append("\n")
                i += 1
            i += 2
            continue
        if c == "/":
            prev = ""
            for ch in reversed(out):
                if ch not in " \t\r\n":
                    prev = ch
                    break
            prev_word = ""
            if prev and (prev.isalnum() or prev in "_$"):
                tail = "".join(out[-64:]).rstrip()
                m = re.search(r"([A-Za-z_$][A-Za-z0-9_$]*)$", tail)
                prev_word = m.group(1) if m else ""
            regex_ok = (
                (not prev)
                or prev in "(,=:[!&|?{};+-*%<>~^"
                or prev_word in KEYWORD_BEFORE_REGEX
            )
            if regex_ok:
                out.append(c)
                i += 1
                in_class = False
                while i < n:
                    rc = src[i]
                    out.append(rc)
                    if rc == "\\" and i + 1 < n:
                        out.append(src[i + 1])
                        i += 2
                        continue
                    if rc == "[":
                        in_class = True
                    elif rc == "]":
                        in_class = False
                    elif rc == "/" and not in_class:
                        i += 1
                        break
                    elif rc == "\n":
                        break
                    i += 1
                while i < n and (src[i].isalnum() or src[i] in "_$"):
                    out.append(src[i])
                    i += 1
                continue
        out.append(c)
        i += 1
    return "".join(out)


def minify_js(src: str) -> str:
    src = strip_js_comments(src)
    lines = []
    for line in src.split("\n"):
        stripped = line.strip()
        if stripped:
            lines.append(stripped)
    return "\n".join(lines) + "\n"


def minify_css(src: str) -> str:
    out: List[str] = []
    i, n = 0, len(src)
    quote = ""
    while i < n:
        c = src[i]
        nxt = src[i + 1] if i + 1 < n else ""
        if quote:
            out.append(c)
            if c == "\\" and i + 1 < n:
                out.append(src[i + 1])
                i += 2
                continue
            if c == quote:
                quote = ""
            i += 1
            continue
        if c in ("'", '"'):
            quote = c
            out.append(c)
            i += 1
            continue
        if c == "/" and nxt == "*":
            i += 2
            while i < n and not (src[i] == "*" and i + 1 < n and src[i + 1] == "/"):
                i += 1
            i += 2
            continue
        out.append(c)
        i += 1

    text = "".join(out)
    text = re.sub(r'@charset\s+"[^"]*";\s*', "", text)
    text = '@charset "utf-8"; ' + text.lstrip()
    text = re.sub(r"\s+", " ", text)
    result: List[str] = []
    quote = ""
    i, n = 0, len(text)
    while i < n:
        c = text[i]
        if quote:
            result.append(c)
            if c == "\\" and i + 1 < n:
                result.append(text[i + 1])
                i += 2
                continue
            if c == quote:
                quote = ""
            i += 1
            continue
        if c in ("'", '"'):
            quote = c
            result.append(c)
            i += 1
            continue
        if c in "{};:,>":
            while result and result[-1] == " ":
                result.pop()
            result.append(c)
            while i + 1 < n and text[i + 1] == " ":
                i += 1
            i += 1
            continue
        result.append(c)
        i += 1
    return "".join(result).strip() + "\n"


def resolve_app_dir(app_dir: Optional[Path] = None) -> Optional[Path]:
    if app_dir:
        cand = Path(app_dir).resolve()
        return cand if (cand / "index.html").is_file() else None
    env_dir = (os.environ.get("APP_DIR") or "").strip()
    candidates = []
    if env_dir:
        candidates.append(Path(env_dir))
    candidates.append(Path(__file__).resolve().parents[2] / "app")
    candidates.append(Path("/app/app"))
    for cand in candidates:
        try:
            r = cand.resolve()
            if (r / "index.html").is_file():
                return r
        except OSError:
            continue
    return None


def _compute_stat_sig(root: Path) -> Tuple[Tuple[str, int, int], ...]:
    sig: List[Tuple[str, int, int]] = []
    for rel in _CORE_FILES:
        fp = root / rel
        try:
            st = fp.stat()
            sig.append((rel, int(st.st_mtime_ns), int(st.st_size)))
        except OSError:
            sig.append((rel, 0, 0))
    return tuple(sig)


def _git_short_commit(root: Path) -> str:
    try:
        proc = subprocess.run(
            ["git", "-C", str(root.parent), "rev-parse", "--short", "HEAD"],
            capture_output=True,
            text=True,
            timeout=2,
        )
        if proc.returncode == 0:
            return (proc.stdout or "").strip()
    except Exception:
        pass
    return ""


def _build_bundle(root: Path, stat_sig: Tuple[Tuple[str, int, int], ...], compile_assets: bool = True) -> Dict[str, Any]:
    raw_parts: Dict[str, str] = {}
    hasher = hashlib.sha1()
    for rel in _CORE_FILES:
        fp = root / rel
        txt = fp.read_text(encoding="utf-8", errors="ignore") if fp.is_file() else ""
        raw_parts[rel] = txt
        hasher.update(rel.encode("utf-8"))
        hasher.update(b"\0")
        hasher.update(txt.encode("utf-8"))
        hasher.update(b"\0")

    content_hash = hasher.hexdigest()[:10]
    git_short = _git_short_commit(root)
    version = f"app-{content_hash}"

    idx_html = raw_parts["index.html"]
    m_body = _BODY_BLOCK_RE.search(idx_html)
    body_html = m_body.group(1).strip() if m_body else ""
    m_sprite = _SPRITE_BLOCK_RE.search(idx_html)
    sprite_html = m_sprite.group(1).strip() if m_sprite else ""
    sprite_hash = hashlib.sha1(sprite_html.encode("utf-8")).hexdigest()[:10]

    js_raw = (
        raw_parts["app.js"]
        + "\n;\n"
        + raw_parts["ui.js"]
        + "\n;\nif(window.MeuTVBoot&&window.MeuTVBoot.onBundleExecuted){window.MeuTVBoot.onBundleExecuted();}\n"
    )
    css_raw = raw_parts["css/style.css"] + "\n" + raw_parts["css/meutv.css"]
    js_bundle = minify_js(js_raw) if compile_assets else None
    css_bundle = minify_css(css_raw) if compile_assets else None

    manifest = {
        "ok": True,
        "version": version,
        "hash": content_hash,
        "git_commit": git_short,
        "sprite_hash": sprite_hash,
        "body_path": "/api/app/body.html",
        "sprite_path": "/api/app/sprite.html",
        "css_path": "/api/app/css/bundle.css",
        "js_path": "/api/app/js/bundle.js",
        "js_bytes": len((js_bundle if js_bundle is not None else js_raw).encode("utf-8")),
        "css_bytes": len((css_bundle if css_bundle is not None else css_raw).encode("utf-8")),
        "body_bytes": len(body_html.encode("utf-8")),
    }
    return {
        "root": str(root),
        "sig": stat_sig,
        "manifest": manifest,
        "body_html": body_html,
        "sprite_html": sprite_html,
        "js_raw": js_raw,
        "css_raw": css_raw,
        "js_bundle": js_bundle,
        "css_bundle": css_bundle,
    }


def _compile_asset(bundle: Dict[str, Any], name: str) -> Optional[str]:
    val = bundle.get(name)
    if val is not None:
        return val
    if name == "js_bundle":
        compiled = minify_js(bundle.get("js_raw") or "")
        with _CACHE_LOCK:
            bundle["js_bundle"] = compiled
            bundle["manifest"]["js_bytes"] = len(compiled.encode("utf-8"))
        return compiled
    if name == "css_bundle":
        compiled = minify_css(bundle.get("css_raw") or "")
        with _CACHE_LOCK:
            bundle["css_bundle"] = compiled
            bundle["manifest"]["css_bytes"] = len(compiled.encode("utf-8"))
        return compiled
    return None


def _get_cached_bundle(
    app_dir: Optional[Path] = None, compile_assets: bool = False
) -> Optional[Dict[str, Any]]:
    root = resolve_app_dir(app_dir)
    if not root:
        return None
    stat_sig = _compute_stat_sig(root)
    key = str(root)
    with _CACHE_LOCK:
        cached = _BUNDLE_CACHE.get(key)
        if cached and cached.get("sig") == stat_sig:
            if not compile_assets or (cached.get("js_bundle") is not None and cached.get("css_bundle") is not None):
                return cached
    built = _build_bundle(root, stat_sig, compile_assets=compile_assets)
    with _CACHE_LOCK:
        _BUNDLE_CACHE[key] = built
    return built


def warm_async(app_dir: Optional[Path] = None) -> None:
    """Pre-compile OTA bundles in background so boot manifest + assets stay instant."""
    def _warm() -> None:
        try:
            _get_cached_bundle(app_dir, compile_assets=True)
        except Exception:
            pass

    threading.Thread(target=_warm, daemon=True, name="AppBundle-Warm").start()


def get_manifest(app_dir: Optional[Path] = None) -> Dict[str, Any]:
    bundle = _get_cached_bundle(app_dir, compile_assets=False)
    if not bundle:
        return {"ok": False, "version": "", "hash": "", "sprite_hash": ""}
    if bundle.get("js_bundle") is None or bundle.get("css_bundle") is None:
        warm_async(app_dir)
    return dict(bundle["manifest"])


_VERSION_CACHE: Dict[str, Tuple[Tuple[Tuple[str, int, int], ...], str]] = {}


def current_version(app_dir: Optional[Path] = None) -> str:
    """Return deterministic content hash version in ~2ms without minifying JS/CSS."""
    root = resolve_app_dir(app_dir)
    if not root:
        return ""
    stat_sig = _compute_stat_sig(root)
    key = str(root)
    with _CACHE_LOCK:
        cached_b = _BUNDLE_CACHE.get(key)
        if cached_b and cached_b.get("sig") == stat_sig:
            return str(cached_b["manifest"]["version"])
        cached_v = _VERSION_CACHE.get(key)
        if cached_v and cached_v[0] == stat_sig:
            return cached_v[1]
    hasher = hashlib.sha1()
    for rel in _CORE_FILES:
        fp = root / rel
        txt = fp.read_text(encoding="utf-8", errors="ignore") if fp.is_file() else ""
        hasher.update(rel.encode("utf-8"))
        hasher.update(b"\0")
        hasher.update(txt.encode("utf-8"))
        hasher.update(b"\0")
    ver = f"app-{hasher.hexdigest()[:10]}"
    with _CACHE_LOCK:
        _VERSION_CACHE[key] = (stat_sig, ver)
    return ver


def get_asset(name: str, app_dir: Optional[Path] = None) -> Optional[str]:
    bundle = _get_cached_bundle(app_dir, compile_assets=False)
    if not bundle:
        return None
    if name in ("js_bundle", "css_bundle"):
        return _compile_asset(bundle, name)
    return bundle.get(name)


if __name__ == "__main__":
    import json
    import sys as _sys

    target = Path(_sys.argv[1]) if len(_sys.argv) > 1 else None
    print(json.dumps(get_manifest(target)))
