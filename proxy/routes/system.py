"""System Status, Self-Update & Maintenance Routes for Web Admin UI."""
import json
import os
import platform
import shlex
import shutil
import signal
import socket
import subprocess
import sys
import time
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from flask import Blueprint, jsonify, request

from core.config import SERVER_PORT
from core.process import get_active_pids

system_bp = Blueprint("system", __name__)

SERVER_START_TS = time.time()
PROXY_DIR = Path(__file__).resolve().parents[1]
CACHE_ROOT = Path(os.environ.get("CACHE_DIR", str(PROXY_DIR / "cache")))


def _find_repo_root() -> Optional[Path]:
    """Walk parent directories to locate the Git repository root, if mounted."""
    cur = Path(__file__).resolve()
    for parent in cur.parents:
        if (parent / ".git").exists():
            return parent
    return None


def _detect_env_mode() -> str:
    """Detect whether proxy runs under Termux, Docker container, or host OS."""
    if Path("/.dockerenv").exists():
        return "docker"
    prefix = os.environ.get("PREFIX", "")
    if "com.termux" in prefix or Path.home().joinpath("meutv-ctl.sh").is_file():
        return "termux"
    return "host"


def _get_local_ip() -> str:
    """Resolve primary LAN IP via kernel routing lookup without sending traffic."""
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        sock.connect(("192.168.100.1", 80))
        return sock.getsockname()[0]
    except Exception:
        try:
            sock.connect(("1.1.1.1", 80))
            return sock.getsockname()[0]
        except Exception:
            return "127.0.0.1"
    finally:
        try:
            sock.close()
        except Exception:
            pass


def _read_meminfo() -> Dict[str, Any]:
    """Parse RAM and swap metrics in MB from /proc/meminfo."""
    vals_kb: Dict[str, int] = {}
    try:
        with open("/proc/meminfo", "r", encoding="utf-8", errors="ignore") as fh:
            for line in fh:
                parts = line.split(":", 1)
                if len(parts) != 2:
                    continue
                key = parts[0].strip()
                num = parts[1].strip().split()[0]
                if num.isdigit():
                    vals_kb[key] = int(num)
    except Exception:
        return {}

    total = vals_kb.get("MemTotal", 0) // 1024
    avail = vals_kb.get("MemAvailable", vals_kb.get("MemFree", 0)) // 1024
    swap_total = vals_kb.get("SwapTotal", 0) // 1024
    swap_free = vals_kb.get("SwapFree", 0) // 1024
    return {
        "total_mb": total,
        "available_mb": avail,
        "used_mb": max(0, total - avail),
        "swap_total_mb": swap_total,
        "swap_free_mb": swap_free,
    }


def _scan_processes() -> Dict[str, List[int]]:
    """Inspect /proc/<pid>/cmdline owned processes for sshd, gunicorn, and slow_reviewer."""
    found: Dict[str, List[int]] = {"sshd": [], "proxy": [], "reviewer": []}
    proc_dir = Path("/proc")
    if not proc_dir.is_dir():
        return found

    for entry in proc_dir.iterdir():
        if not entry.name.isdigit():
            continue
        pid = int(entry.name)
        try:
            raw = (entry / "cmdline").read_bytes()
        except Exception:
            continue
        if not raw:
            continue
        parts = [p.decode("utf-8", "ignore") for p in raw.split(b"\x00") if p]
        if not parts:
            continue
        joined = " ".join(parts)
        exe_name = os.path.basename(parts[0])
        if exe_name == "sshd":
            found["sshd"].append(pid)
        elif "gunicorn" in joined and "server:app" in joined:
            found["proxy"].append(pid)
        elif "core.slow_reviewer" in joined and exe_name.startswith("python"):
            found["reviewer"].append(pid)

    for key in found:
        found[key].sort()
    return found


def _read_reviewer_status() -> Dict[str, Any]:
    """Read slow_reviewer heartbeat JSON if present."""
    st_file = CACHE_ROOT / "reviewer_status.json"
    try:
        if st_file.is_file():
            data = json.loads(st_file.read_text(encoding="utf-8"))
            data["service_online"] = (int(time.time()) - int(data.get("last_heartbeat") or 0)) <= 20
            return data
    except Exception:
        pass
    return {"service_online": False, "running": False, "last_summary": ""}


