"""OrsayCast State, Queue, and Extraction Manager.

Handles:
- Playlist queue management (chaining URLs, next, previous, remove, clear)
- Audio-only music mode ('music') vs full video mode ('video')
- Synchronized lyrics lookup via LRCLIB open API for music tracks
- Thread-safe state transitions ('idle', 'extracting', 'ready', 'playing', 'error')
- Playback state control ('playing', 'paused')
- Lazy background yt-dlp metadata extraction without downloading (pre-muxed / H.264+AAC / audio-only)
- FFmpeg subprocess lifecycle management optimized for 512MB RAM VPS environments.
"""
import json
import os
import re
import ssl
import threading
import time
import urllib.parse
import urllib.request
from typing import Any, Dict, List, Optional, Tuple

from core.config import ytdlp_cookie_opts
from core.device_scope import DEFAULT_DEVICE_ID, normalize_device_id
from core.process import kill_process, release_os_memory


_YT_VID_URL_RE = re.compile(r"(?:[?&]v=|youtu\.be/|/embed/|/shorts/|^)([A-Za-z0-9_-]{11})(?:$|[?&#/])")
_YT_VID_ID_RE = re.compile(r"^[A-Za-z0-9_-]{11}$")
_YT_PREVIEW_CACHE_LOCK = threading.Lock()
_YT_PREVIEW_CACHE: Dict[str, Tuple[float, Optional[Dict[str, Any]]]] = {}
_YT_PREVIEW_LOCKS_GUARD = threading.Lock()
_YT_PREVIEW_LOCKS: Dict[str, threading.Lock] = {}
_YT_PREVIEW_TTL = 1800.0
_YT_PREVIEW_NEG_TTL = 120.0


def _yt_video_id_from_url(url: str) -> str:
    m = _YT_VID_URL_RE.search(str(url or "").strip())
    return m.group(1) if m else ""


def _preview_lock_for(vid: str) -> threading.Lock:
    with _YT_PREVIEW_LOCKS_GUARD:
        lk = _YT_PREVIEW_LOCKS.get(vid)
        if lk is None:
            if len(_YT_PREVIEW_LOCKS) > 512:
                _YT_PREVIEW_LOCKS.clear()
            lk = threading.Lock()
            _YT_PREVIEW_LOCKS[vid] = lk
        return lk


