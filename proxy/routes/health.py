import logging
import sys
from flask import Blueprint, jsonify, request

from core.process import get_active_pids

health_bp = Blueprint('health', __name__)
logger = logging.getLogger("meutv.tvlog")


@health_bp.route('/health')
def health():
    """Diagnostic health check returning active process count and status."""
    active_pids = get_active_pids()
    return jsonify({
        "status": "ok",
        "service": "meutv-proxy",
        "active_stream_count": len(active_pids),
        "active_pids": active_pids,
        "python_version": sys.version
    })


@health_bp.route('/log')
def tv_log():
    """Lightweight diagnostic log beacon compatible with TV WebKit image requests."""
    msg = request.args.get('m', '')
    if msg:
        logger.info("[TV_LOG] %s", msg)
    return '', 204


