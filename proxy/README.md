# Orsay Proxy

Motor backend do **MeuTV2** em Flask + Gunicorn + FFmpeg (`port 7833`). Consulte o [README principal](../README.md) na raiz do projeto para instruções completas de build, Docker Compose e endpoints.

## Módulos
- `core/`: `cast_manager.py`, `channel_health.py`, `slow_reviewer.py`, `process.py`, `config.py`
- `routes/`: `stream.py`, `iptv.py`, `cast.py`, `youtube.py`, `music.py`, `local.py`, `logo.py`, `remote.py`, `health.py`
