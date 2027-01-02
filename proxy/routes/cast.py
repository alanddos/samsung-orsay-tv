"""OrsayCast Routes Blueprint.

Provides network endpoints for the mobile casting controller and TV client:
- POST /cast: Receives target media URL (video/music) from mobile and initiates cast or queues it.
- GET /queue: Inspect the full playlist queue.
- POST /queue: Add a video or music track to the playlist queue.
- POST /queue/clear, DELETE /queue: Clear the playlist queue.
- DELETE /queue/<id>: Remove an item from the queue.
- POST, GET /next: Skip to next media item in queue.
- POST, GET /previous: Go back to previous media item in queue.
- POST /play: Resume playback (GET /play is the public offload player page).
- POST, GET /pause: Pause playback.
- POST, GET /playpause: Toggle play/pause.
- GET /status: Polling endpoint for TV and mobile controller (includes lyrics, artist, media_type).
- GET, POST /stop: Terminates current playback.
- GET /cast_stream.ts: Remuxes the extracted stream into MPEG-TS (audio-only -vn for music).
"""
import os
import subprocess
from flask import Blueprint, Response, g, jsonify, request

from core.cast_manager import get_cast_manager, list_cast_managers
from core.device_scope import (
    DEFAULT_DEVICE_ID,
    device_from_request,
    resolve_device_id,
    resolve_effective_proc_mode,
)
from core.channel_health import health_registry, stream_tracker
from core import remote_control
from core.process import get_ffmpeg_binary, kill_process

cast_bp = Blueprint('cast', __name__)


def _cast_manager_for_request(req, stream_fallback: bool = False):
    """Resolve the per-device cast manager from header/query/JSON physical device id."""
    dev_id = resolve_device_id(req)
    mgr = get_cast_manager(dev_id)
    if stream_fallback and dev_id == DEFAULT_DEVICE_ID and mgr.status == 'idle':
        # Backward compatibility for cached clients whose <video src="/cast_stream.ts">
        # does not append ?device= yet: when exactly one other device is casting,
        # serve that stream. New clients always send the device id explicitly.
        active = [
            m for key, m in list_cast_managers().items()
            if key != DEFAULT_DEVICE_ID and m.status != 'idle'
        ]
        if len(active) == 1:
            return active[0]
    return mgr


@cast_bp.route('/cast', methods=['POST'])
def cast():
    """Start extraction and prepare cast for the given URL.

    JSON payload:
    {
        "url": "https://...",
        "type": "video" | "music",   (default: "video")
        "title": "Optional title",
        "play_now": true | false     (default: true)
    }
    """
    payload = request.get_json(silent=True) or {}
    url = payload.get('url')
    if not url or not isinstance(url, str):
        return jsonify({"error": "Missing or invalid 'url' in JSON body"}), 400

    url = url.strip()
    if not url:
        return jsonify({"error": "Empty 'url' provided"}), 400

    # Read media type ('video' default, or 'music')
    media_type = payload.get('type') or payload.get('media_type') or 'video'
    if media_type not in ('video', 'music'):
        media_type = 'video'

    title = payload.get('title')
    mode = payload.get('mode', '')
    play_now = payload.get('play_now', mode != 'queue')
    replace_queue = bool(payload.get('replace_queue', False))

    dev_id = resolve_device_id(request)
    profile_id = device_from_request(request)
    mgr = get_cast_manager(dev_id)
    item = mgr.add_to_queue(
        url,
        play_now=bool(play_now),
        title=title,
        media_type=media_type,
        replace_queue=replace_queue,
        device_id=dev_id,
        profile_id=profile_id,
    )
    msg = "Extraction started" if play_now else "Added to queue"
    return jsonify({
        "message": msg,
        "type": media_type,
        "device_id": dev_id,
        "item": item.to_dict(),
        "queue_index": mgr.queue_index,
        "queue_count": len(mgr.queue),
    }), 202


@cast_bp.route('/queue', methods=['GET'])
def get_queue():
    """Return the entire playlist queue with items and current index for this device."""
    mgr = _cast_manager_for_request(request)
    return jsonify(mgr.get_queue_info()), 200