def _run_git(repo: Path, args: List[str], timeout: int = 15) -> Tuple[int, str]:
    """Run a whitelisted git command safely with timeout."""
    proc = subprocess.run(
        ["git", "-C", str(repo), *args],
        capture_output=True,
        text=True,
        timeout=timeout,
    )
    out = ((proc.stdout or "") + "\n" + (proc.stderr or "")).strip()
    return proc.returncode, out


def _get_git_info(repo: Optional[Path]) -> Dict[str, Any]:
    """Return local git HEAD summary without performing network calls."""
    if not repo:
        return {"available": False}
    try:
        rc, branch = _run_git(repo, ["rev-parse", "--abbrev-ref", "HEAD"], timeout=5)
        rc2, log_line = _run_git(repo, ["log", "-1", "--format=%h|%cs|%s"], timeout=5)
        if rc == 0 and rc2 == 0 and "|" in log_line:
            commit, date_str, subject = log_line.split("|", 2)
            return {
                "available": True,
                "repo_dir": str(repo),
                "branch": branch,
                "commit": commit,
                "date": date_str,
                "subject": subject,
            }
    except Exception as exc:
        return {"available": False, "error": str(exc)}
    return {"available": False}


def _tail_lines(path: Path, limit: int, tv_only: bool = False) -> Tuple[bool, List[str]]:
    """Read the last N lines of a log file without loading huge files entirely."""
    if not path.is_file():
        return False, []
    try:
        size = path.stat().st_size
        read_bytes = min(size, 196608)
        with open(path, "rb") as fh:
            if size > read_bytes:
                fh.seek(size - read_bytes)
            chunk = fh.read().decode("utf-8", errors="replace")
        lines = chunk.splitlines()
        if size > read_bytes and lines:
            lines = lines[1:]
        if tv_only:
            lines = [ln for ln in lines if "[TV_LOG]" in ln or "/log?m=" in ln]
        return True, lines[-limit:]
    except Exception as exc:
        return False, [f"Erro lendo log: {exc}"]


def _schedule_termux_proxy_restart(auto_cleanup: str) -> Tuple[bool, str]:
    """Detach a helper that waits for current proxy PIDs to exit before restarting."""
    ctl = Path.home() / "meutv-ctl.sh"
    if not ctl.is_file():
        return False, "Script ~/meutv-ctl.sh nao encontrado neste ambiente."

    cleanup_val = "0" if auto_cleanup == "0" else "1"
    pids = _scan_processes()["proxy"] or [os.getpid()]
    pids_str = " ".join(str(int(p)) for p in pids)
    helper = (
        f"sleep 0.4; "
        f"kill -TERM {pids_str} 2>/dev/null || true; "
        f"for i in 1 2 3 4 5 6 7 8 9 10 11 12 13 14 15; do "
        f"  alive=0; "
        f"  for p in {pids_str}; do kill -0 \"$p\" 2>/dev/null && alive=1; done; "
        f"  [ \"$alive\" -eq 0 ] && break; "
        f"  sleep 0.25; "
        f"done; "
        f"kill -KILL {pids_str} 2>/dev/null || true; "
        f"sleep 0.2; "
        f"AUTO_CLEANUP_ENABLED={cleanup_val} exec bash {shlex.quote(str(ctl))} start-proxy"
    )
    env = os.environ.copy()
    env["AUTO_CLEANUP_ENABLED"] = cleanup_val
    subprocess.Popen(
        ["bash", "-c", helper],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        stdin=subprocess.DEVNULL,
        env=env,
        start_new_session=True,
    )
    return True, "Reinicio do proxy agendado."


