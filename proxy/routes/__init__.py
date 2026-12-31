"""Route blueprints for Unified Samsung Orsay Proxy."""
from flask import Flask

from .access import access_bp, install_access_guard
from .app_ota import app_ota_bp
from .cast import cast_bp
from .devices import devices_bp
from .health import health_bp
from .iptv import iptv_bp
from .local import local_bp
from .logo import logo_bp
from .mobile_remote import mobile_remote_bp
from .play import play_bp
from .music import music_bp
from .remote import remote_bp
from .stream import stream_bp
from .system import system_bp
from .thumbs import thumbs_bp, start_thumb_scheduler
from .weather import weather_bp
from .youtube import youtube_bp

ALL_BLUEPRINTS = [
    access_bp,
    app_ota_bp,
    devices_bp,
    stream_bp,
    logo_bp,
    health_bp,
    cast_bp,
    music_bp,
    youtube_bp,
    iptv_bp,
    local_bp,
    remote_bp,
    mobile_remote_bp,
    play_bp,
    system_bp,
    weather_bp,
    thumbs_bp,
]


def register_routes(app: Flask) -> None:
    """Register the access guard and all route blueprints onto the app."""
    install_access_guard(app)
    for bp in ALL_BLUEPRINTS:
        app.register_blueprint(bp)