@cast_bp.route('/queue', methods=['POST'])
def add_queue():
    """Explicit endpoint to append an item to the playlist queue."""
    payload = request.get_json(silent=True) or {}
    url = payload.get('url')
    if not url or not isinstance(url, str):
        return jsonify({"error": "Missing or invalid 'url' in JSON body"}), 400

    url = url.strip()
    if not url:
        return jsonify({"error": "Empty 'url' provided"}), 400

    media_type = payload.get('type') or payload.get('media_type') or 'video'
    if media_type not in ('video', 'music'):
        media_type = 'video'

    title = payload.get('title')
    play_now = bool(payload.get('play_now', False))

    dev_id = resolve_device_id(request)
    profile_id = device_from_request(request)
    mgr = get_cast_manager(dev_id)
    item = mgr.add_to_queue(
        url,
        play_now=play_now,
        title=title,
        media_type=media_type,
        device_id=dev_id,
        profile_id=profile_id,
    )
    return jsonify({
        "message": "Added to queue",
        "type": media_type,
        "device_id": dev_id,
        "item": item.to_dict(),
        "queue_count": len(mgr.queue),
    }), 201


@cast_bp.route('/queue/clear', methods=['POST', 'GET'])
@cast_bp.route('/queue', methods=['DELETE'])
def clear_queue():
    """Clear all items from the playlist queue and stop playback for this device."""
    mgr = _cast_manager_for_request(request)
    mgr.clear_queue()
    return jsonify({"message": "Queue cleared", "status": "idle", "device_id": mgr.device_id}), 200


@cast_bp.route('/queue/<int:item_id>', methods=['DELETE', 'POST'])
def remove_queue_item(item_id: int):
    """Remove a specific item from the playlist queue by ID for this device."""
    mgr = _cast_manager_for_request(request)
    removed = mgr.remove_queue_item(item_id)
    if not removed:
        return jsonify({"error": f"Item #{item_id} not found in queue"}), 404
    return jsonify({"message": f"Item #{item_id} removed from queue", "queue_count": len(mgr.queue)}), 200


@cast_bp.route('/queue/play', methods=['POST'])
def play_queue_index():
    """Jump playback directly to a specific zero-based index in the cast queue."""
    payload = request.get_json(silent=True) or {}
    try:
        idx = int(payload.get('index', -1))
    except (TypeError, ValueError):
        return jsonify({"error": "Invalid 'index'"}), 400
    mgr = _cast_manager_for_request(request)
    ok, item = mgr.play_index(idx)
    if not ok or not item:
        return jsonify({"error": "Queue index out of range"}), 404
    return jsonify({
        "message": f"Playing queue index {idx}",
        "status": mgr.status,
        "device_id": mgr.device_id,
        "item": item.to_dict(),
        "queue_index": mgr.queue_index,
    }), 200


@cast_bp.route('/next', methods=['POST', 'GET'])
def next_item():
    """Advance to the next track in the playlist queue."""
    mgr = _cast_manager_for_request(request)
    has_next, next_item = mgr.next_track()
    if has_next and next_item:
        return jsonify({
            "message": "Switched to next track",
            "status": mgr.status,
            "device_id": mgr.device_id,
            "item": next_item.to_dict(),
            "queue_index": mgr.queue_index,
        }), 200
    return jsonify({
        "message": "End of queue reached",
        "status": "idle",
        "device_id": mgr.device_id,
        "queue_index": mgr.queue_index,
    }), 200


@cast_bp.route('/previous', methods=['POST', 'GET'])
def previous_item():
    """Go back to the previous track or restart current track."""
    mgr = _cast_manager_for_request(request)
    has_prev, prev_item = mgr.previous_track()
    if has_prev and prev_item:
        return jsonify({
            "message": "Switched to previous track",
            "status": mgr.status,
            "device_id": mgr.device_id,
            "item": prev_item.to_dict(),
            "queue_index": mgr.queue_index,
        }), 200
    return jsonify({
        "message": "Already at the start of queue",
        "status": mgr.status,
        "device_id": mgr.device_id,
        "queue_index": mgr.queue_index,
    }), 200