def _start_termux_reviewer() -> Tuple[bool, str]:
    """Start core.slow_reviewer cleanly in background if not already running."""
    procs = _scan_processes()
    if procs["reviewer"]:
        return True, f"Slow Reviewer ja ativo (PID {', '.join(map(str, procs['reviewer']))})."

    CACHE_ROOT.mkdir(parents=True, exist_ok=True)
    log_path = CACHE_ROOT / "reviewer.log"
    env = os.environ.copy()
    env.setdefault("CACHE_DIR", str(CACHE_ROOT))
    env.setdefault("PROXY_API_URL", f"http://127.0.0.1:{SERVER_PORT}")
    env.setdefault("REVIEW_INTERVAL_SEC", "600")
    env.setdefault("REVIEW_WORKERS", "3")
    env["PYTHONUNBUFFERED"] = "1"

    log_fh = open(log_path, "a", encoding="utf-8")
    try:
        proc = subprocess.Popen(
            [sys.executable, "-u", "-m", "core.slow_reviewer"],
            cwd=str(PROXY_DIR),
            stdout=log_fh,
            stderr=subprocess.STDOUT,
            stdin=subprocess.DEVNULL,
            env=env,
            start_new_session=True,
        )
    finally:
        log_fh.close()
    return True, f"Slow Reviewer iniciado (PID {proc.pid})."


def _stop_termux_reviewer() -> Tuple[bool, str]:
    """Terminate running core.slow_reviewer process(es) by PID."""
    procs = _scan_processes()["reviewer"]
    if not procs:
        return True, "Slow Reviewer ja estava parado."
    stopped: List[int] = []
    for pid in procs:
        try:
            os.kill(pid, signal.SIGTERM)
            stopped.append(pid)
        except Exception:
            pass
    return True, f"Slow Reviewer encerrado (PID {', '.join(map(str, stopped))})."


@system_bp.route("/api/system/status", methods=["GET"])
def system_status():
    """Return host, memory, git, process, and active stream diagnostics."""
    env_mode = _detect_env_mode()
    repo = _find_repo_root()
    procs = _scan_processes()
    rv_status = _read_reviewer_status()
    active_pids = get_active_pids()

    disk_info: Dict[str, Any] = {}
    try:
        du = shutil.disk_usage(str(CACHE_ROOT if CACHE_ROOT.exists() else PROXY_DIR))
        disk_info = {
            "free_gb": round(du.free / (1024 ** 3), 2),
            "total_gb": round(du.total / (1024 ** 3), 2),
        }
    except Exception:
        pass

    return jsonify({
        "env_mode": env_mode,
        "local_ip": _get_local_ip(),
        "port": SERVER_PORT,
        "uptime_s": int(time.time() - SERVER_START_TS),
        "python_version": platform.python_version(),
        "auto_cleanup_enabled": os.environ.get("AUTO_CLEANUP_ENABLED", "1") != "0",
        "memory": _read_meminfo(),
        "disk": disk_info,
        "git": _get_git_info(repo),
        "processes": {
            "sshd": {"running": len(procs["sshd"]) > 0, "pids": procs["sshd"]},
            "proxy": {
                "running": len(procs["proxy"]) > 0,
                "pids": procs["proxy"],
                "active_stream_count": len(active_pids),
            },
            "reviewer": {
                "running": len(procs["reviewer"]) > 0 or bool(rv_status.get("service_online")),
                "pids": procs["reviewer"],
                "service_online": bool(rv_status.get("service_online")),
                "running_pass": bool(rv_status.get("running")),
                "last_summary": rv_status.get("last_summary") or "",
            },
        },
        "capabilities": {
            "can_git": bool(repo),
            "can_restart_proxy": env_mode == "termux" and Path.home().joinpath("meutv-ctl.sh").is_file(),
            "can_toggle_reviewer": env_mode == "termux",
            "can_start_ssh": env_mode == "termux",
        },
    }), 200


@system_bp.route("/api/system/logs", methods=["GET"])
def system_logs():
    """Tail proxy.log or reviewer.log safely using whitelisted names."""
    kind = (request.args.get("kind") or "proxy").strip().lower()
    try:
        limit = max(20, min(400, int(request.args.get("lines") or 120)))
    except ValueError:
        limit = 120

    file_map = {
        "proxy": CACHE_ROOT / "proxy.log",
        "tv": CACHE_ROOT / "proxy.log",
        "reviewer": CACHE_ROOT / "reviewer.log",
    }
    target = file_map.get(kind)
    if not target:
        return jsonify({"error": "Tipo de log invalido."}), 400

    exists, lines = _tail_lines(target, limit, tv_only=(kind == "tv"))
    return jsonify({
        "kind": kind,
        "path": str(target),
        "exists": exists,
        "lines": lines,
    }), 200