def extract_youtube_media(url: str, media_type: str = 'video') -> Dict[str, Any]:
    """Extract direct stream URL(s) and metadata for a YouTube/media URL via yt-dlp."""
    vid_hint = _yt_video_id_from_url(url) if media_type == 'video' else ''
    if vid_hint and ('youtube.com' in url.lower() or 'youtu.be' in url.lower()):
        now = time.time()
        with _YT_PREVIEW_CACHE_LOCK:
            hit = _YT_PREVIEW_CACHE.get(vid_hint)
            if hit and hit[1] is not None and (now - hit[0]) < _YT_PREVIEW_TTL:
                return dict(hit[1])

    import yt_dlp

    # Format selection strictly optimized for Samsung Smart TV Orsay hardware decoder:
    # H.264 (avc1) <= 720p @ 30fps + AAC (mp4a).
    if media_type == 'music':
        format_selector = (
            'bestvideo[height<=720][fps<=30][vcodec^=avc1]+bestaudio[acodec^=mp4a]/'
            'best[height<=720][fps<=30][vcodec^=avc1][acodec^=mp4a]/'
            'bestvideo[height<=480][fps<=30][vcodec^=avc1]+bestaudio[acodec^=mp4a]/'
            'best[height<=720][ext=mp4]/'
            'best[height<=480][ext=mp4]/'
            'bestaudio[acodec^=mp4a]/bestaudio[ext=m4a]/bestaudio/best'
        )
    else:
        format_selector = (
            'bestvideo[height<=720][fps<=30][vcodec^=avc1]+bestaudio[acodec^=mp4a]/'
            'best[height<=720][fps<=30][vcodec^=avc1][acodec^=mp4a]/'
            'bestvideo[height<=480][fps<=30][vcodec^=avc1]+bestaudio[acodec^=mp4a]/'
            'best[height<=480][ext=mp4]/'
            'bestvideo[height<=720][vcodec^=avc1]+bestaudio[acodec^=mp4a]/'
            'best[height<=720][ext=mp4]/'
            'bestvideo[height<=720][vcodec^=avc1]+bestaudio/'
            'best[ext=mp4]/'
            'best'
        )

    deno_bin = os.path.expanduser("~/.deno/bin")
    if os.path.isdir(deno_bin) and deno_bin not in (os.environ.get("PATH") or ""):
        os.environ["PATH"] = deno_bin + os.pathsep + (os.environ.get("PATH") or "")

    ydl_opts = {
        'format': format_selector,
        'quiet': True,
        'no_warnings': True,
        'noplaylist': True,
        'remote_components': ['ejs:github'],
    }
    ydl_opts.update(ytdlp_cookie_opts())

    client_groups = [
        None,
        ['android_vr'],
        ['tv_embedded', 'android'],
        ['mweb'],
    ]
    info = None
    first_err = None
    for clients in client_groups:
        attempt_opts = dict(ydl_opts)
        if clients:
            attempt_opts['extractor_args'] = {'youtube': {'player_client': clients}}
        try:
            with yt_dlp.YoutubeDL(attempt_opts) as ydl:
                info = ydl.extract_info(url, download=False)
        except Exception as _e:
            if first_err is None:
                first_err = _e
            info = None
            print(f"[OrsayCast] yt-dlp client={clients or 'default'} failed: {str(_e).splitlines()[0][:160]}")
        if info:
            print(f"[OrsayCast] yt-dlp ok with client={clients or 'default'} url={url}")
            break
    if not info:
        for clients in (None, ['android_vr'], ['android']):
            retry_opts = dict(ydl_opts)
            retry_opts['format'] = 'best'
            if clients:
                retry_opts['extractor_args'] = {'youtube': {'player_client': clients}}
            try:
                with yt_dlp.YoutubeDL(retry_opts) as ydl:
                    info = ydl.extract_info(url, download=False)
            except Exception as _e:
                if first_err is None:
                    first_err = _e
                info = None
            if info:
                print(f"[OrsayCast] yt-dlp ok (best fallback) client={clients or 'default'} url={url}")
                break
    if not info:
        if first_err is not None:
            raise first_err
        raise ValueError("yt-dlp returned empty metadata")

    direct_v_url = None
    direct_a_url = None
    user_agent = ''
    requested_formats = info.get('requested_formats')
    vcodec_raw = ''
    if requested_formats and len(requested_formats) >= 2:
        direct_v_url = requested_formats[0].get('url')
        direct_a_url = requested_formats[1].get('url')
        vcodec_raw = str(requested_formats[0].get('vcodec') or '')
        hdrs0 = requested_formats[0].get('http_headers') or requested_formats[1].get('http_headers') or info.get('http_headers') or {}
        if isinstance(hdrs0, dict):
            user_agent = str(hdrs0.get('User-Agent') or hdrs0.get('user-agent') or '').strip()
    elif requested_formats and len(requested_formats) == 1:
        direct_v_url = requested_formats[0].get('url')
        vcodec_raw = str(requested_formats[0].get('vcodec') or '')
        hdrs0 = requested_formats[0].get('http_headers') or info.get('http_headers') or {}
        if isinstance(hdrs0, dict):
            user_agent = str(hdrs0.get('User-Agent') or hdrs0.get('user-agent') or '').strip()
    else:
        direct_v_url = info.get('url')
        vcodec_raw = str(info.get('vcodec') or '')
        hdrs0 = info.get('http_headers') or {}
        if not direct_v_url and 'formats' in info and len(info['formats']) > 0:
            direct_v_url = info['formats'][-1].get('url')
            vcodec_raw = str(info['formats'][-1].get('vcodec') or vcodec_raw)
            hdrs0 = info['formats'][-1].get('http_headers') or hdrs0
        if not direct_v_url and 'entries' in info and len(info['entries']) > 0:
            first = info['entries'][0]
            if isinstance(first, dict):
                direct_v_url = first.get('url')
                vcodec_raw = str(first.get('vcodec') or vcodec_raw)
                hdrs0 = first.get('http_headers') or hdrs0
        if isinstance(hdrs0, dict):
            user_agent = str(hdrs0.get('User-Agent') or hdrs0.get('user-agent') or '').strip()

    if not direct_v_url:
        raise ValueError("No direct media stream URL could be extracted")

    has_video = bool(vcodec_raw and vcodec_raw.lower() != 'none')
    video_codec = vcodec_raw.lower()
    inputs = [direct_v_url] + ([direct_a_url] if direct_a_url else [])
    artist = info.get('artist') or info.get('creator') or info.get('uploader') or info.get('channel')
    result = {
        "direct_v_url": direct_v_url,
        "direct_a_url": direct_a_url,
        "inputs": inputs,
        "has_video": has_video,
        "video_codec": video_codec,
        "user_agent": user_agent,
        "title": info.get('title'),
        "duration": info.get('duration'),
        "thumbnail": info.get('thumbnail'),
        "artist": artist,
        "video_id": str(info.get('id') or vid_hint or ''),
        "channel": info.get('channel') or info.get('uploader') or artist or '',
        "channel_id": info.get('channel_id') or '',
    }
    cache_vid = result["video_id"] or vid_hint
    if media_type == 'video' and cache_vid and _YT_VID_ID_RE.match(cache_vid):
        with _YT_PREVIEW_CACHE_LOCK:
            if len(_YT_PREVIEW_CACHE) > 64:
                _YT_PREVIEW_CACHE.clear()
            _YT_PREVIEW_CACHE[cache_vid] = (time.time(), dict(result))
    return result