@cast_bp.route('/play', methods=['POST'])
def play():
    """Resume playback."""
    mgr = _cast_manager_for_request(request)
    mgr.play()
    return jsonify({
        "message": "Playback set to play",
        "playback_state": "playing",
        "status": mgr.status,
        "device_id": mgr.device_id,
    }), 200


@cast_bp.route('/pause', methods=['POST', 'GET'])
def pause():
    """Pause playback."""
    mgr = _cast_manager_for_request(request)
    mgr.pause()
    return jsonify({
        "message": "Playback paused",
        "playback_state": "paused",
        "status": mgr.status,
        "device_id": mgr.device_id,
    }), 200


@cast_bp.route('/playpause', methods=['POST', 'GET'])
@cast_bp.route('/toggle', methods=['POST', 'GET'])
def toggle_playpause():
    """Toggle between play and pause."""
    mgr = _cast_manager_for_request(request)
    new_state = mgr.toggle_play_pause()
    return jsonify({
        "message": f"Playback toggled to {new_state}",
        "playback_state": new_state,
        "status": mgr.status,
        "device_id": mgr.device_id,
    }), 200


@cast_bp.route('/status', methods=['GET'])
def status():
    """Return the current casting state, live stream throughput, IPTV updates, and pending remote commands."""
    dev_id = resolve_device_id(request)
    mgr = get_cast_manager(dev_id)
    state = mgr.get_status()
    state["stream_stats"] = stream_tracker.get_active_stats(device_id=dev_id)
    state.update(health_registry.get_event_info())
    try:
        from routes.stream import active_viewer_count
        state["real_viewers"] = active_viewer_count()
    except Exception:
        state["real_viewers"] = 0
    try:
        ack_seq = int(request.args.get("cmd_ack") or 0)
    except (TypeError, ValueError):
        ack_seq = 0
    cmds, latest_seq = remote_control.poll_commands(dev_id, ack_seq=ack_seq)
    state["remote_commands"] = cmds
    state["remote_cmd_seq"] = latest_seq
    tok = getattr(g, "access_token", None)
    acct_id = str(tok.get("id") or "").strip() if isinstance(tok, dict) else ""
    eff_pm, pm_src = resolve_effective_proc_mode(account_id=acct_id, device_id=dev_id)
    state["proc_mode"] = eff_pm
    state["proc_mode_source"] = pm_src
    return jsonify(state), 200


@cast_bp.route('/stop', methods=['GET', 'POST'])
def stop():
    """Stop current streaming playback without clearing the queue."""
    mgr = _cast_manager_for_request(request)
    mgr.stop_cast()
    try:
        from routes.stream import stop_all_relays, stop_idle_relays
        payload = request.get_json(silent=True) or {}
        if request.args.get("all") == "1" or payload.get("all"):
            stop_all_relays()
        else:
            stop_idle_relays()
    except Exception:
        pass
    return jsonify({"message": "Cast stopped", "status": "idle", "device_id": mgr.device_id}), 200


