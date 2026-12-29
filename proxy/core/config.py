import os
from pathlib import Path
from typing import Optional

# Paths
BASE_DIR = Path(__file__).resolve().parent.parent
CACHE_DIR = Path(os.environ.get("CACHE_DIR", str(BASE_DIR / "cache")))
LOGOS_CACHE_DIR = CACHE_DIR / "logos"
PLAYLISTS_DIR = Path(os.environ.get("PLAYLISTS_DIR", str(BASE_DIR / "playlists")))

# Ensure cache directories exist
LOGOS_CACHE_DIR.mkdir(parents=True, exist_ok=True)

# Server network settings
SERVER_PORT = int(os.environ.get("SERVER_PORT", 7833))
SERVER_HOST = os.environ.get("SERVER_HOST", "0.0.0.0")


def background_disabled() -> bool:
    """True when running tests/offline scripts that must not start daemon threads."""
    return os.environ.get("MEUTV_DISABLE_BACKGROUND", "").strip().lower() in ("1", "true", "yes")


def ytdlp_cookies_path() -> Optional[str]:
    """Return the path to a yt-dlp cookies.txt (Netscape format) if one is configured/available.

    Resolves, in order:
      1. $YTDLP_COOKIES env var (absolute path to a cookies.txt)
      2. <cache>/yt_cookies.txt
      3. <playlists>/yt_cookies.txt
      4. <repo>/cookies.txt
    """
    candidates = []
    env = os.environ.get("YTDLP_COOKIES", "").strip()
    if env:
        candidates.append(Path(env).expanduser())
    candidates.append(CACHE_DIR / "yt_cookies.txt")
    candidates.append(PLAYLISTS_DIR / "yt_cookies.txt")
    candidates.append(BASE_DIR / "cookies.txt")
    for cand in candidates:
        try:
            if cand.is_file() and cand.stat().st_size > 0:
                return str(cand)
        except OSError:
            continue
    return None


def ytdlp_cookie_opts() -> dict:
    """Return yt-dlp opts fragment enabling a cookies file, if available."""
    path = ytdlp_cookies_path()
    return {"cookiefile": path} if path else {}