def get_youtube_preview_streams(video_id: str) -> Optional[Dict[str, Any]]:
    """Return cached or freshly extracted direct YouTube streams for inline trailer preview."""
    vid = str(video_id or "").strip()
    if not _YT_VID_ID_RE.match(vid):
        return None
    now = time.time()
    with _YT_PREVIEW_CACHE_LOCK:
        hit = _YT_PREVIEW_CACHE.get(vid)
        if hit:
            ttl = _YT_PREVIEW_TTL if hit[1] is not None else _YT_PREVIEW_NEG_TTL
            if (now - hit[0]) < ttl:
                return dict(hit[1]) if hit[1] is not None else None
    with _preview_lock_for(vid):
        now = time.time()
        with _YT_PREVIEW_CACHE_LOCK:
            hit = _YT_PREVIEW_CACHE.get(vid)
            if hit:
                ttl = _YT_PREVIEW_TTL if hit[1] is not None else _YT_PREVIEW_NEG_TTL
                if (now - hit[0]) < ttl:
                    return dict(hit[1]) if hit[1] is not None else None
        try:
            return extract_youtube_media(f"https://www.youtube.com/watch?v={vid}", media_type='video')
        except Exception as e:
            print(f"[OrsayCast] Preview extract error for {vid}: {e}")
            with _YT_PREVIEW_CACHE_LOCK:
                if len(_YT_PREVIEW_CACHE) > 64:
                    _YT_PREVIEW_CACHE.clear()
                _YT_PREVIEW_CACHE[vid] = (time.time(), None)
            return None


def fetch_lrclib_lyrics(artist: Optional[str], title: Optional[str]) -> Optional[str]:
    """Fetch synchronized lyrics from LRCLIB open API without crashing on failure."""
    if not title:
        return None

    clean_title = title
    clean_artist = artist or ""

    # Smart parsing if artist wasn't explicitly given but title contains 'Artist - Track'
    if not clean_artist and ' - ' in clean_title:
        parts = clean_title.split(' - ', 1)
        clean_artist = parts[0].strip()
        clean_title = parts[1].strip()

    # Clean typical YouTube music video noise from title e.g. (Official Music Video), [Audio]
    clean_title = re.sub(
        r'(?i)[\(\[](official\s*(music\s*)?video|official\s*audio|official|lyrics?|audio|hd|4k|remastered)[\)\]]',
        '',
        clean_title
    ).strip()

    try:
        query = urllib.parse.urlencode({
            'artist_name': clean_artist,
            'track_name': clean_title
        })
        url = f"https://lrclib.net/api/get?{query}"
        req = urllib.request.Request(
            url,
            headers={
                'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) OrsayCast/1.0'
            }
        )

        ctx = ssl.create_default_context()
        with urllib.request.urlopen(req, timeout=6, context=ctx) as resp:
            if resp.status == 200:
                data = json.loads(resp.read().decode('utf-8'))
                synced = data.get('syncedLyrics')
                plain = data.get('plainLyrics')
                return synced if synced else plain
    except Exception as e:
        print(f"[OrsayCast] LRCLIB lyrics lookup failed ({clean_artist} - {clean_title}): {e}")

    return None