def build_cast_ffmpeg_cmd(
    inputs,
    *,
    fmt: str = 'ts',
    start_sec: float = 0.0,
    has_video: bool = True,
    video_codec: str = '',
    user_agent: str = '',
):
    """Build unified FFmpeg remux command for YouTube streams (TS for Orsay TV / MP4 for Web)."""
    is_h264 = (not video_codec) or ('avc1' in video_codec) or ('h264' in video_codec)
    eff_ua = (
        str(user_agent or '').strip()
        or 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36'
    )

    ffmpeg_cmd = [
        get_ffmpeg_binary(),
        '-hide_banner',
        '-loglevel', 'error',
        '-probesize', '400000',
        '-analyzeduration', '600000',
    ]

    def _http_input_opts(inp: str) -> list:
        opts = [
            '-rw_timeout', '15000000',
        ]
        # Omitting -reconnect_streamed during HTTP Range seek prevents ffmpeg abort/partial-atom stalls.
        if start_sec <= 0.5:
            opts.extend([
                '-reconnect', '1',
                '-reconnect_streamed', '1',
                '-reconnect_delay_max', '4',
                '-reconnect_on_http_error', '4xx,5xx',
            ])
        opts.extend(['-user_agent', eff_ua])
        if start_sec > 0.5:
            opts.extend(['-ss', f'{start_sec:.2f}'])
        opts.extend(['-i', inp])
        return opts

    if not has_video and len(inputs) == 1:
        ffmpeg_cmd.extend([
            '-re', '-f', 'lavfi', '-i', 'color=c=black:s=640x360:r=5',
        ])
        ffmpeg_cmd.extend(_http_input_opts(inputs[0]))
        ffmpeg_cmd.extend([
            '-shortest',
            '-map', '0:v:0',
            '-map', '1:a:0?',
            '-c:v', 'libx264', '-preset', 'ultrafast', '-tune', 'stillimage', '-pix_fmt', 'yuv420p',
        ])
    else:
        for inp in inputs:
            ffmpeg_cmd.extend(_http_input_opts(inp))
        if len(inputs) >= 2:
            ffmpeg_cmd.extend(['-map', '0:v:0?', '-map', '1:a:0?'])
        else:
            ffmpeg_cmd.extend(['-map', '0:v:0?', '-map', '0:a?'])
        if is_h264:
            if fmt == 'ts':
                ffmpeg_cmd.extend(['-c:v', 'copy', '-bsf:v', 'h264_mp4toannexb'])
            else:
                ffmpeg_cmd.extend(['-c:v', 'copy'])
        else:
            ffmpeg_cmd.extend([
                '-c:v', 'libx264', '-preset', 'ultrafast', '-tune', 'zerolatency',
                '-pix_fmt', 'yuv420p', '-vf', "scale='min(1280,iw)':-2",
            ])

    ffmpeg_cmd.extend([
        '-c:a', 'aac',
        '-b:a', '192k',
        '-ar', '44100',
        '-ac', '2',
        '-avoid_negative_ts', 'make_zero',
        '-max_muxing_queue_size', '1024',
    ])
    if fmt == 'mp4':
        ffmpeg_cmd.extend([
            '-f', 'mp4',
            '-movflags', 'frag_keyframe+empty_moov+default_base_moof',
            '-frag_duration', '1000000',
            'pipe:1'
        ])
        out_mime = 'video/mp4'
        out_name = 'cast_stream.mp4'
    else:
        ffmpeg_cmd.extend([
            '-f', 'mpegts',
            '-flush_packets', '1',
            '-max_delay', '500000',
            '-mpegts_flags', '+resend_headers+initial_discontinuity',
            'pipe:1'
        ])
        out_mime = 'video/MP2T'
        out_name = 'cast_stream.ts'
    return ffmpeg_cmd, out_mime, out_name


