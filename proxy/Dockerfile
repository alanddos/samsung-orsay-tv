FROM alpine:latest

RUN apk add --no-cache python3 py3-pip ffmpeg nodejs ca-certificates \
    && pip3 install --no-cache-dir --break-system-packages flask yt-dlp ytmusicapi gunicorn

WORKDIR /app
COPY . /app

ENV PYTHONUNBUFFERED=1
ENV SERVER_HOST=0.0.0.0
ENV SERVER_PORT=7833
ENV PLAYLISTS_DIR=/app/playlists

EXPOSE 7833

CMD ["gunicorn", "-w", "1", "--threads", "24", "-b", "0.0.0.0:7833", "--access-logfile", "-", "--error-logfile", "-", "server:app"]