class QueueItem:
    """Represents a single media item in the playback queue."""

    def __init__(
        self,
        item_id: int,
        url: str,
        title: Optional[str] = None,
        media_type: str = 'video',
        device_id: str = DEFAULT_DEVICE_ID,
        profile_id: str = "",
    ) -> None:
        self.id: int = item_id
        self.url: str = url
        self.title: str = title or url
        self.media_type: str = media_type if media_type in ('video', 'music') else 'video'
        # device_id is the physical target (TV/browser) that owns the cast queue/stream.
        # profile_id is the profile (account acct_<id> or device) credited for watch history.
        self.device_id: str = normalize_device_id(device_id, DEFAULT_DEVICE_ID)
        self.profile_id: str = str(profile_id or "").strip() or self.device_id
        self.artist: Optional[str] = None
        self.thumbnail: Optional[str] = None
        self.lyrics: Optional[str] = None
        self.direct_stream_url: Optional[str] = None
        self.direct_audio_url: Optional[str] = None
        self.direct_user_agent: str = ""
        self.has_video: bool = True
        self.video_codec: str = "h264"
        self.duration: Optional[int] = None
        self.status: str = 'pending'  # 'pending' | 'extracting' | 'ready' | 'playing' | 'played' | 'error'
        self.error: Optional[str] = None

    def to_dict(self) -> Dict[str, Any]:
        """Convert queue item to dictionary representation."""
        return {
            "id": self.id,
            "url": self.url,
            "title": self.title,
            "media_type": self.media_type,
            "artist": self.artist,
            "thumbnail": self.thumbnail,
            "lyrics": self.lyrics,
            "status": self.status,
            "duration": self.duration,
            "has_audio": bool(self.direct_audio_url or self.direct_stream_url),
            "device_id": self.device_id,
            "error": self.error,
        }


