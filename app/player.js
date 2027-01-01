/* MeuTV public offload player (/play#<lease_token>) - ES5 strict.
 *
 * The page is served over plain HTTP with no session cookie so a browser
 * opening the HTTPS SPA can navigate here to play an HTTP IPTV source without
 * mixed-content blocking. Authorization is the short-lived signed lease token
 * carried in the URL fragment (never sent to the server) and validated by the
 * /api/iptv/lease/* endpoints and by /stream.ts?lt=... on the proxy fallback.
 */
(function() {
    "use strict";

    var video = document.getElementById("pVideo");
    var msgEl = document.getElementById("pMsg");
    var titleEl = document.getElementById("pTitle");
    var subEl = document.getElementById("pSub");
    var badgeEl = document.getElementById("pBadge");
    var topEl = document.getElementById("pTop");
    var backBtn = document.getElementById("pBackBtn");

    function goBackToMeuTv() {
        var ret = "";
        try {
            if (typeof localStorage !== "undefined" && localStorage.getItem) {
                ret = String(localStorage.getItem("meutv_play_return_url") || "");
            }
        } catch (e) {}
        try {
            if (window.history && window.history.length > 1) {
                window.history.back();
                return;
            }
        } catch (eh) {}
        window.location.href = ret || "/tv";
    }

    var st = {
        token: "",
        data: null,
        sources: [],
        sourceIdx: 0,
        engine: null,
        engineKind: "",
        attempt: 0,
        usingProxy: false,
        forcingProxy: false,
        dead: false,
        released: false,
        started: false,
        startSec: 0,
        seekApplied: false,
        isVod: false,
        hbTimer: null,
        hbInFlight: false,
        watchdogTimer: null,
        topTimer: null,
        lastPos: -1,
        lastAdvanceTs: 0,
        resetting: false,
        resetUntilTs: 0,
        openAttempts: 0,
        playGateShown: false
    };

    function nowMs() {
        return (new Date()).getTime();
    }

    function parseResponse(txt) {
        if (!txt) return null;
        try { return JSON.parse(txt); } catch (e) { return null; }
    }

    function postJson(path, payload, cb) {
        var xhr;
        var done = false;
        function finish(status, txt) {
            if (done) return;
            done = true;
            if (cb) cb(status, txt);
        }
        try {
            xhr = new XMLHttpRequest();
            xhr.open("POST", path, true);
            xhr.setRequestHeader("Content-Type", "application/json");
            xhr.timeout = 15000;
            xhr.onreadystatechange = function() {
                if (xhr.readyState === 4) finish(xhr.status, xhr.responseText);
            };
            xhr.ontimeout = function() { finish(0, ""); };
            xhr.onerror = function() { finish(0, ""); };
            xhr.send(JSON.stringify(payload || {}));
        } catch (e) {
            finish(0, "");
        }
    }

    function extractToken() {
        var raw = "";
        try { raw = String(window.location.hash || ""); } catch (e) {}
        if (raw.charAt(0) === "#") raw = raw.substring(1);
        if (raw) {
            var hashVal = raw;
            try { hashVal = decodeURIComponent(raw); } catch (e1) {}
            if (hashVal.indexOf("lt=") === 0) return hashVal.substring(3).split("&")[0];
            if (hashVal.indexOf("lease_token=") === 0) return hashVal.substring(12).split("&")[0];
            var hm = hashVal.match(/(?:^|&)(?:lt|lease_token)=([^&]+)/);
            if (hm) return hm[1];
            return hashVal.split("&")[0];
        }
        var search = "";
        try { search = String(window.location.search || ""); } catch (e2) {}
        var m = search.match(/[?&](?:lt|lease_token)=([^&]+)/);
        if (m && m[1]) {
            try { return decodeURIComponent(m[1]); } catch (e3) { return m[1]; }
        }
        return "";
    }

    function setTitle(t) {
        if (titleEl) titleEl.textContent = t || "MeuTV";
    }

    function setSub(t) {
        if (subEl) subEl.textContent = t || "";
    }

    function setBadge(t) {
        if (badgeEl) badgeEl.textContent = t || "MeuTV";
    }

    function showTop() {
        if (!topEl) return;
        topEl.className = "";
        if (st.topTimer) {
            clearTimeout(st.topTimer);
            st.topTimer = null;
        }
        st.topTimer = setTimeout(function() {
            st.topTimer = null;
            if (topEl && video && !video.paused) topEl.className = "hidden";
        }, 4500);
    }

    function hideMsg() {
        if (msgEl) {
            msgEl.className = "";
            msgEl.innerHTML = "";
        }
        st.playGateShown = false;
    }

    function showMsg(text, btnLabel, btnAction) {
        if (!msgEl) return;
        msgEl.innerHTML = "";
        var div = document.createElement("div");
        div.textContent = text;
        msgEl.appendChild(div);
        if (btnLabel && typeof btnAction === "function") {
            var btn = document.createElement("button");
            btn.type = "button";
            btn.textContent = btnLabel;
            btn.onclick = btnAction;
            msgEl.appendChild(btn);
        }
        msgEl.className = "show";
    }

    function showReloadError(text, label) {
        showMsg(text, label || "Tentar novamente", function() {
            window.location.reload();
        });
    }

    function clearPrebuf() {
        if (st.prebufTimer) {
            clearTimeout(st.prebufTimer);
            st.prebufTimer = null;
        }
    }

    function destroyEngine() {
        clearPrebuf();
        var eng = st.engine;
        st.engine = null;
        st.engineKind = "";
        if (!eng || !eng.inst) return;
        try {
            if (eng.kind === "hls") {
                if (typeof eng.inst.stopLoad === "function") eng.inst.stopLoad();
                if (typeof eng.inst.destroy === "function") eng.inst.destroy();
            } else if (eng.kind === "mpegts") {
                if (typeof eng.inst.pause === "function") eng.inst.pause();
                if (typeof eng.inst.unload === "function") eng.inst.unload();
                if (typeof eng.inst.detachMediaElement === "function") eng.inst.detachMediaElement();
                if (typeof eng.inst.destroy === "function") eng.inst.destroy();
            }
        } catch (e) {}
    }

    function clearWatchdog() {
        if (st.watchdogTimer) {
            clearTimeout(st.watchdogTimer);
            st.watchdogTimer = null;
        }
    }

    function resetVideo() {
        st.resetting = true;
        st.resetUntilTs = nowMs() + 250;
        st.seekApplied = false;
        try { if (video) video.pause(); } catch (e0) {}
        try { if (video) video.removeAttribute("src"); } catch (e1) {}
        try { if (video) video.load(); } catch (e2) {}
        st.resetting = false;
    }

    function tryPlay() {
        if (!video) return;
        try {
            var p = video.play();
            if (p && typeof p.catch === "function") {
                p.catch(function(err) {
                    if (err && err.name === "NotAllowedError" && !st.playGateShown) {
                        st.playGateShown = true;
                        setSub("Toque para iniciar");
                        showMsg("Toque para iniciar a reprodução.", "Reproduzir", function() {
                            hideMsg();
                            tryPlay();
                        });
                    }
                });
            }
        } catch (e) {}
    }

    function clearHeartbeat() {
        if (st.hbTimer) {
            clearInterval(st.hbTimer);
            st.hbTimer = null;
        }
    }

    function releaseLease(useBeacon) {
        if (!st.token || st.released) return;
        st.released = true;
        clearHeartbeat();
        clearWatchdog();
        destroyEngine();
        var payload = { lease_token: st.token, device_id: (st.data && st.data.device_id) || "" };
        if (useBeacon && typeof navigator !== "undefined" && typeof navigator.sendBeacon === "function" && typeof Blob !== "undefined") {
            try {
                var blob = new Blob([JSON.stringify(payload)], { type: "application/json" });
                if (navigator.sendBeacon("/api/iptv/lease/release", blob)) return;
            } catch (e) {}
        }
        postJson("/api/iptv/lease/release", payload, function() {});
    }

    function heartbeatPayload() {
        var pos = 0;
        var dur = 0;
        try {
            if (video && isFinite(video.currentTime) && video.currentTime > 0) pos = Math.round(video.currentTime);
            if (video && isFinite(video.duration) && video.duration > 0) dur = Math.round(video.duration);
        } catch (e) {}
        var vol = 100;
        var muted = false;
        try {
            if (video) {
                vol = Math.round((typeof video.volume === "number" ? video.volume : 1) * 100);
                muted = !!video.muted;
            }
        } catch (e2) {}
        return {
            lease_token: st.token,
            device_id: (st.data && st.data.device_id) || "",
            offload: !st.usingProxy,
            paused: !!(video && video.paused),
            pos_sec: pos,
            dur_sec: dur,
            volume: Math.max(0, Math.min(100, vol)),
            muted: muted
        };
    }

    function stopForExpired(status) {
        if (st.dead) return;
        st.dead = true;
        clearHeartbeat();
        clearWatchdog();
        destroyEngine();
        try { if (video) video.pause(); } catch (e) {}
        resetVideo();
        var text = (status === 403)
            ? "Seu acesso foi revogado ou expirou. Volte para a MeuTV e peça um novo código."
            : "Sessão expirada. Volte para a MeuTV e abra o canal novamente.";
        setSub(status === 403 ? "Acesso encerrado" : "Sessão expirada");
        showMsg(text, "Voltar para MeuTV", goBackToMeuTv);
    }

    function sendHeartbeat(force) {
        if (!st.token || st.dead || st.released) return;
        if (st.hbInFlight && !force) return;
        st.hbInFlight = true;
        postJson("/api/iptv/lease/heartbeat", heartbeatPayload(), function(status, txt) {
            st.hbInFlight = false;
            if (status === 403) {
                stopForExpired(403);
                return;
            }
            if (status === 404) {
                if (!st.started) stopForExpired(404);
                return;
            }
            if (status === 200) {
                var data = parseResponse(txt);
                if (data && data.ok === false && !st.started) {
                    stopForExpired(404);
                }
            }
        });
    }

    function startHeartbeat() {
        clearHeartbeat();
        var intervalSec = 5;
        if (st.data && st.data.heartbeat_interval) {
            var parsed = parseInt(st.data.heartbeat_interval, 10);
            if (parsed >= 2 && parsed <= 60) intervalSec = parsed;
        }
        st.hbTimer = setInterval(function() {
            sendHeartbeat(false);
        }, intervalSec * 1000);
    }

    function applyStartSeek() {
        if (!video || st.seekApplied) return;
        if (!(st.startSec > 0.5)) return;
        if (!st.isVod) return;
        if (video.readyState < 1) return;
        // On the proxy fallback, remuxed VOD URLs already carry ?start= and
        // their timeline begins at 0; only native passthrough VOD should seek
        // in place (matches the SPA's directSeekOffset/pendingNativeSeek split).
        if (st.usingProxy && !(st.data && st.data.proxy_native_vod)) return;
        var target = st.startSec;
        try {
            var dur = video.duration;
            if (isFinite(dur) && dur > 1) {
                target = Math.min(target, Math.max(0, dur - 1));
            }
            video.currentTime = target;
            st.seekApplied = true;
        } catch (e) {}
    }

    function currentPosition() {
        try {
            if (video && isFinite(video.currentTime) && video.currentTime > 0) return video.currentTime;
        } catch (e) {}
        return st.startSec || 0;
    }

    function updateBadge() {
        setBadge(st.usingProxy ? "MeuTV • PROXY" : "MeuTV • DIRETO");
    }

    function showProxyError() {
        setSub("Erro no proxy");
        showReloadError("Não foi possível carregar o vídeo pelo proxy. Verifique a conexão e tente novamente.");
    }

    function showDirectWatchdog(attempt, mode, idx, total) {
        clearWatchdog();
        var waitMs = !st.isVod ? (idx > 0 ? 5000 : 7000) : 10000;
        st.watchdogTimer = setTimeout(function() {
            st.watchdogTimer = null;
            if (attempt !== st.attempt || st.usingProxy || st.forcingProxy) return;
            if (st.started) return;
            var v = video;
            if (!v) return;
            if (st.playGateShown && v.paused) return;
            if (isFinite(v.currentTime) && v.currentTime > 0.15) return;
            directFailed("watchdog_" + mode + "_" + idx + "_" + total);
        }, waitMs);
    }

    function bufferedAhead(v) {
        if (!v) return 0;
        try {
            var b = v.buffered;
            var ct = v.currentTime || 0;
            if (b && b.length > 0) {
                for (var i = 0; i < b.length; i++) {
                    if (ct >= b.start(i) - 0.5 && ct <= b.end(i)) {
                        return Math.max(0, b.end(i) - ct);
                    }
                }
                return Math.max(0, b.end(b.length - 1) - ct);
            }
        } catch (e) {}
        return 0;
    }

    function directFailed(reason) {
        if (st.usingProxy || st.forcingProxy || st.dead) return;
        if (reason === "mixed_content" && String(window.location.protocol || "") === "https:") {
            try {
                if (typeof localStorage !== "undefined" && localStorage.setItem) {
                    localStorage.setItem("meutv_play_https_upgraded", String(nowMs()));
                }
            } catch (e) {}
        }
        if (st.isVod && st.started) {
            var pos = currentPosition();
            if (pos > 3) st.startSec = pos;
        }
        st.attempt++;
        clearWatchdog();
        destroyEngine();
        var nextIdx = st.sourceIdx + 1;
        if (nextIdx < st.sources.length) {
            trySource(nextIdx);
            return;
        }
        fallbackToProxy(reason || "sources_failed");
    }

    function fallbackToProxy(reason) {
        if (st.usingProxy || st.forcingProxy || st.dead) return;
        st.forcingProxy = true;
        if (st.isVod && st.started) {
            var pos = currentPosition();
            if (pos > 3) st.startSec = pos;
        }
        st.usingProxy = true;
        st.attempt++;
        clearWatchdog();
        destroyEngine();
        resetVideo();
        var proxyUrl = (st.data && st.data.proxy_url) || "";
        if (!proxyUrl) {
            setSub("Erro ao abrir");
            showReloadError("Não foi possível abrir o vídeo. Volte para a MeuTV e tente novamente.");
            return;
        }
        setSub("Conectando via proxy...");
        updateBadge();
        try {
            video.src = proxyUrl;
            video.load();
            tryPlay();
        } catch (e) {
            showProxyError();
            return;
        }
        sendHeartbeat(false);
        setSub((st.data && st.data.group) ? (st.data.group + " • via proxy") : "Reproduzindo via proxy");
    }

    function trySource(idx) {
        if (st.usingProxy || st.dead) return;
        if (!st.sources || idx >= st.sources.length) {
            fallbackToProxy("no_sources");
            return;
        }
        var src = st.sources[idx] || {};
        var mode = String(src.mode || "").toLowerCase();
        var url = String(src.url || "");
        if (!url) {
            st.sourceIdx = idx;
            directFailed("empty_source");
            return;
        }
        if (String(window.location.protocol || "") === "https:" && url.toLowerCase().indexOf("http://") === 0) {
            st.sourceIdx = idx;
            directFailed("mixed_content");
            return;
        }
        st.sourceIdx = idx;
        st.attempt++;
        var attempt = st.attempt;
        clearWatchdog();
        destroyEngine();
        resetVideo();
        updateBadge();
        var total = st.sources.length;
        setSub("Conectando direto (" + (idx + 1) + "/" + total + ")...");
        var fail = function(reason) {
            if (attempt !== st.attempt || st.usingProxy || st.dead) return;
            directFailed(reason);
        };
        if (mode === "native") {
            try {
                video.src = url;
                video.load();
                tryPlay();
            } catch (e) {
                fail("native_error");
                return;
            }
            showDirectWatchdog(attempt, mode, idx, total);
            return;
        }
        if (mode === "hls") {
            var HlsCtor = window.Hls;
            if (HlsCtor && typeof HlsCtor.isSupported === "function" && HlsCtor.isSupported()) {
                try {
                    var hls = new HlsCtor({
                        enableWorker: true,
                        lowLatencyMode: false,
                        maxBufferLength: 35,
                        maxMaxBufferLength: 60,
                        backBufferLength: 20,
                        manifestLoadingMaxRetry: 3,
                        levelLoadingMaxRetry: 3,
                        fragLoadingMaxRetry: 5,
                        fragLoadingRetryDelay: 700
                    });
                    var lastHlsRecoverTs = 0;
                    st.engine = { kind: "hls", inst: hls };
                    st.engineKind = "hls";
                    hls.on(HlsCtor.Events.ERROR, function(evt, data) {
                        if (!data || !data.fatal) return;
                        var now = nowMs();
                        if (st.started && (now - lastHlsRecoverTs) > 15000 && HlsCtor.ErrorTypes) {
                            if (data.type === HlsCtor.ErrorTypes.MEDIA_ERROR && typeof hls.recoverMediaError === "function") {
                                lastHlsRecoverTs = now;
                                try { hls.recoverMediaError(); return; } catch (er1) {}
                            }
                            if (data.type === HlsCtor.ErrorTypes.NETWORK_ERROR && typeof hls.startLoad === "function") {
                                lastHlsRecoverTs = now;
                                try { hls.startLoad(); return; } catch (er2) {}
                            }
                        }
                        fail("hls_" + (data.type || "error"));
                    });
                    hls.on(HlsCtor.Events.MANIFEST_PARSED, function() {
                        if (attempt !== st.attempt) return;
                        tryPlay();
                    });
                    hls.loadSource(url);
                    hls.attachMedia(video);
                    showDirectWatchdog(attempt, mode, idx, total);
                } catch (eh) {
                    fail("hls_init");
                }
                return;
            }
            var canNativeHls = false;
            try {
                canNativeHls = !!(video && video.canPlayType &&
                    (video.canPlayType("application/vnd.apple.mpegurl") || video.canPlayType("application/x-mpegurl")));
            } catch (ec) {}
            if (!canNativeHls) {
                fail("hls_unsupported");
                return;
            }
            try {
                video.src = url;
                video.load();
                tryPlay();
            } catch (eh2) {
                fail("hls_native_error");
                return;
            }
            showDirectWatchdog(attempt, mode, idx, total);
            return;
        }
        if (mode === "mpegts") {
            var M = window.mpegts;
            if (!M || typeof M.createPlayer !== "function" || (typeof M.isSupported === "function" && !M.isSupported())) {
                fail("mpegts_unsupported");
                return;
            }
            try {
                var player = M.createPlayer({
                    type: "mpegts",
                    isLive: !st.isVod,
                    url: url,
                    cors: true,
                    hasAudio: true,
                    hasVideo: true
                }, {
                    enableWorker: false,
                    lazyLoad: false,
                    autoCleanupSourceBuffer: true
                });
                st.engine = { kind: "mpegts", inst: player };
                st.engineKind = "mpegts";
                player.on(M.Events.ERROR, function(errType, errDetail) {
                    fail("mpegts_" + errType + "_" + errDetail);
                });
                player.attachMediaElement(video);
                player.load();
                var startMpegtsPlay = function() {
                    if (typeof player.play === "function") {
                        try {
                            var mp = player.play();
                            if (mp && typeof mp.catch === "function") mp.catch(function() {});
                        } catch (emp) {}
                    }
                    tryPlay();
                };
                if (!st.isVod) {
                    var prebufStart = nowMs();
                    var stepLivePrebuf = function() {
                        st.prebufTimer = null;
                        if (attempt !== st.attempt || st.usingProxy || st.forcingProxy || st.dead) return;
                        var ahead = bufferedAhead(video);
                        var ready = (video && video.readyState) ? video.readyState : 0;
                        var elapsed = nowMs() - prebufStart;
                        if ((ahead >= 2.2 && ready >= 2) || (elapsed >= 2800 && ahead > 0.1 && ready >= 2) || elapsed >= 4500) {
                            startMpegtsPlay();
                            return;
                        }
                        st.prebufTimer = setTimeout(stepLivePrebuf, 100);
                    };
                    stepLivePrebuf();
                } else {
                    startMpegtsPlay();
                }
            } catch (em) {
                fail("mpegts_init");
                return;
            }
            showDirectWatchdog(attempt, mode, idx, total);
            return;
        }
        fail("mode_" + mode);
    }

    function beginPlayback(data) {
        st.data = data || {};
        st.sources = (data && data.sources) || [];
        st.isVod = !!(data && data.is_vod);
        st.startSec = Number((data && data.start_sec) || 0);
        if (!isFinite(st.startSec) || st.startSec < 0) st.startSec = 0;
        st.started = false;
        st.seekApplied = false;
        st.lastPos = -1;
        st.lastAdvanceTs = nowMs();
        st.usingProxy = false;
        st.forcingProxy = false;
        st.dead = false;
        st.released = false;
        setTitle((data && (data.title || data.name)) || "MeuTV");
        setBadge("MeuTV");
        showTop();
        updateBadge();
        startHeartbeat();
        if (st.sources.length > 0) {
            trySource(0);
        } else {
            fallbackToProxy("no_sources");
        }
    }

    function openLease() {
        if (st.openAttempts >= 3) {
            setSub("Sem conexão");
            showReloadError("Não foi possível conectar ao servidor da MeuTV. Verifique sua internet e tente novamente.");
            return;
        }
        st.openAttempts++;
        setSub(st.openAttempts > 1 ? ("Reconectando (" + st.openAttempts + "/3)...") : "Conectando...");
        postJson("/api/iptv/lease/open", { lease_token: st.token }, function(status, txt) {
            if (status === 404) {
                st.dead = true;
                setSub("Sessão expirada");
                showMsg("Sessão expirada. Volte para a MeuTV e abra o canal novamente.", "Voltar para MeuTV", goBackToMeuTv);
                return;
            }
            if (status === 403) {
                st.dead = true;
                setSub("Acesso encerrado");
                showMsg("Seu acesso foi revogado ou expirou. Volte para a MeuTV.", "Voltar para MeuTV", goBackToMeuTv);
                return;
            }
            var data = parseResponse(txt);
            if (status === 200 && data && data.ok) {
                beginPlayback(data);
                return;
            }
            if (status === 0 || status >= 500) {
                setTimeout(openLease, 1500);
                return;
            }
            setSub("Erro ao abrir");
            showReloadError("Não foi possível abrir o canal. Volte para a MeuTV e tente novamente.");
        });
    }

    function onVideoError() {
        if (st.resetting) return;
        if (nowMs() < st.resetUntilTs) return;
        if (!st.data || st.dead) return;
        if (st.usingProxy) {
            showProxyError();
            return;
        }
        directFailed("video_error");
    }

    function onVideoEnded() {
        if (!st.data || st.dead) return;
        if (st.usingProxy) {
            if (st.isVod) {
                releaseLease(false);
                setSub("Fim do vídeo");
                showMsg("Fim da reprodução.", "Voltar", function() {
                    try { window.history.back(); } catch (e) { window.location.reload(); }
                });
            } else {
                showReloadError("Transmissão encerrada. Toque para tentar novamente.", "Reconectar");
            }
            return;
        }
        if (st.isVod) {
            releaseLease(false);
            setSub("Fim do vídeo");
            showMsg("Fim da reprodução.", "", null);
            return;
        }
        directFailed("ended_live");
    }

    function onVideoPlaying() {
        st.started = true;
        clearWatchdog();
        st.lastPos = currentPosition();
        st.lastAdvanceTs = nowMs();
        hideMsg();
        showTop();
        var grp = (st.data && st.data.group) || "";
        var q = (st.data && st.data.quality) || "";
        var parts = [];
        if (grp) parts.push(grp);
        if (q) parts.push(q);
        if (st.usingProxy) parts.push("via proxy");
        setSub(parts.length ? parts.join(" • ") : (st.data && st.data.name) || "Reproduzindo");
    }

    function onVideoLoadedMeta() {
        clearWatchdog();
        applyStartSeek();
    }

    function bindVideo() {
        if (!video) return;
        video.addEventListener("loadedmetadata", onVideoLoadedMeta);
        video.addEventListener("canplay", function() { clearWatchdog(); });
        video.addEventListener("playing", onVideoPlaying);
        video.addEventListener("error", onVideoError);
        video.addEventListener("ended", onVideoEnded);
        video.addEventListener("pause", function() {
            if (st.data && !st.dead && !st.released) sendHeartbeat(true);
        });
        video.addEventListener("play", function() {
            if (st.data && !st.dead && !st.released) sendHeartbeat(true);
        });
        video.addEventListener("seeked", function() {
            st.seekApplied = true;
            if (st.data && !st.dead && !st.released) sendHeartbeat(true);
        });
    }

    function startStallMonitor() {
        setInterval(function() {
            if (!st.data || st.dead || st.released || !video) return;
            if (video.paused || video.ended) {
                st.lastPos = currentPosition();
                st.lastAdvanceTs = nowMs();
                return;
            }
            var pos = currentPosition();
            if (Math.abs(pos - st.lastPos) > 0.15) {
                st.lastPos = pos;
                st.lastAdvanceTs = nowMs();
                return;
            }
            if (st.usingProxy || !st.started) return;
            if ((nowMs() - st.lastAdvanceTs) > 22000) {
                st.lastAdvanceTs = nowMs();
                directFailed("stall");
            }
        }, 5000);
    }

    function init() {
        st.token = extractToken();
        if (backBtn) backBtn.onclick = goBackToMeuTv;
        bindVideo();
        document.addEventListener("mousemove", showTop);
        document.addEventListener("touchstart", showTop);
        window.addEventListener("pagehide", function(ev) {
            if (ev && ev.persisted) return;
            if (!st.dead) releaseLease(true);
        });
        window.addEventListener("beforeunload", function() {
            if (!st.dead) releaseLease(true);
        });
        if (!st.token) {
            setSub("Link inválido");
            showMsg("Link inválido ou sessão expirada. Abra o canal novamente pela MeuTV.", "Voltar para MeuTV", goBackToMeuTv);
            return;
        }
        startStallMonitor();
        openLease();
    }

    init();
})();
