"""Local PC Media Browser & Streamer Blueprint."""
import base64
import json
import os
import subprocess
from pathlib import Path
from typing import Dict, List, Tuple
from flask import Blueprint, Response, jsonify, request

from core.channel_health import stream_tracker
from core.process import get_ffmpeg_binary, register_stream, unregister_stream

local_bp = Blueprint("local", __name__)

MEDIA_EXTS = {".mp4", ".mkv", ".avi", ".mov", ".webm", ".ts", ".m4v", ".flv", ".mp3", ".m4a"}


def _get_media_roots() -> List[Tuple[str, Path]]:
    """Return configured local media root folders."""
    roots: List[Tuple[str, Path]] = []
    candidates = [
        ("Videos", Path(os.environ.get("MEDIA_VIDEOS_DIR", "/media/videos"))),
        ("Downloads", Path(os.environ.get("MEDIA_DOWNLOADS_DIR", "/media/downloads"))),
    ]
    for label, path in candidates:
        if path.is_dir():
            roots.append((label, path.resolve()))
    return roots


def _resolve_safe_media(token: str) -> Path | None:
    """Decode base64 path token and validate it resides inside an allowed root."""
    try:
        decoded = base64.b64decode(token).decode("utf-8")
        root_label, rel = decoded.split("::", 1)
    except Exception:
        return None

    for label, root_path in _get_media_roots():
        if label != root_label:
            continue
        candidate = (root_path / rel).resolve()
        if candidate.is_file() and (candidate == root_path or root_path in candidate.parents):
            if candidate.suffix.lower() in MEDIA_EXTS:
                return candidate
    return None


def _probe_video_codec(file_path: Path) -> str:
    """Detect primary video codec using ffprobe so H.264 can stream-copy without CPU overhead."""
    try:
        out = subprocess.check_output(
            [
                "ffprobe", "-v", "error", "-select_streams", "v:0",
                "-show_entries", "stream=codec_name", "-of", "json", str(file_path),
            ],
            stderr=subprocess.DEVNULL,
            timeout=3,
        )
        data = json.loads(out.decode("utf-8", errors="ignore"))
        streams = data.get("streams") or []
        if streams:
            return (streams[0].get("codec_name") or "").lower()
    except Exception:
        pass
    return ""


@local_bp.route("/api/local/list", methods=["GET"])
def list_local_files():
    """List playable local video/audio files across mounted PC media folders."""
    query = (request.args.get("q") or "").strip().lower()
    items: List[Dict[str, object]] = []

    for label, root_path in _get_media_roots():
        for dirpath, _, filenames in os.walk(root_path):
            current = Path(dirpath)
            # Limit depth to 3 levels to keep scanning fast on Downloads
            try:
                depth = len(current.relative_to(root_path).parts)
            except ValueError:
                continue
            if depth > 3:
                continue
            for fname in sorted(filenames):
                fpath = current / fname
                if fpath.suffix.lower() not in MEDIA_EXTS:
                    continue
                if query and query not in fname.lower():
                    continue
                try:
                    rel = fpath.relative_to(root_path).as_posix()
                    size_mb = round(fpath.stat().st_size / (1024 * 1024), 1)
                except OSError:
                    continue
                token = base64.b64encode(f"{label}::{rel}".encode("utf-8")).decode("ascii")
                items.append({
                    "name": fname,
                    "folder": label,
                    "relPath": rel,
                    "sizeMb": size_mb,
                    "streamPath": f"/local_stream.ts?b64={token}",
                })
                if len(items) >= 120:
                    break
            if len(items) >= 120:
                break

    items.sort(key=lambda x: str(x["name"]).lower())
    return jsonify({"files": items, "count": len(items)}), 200


@local_bp.route("/local_stream.ts", methods=["GET"])
def stream_local_file():
    """Stream or remux a local PC media file into MPEG-TS for the Samsung Orsay player."""
    token = request.args.get("b64", "")
    file_path = _resolve_safe_media(token)
    if not file_path:
        return "Arquivo nao encontrado", 404
    try:
        start_sec = max(0.0, float(request.args.get("start") or 0))
    except Exception:
        start_sec = 0.0
    seek_args = ["-noaccurate_seek", "-ss", f"{start_sec:.3f}"] if (start_sec > 0 and vcodec) else (["-ss", f"{start_sec:.3f}"] if start_sec > 0 else [])

    vcodec = _probe_video_codec(file_path)
    video_args = ["-c:v", "copy"] if vcodec == "h264" else [
        "-c:v", "libx264", "-preset", "ultrafast", "-tune", "zerolatency", "-crf", "23",
        "-vf", "scale='min(1280,iw)':-2",
    ]
    if not vcodec:
        # Audio-only file: generate lightweight static black frame so Orsay <video> initializes
        ffmpeg_cmd = [
            get_ffmpeg_binary(),
            "-hide_banner", "-loglevel", "error",
            "-re", "-f", "lavfi", "-i", "color=c=black:s=640x360:r=10",
            *seek_args,
            "-i", str(file_path),
            "-shortest",
            "-c:v", "libx264", "-preset", "ultrafast", "-tune", "stillimage", "-pix_fmt", "yuv420p",
            "-c:a", "aac", "-b:a", "192k", "-ar", "44100", "-ac", "2",
            "-f", "mpegts", "-flush_packets", "1", "pipe:1",
        ]
    else:
        ffmpeg_cmd = [
            get_ffmpeg_binary(),
            "-hide_banner", "-loglevel", "error",
            "-re", *seek_args, "-i", str(file_path),
            "-map", "0:v:0", "-map", "0:a:0?",
            *video_args,
            "-c:a", "aac", "-b:a", "192k", "-ar", "44100", "-ac", "2",
            "-avoid_negative_ts", "make_zero",
            "-f", "mpegts", "-flush_packets", "1",
            "-mpegts_flags", "+resend_headers+initial_discontinuity",
            "pipe:1",
        ]

    popen_kwargs = {"stdout": subprocess.PIPE, "stderr": subprocess.DEVNULL}
    if os.name != "nt":
        popen_kwargs["start_new_session"] = True

    proc = subprocess.Popen(ffmpeg_cmd, **popen_kwargs)
    register_stream(proc)
    sid = stream_tracker.begin_stream(title=file_path.name, kind="local", url=str(file_path))
    cleaned_up = [False]

    def cleanup():
        if cleaned_up[0]:
            return
        cleaned_up[0] = True
        unregister_stream(proc)
        stream_tracker.end_stream(sid)

    def generate():
        read_chunk = getattr(proc.stdout, "read1", proc.stdout.read)
        try:
            while True:
                chunk = read_chunk(65536)
                if not chunk:
                    break
                stream_tracker.record_chunk(sid, len(chunk))
                yield chunk
        except GeneratorExit:
            pass
        finally:
            cleanup()

    response = Response(generate(), mimetype="video/MP2T")
    response.call_on_close(cleanup)
    response.headers["Content-Disposition"] = 'inline; filename="local_stream.ts"'
    response.headers["Cache-Control"] = "no-cache, no-store, must-revalidate"
    response.headers["Access-Control-Allow-Origin"] = "*"
    return response