@system_bp.route("/api/system/action", methods=["POST"])
def system_action():
    """Execute whitelisted maintenance actions from the web UI."""
    payload: Dict[str, Any] = request.get_json(silent=True) or {}
    action = (payload.get("action") or "").strip().lower()
    env_mode = _detect_env_mode()
    repo = _find_repo_root()
    auto_cleanup = "1" if payload.get("auto_cleanup", os.environ.get("AUTO_CLEANUP_ENABLED", "1") != "0") else "0"

    if action == "git_check":
        if not repo:
            return jsonify({"ok": False, "error": "Repositorio .git nao montado neste container Docker."}), 400
        try:
            rc, fetch_out = _run_git(repo, ["fetch", "origin"], timeout=20)
            if rc != 0:
                return jsonify({"ok": False, "error": f"Falha no git fetch: {fetch_out}"}), 500
            rc_u, upstream = _run_git(repo, ["rev-parse", "--abbrev-ref", "--symbolic-full-name", "@{u}"], timeout=5)
            target_ref = upstream if (rc_u == 0 and upstream) else "origin/main"
            _, pending = _run_git(repo, ["log", "--oneline", f"HEAD..{target_ref}"], timeout=5)
            commits = [ln for ln in pending.splitlines() if ln.strip()]
            return jsonify({
                "ok": True,
                "behind_count": len(commits),
                "pending": commits,
                "output": f"{len(commits)} atualizacao(oes) disponivel(is)." if commits else "Ja esta na versao mais recente.",
            }), 200
        except Exception as exc:
            return jsonify({"ok": False, "error": f"Erro ao checar GitHub: {exc}"}), 500

    if action in ("git_pull", "git_update_restart"):
        if not repo:
            return jsonify({"ok": False, "error": "Repositorio .git nao montado neste container Docker."}), 400
        try:
            rc, pull_out = _run_git(repo, ["pull", "--ff-only"], timeout=25)
            if rc != 0:
                return jsonify({"ok": False, "error": f"git pull falhou: {pull_out}"}), 500
            restarting = False
            if action == "git_update_restart":
                if env_mode == "termux":
                    restarting, rmsg = _schedule_termux_proxy_restart(auto_cleanup)
                    if restarting:
                        pull_out = f"{pull_out}\n{rmsg}"
                else:
                    pull_out = f"{pull_out}\nDocker detectado: reinicie o container no host se alterou Python."
            return jsonify({
                "ok": True,
                "output": pull_out,
                "restarting": restarting,
                "git": _get_git_info(repo),
            }), 200
        except Exception as exc:
            return jsonify({"ok": False, "error": f"Erro no git pull: {exc}"}), 500

    if action == "restart_proxy":
        if env_mode != "termux":
            return jsonify({"ok": False, "error": "Reinicio automatico via Web disponivel no Termux (Zenfone). No Docker use docker compose restart."}), 400
        ok, msg = _schedule_termux_proxy_restart(auto_cleanup)
        return jsonify({"ok": ok, "output": msg, "restarting": ok}), 200 if ok else 500

    if action == "reviewer_start":
        if env_mode != "termux":
            return jsonify({"ok": False, "error": "No Docker o orsay-slow-reviewer roda em container proprio."}), 400
        ok, msg = _start_termux_reviewer()
        return jsonify({"ok": ok, "output": msg}), 200 if ok else 500

    if action == "reviewer_stop":
        if env_mode != "termux":
            return jsonify({"ok": False, "error": "No Docker pare o container orsay-slow-reviewer pelo host."}), 400
        ok, msg = _stop_termux_reviewer()
        return jsonify({"ok": ok, "output": msg}), 200 if ok else 500

    if action == "start_ssh":
        if env_mode != "termux":
            return jsonify({"ok": False, "error": "SSH do Termux nao aplicavel neste ambiente."}), 400
        procs = _scan_processes()["sshd"]
        if procs:
            return jsonify({"ok": True, "output": f"SSH (sshd) ja ativo (PID {', '.join(map(str, procs))})."}), 200
        subprocess.run(["sshd"], check=False)
        subprocess.run(["termux-wake-lock"], check=False)
        procs = _scan_processes()["sshd"]
        return jsonify({"ok": True, "output": f"SSH iniciado (PID {', '.join(map(str, procs))})."}), 200

    return jsonify({"ok": False, "error": f"Acao desconhecida: {action}"}), 400