class CastManager:
    """Thread-safe cast state and playlist manager scoped to one target device."""

    def __init__(self, device_id: str = DEFAULT_DEVICE_ID) -> None:
        self.device_id: str = normalize_device_id(device_id, DEFAULT_DEVICE_ID)
        self.lock = threading.RLock()
        self.queue: List[QueueItem] = []
        self.queue_index: int = -1
        self.item_counter: int = 0
        self._cast_epoch: int = 0
        self.status: str = 'idle'  # 'idle' | 'extracting' | 'ready' | 'playing' | 'error'
        self.playback_state: str = 'playing'  # 'playing' | 'paused'
        self.active_process: Optional[Any] = None
        self.error_message: Optional[str] = None

    def current_item(self) -> Optional[QueueItem]:
        """Return the current queue item, or None if queue is empty/unselected."""
        if 0 <= self.queue_index < len(self.queue):
            return self.queue[self.queue_index]
        return None

    def get_media_type(self) -> str:
        """Return the media_type ('video' or 'music') of the currently selected track."""
        with self.lock:
            curr = self.current_item()
            return curr.media_type if curr else 'video'

    def get_status(self) -> Dict[str, Any]:
        """Return the current cast state dictionary for polling."""
        with self.lock:
            curr = self.current_item()
            state: Dict[str, Any] = {
                "device_id": self.device_id,
                "status": self.status,
                "playback_state": self.playback_state,
                "cast_epoch": self._cast_epoch,
                "media_type": curr.media_type if curr else "video",
                "original_url": curr.url if curr else None,
                "title": curr.title if curr else None,
                "artist": curr.artist if curr else None,
                "thumbnail": curr.thumbnail if curr else None,
                "lyrics": curr.lyrics if curr else None,
                "duration": curr.duration if curr else None,
                "queue_index": self.queue_index,
                "queue_count": len(self.queue),
                "has_next": self.queue_index + 1 < len(self.queue),
                "has_prev": self.queue_index > 0,
            }
            if self.error_message:
                state["error"] = self.error_message
            elif curr and curr.error:
                state["error"] = curr.error
            return state

    def get_queue_info(self) -> Dict[str, Any]:
        """Return full playlist queue metadata."""
        with self.lock:
            return {
                "device_id": self.device_id,
                "current_index": self.queue_index,
                "count": len(self.queue),
                "items": [item.to_dict() for item in self.queue],
            }

    def get_stream_inputs(self) -> List[str]:
        """Return list of stream inputs for FFmpeg (video + optional audio)."""
        with self.lock:
            curr = self.current_item()
            if not curr:
                return []
            inputs = []
            if curr.direct_stream_url:
                inputs.append(curr.direct_stream_url)
            if curr.direct_audio_url:
                inputs.append(curr.direct_audio_url)
            return inputs

    def get_stream_user_agent(self) -> str:
        """Return HTTP User-Agent extracted alongside the stream URLs, if any."""
        with self.lock:
            curr = self.current_item()
            return str(getattr(curr, "direct_user_agent", "") or "").strip() if curr else ""

    def is_ready_or_playing(self) -> bool:
        """Check if a direct stream is ready for playback."""
        with self.lock:
            curr = self.current_item()
            return bool(curr and (curr.direct_stream_url or curr.direct_audio_url))

    def set_active_process(self, proc: Any) -> bool:
        """Set the active FFmpeg process and update status to 'playing' unless stopped."""
        with self.lock:
            if self.status == 'idle':
                return False
            self.active_process = proc
            self.status = 'playing'
            curr = self.current_item()
            if curr:
                curr.status = 'playing'
            return True

    def stop_active_stream(self, target_proc: Optional[Any] = None) -> None:
        """Terminate target FFmpeg process (or active process if None) safely."""
        proc = None
        with self.lock:
            if target_proc is not None:
                proc = target_proc
                if self.active_process is target_proc:
                    self.active_process = None
            elif self.active_process is not None:
                proc = self.active_process
                self.active_process = None

        if proc is not None:
            kill_process(proc)

        release_os_memory()

    def stop_cast(self) -> None:
        """Completely stop current playback, invalidate stale workers, and reset state to 'idle'."""
        proc = None
        with self.lock:
            self._cast_epoch += 1
            self.status = 'idle'
            self.playback_state = 'playing'
            self.error_message = None
            if self.active_process is not None:
                proc = self.active_process
                self.active_process = None
        if proc is not None:
            kill_process(proc)
        release_os_memory()

    def clear_queue(self) -> None:
        """Clear the entire queue and stop any running streams."""
        proc = None
        with self.lock:
            self._cast_epoch += 1
            self.queue.clear()
            self.queue_index = -1
            self.status = 'idle'
            self.playback_state = 'playing'
            self.error_message = None
            if self.active_process is not None:
                proc = self.active_process
                self.active_process = None
        if proc is not None:
            kill_process(proc)
        release_os_memory()

    def remove_queue_item(self, item_id: int) -> bool:
        """Remove an item from the queue by its ID."""
        with self.lock:
            target_idx = -1
            for idx, item in enumerate(self.queue):
                if item.id == item_id:
                    target_idx = idx
                    break

            if target_idx == -1:
                return False

            if target_idx == self.queue_index:
                del self.queue[target_idx]
                if target_idx < len(self.queue):
                    self._prepare_play_item_locked(target_idx)
                elif self.queue:
                    self._prepare_play_item_locked(len(self.queue) - 1)
                else:
                    self.queue_index = -1
                    self.status = 'idle'
            else:
                if target_idx < self.queue_index:
                    self.queue_index -= 1
                del self.queue[target_idx]

            return True

    def _parse_youtube_playlist(self, url: str) -> Tuple[Optional[str], Optional[str]]:
        """Extract (video_id, playlist_id) if url points to a YouTube playlist or watch+list."""
        try:
            parsed = urllib.parse.urlparse(url or "")
            host = (parsed.hostname or "").lower()
            if "youtube.com" not in host and "youtu.be" not in host:
                return (None, None)
            qs = urllib.parse.parse_qs(parsed.query or "")
            list_id = (qs.get("list") or [""])[0].strip() or None
            vid = (qs.get("v") or [""])[0].strip() or None
            if not vid and "youtu.be" in host:
                seg = parsed.path.strip("/").split("/")[0]
                if len(seg) == 11:
                    vid = seg
            return (vid, list_id)
        except Exception:
            return (None, None)

    def add_to_queue(
        self,
        url: str,
        play_now: bool = False,
        title: Optional[str] = None,
        media_type: str = 'video',
        replace_queue: bool = False,
        device_id: str = DEFAULT_DEVICE_ID,
        profile_id: str = "",
    ) -> QueueItem:
        """Add a media URL (or YouTube playlist) to the playback queue."""
        worker_task = None
        playlist_expand_args = None
        vid, list_id = self._parse_youtube_playlist(url)

        with self.lock:
            if play_now and (list_id or replace_queue):
                # Fresh video/playlist cast replaces old queue so single-video clicks don't stack stale items
                self.stop_active_stream()
                self.queue.clear()
                self.queue_index = -1

            self.item_counter += 1
            first_url = f"https://www.youtube.com/watch?v={vid}" if (list_id and vid) else url
            item = QueueItem(
                self.item_counter,
                first_url,
                title,
                media_type=media_type,
                device_id=device_id,
                profile_id=profile_id,
            )
            self.queue.append(item)

            should_start = play_now or self.status == 'idle' or self.queue_index == -1
            if list_id and not vid:
                # Pure /playlist?list=... URL: expand list first, then extract item #0
                if should_start:
                    self.queue_index = len(self.queue) - 1
                    item.status = 'extracting'
                    self.status = 'extracting'
                playlist_expand_args = (url, None, item.id, media_type, should_start)
            else:
                if should_start:
                    target_idx = len(self.queue) - 1
                    worker_task = self._prepare_play_item_locked(target_idx)
                if list_id:
                    playlist_expand_args = (url, vid, item.id, media_type, False)

        if worker_task:
            item_id, item_url, item_type = worker_task
            worker = threading.Thread(
                target=self._extract_worker,
                args=(item_id, item_url, item_type),
                name=f"OrsayCast-Extract-{item_id}",
                daemon=True
            )
            worker.start()

        if playlist_expand_args:
            threading.Thread(
                target=self._expand_playlist_worker,
                args=playlist_expand_args,
                name=f"OrsayCast-Playlist-{item.id}",
                daemon=True
            ).start()

        return item

    def _expand_playlist_worker(
        self,
        url: str,
        seed_vid: Optional[str],
        anchor_item_id: int,
        media_type: str,
        start_first_as_replace: bool,
    ) -> None:
        """Fetch playlist items via yt-dlp flat extraction and populate queue."""
        with self.lock:
            expected_epoch = self._cast_epoch
        try:
            import yt_dlp
            ydl_opts = {
                'quiet': True,
                'no_warnings': True,
                'extract_flat': 'in_playlist',
                'playlistend': 25,
                'ignoreerrors': True,
            }
            ydl_opts.update(ytdlp_cookie_opts())
            with yt_dlp.YoutubeDL(ydl_opts) as ydl:
                data = ydl.extract_info(url, download=False)
            entries = (data or {}).get('entries') or []
            parsed_entries: List[Tuple[str, str]] = []
            for e in entries:
                if not isinstance(e, dict):
                    continue
                evid = (e.get('id') or '').strip()
                if not evid or len(evid) != 11:
                    continue
                etitle = (e.get('title') or f"Video {evid}").strip()
                parsed_entries.append((f"https://www.youtube.com/watch?v={evid}", etitle))

            if not parsed_entries:
                if start_first_as_replace:
                    self._extract_worker(anchor_item_id, url, media_type)
                return

            extract_task = None
            added_count = 0
            with self.lock:
                anchor_pos = next((i for i, q in enumerate(self.queue) if q.id == anchor_item_id), len(self.queue) - 1)
                anchor_device = DEFAULT_DEVICE_ID
                anchor_profile = ""
                if 0 <= anchor_pos < len(self.queue):
                    anchor_device = getattr(self.queue[anchor_pos], "device_id", DEFAULT_DEVICE_ID)
                    anchor_profile = getattr(self.queue[anchor_pos], "profile_id", "") or ""
                if start_first_as_replace:
                    first_u, first_t = parsed_entries[0]
                    anchor_item = self.queue[anchor_pos]
                    anchor_item.url = first_u
                    anchor_item.title = first_t
                    rest = parsed_entries[1:]
                    extract_task = self._prepare_play_item_locked(anchor_pos)
                else:
                    # Keep videos following seed_vid (or all other videos if seed_vid wasn't found)
                    seed_url = f"https://www.youtube.com/watch?v={seed_vid}" if seed_vid else ""
                    seed_idx = next((i for i, (eu, _) in enumerate(parsed_entries) if eu == seed_url), -1)
                    if seed_idx != -1:
                        rest = parsed_entries[seed_idx + 1:]
                    else:
                        rest = [(eu, et) for eu, et in parsed_entries if eu != seed_url]

                insert_at = anchor_pos + 1
                for eu, et in rest:
                    self.item_counter += 1
                    new_it = QueueItem(
                        self.item_counter,
                        eu,
                        et,
                        media_type=media_type,
                        device_id=anchor_device,
                        profile_id=anchor_profile,
                    )
                    self.queue.insert(insert_at, new_it)
                    insert_at += 1
                    added_count += 1

            print(f"[OrsayCast] Playlist expanded: +{added_count} itens na fila")
            if extract_task:
                self._extract_worker(*extract_task)
        except Exception as exc:
            print(f"[OrsayCast] Playlist expansion failed ({url}): {exc}")
            if start_first_as_replace:
                self._extract_worker(anchor_item_id, url, media_type)

    def play_index(self, index: int) -> Tuple[bool, Optional[QueueItem]]:
        """Jump directly to a specific index in the playlist queue."""
        worker_task = None
        target_item = None
        with self.lock:
            if index < 0 or index >= len(self.queue):
                return (False, None)
            curr = self.current_item()
            if curr and curr.status == 'playing':
                curr.status = 'played'
            worker_task = self._prepare_play_item_locked(index)
            target_item = self.queue[index]

        if worker_task:
            item_id, item_url, item_type = worker_task
            threading.Thread(
                target=self._extract_worker,
                args=(item_id, item_url, item_type),
                name=f"OrsayCast-Extract-{item_id}",
                daemon=True
            ).start()
        return (True, target_item)

    def start_cast(self, url: str, media_type: str = 'video', device_id: str = DEFAULT_DEVICE_ID) -> None:
        """Shortcut to play a URL immediately."""
        self.add_to_queue(url, play_now=True, media_type=media_type, device_id=device_id)

    def next_track(self) -> Tuple[bool, Optional[QueueItem]]:
        """Advance playback to the next track in the queue."""
        worker_task = None
        next_item = None
        has_next = False

        with self.lock:
            if self.queue_index + 1 < len(self.queue):
                has_next = True
                curr = self.current_item()
                if curr and curr.status == 'playing':
                    curr.status = 'played'

                target_idx = self.queue_index + 1
                worker_task = self._prepare_play_item_locked(target_idx)
                next_item = self.queue[target_idx]
            else:
                curr = self.current_item()
                if curr and curr.status == 'playing':
                    curr.status = 'played'
                self.status = 'idle'

        if worker_task:
            item_id, item_url, item_type = worker_task
            worker = threading.Thread(
                target=self._extract_worker,
                args=(item_id, item_url, item_type),
                name=f"OrsayCast-Extract-{item_id}",
                daemon=True
            )
            worker.start()

        return (has_next, next_item)

    def previous_track(self) -> Tuple[bool, Optional[QueueItem]]:
        """Go back to the previous track or restart current track."""
        worker_task = None
        target_item = None
        has_prev = False

        with self.lock:
            if self.queue_index > 0:
                has_prev = True
                target_idx = self.queue_index - 1
                worker_task = self._prepare_play_item_locked(target_idx)
                target_item = self.queue[target_idx]
            elif self.queue_index == 0:
                has_prev = True
                worker_task = self._prepare_play_item_locked(0)
                target_item = self.queue[0]

        if worker_task:
            item_id, item_url, item_type = worker_task
            worker = threading.Thread(
                target=self._extract_worker,
                args=(item_id, item_url, item_type),
                name=f"OrsayCast-Extract-{item_id}",
                daemon=True
            )
            worker.start()

        return (has_prev, target_item)

    def play(self) -> bool:
        """Set playback state to 'playing' or resume current track."""
        worker_task = None
        with self.lock:
            self.playback_state = 'playing'
            if self.status == 'idle' and self.queue:
                idx = max(0, self.queue_index)
                if idx < len(self.queue):
                    worker_task = self._prepare_play_item_locked(idx)

        if worker_task:
            item_id, item_url, item_type = worker_task
            worker = threading.Thread(
                target=self._extract_worker,
                args=(item_id, item_url, item_type),
                name=f"OrsayCast-Extract-{item_id}",
                daemon=True
            )
            worker.start()

        return True

    def pause(self) -> bool:
        """Set playback state to 'paused'."""
        with self.lock:
            self.playback_state = 'paused'
            return True

    def toggle_play_pause(self) -> str:
        """Toggle between 'playing' and 'paused'."""
        with self.lock:
            if self.playback_state == 'playing':
                self.playback_state = 'paused'
                return 'paused'

        self.play()
        return 'playing'

    def _prepare_play_item_locked(self, index: int) -> Optional[Tuple[int, str, str]]:
        """Internal helper: prepare item for playback under lock.

        Returns (item_id, url, media_type) tuple if background extraction is needed.
        """
        old_proc = self.active_process
        self.active_process = None

        if old_proc is not None:
            kill_process(old_proc)

        self._cast_epoch += 1
        self.queue_index = index
        item = self.queue[index]
        setattr(item, '_play_epoch', self._cast_epoch)

        if item.status == 'ready' and item.direct_stream_url:
            self.status = 'ready'
            self.playback_state = 'playing'
            self.error_message = None
            return None

        item.status = 'extracting'
        item.error = None
        self.status = 'extracting'
        self.playback_state = 'playing'
        self.error_message = None
        return (item.id, item.url, item.media_type)

    def _extract_worker(self, item_id: int, url: str, media_type: str) -> None:
        """Background worker executing yt-dlp metadata extraction and LRCLIB lyrics lookup."""
        with self.lock:
            expected_epoch = self._cast_epoch
        try:
            ext = extract_youtube_media(url, media_type=media_type)
            direct_v_url = ext["direct_v_url"]
            direct_a_url = ext["direct_a_url"]
            has_video = ext["has_video"]
            video_codec = ext["video_codec"]
            title = ext["title"]
            duration = ext["duration"]
            thumbnail = ext["thumbnail"]
            artist = ext["artist"]

            # 2. LRCLIB API Integration: Fetch synced lyrics for music mode
            lyrics = None
            if media_type == 'music':
                lyrics = fetch_lrclib_lyrics(artist, title)

            # 3. Save extracted metadata under lock
            with self.lock:
                target_item = None
                for it in self.queue:
                    if it.id == item_id:
                        target_item = it
                        break

                target_device = DEFAULT_DEVICE_ID
                target_profile = ""
                if target_item:
                    target_device = getattr(target_item, "device_id", DEFAULT_DEVICE_ID)
                    target_profile = getattr(target_item, "profile_id", "") or target_device
                    target_item.direct_stream_url = direct_v_url
                    target_item.direct_audio_url = direct_a_url
                    target_item.direct_user_agent = str(ext.get("user_agent") or "")
                    target_item.has_video = has_video
                    target_item.video_codec = video_codec
                    if title:
                        target_item.title = title
                    target_item.artist = artist
                    target_item.thumbnail = thumbnail
                    target_item.lyrics = lyrics
                    target_item.duration = duration
                    target_item.status = 'ready'
                    target_item.error = None

                curr = self.current_item()
                item_epoch = getattr(target_item, '_play_epoch', None) if target_item else None
                if self.status != 'idle' and curr and curr.id == item_id and (item_epoch is None or item_epoch == self._cast_epoch):
                    self.status = 'ready'
                    self.error_message = None
                    print(f"[OrsayCast] #{item_id} ready ({media_type}): {title} by {artist} (lyrics={bool(lyrics)})")

            should_record = (media_type in ('video', 'music') and (ext.get('video_id') or artist or ext.get('channel_id')))
            with self.lock:
                still_valid = (self.status != 'idle' and self._cast_epoch == expected_epoch)
            if should_record and still_valid:
                try:
                    from core.yt_profile import record_watch
                    record_watch(
                        url=url,
                        video_id=ext.get('video_id') or '',
                        title=title or '',
                        channel=ext.get('channel') or '',
                        channel_id=ext.get('channel_id') or '',
                        device_id=target_profile or target_device,
                    )
                except Exception:
                    pass

        except Exception as e:
            print(f"[OrsayCast] Extraction error for #{item_id} ({url}): {e}")
            with self.lock:
                target_item = None
                for it in self.queue:
                    if it.id == item_id:
                        target_item = it
                        break

                if target_item:
                    target_item.status = 'error'
                    target_item.error = str(e)

                curr = self.current_item()
                if self.status != 'idle' and curr and curr.id == item_id and self._cast_epoch == expected_epoch:
                    self.status = 'error'
                    self.error_message = str(e)
        finally:
            release_os_memory()


