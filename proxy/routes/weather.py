"""Weather endpoint — proxies Open-Meteo for the TV topbar widget."""
import json
import os
import ssl
import threading
import time
import urllib.request

from flask import Blueprint, jsonify, request

weather_bp = Blueprint("weather", __name__)

_LOCK = threading.Lock()
_CACHE = {"ts": 0.0, "data": None}
_CACHE_TTL = 15 * 60  # 15 minutes

DEFAULT_LAT = float(os.environ.get("MEUTV_WEATHER_LAT", "-22.2211"))
DEFAULT_LON = float(os.environ.get("MEUTV_WEATHER_LON", "-54.8056"))

WMO = {
    0: "Céu limpo", 1: "Poucas nuvens", 2: "Parcialmente nublado", 3: "Nublado",
    45: "Névoa", 48: "Névoa com geada",
    51: "Garoa leve", 53: "Garoa", 55: "Garoa forte",
    61: "Chuva leve", 63: "Chuva", 65: "Chuva forte",
    66: "Chuva congelante leve", 67: "Chuva congelante",
    71: "Neve leve", 73: "Neve", 75: "Neve forte",
    80: "Pancadas leves", 81: "Pancadas", 82: "Pancadas fortes",
    95: "Trovoadas", 96: "Trovoadas com granizo", 99: "Trovoadas com granizo forte",
}


def _icon_for(code: int, is_day: bool) -> str:
    if code == 0:
        return "sun" if is_day else "moon"
    if code in (1, 2):
        return "partly"
    if code == 3:
        return "cloud"
    if code in (45, 48):
        return "fog"
    if 51 <= code <= 67 or 80 <= code <= 82:
        return "rain"
    if 71 <= code <= 75:
        return "snow"
    if 95 <= code <= 99:
        return "storm"
    return "partly"


@weather_bp.route("/api/weather", methods=["GET"])
def weather_now():
    lat = float(request.args.get("lat", DEFAULT_LAT))
    lon = float(request.args.get("lon", DEFAULT_LON))
    with _LOCK:
        cached = _CACHE["data"]
        if cached and (time.time() - _CACHE["ts"]) < _CACHE_TTL:
            return jsonify(cached)

    try:
        url = (
            f"https://api.open-meteo.com/v1/forecast?latitude={lat}&longitude={lon}"
            f"&current=temperature_2m,weather_code,is_day&timezone=auto"
        )
        req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
        ctx = ssl.create_default_context()
        with urllib.request.urlopen(req, timeout=10, context=ctx) as resp:
            payload = json.loads(resp.read().decode("utf-8"))
        cur = payload.get("current") or {}
        code = int(cur.get("weather_code", 0))
        is_day = bool(cur.get("is_day", 1))
        data = {
            "ok": True,
            "temp_c": round(cur.get("temperature_2m", 0)),
            "description": WMO.get(code, ""),
            "icon": _icon_for(code, is_day),
        }
    except Exception as e:  # noqa: BLE001
        data = {"ok": False, "error": str(e), "temp_c": None}

    with _LOCK:
        _CACHE["ts"] = time.time()
        _CACHE["data"] = data
    return jsonify(data)
