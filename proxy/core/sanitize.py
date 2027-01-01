"""Sanitization for untrusted M3U playlist and EPG data.

Playlists are arbitrary files downloaded from the internet. Names, groups,
logos and EPG titles must never reach the TV as raw HTML, and stream URLs must
be restricted to playable schemes. Content-derived URLs are also checked
against private/link-local addresses so a malicious list cannot make the proxy
talk to the TV, the LAN or the proxy itself (SSRF).
"""
import html
import ipaddress
import re
import socket
import threading
import time
import urllib.error
import urllib.parse
import urllib.request

_TAG_RE = re.compile(r"<[^>]{0,1000}>")
_CTRL_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")
_WS_RE = re.compile(r"\s+")

# Common API/HTTP error text that providers sometimes return in EPG fields.
_BAD_EPG_RE = re.compile(
    r"(does not exist|no longer available|video unavailable|not available|"
    r"sign in to confirm|not a bot|access denied|forbidden|unauthorized|"
    r"internal server error|bad gateway|service unavailable|gateway time-?out|"
    r"error\s*(code|:)|erro\s*(ao|:))",
    re.I,
)

_SAFE_HOST_TTL = 60.0
_SAFE_HOST_ERR_TTL = 2.0
_safe_host_cache: dict = {}
_safe_host_lock = threading.Lock()


def clean_text(raw: object, max_len: int = 120, fallback: str = "") -> str:
    """Strip HTML/control characters and cap the length of untrusted text."""
    txt = html.unescape(str(raw or ""))
    txt = _TAG_RE.sub(" ", txt)
    txt = txt.replace("<", " ").replace(">", " ")
    txt = _CTRL_RE.sub(" ", txt)
    txt = _WS_RE.sub(" ", txt).strip()
    if len(txt) > max_len:
        txt = txt[:max_len].rstrip()
    return txt or fallback


def clean_epg_title(raw: object, max_len: int = 90) -> str:
    """Sanitize an EPG programme title and reject provider/API error strings."""
    txt = clean_text(raw, max_len)
    if not txt or _BAD_EPG_RE.search(txt):
        return ""
    return txt


def clean_url(
    raw: object,
    max_len: int = 8192,
    schemes: tuple = ("http", "https", "rtsp"),
) -> str:
    """Return a playable URL or an empty string when the value is unsafe."""
    url = str(raw or "").strip()
    if not url or len(url) > max_len:
        return ""
    if any(ch in url for ch in "<>\"' \t\r\n\\"):
        return ""
    try:
        parsed = urllib.parse.urlsplit(url)
    except ValueError:
        return ""
    if parsed.scheme.lower() not in schemes or not parsed.netloc:
        return ""
    return url


def clean_http_url(raw: object, max_len: int = 1000) -> str:
    """Return an http/https URL (used for logos) or an empty string."""
    return clean_url(raw, max_len=max_len, schemes=("http", "https"))


def _host_is_private(host: str) -> bool:
    """True when the host name is local, private, link-local or unresolvable."""
    name = (host or "").strip().strip("[]").lower()
    if not name:
        return True
    if name in ("localhost", "localhost.localdomain", "ip6-localhost", "ip6-loopback"):
        return True
    if name.endswith(".local") or name.endswith(".internal") or name.endswith(".lan"):
        return True

    now = time.time()
    with _safe_host_lock:
        hit = _safe_host_cache.get(name)
        if hit and now < hit[0]:
            return hit[1]

    bad = False
    lookup_failed = False
    infos = []
    for attempt in range(2):
        try:
            proto = socket.IPPROTO_TCP if attempt == 0 else 0
            infos = socket.getaddrinfo(name, None, proto=proto)
            if infos:
                lookup_failed = False
                break
            lookup_failed = True
        except Exception:
            lookup_failed = True
            if attempt == 0:
                time.sleep(0.05)

    if lookup_failed or not infos:
        # Fail closed for safety, but never blackhole the host for 60s on a transient DNS blip.
        bad = True
        ttl = _SAFE_HOST_ERR_TTL
    else:
        ttl = _SAFE_HOST_TTL
        for info in infos:
            try:
                ip = ipaddress.ip_address(info[4][0])
            except Exception:
                bad = True
                break
            if (
                ip.is_private
                or ip.is_loopback
                or ip.is_link_local
                or ip.is_multicast
                or ip.is_reserved
                or ip.is_unspecified
            ):
                bad = True
                break

    with _safe_host_lock:
        _safe_host_cache[name] = (time.time() + ttl, bad)
    return bad


def _literal_host_is_private(host: str) -> bool:
    """Fast check for literal IPs/local names, without doing DNS."""
    name = (host or "").strip().strip("[]").lower()
    if not name:
        return True
    if name in ("localhost", "localhost.localdomain", "ip6-localhost", "ip6-loopback"):
        return True
    if name.endswith(".local") or name.endswith(".internal") or name.endswith(".lan"):
        return True
    try:
        ip = ipaddress.ip_address(name)
    except ValueError:
        return False
    return bool(
        ip.is_private
        or ip.is_loopback
        or ip.is_link_local
        or ip.is_multicast
        or ip.is_reserved
        or ip.is_unspecified
    )


def clean_public_url(
    raw: object,
    max_len: int = 8192,
    schemes: tuple = ("http", "https", "rtsp"),
) -> str:
    """Clean a URL and reject obvious local/private literal hosts immediately.

    Hostnames are not resolved here: imports must stay fast. The DNS-level
    check happens right before any server-side fetch via is_safe_remote_url().
    """
    url = clean_url(raw, max_len=max_len, schemes=schemes)
    if not url:
        return ""
    try:
        host = urllib.parse.urlsplit(url).hostname or ""
    except ValueError:
        return ""
    if _literal_host_is_private(host):
        return ""
    return url


def is_safe_remote_url(raw: object, schemes: tuple = ("http", "https")) -> str:
    """Return the URL when it is a public http(s) endpoint, else ''.

    Call this immediately before a server-side fetch. It intentionally does
    not run while parsing playlists, where thousands of DNS lookups would make
    imports slow and would drop channels during transient DNS failures.
    """
    url = clean_url(raw, schemes=schemes)
    if not url:
        return ""
    try:
        parsed = urllib.parse.urlsplit(url)
        host = parsed.hostname or ""
        # Accessing .port validates malformed ports.
        _ = parsed.port
    except ValueError:
        return ""
    if _host_is_private(host):
        return ""
    return url


class _SafeRedirectHandler(urllib.request.HTTPRedirectHandler):
    """Reject redirects that escape to a private/local address."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if not is_safe_remote_url(newurl, schemes=("http", "https")):
            raise urllib.error.URLError("unsafe redirect target")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def safe_urlopen(req, timeout: float, context=None):
    """urlopen replacement that validates the initial URL and redirects."""
    url = req.full_url if isinstance(req, urllib.request.Request) else str(req)
    if not is_safe_remote_url(url, schemes=("http", "https")):
        raise urllib.error.URLError("unsafe remote url")
    opener = urllib.request.build_opener(_SafeRedirectHandler())
    if context is not None:
        opener = urllib.request.build_opener(
            urllib.request.HTTPSHandler(context=context),
            _SafeRedirectHandler(),
        )
    return opener.open(req, timeout=timeout)