# Registry of per-device CastManager instances. The legacy singleton remains
# available as the "default" device manager for clients without a device_id.
_cast_managers_lock = threading.RLock()
_cast_managers: Dict[str, CastManager] = {}


def get_cast_manager(device_id: Optional[str] = None) -> CastManager:
    """Return the cast manager for a physical device_id (creating it on demand)."""
    key = normalize_device_id(device_id, DEFAULT_DEVICE_ID)
    with _cast_managers_lock:
        mgr = _cast_managers.get(key)
        if mgr is None:
            mgr = CastManager(key)
            _cast_managers[key] = mgr
        return mgr


def list_cast_managers() -> Dict[str, CastManager]:
    """Return a snapshot dict of all created device managers."""
    with _cast_managers_lock:
        return dict(_cast_managers)


def drop_cast_manager(device_id: Optional[str] = None) -> bool:
    """Stop and discard a device manager (used when removing a device)."""
    key = normalize_device_id(device_id, DEFAULT_DEVICE_ID)
    if key == DEFAULT_DEVICE_ID:
        return False
    with _cast_managers_lock:
        mgr = _cast_managers.pop(key, None)
    if mgr is not None:
        try:
            mgr.clear_queue()
        except Exception:
            pass
        return True
    return False


def reset_cast_managers() -> None:
    """Stop and clear all non-default managers (test/helper utility)."""
    managers = list_cast_managers()
    for key, mgr in managers.items():
        try:
            mgr.clear_queue()
        except Exception:
            pass
    with _cast_managers_lock:
        _cast_managers.clear()
        _cast_managers[DEFAULT_DEVICE_ID] = cast_manager


cast_manager = CastManager(DEFAULT_DEVICE_ID)
_cast_managers[DEFAULT_DEVICE_ID] = cast_manager