@cast_bp.route('/cast_stream.ts', methods=['GET'])
@cast_bp.route('/cast_stream.mp4', methods=['GET'])
def cast_stream():
    """Remux extracted stream(s) into MPEG-TS (TV) or fragmented MP4 (Web preview), with optional ?start= seek."""
    import time

    mgr = _cast_manager_for_request(request, stream_fallback=True)
    curr = mgr.current_item()
    if not curr or mgr.status == 'idle':
        return "Cast stopped", 409

    for _ in range(50):
        if mgr.status == 'extracting' or (curr and curr.status == 'extracting'):
            time.sleep(0.2)
        else:
            break

    if mgr.status == 'idle':
        return "Cast stopped", 409

    inputs = mgr.get_stream_inputs()
    if not inputs:
        if curr and curr.error:
            return f"Extraction failed: {curr.error}", 500
        return "No stream ready to cast", 400

    fmt = (request.args.get('fmt') or ('mp4' if request.path.endswith('.mp4') else 'ts')).strip().lower()
    if fmt not in ('ts', 'mp4'):
        fmt = 'ts'
    try:
        start_sec = max(0.0, float(request.args.get('start') or 0))
    except (TypeError, ValueError):
        start_sec = 0.0

    media_type = mgr.get_media_type()
    has_video = getattr(curr, 'has_video', True)
    video_codec = str(getattr(curr, 'video_codec', '') or '').lower()
    stream_ua = mgr.get_stream_user_agent()
    print(f"[OrsayCast] Remuxing stream (fmt={fmt}, start={start_sec:.1f}s, type={media_type}, vcodec={video_codec}, inputs={len(inputs)})")

    popen_kwargs = {
        'stdout': subprocess.PIPE,
        'stderr': subprocess.DEVNULL
    }
    if os.name != 'nt':
        popen_kwargs['start_new_session'] = True

    def _spawn_and_read_first(in_urls, vid_flag, vcodec_val, ua_val):
        cmd, mime_val, name_val = build_cast_ffmpeg_cmd(
            in_urls,
            fmt=fmt,
            start_sec=start_sec,
            has_video=vid_flag,
            video_codec=vcodec_val,
            user_agent=ua_val,
        )
        p = subprocess.Popen(cmd, **popen_kwargs)
        if not mgr.set_active_process(p):
            kill_process(p)
            return None, b"", mime_val, name_val, True
        rc = getattr(p.stdout, 'read1', p.stdout.read)
        chunk0 = rc(65536)
        return p, (chunk0 or b""), mime_val, name_val, False

    proc, first_chunk, out_mime, out_name, stopped = _spawn_and_read_first(
        inputs, has_video, video_codec, stream_ua
    )
    if stopped:
        return "Cast stopped", 409

    if not first_chunk and curr.url:
        if proc:
            mgr.stop_active_stream(proc)
        try:
            import importlib
            _cm = importlib.import_module("core.cast_manager")
            vid_id = _cm._yt_video_id_from_url(curr.url)
            if vid_id:
                with _cm._YT_PREVIEW_CACHE_LOCK:
                    _cm._YT_PREVIEW_CACHE.pop(vid_id, None)
            print(f"[OrsayCast] Empty initial ffmpeg output; refreshing YouTube extraction for {curr.url}")
            ext = _cm.extract_youtube_media(curr.url, media_type=media_type)
            with mgr.lock:
                if mgr.status != 'idle' and mgr.current_item() is curr:
                    curr.direct_stream_url = ext.get("direct_v_url")
                    curr.direct_audio_url = ext.get("direct_a_url")
                    curr.direct_user_agent = str(ext.get("user_agent") or "")
                    curr.has_video = bool(ext.get("has_video", has_video))
                    curr.video_codec = str(ext.get("video_codec") or "")
                    inputs = mgr.get_stream_inputs()
                    has_video = curr.has_video
                    video_codec = curr.video_codec.lower()
                    stream_ua = curr.direct_user_agent
        except Exception as _re_err:
            print(f"[OrsayCast] Refresh extraction failed: {_re_err}")
            inputs = []

        if inputs and mgr.status != 'idle':
            proc, first_chunk, out_mime, out_name, stopped = _spawn_and_read_first(
                inputs, has_video, video_codec, stream_ua
            )
            if stopped:
                return "Cast stopped", 409

    if not first_chunk or not proc:
        if proc:
            mgr.stop_active_stream(proc)
        return "Stream extraction returned empty output", 502

    sid = stream_tracker.begin_stream(
        title=getattr(curr, 'title', 'Cast') or 'Cast',
        kind=media_type,
        url=getattr(curr, 'url', '') or '',
    )

    cleaned_up = [False]

    def cleanup():
        if cleaned_up[0]:
            return
        cleaned_up[0] = True
        mgr.stop_active_stream(proc)
        stream_tracker.end_stream(sid)

    def generate():
        read_chunk = getattr(proc.stdout, 'read1', proc.stdout.read)
        try:
            stream_tracker.record_chunk(sid, len(first_chunk))
            yield first_chunk
            while True:
                data = read_chunk(65536)
                if not data:
                    break
                stream_tracker.record_chunk(sid, len(data))
                yield data
        except GeneratorExit:
            pass
        finally:
            cleanup()

    response = Response(generate(), mimetype=out_mime)
    response.call_on_close(cleanup)
    response.headers['Content-Disposition'] = f'inline; filename="{out_name}"'
    response.headers['Cache-Control'] = 'no-cache, no-store, must-revalidate'
    response.headers['Pragma'] = 'no-cache'
    response.headers['Expires'] = '0'
    response.headers['X-Accel-Buffering'] = 'no'
    response.headers['Accept-Ranges'] = 'none'
    response.headers['Access-Control-Allow-Origin'] = '*'

    return response
