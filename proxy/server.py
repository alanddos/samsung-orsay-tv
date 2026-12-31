"""IPTV Proxy Server - Main Application Controller.

Orchestrates Flask application initialization, route blueprint registration,
custom logging filters for high-frequency polling endpoints, and server startup.
"""
import logging
import os
import re
import sys
import threading
import time
from pathlib import Path
from flask import Flask

# Ensure services/iptv-proxy root is on sys.path for direct script execution
BASE_DIR = Path(__file__).resolve().parent
if str(BASE_DIR) not in sys.path:
    sys.path.insert(0, str(BASE_DIR))

from core.config import SERVER_HOST, SERVER_PORT
from routes import register_routes


class PollingLogFilter(logging.Filter):
    """Filters out routine, high-frequency polling requests from console logs.

    Instead of printing individual lines every second, aggregates them
    and prints a single summary line periodically (every 60 seconds).
    Non-200/204 responses (errors) are always logged immediately.
    """

    POLL_PATTERN = re.compile(r'"GET /(status|queue|health)[^"]*"\s+(200|204)\b')

    def __init__(self, aggregate_interval_seconds: int = 60) -> None:
        super().__init__()
        self.lock = threading.Lock()
        self.count = 0
        self.last_log_time = time.time()
        self.interval = aggregate_interval_seconds

    def filter(self, record: logging.LogRecord) -> bool:
        msg = record.getMessage()

        # Check if this record is a successful polling request
        if self.POLL_PATTERN.search(msg):
            with self.lock:
                self.count += 1
                now = time.time()
                if now - self.last_log_time >= self.interval:
                    count_snapshot = self.count
                    self.count = 0
                    self.last_log_time = now
                    print(f"[IPTV Proxy] Polling aggregated: {count_snapshot} requests handled (/status, /queue)")
            return False

        return True


def configure_logging() -> None:
    """Attach the polling aggregator filter to the Werkzeug logger."""
    werkzeug_logger = logging.getLogger("werkzeug")
    if not any(isinstance(f, PollingLogFilter) for f in werkzeug_logger.filters):
        werkzeug_logger.addFilter(PollingLogFilter())


def create_app() -> Flask:
    """Application factory for the IPTV Proxy server."""
    configure_logging()
    app = Flask(__name__)

    # Global CORS handler for Samsung Smart TV WebKit widgets and cross-origin controllers
    @app.after_request
    def add_cors_headers(response):
        response.headers['Access-Control-Allow-Origin'] = '*'
        response.headers['Access-Control-Allow-Methods'] = 'GET, POST, PUT, DELETE, OPTIONS'
        response.headers['Access-Control-Allow-Headers'] = 'Content-Type, Authorization, X-Access-Token, X-Requested-With, Accept, Range, X-Device-Id'
        return response

    @app.route('/', defaults={'path': ''}, methods=['OPTIONS'])
    @app.route('/<path:path>', methods=['OPTIONS'])
    def options_preflight(path):
        response = app.make_response(('', 200))
        response.headers['Access-Control-Allow-Origin'] = '*'
        response.headers['Access-Control-Allow-Methods'] = 'GET, POST, PUT, DELETE, OPTIONS'
        response.headers['Access-Control-Allow-Headers'] = 'Content-Type, Authorization, X-Access-Token, X-Requested-With, Accept, Range, X-Device-Id'
        return response

    # Register modular route blueprints
    register_routes(app)

    try:
        from core import anime_meta, app_bundle
        from core.config import background_disabled

        if not background_disabled():
            app_bundle.warm_async()
        anime_meta.start_background_anime_warmup()
    except Exception:
        pass

    return app


app = create_app()

if __name__ == '__main__':
    print(f"Starting IPTV Proxy on http://{SERVER_HOST}:{SERVER_PORT}")
    app.run(host=SERVER_HOST, port=SERVER_PORT)
