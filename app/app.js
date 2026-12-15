/* MeuTV - App Unificado Samsung Orsay (Strict ES5 for Maple2012 / WebKit 537) */

var PROXY_URL = "http://192.168.100.217:7833";
var LOG_URL = "http://192.168.100.217:7833/log";
var DEFAULT_PROXY_URL = PROXY_URL;
var DEFAULT_LOG_URL = LOG_URL;
var IS_WEB_PREVIEW = (typeof window !== "undefined" && window.location && window.location.protocol && window.location.protocol.indexOf("http") === 0);

/* Optional ?proxy=http://host:port override (web preview / testing). */
var PREVIEW_PROXY = "";
try {
    var _previewQs = String((typeof window !== "undefined" && window.location && window.location.search) || "");
    var _previewPm = _previewQs.match(/[?&]proxy=([^&]+)/);
    if (_previewPm && _previewPm[1]) {
        PREVIEW_PROXY = decodeURIComponent(_previewPm[1]).replace(/\/+$/, "");
        if (PREVIEW_PROXY.indexOf("http") === 0) {
            PROXY_URL = PREVIEW_PROXY;
            LOG_URL = PREVIEW_PROXY + "/log";
        } else {
            PREVIEW_PROXY = "";
        }
    }
} catch (_previewErr) {}
if (IS_WEB_PREVIEW && !PREVIEW_PROXY && window.location) {
    var _localHost = String(window.location.hostname || "");
    if (_localHost === "localhost" || _localHost === "127.0.0.1") {
        PREVIEW_PROXY = window.location.protocol + "//" + _localHost + ":7833";
        PROXY_URL = PREVIEW_PROXY;
        LOG_URL = PREVIEW_PROXY + "/log";
    }
}

function readPrefKey(key) {
    try {
        if (typeof localStorage !== "undefined" && localStorage && localStorage.getItem) {
            var v = localStorage.getItem(key);
            if (v) return String(v);
        }
    } catch (e1) {}
    try {
        if (typeof curWidget !== "undefined" && curWidget && curWidget.preferenceForKey) {
            var wv = curWidget.preferenceForKey(key);
            if (wv) return String(wv);
        }
    } catch (e2) {}
    return "";
}

function writePrefKey(key, val) {
    try {
        if (typeof localStorage !== "undefined" && localStorage && localStorage.setItem) {
            localStorage.setItem(key, String(val));
        }
    } catch (e1) {}
    try {
        if (typeof curWidget !== "undefined" && curWidget && curWidget.setPreference) {
            curWidget.setPreference(key, String(val));
        }
    } catch (e2) {}
}

function extractProxyHost(url) {
    if (!url) return "";
    var m = String(url).match(/^https?:\/\/([^:\/]+)/i);
    return m ? m[1] : "";
}

function extractSubnetPrefix(url) {
    var host = extractProxyHost(url);
    var m = host.match(/^(\d{1,3}\.\d{1,3}\.\d{1,3})\.\d{1,3}$/);
    return m ? (m[1] + ".") : "";
}

function parseHealthPayload(txt) {
    if (!txt) return false;
    try {
        var d = JSON.parse(txt);
        return !!(d && d.status === "ok" && (d.service === "meutv-proxy" || typeof d.active_stream_count === "number"));
    } catch (e) {
        return false;
    }
}

var widgetAPI = null;
var tvKey = null;
var pluginAPI = null;

function logToPC(msg) {
    try {
        var img = new Image();
        img.src = LOG_URL + "?m=" + encodeURIComponent(String(msg)) + "&t=" + (new Date().getTime());
    } catch (e) {}
}

window.onerror = function(msg, url, line) {
    logToPC("JS_ERR=" + msg + " L" + line);
};

try {
    if (typeof Common !== "undefined" && Common.API) {
        if (Common.API.Widget) widgetAPI = new Common.API.Widget();
        if (Common.API.TVKeyValue) tvKey = new Common.API.TVKeyValue();
        if (Common.API.Plugin) pluginAPI = new Common.API.Plugin();
    }
} catch (apiErr) {}

var Main = {
    view: "browse",           // "browse" | "player"
    focusZone: "tabs",        // "tabs" | "search" | "filters" | "grid"
    activeTab: 0,             // 0=YouTube, 1=IPTV, 2=Arquivos PC
    tabFocusIdx: 0,
    tabQueries: ["", "", ""],
    searchFocusIdx: 0,        // 0=input, 1=Apagar, 2=Buscar, 3=Limpar, 4=Atualizar
    filterFocusIdx: 0,        // Index in iptvCategories pill strip
    iptvCatScrollStart: 0,
    usbTypedInSearch: false,
    audioPlugin: null,
    swVolume: 1.0,
    volToastTimer: null,
    items: [],
    cardIdx: 0,
    pageSize: 6,
    currentPage: -1,
    ytMoreQueries: [],
    ytMoreIdx: 0,
    ytMoreLoading: false,
    ytMoreExhausted: true,
    currentEmptyMsg: "Nenhum item encontrado.",
    activeTabXhr: null,
    activeTabSeq: 0,
    videoEl: null,
    pollTimer: null,
    pollSeq: 0,
    osdTimer: null,
    isPlaying: false,
    isPaused: false,
    streamEnded: false,
    currentStreamUrl: "",
    currentStreamTitle: "",
    currentStreamBadge: "VIDEO",
    liveRetryCount: 0,
    liveRetryTimer: null,
    activeCastKey: "",
    dismissedCastKey: "",
    castStopPending: false,
    castStopTimer: null,
    castMode: false,
    iptvCategories: ["Todas"],
    iptvCatIdx: 0,
    iptvQualities: ["Todas", "1080p", "720p", "480p", "SD", "estaveis"],
    iptvQualIdx: 0,
    iptvFavoritesCount: 0,
    hideUnstable: false,
    knownIptvVersion: 0,
    pendingUpdate: false,
    currentChannelMeta: null,
    offlinePromptOpen: false,
    playStartTs: 0,
    hasStartedPlaying: false,
    stallCount: 0,
    reportedOk: false,
    reportedSlow: false,
    lastProxyStats: null,
    proxyOnline: false,
    isDiscovering: false,
    lastDiscoveryTs: 0,
    pollFailCount: 0,
    ytHistory: [],
    ytHistoryIdx: 0,
    sideMenuOpen: false,
    sideMenuIdx: 0,
    sideMenuTimer: null,
    playOrigin: "home",
    osdFocusRow: "bottom",
    osdFocusIdx: 1,
    epgGuideOpen: false,
    epgGuideBtnIdx: 0,
    epgGuideScroll: 0,
    trayFocusArea: "cards",
    trayRowOffset: 0,
    traySections: [],
    traySectionIdx: 0,
    traySearchQuery: "",
    trayPaginated: {},
    trayQueryCache: {},
    trayIptvCatCache: {},
    trayFeedItems: null,
    trayLoading: false,
    kbTarget: "global",
    evtSource: null,
    relatedItems: [],
    relatedForKey: "",
    relatedLoading: false,
    relatedExhausted: false,
    activeCastItem: null,
    castHistory: [],
    castSeekOffset: 0,
    castDuration: 0,
    pendingSeekTarget: null,
    seekDebounceTimer: null,
    pendingDirectSeek: null,
    directSeekTimer: null,
    directSeekOffset: 0,
    mediaDuration: 0,
    lastResumeSaveTs: 0,
    vodEndedOnce: false,
    vodResumeAt: null,
    fallbackIdx: 0,
    switchingFallback: false,
    castHasNext: false,
    castQueueCount: 0,
    castQueueIndex: -1,
    castQueueItems: [],
    castPlayPending: false,
    castPlayPendingTs: 0,
    kbOpen: false,
    kbText: "",
    kbRow: 3,
    kbCol: 0,
    kbRows: [
        ["APAGAR", "BUSCAR", "LIMPAR"],
        ["CAZETV", "PODPAH", "FUTEBOL", "NOTICIAS", "FILMES", "MUSICA"],
        ["1", "2", "3", "4", "5", "6", "7", "8", "9", "0"],
        ["Q", "W", "E", "R", "T", "Y", "U", "I", "O", "P"],
        ["A", "S", "D", "F", "G", "H", "J", "K", "L", "-"],
        ["Z", "X", "C", "V", "B", "N", "M", "ESPACO"]
    ],

    onLoad: function() {
        this.videoEl = document.getElementById("videoPlayer");
        this.initAudio();
        this.bindVideoEvents();
        this.registerKeys();
        try {
            if (pluginAPI && pluginAPI.SetBannerState) {
                pluginAPI.SetBannerState(1);
            }
        } catch (eb) {}
        document.onkeydown = function(e) { return Main.onKeyDown(e || window.event); };

        try {
            if (typeof curWidget !== "undefined" && curWidget && curWidget.setPreference) {
                curWidget.setPreference("ready", "true");
            }
        } catch (e1) {}
        try {
            if (widgetAPI && widgetAPI.sendReadyEvent) {
                widgetAPI.sendReadyEvent();
            }
        } catch (e2) {}

        this.focusAnchor();
        this.loadLocalYtHistory();
        this.updateFocusUI();
        this.updateRemoteHint();

        var self = this;
        this.resolveProxy(true, function(found) {
            if (found) {
                logToPC("meutv_v2_onload proxy=" + PROXY_URL);
                self.syncYtHistoryFromServer();
                if (typeof UI !== "undefined" && UI.onProxyReady) {
                    UI.onProxyReady(true);
                } else {
                    var tabIdx = self.activeTab;
                    var initQ = (self.tabQueries && self.tabQueries[tabIdx]) ? self.tabQueries[tabIdx] : "";
                    self.loadTab(tabIdx, initQ);
                }
                self.initEventStream();
            } else if (typeof UI !== "undefined" && UI.onProxyReady) {
                UI.onProxyReady(false);
            } else {
                self.setStatusText("YouTube - Desconectado", "Proxy offline");
                self.setItems([], "Servidor MeuTV (:7833) nao encontrado na rede. Confira se o Zenfone/PC esta ligado e clique em Atualizar.");
            }
            self.pollStatus();
        });
    },

    initEventStream: function() {
        if (typeof EventSource === "undefined") return;
        try {
            if (String((window.location && window.location.search) || "").indexOf("noevents=1") !== -1) return;
        } catch (eev) {}
        var self = this;
        try {
            if (this.evtSource) {
                try { this.evtSource.close(); } catch (ec) {}
            }
            this.evtSource = new EventSource(PROXY_URL + "/api/iptv/events");
            this.evtSource.addEventListener("hello", function(ev) {
                try {
                    var info = JSON.parse(ev.data || "{}");
                    if (self.knownIptvVersion === 0 && info.iptv_version) {
                        self.knownIptvVersion = info.iptv_version;
                    }
                } catch (eh) {}
            });
            this.evtSource.addEventListener("iptv_update", function(ev) {
                try {
                    var payload = JSON.parse(ev.data || "{}");
                    if (payload.iptv_version && payload.iptv_version > self.knownIptvVersion) {
                        self.pendingUpdate = true;
                        self.showVolToast(payload.iptv_event || "Lista IPTV atualizada no PC!");
                    }
                } catch (ep) {}
            });
        } catch (e) {}
    },

    onUnload: function() {
        if (this.evtSource) {
            try { this.evtSource.close(); } catch (e) {}
            this.evtSource = null;
        }
        this.stopPlayback(false);
    },

    focusAnchor: function() {
        var inp = document.getElementById("searchInput");
        if (inp && inp.blur) {
            try { inp.blur(); } catch (e) {}
        }
        var a = document.getElementById("keyAnchor");
        if (a && a.focus) {
            try { a.focus(); } catch (e2) {}
        }
    },

    initAudio: function() {
        this.audioPlugin = document.getElementById("pluginObjectAudio");
        var hasAudio = !!(this.audioPlugin && (typeof this.audioPlugin.SetVolumeWithKey === "function" || typeof this.audioPlugin.GetVolume === "function"));
        logToPC("audio_init=" + (hasAudio ? "ok" : "none"));
    },

    showVolToast: function(text) {
        var el = document.getElementById("volToast");
        if (!el) return;
        el.innerHTML = this.esc(text);
        el.style.display = "block";
        if (this.volToastTimer) clearTimeout(this.volToastTimer);
        this.volToastTimer = setTimeout(function() {
            var t = document.getElementById("volToast");
            if (t) t.style.display = "none";
        }, 2000);
    },

    adjustVolume: function(delta) {
        var ap = this.audioPlugin;
        var hwDone = false;
        if (ap && typeof ap.SetVolumeWithKey === "function") {
            try {
                // Orsay PL_AUDIO: 0 = Vol Up, 1 = Vol Down
                ap.SetVolumeWithKey(delta > 0 ? 0 : 1);
                var hwVol = (typeof ap.GetVolume === "function") ? ap.GetVolume() : null;
                if (typeof ap.SetSystemMute === "function" && typeof ap.GetSystemMute === "function") {
                    try { if (ap.GetSystemMute()) ap.SetSystemMute(false); } catch (em) {}
                }
                hwDone = true;
                if (typeof hwVol === "number" && !isNaN(hwVol) && hwVol >= 0) {
                    this.showVolToast("Volume: " + hwVol);
                    logToPC("vol_hw=" + hwVol);
                } else {
                    this.showVolToast(delta > 0 ? "Volume +" : "Volume -");
                    logToPC("vol_hw_step=" + delta);
                }
            } catch (e) {
                hwDone = false;
            }
        }
        if (!hwDone) {
            this.swVolume = Math.max(0, Math.min(1, Math.round((this.swVolume + (delta > 0 ? 0.1 : -0.1)) * 10) / 10));
            if (this.videoEl) {
                try {
                    this.videoEl.muted = false;
                    this.videoEl.volume = this.swVolume;
                } catch (ev) {}
            }
            var pct = Math.round(this.swVolume * 100);
            this.showVolToast("Volume: " + pct + "%");
            logToPC("vol_sw=" + pct);
        }
    },

    toggleMute: function() {
        var ap = this.audioPlugin;
        if (ap && typeof ap.SetSystemMute === "function") {
            try {
                var cur = (typeof ap.GetSystemMute === "function") ? !!ap.GetSystemMute() : false;
                var next = !cur;
                ap.SetSystemMute(next);
                var volTxt = "";
                if (!next && typeof ap.GetVolume === "function") {
                    var v = ap.GetVolume();
                    if (typeof v === "number" && !isNaN(v)) volTxt = ": " + v;
                }
                this.showVolToast(next ? "Mudo" : ("Som" + volTxt));
                logToPC("mute_hw=" + next);
                return;
            } catch (e) {}
        }
        if (this.videoEl) {
            try {
                this.videoEl.muted = !this.videoEl.muted;
                this.showVolToast(this.videoEl.muted ? "Mudo" : ("Volume: " + Math.round((this.videoEl.volume || 1) * 100) + "%"));
                logToPC("mute_sw=" + this.videoEl.muted);
            } catch (ev) {}
        }
    },

    registerKeys: function() {
        if (!pluginAPI || !pluginAPI.registKey) return;
        var keys = [
            4, 5, 7, 8, 11, 13, 27, 32, 37, 38, 39, 40, 45, 46,
            48, 49, 50, 51, 52, 53, 54, 55, 56, 57,
            65, 66, 67, 68, 69, 70, 71, 72, 73, 74, 75, 76, 77,
            78, 79, 80, 81, 82, 83, 84, 85, 86, 87, 88, 89, 90,
            96, 97, 98, 99, 100, 101, 102, 103, 104, 105,
            173, 174, 175, 259, 403, 404, 405, 406,
            412, 413, 415, 417, 427, 428, 447, 448, 449,
            10009, 10182, 10252, 29443
        ];
        if (tvKey) {
            for (var k in tvKey) {
                if (tvKey.hasOwnProperty(k) && typeof tvKey[k] === "number") {
                    keys.push(tvKey[k]);
                }
            }
        }
        var seen = {};
        for (var j = 0; j < keys.length; j++) {
            var code = keys[j];
            if (seen[code]) continue;
            seen[code] = true;
            try { pluginAPI.registKey(code); } catch (err) {}
        }
    },

    esc: function(s) {
        if (!s) return "";
        return String(s)
            .replace(/&/g, "&amp;")
            .replace(/</g, "&lt;")
            .replace(/>/g, "&gt;")
            .replace(/"/g, "&quot;");
    },

    xhrTabGet: function(url, cb) {
        if (this.activeTabXhr) {
            try { this.activeTabXhr.abort(); } catch (ea) {}
            this.activeTabXhr = null;
        }
        var self = this;
        var mySeq = ++this.activeTabSeq;
        var xhr = new XMLHttpRequest();
        this.activeTabXhr = xhr;
        xhr.open("GET", url, true);
        xhr.timeout = 20000;
        xhr.onreadystatechange = function() {
            if (xhr.readyState === 4) {
                if (mySeq !== self.activeTabSeq) return;
                self.activeTabXhr = null;
                cb(xhr.status, xhr.responseText);
            }
        };
        xhr.ontimeout = function() {
            if (mySeq !== self.activeTabSeq) return;
            self.activeTabXhr = null;
            cb(0, "");
        };
        xhr.onerror = function() {
            if (mySeq !== self.activeTabSeq) return;
            self.activeTabXhr = null;
            cb(0, "");
        };
        try { xhr.send(null); } catch (e) {
            if (mySeq === self.activeTabSeq) cb(0, "");
        }
    },

    xhrGet: function(url, cb) {
        var xhr = new XMLHttpRequest();
        xhr.open("GET", url, true);
        xhr.timeout = 25000;
        xhr.onreadystatechange = function() {
            if (xhr.readyState === 4) {
                cb(xhr.status, xhr.responseText);
            }
        };
        xhr.ontimeout = function() { cb(0, ""); };
        xhr.onerror = function() { cb(0, ""); };
        try { xhr.send(null); } catch (e) { cb(0, ""); }
    },

    safeB64: function(str) {
        try {
            if (typeof btoa !== "undefined") return btoa(str);
        } catch (e) {}
        return "";
    },

    xhrPost: function(url, payload, cb) {
        var xhr = new XMLHttpRequest();
        xhr.open("POST", url, true);
        xhr.timeout = 15000;
        xhr.setRequestHeader("Content-Type", "application/json");
        xhr.onreadystatechange = function() {
            if (xhr.readyState === 4 && cb) {
                cb(xhr.status, xhr.responseText);
            }
        };
        xhr.ontimeout = function() { if (cb) cb(0, ""); };
        xhr.onerror = function() { if (cb) cb(0, ""); };
        try { xhr.send(JSON.stringify(payload || {})); } catch (e) { if (cb) cb(0, ""); }
    },

    updateRemoteHint: function() {
        var el = document.getElementById("remoteUrlHint");
        if (el) {
            el.innerHTML = this.esc(PROXY_URL + "/remote");
        }
    },

    setProxyBadge: function(online, customText) {
        var badge = document.getElementById("serverBadge");
        if (!badge) return;
        if (online) {
            badge.className = "server-badge online";
            if (customText) {
                badge.innerHTML = this.esc(customText);
            } else {
                var host = extractProxyHost(PROXY_URL);
                var parts = host.split(".");
                var suffix = (parts.length === 4) ? (" ." + parts[3]) : "";
                badge.innerHTML = "Online" + suffix;
            }
        } else {
            badge.className = "server-badge offline";
            badge.innerHTML = this.esc(customText || "Proxy Offline");
        }
    },

    applyProxyUrl: function(url, persist) {
        var cleanUrl = String(url || "").replace(/\/+$/, "");
        if (!cleanUrl) return;
        var changed = (cleanUrl !== PROXY_URL);
        PROXY_URL = cleanUrl;
        LOG_URL = (cleanUrl === DEFAULT_PROXY_URL && DEFAULT_LOG_URL) ? DEFAULT_LOG_URL : (cleanUrl + "/log");
        this.proxyOnline = true;
        this.pollFailCount = 0;
        this.updateRemoteHint();
        this.setProxyBadge(true, null);
        if (persist) {
            writePrefKey("meutv_proxy_url", cleanUrl);
            writePrefKey("meutv_default_proxy", DEFAULT_PROXY_URL);
        }
        if (changed && this.evtSource) {
            this.initEventStream();
        }
    },

    probeProxyUrl: function(baseUrl, timeoutMs, cb) {
        var xhr = new XMLHttpRequest();
        var done = false;
        var timer = null;
        var cleanUrl = String(baseUrl || "").replace(/\/+$/, "");

        function finish(ok) {
            if (done) return;
            done = true;
            xhr._probeDone = true;
            if (timer) {
                clearTimeout(timer);
                timer = null;
            }
            xhr.onreadystatechange = null;
            xhr.ontimeout = null;
            xhr.onerror = null;
            if (!ok && xhr.readyState !== 4) {
                try { xhr.abort(); } catch (ea) {}
            }
            cb(ok, cleanUrl, xhr);
        }

        try {
            xhr.open("GET", cleanUrl + "/health?_t=" + (new Date().getTime()), true);
            try { xhr.timeout = timeoutMs; } catch (et) {}
            xhr.onreadystatechange = function() {
                if (xhr.readyState === 4) {
                    finish(xhr.status === 200 && parseHealthPayload(xhr.responseText));
                }
            };
            xhr.ontimeout = function() { finish(false); };
            xhr.onerror = function() { finish(false); };
            timer = setTimeout(function() { finish(false); }, timeoutMs + 150);
            xhr.send(null);
        } catch (e) {
            finish(false);
        }
        return xhr;
    },

    buildPreferredCandidates: function() {
        if (PREVIEW_PROXY) {
            // Explicit ?proxy= in the browser preview must never fall back to
            // a saved/production server from localStorage or subnet scan.
            return [PREVIEW_PROXY];
        }
        var saved = readPrefKey("meutv_proxy_url");
        var savedDefault = readPrefKey("meutv_default_proxy");
        var list = [];
        function addUnique(u) {
            var cu = String(u || "").replace(/\/+$/, "");
            if (!cu || cu.indexOf("http") !== 0) return;
            if (list.indexOf(cu) === -1) list.push(cu);
        }
        if (PREVIEW_PROXY) {
            addUnique(PREVIEW_PROXY);
        }
        if (IS_WEB_PREVIEW && window.location && window.location.host) {
            addUnique(window.location.protocol + "//" + window.location.host);
        }
        // If widget build default changed, prefer new DEFAULT_PROXY_URL before stale saved IP.
        if (savedDefault && savedDefault === DEFAULT_PROXY_URL) {
            addUnique(saved);
            addUnique(PROXY_URL);
            addUnique(DEFAULT_PROXY_URL);
        } else {
            addUnique(DEFAULT_PROXY_URL);
            addUnique(PROXY_URL);
            addUnique(saved);
        }
        return list;
    },

    probeCandidatesSequential: function(candidates, idx, cb) {
        if (idx >= candidates.length) {
            cb(false, "");
            return;
        }
        var self = this;
        this.probeProxyUrl(candidates[idx], 1500, function(ok, url) {
            if (ok) {
                cb(true, url);
            } else {
                self.probeCandidatesSequential(candidates, idx + 1, cb);
            }
        });
    },

    scanSubnetForProxy: function(skipHostsMap, cb) {
        var self = this;
        var prefixes = [];
        function addPrefix(u) {
            var p = extractSubnetPrefix(u);
            if (p && prefixes.indexOf(p) === -1) prefixes.push(p);
        }
        addPrefix(DEFAULT_PROXY_URL);
        addPrefix(PROXY_URL);
        addPrefix(readPrefKey("meutv_proxy_url"));
        if (prefixes.length === 0) prefixes.push("192.168.100.");

        var targets = [];
        var pi, octet;
        for (pi = 0; pi < prefixes.length; pi++) {
            var pfx = prefixes[pi];
            for (octet = 2; octet <= 254; octet++) {
                var host = pfx + octet;
                if (!skipHostsMap[host]) targets.push("http://" + host + ":7833");
            }
            if (!skipHostsMap[pfx + "1"]) targets.push("http://" + pfx + "1:7833");
        }

        if (targets.length === 0) {
            cb(false, "");
            return;
        }

        var nextIdx = 0;
        var activeCount = 0;
        var completed = false;
        var inFlight = [];
        var maxWorkers = 18;

        function abortRemaining() {
            var k;
            for (k = 0; k < inFlight.length; k++) {
                var x = inFlight[k];
                if (x) {
                    x.onreadystatechange = null;
                    x.ontimeout = null;
                    x.onerror = null;
                    try { x.abort(); } catch (ea) {}
                }
            }
            inFlight = [];
        }

        function removeInFlight(xhr) {
            var idx = inFlight.indexOf(xhr);
            if (idx !== -1) inFlight.splice(idx, 1);
        }

        function launchNext() {
            if (completed) return;
            while (activeCount < maxWorkers && nextIdx < targets.length && !completed) {
                startOne(targets[nextIdx++]);
            }
            if (activeCount === 0 && nextIdx >= targets.length && !completed) {
                completed = true;
                cb(false, "");
            }
        }

        function startOne(targetUrl) {
            activeCount++;
            var xhrRef = self.probeProxyUrl(targetUrl, 800, function(ok, foundUrl, xhr) {
                activeCount--;
                removeInFlight(xhr);
                if (completed) return;
                if (ok) {
                    completed = true;
                    abortRemaining();
                    cb(true, foundUrl);
                    return;
                }
                launchNext();
            });
            if (xhrRef && !xhrRef._probeDone && !completed) inFlight.push(xhrRef);
        }

        launchNext();
    },

    resolveProxy: function(isBoot, cb) {
        var self = this;
        if (this.isDiscovering) {
            if (cb) cb(this.proxyOnline, PROXY_URL);
            return;
        }
        this.isDiscovering = true;
        this.lastDiscoveryTs = new Date().getTime();

        var candidates = this.buildPreferredCandidates();
        var skipHosts = {};
        var ci;
        for (ci = 0; ci < candidates.length; ci++) {
            var h = extractProxyHost(candidates[ci]);
            if (h) skipHosts[h] = true;
        }

        this.probeCandidatesSequential(candidates, 0, function(ok, winnerUrl) {
            if (ok) {
                self.isDiscovering = false;
                self.applyProxyUrl(winnerUrl, true);
                if (cb) cb(true, winnerUrl);
                return;
            }

            if (PREVIEW_PROXY) {
                self.isDiscovering = false;
                self.proxyOnline = false;
                self.setProxyBadge(false, "Proxy Offline");
                if (cb) cb(false, "");
                return;
            }

            var pfx = extractSubnetPrefix(DEFAULT_PROXY_URL) || extractSubnetPrefix(PROXY_URL) || "192.168.100.";
            self.setProxyBadge(false, "Buscando...");
            if (isBoot) {
                self.setStatusText("Rede local", "Buscando servidor...");
                var grid = document.getElementById("cardsGrid");
                if (grid) {
                    grid.innerHTML = '<div class="empty-msg">Procurando servidor MeuTV na rede (' + self.esc(pfx) + 'x:7833)...</div>';
                }
            }

            self.scanSubnetForProxy(skipHosts, function(scanOk, scannedUrl) {
                self.isDiscovering = false;
                if (scanOk) {
                    self.applyProxyUrl(scannedUrl, true);
                    if (cb) cb(true, scannedUrl);
                } else {
                    self.proxyOnline = false;
                    self.setProxyBadge(false, "Proxy Offline");
                    if (cb) cb(false, "");
                }
            });
        });
    },

    checkHealth: function() {
        var self = this;
        this.xhrGet(PROXY_URL + "/health?_t=" + (new Date().getTime()), function(status, txt) {
            if (status === 200 && parseHealthPayload(txt)) {
                self.applyProxyUrl(PROXY_URL, false);
            } else {
                self.proxyOnline = false;
                self.setProxyBadge(false, "Proxy Offline");
            }
        });
    },

    selectTab: function(idx) {
        var qEl = document.getElementById("searchInput");
        if (qEl && this.tabQueries && this.activeTab >= 0 && this.activeTab < this.tabQueries.length) {
            this.tabQueries[this.activeTab] = qEl.value.replace(/^\s+|\s+$/g, "");
        }
        this.activeTab = idx;
        this.tabFocusIdx = idx;
        var nextQ = (this.tabQueries && this.tabQueries[idx]) ? this.tabQueries[idx] : "";
        if (qEl) qEl.value = nextQ;
        this.usbTypedInSearch = false;
        this.loadTab(idx, nextQ);
        this.updateFocusUI();
    },

    reloadCurrentTab: function() {
        var qEl = document.getElementById("searchInput");
        var q = qEl ? qEl.value.replace(/^\s+|\s+$/g, "") : "";
        if (this.tabQueries && this.activeTab >= 0 && this.activeTab < this.tabQueries.length) {
            this.tabQueries[this.activeTab] = q;
        }
        var self = this;
        if (!this.proxyOnline && !this.isDiscovering) {
            this.resolveProxy(true, function(found) {
                if (found) {
                    self.initEventStream();
                    self.loadTab(self.activeTab, q);
                } else {
                    self.setItems([], "Servidor MeuTV (:7833) nao encontrado na rede. Tente Atualizar novamente.");
                }
            });
            return;
        }
        this.loadTab(this.activeTab, q);
    },

    backspaceSearch: function() {
        var inp = document.getElementById("searchInput");
        if (inp && inp.value && inp.value.length > 0) {
            inp.value = inp.value.substring(0, inp.value.length - 1);
            if (this.tabQueries && this.activeTab >= 0 && this.activeTab < this.tabQueries.length) {
                this.tabQueries[this.activeTab] = inp.value;
            }
        }
        this.updateFocusUI();
    },

    clearSearch: function() {
        var inp = document.getElementById("searchInput");
        var hadText = !!(inp && inp.value && inp.value.length > 0);
        if (inp) inp.value = "";
        if (this.tabQueries && this.activeTab >= 0 && this.activeTab < this.tabQueries.length) {
            this.tabQueries[this.activeTab] = "";
        }
        this.usbTypedInSearch = false;
        this.searchFocusIdx = 0;
        this.updateFocusUI();
        if (hadText && (this.activeTab === 0 || this.activeTab === 1 || this.activeTab === 2)) {
            this.reloadCurrentTab();
        }
    },

    loadLocalYtHistory: function() {
        var raw = readPrefKey("meutv_yt_history");
        if (!raw) return;
        try {
            var arr = JSON.parse(raw);
            if (arr && arr.length) {
                var clean = [];
                for (var i = 0; i < arr.length && clean.length < 12; i++) {
                    var s = String(arr[i] || "").replace(/^\s+|\s+$/g, "");
                    if (s) clean.push(s);
                }
                this.ytHistory = clean;
            }
        } catch (e) {}
    },

    syncYtHistoryFromServer: function() {
        var self = this;
        this.xhrGet(PROXY_URL + "/api/youtube/history?_t=" + (new Date().getTime()), function(st, txt) {
            if (st !== 200) return;
            try {
                var d = JSON.parse(txt);
                var srv = (d && d.history) ? d.history : [];
                if (srv.length > 0) {
                    self.ytHistory = srv.slice(0, 12);
                    writePrefKey("meutv_yt_history", JSON.stringify(self.ytHistory));
                    self.updateFocusUI();
                    if (self.sideMenuOpen) {
                        self.buildTraySections();
                        self.renderSideMenu();
                    }
                } else if (self.ytHistory && self.ytHistory.length > 0) {
                    for (var i = self.ytHistory.length - 1; i >= 0; i--) {
                        self.xhrPost(PROXY_URL + "/api/youtube/history", { query: self.ytHistory[i] });
                    }
                }
            } catch (e) {}
        });
    },

    saveYtSearchTerm: function(term) {
        var clean = String(term || "").replace(/^\s+|\s+$/g, "");
        if (!clean || clean.toLowerCase() === "podcasts futebol noticias brasil") return;
        var low = clean.toLowerCase();
        var next = [clean];
        for (var i = 0; i < this.ytHistory.length && next.length < 12; i++) {
            if (String(this.ytHistory[i] || "").toLowerCase() !== low) {
                next.push(this.ytHistory[i]);
            }
        }
        this.ytHistory = next;
        this.ytHistoryIdx = 0;
        writePrefKey("meutv_yt_history", JSON.stringify(next));
        if (this.proxyOnline) {
            this.xhrPost(PROXY_URL + "/api/youtube/history", { query: clean });
        }
        this.updateFocusUI();
    },

    getVisibleYtHistory: function() {
        var out = [];
        var usedChars = 10;
        for (var i = 0; i < this.ytHistory.length && out.length < 6; i++) {
            var t = String(this.ytHistory[i] || "");
            if (!t) continue;
            var labelLen = Math.min(18, t.length) + 4;
            if (out.length >= 2 && (usedChars + labelLen) > 96) break;
            usedChars += labelLen;
            out.push(t);
        }
        return out;
    },

    selectYtHistoryChip: function(idx) {
        var vis = this.getVisibleYtHistory();
        if (idx < 0 || idx >= vis.length) return;
        var term = vis[idx];
        var inp = document.getElementById("searchInput");
        if (inp) inp.value = term;
        if (this.tabQueries) this.tabQueries[0] = term;
        this.saveYtSearchTerm(term);
        this.focusZone = "grid";
        this.loadTab(0, term);
        this.updateFocusUI();
    },

    submitSearch: function() {
        this.usbTypedInSearch = false;
        this.focusAnchor();
        this.focusZone = "grid";
        if (this.activeTab === 0) {
            var inp = document.getElementById("searchInput");
            var q = inp ? inp.value.replace(/^\s+|\s+$/g, "") : "";
            if (q) this.saveYtSearchTerm(q);
        }
        this.reloadCurrentTab();
    },

    setStatusText: function(title, status) {
        var t = document.getElementById("listTitle");
        var s = document.getElementById("listStatus");
        if (t && title !== null) t.innerHTML = this.esc(title);
        if (s && status !== null) s.innerHTML = this.esc(status);
    },

    mapYtArray: function(arr, markRelated) {
        var mapped = [];
        if (!arr || !arr.length) return mapped;
        for (var i = 0; i < arr.length; i++) {
            var it = arr[i];
            if (!it || !it.url) continue;
            var pub = it.published || "";
            var dur = it.duration || "";
            var chName = it.channel || "YouTube";
            var subParts = [chName];
            if (pub) subParts.push(pub);
            else if (dur) subParts.push(dur);
            mapped.push({
                kind: "cast_video",
                isRelated: !!markRelated,
                videoId: it.videoId || "",
                title: it.title,
                sub: subParts.join(" • "),
                channel: chName,
                duration: dur,
                published: pub,
                watched: !!it.watched,
                thumb: it.thumbnail ? (PROXY_URL + it.thumbnail) : "",
                url: it.url
            });
        }
        return mapped;
    },

    startYtMoreLoading: function(preload, exclude) {
        var queries = [];
        var used = {};
        var skip = String(exclude || "").toLowerCase();
        for (var i = 0; i < this.ytHistory.length && queries.length < 12; i++) {
            var q = String(this.ytHistory[i] || "").replace(/^\s+|\s+$/g, "");
            var key = q.toLowerCase();
            if (!q || used[key] || key === skip) continue;
            used[key] = true;
            queries.push(q);
        }
        var defaults = [
            "videos populares brasil", "novidades brasil", "musica brasileira",
            "noticias hoje", "futebol", "documentarios", "humor brasil",
            "viagens", "tecnologia", "receitas", "curiosidades", "ao vivo agora"
        ];
        for (var d = 0; d < defaults.length && queries.length < 12; d++) {
            var dq = defaults[d];
            if (used[dq]) continue;
            used[dq] = true;
            queries.push(dq);
        }
        this.ytMoreQueries = queries;
        this.ytMoreIdx = 0;
        this.ytMoreExhausted = (queries.length === 0);
        if (preload && queries.length > 0) this.loadNextYtMore();
    },

    loadNextYtMore: function() {
        if (this.activeTab !== 0 || this.ytMoreLoading || this.ytMoreExhausted) return;
        if (this.items.length >= 60) {
            this.ytMoreExhausted = true;
            return;
        }
        if (this.ytMoreIdx >= this.ytMoreQueries.length) {
            this.ytMoreExhausted = true;
            return;
        }
        var self = this;
        var query = this.ytMoreQueries[this.ytMoreIdx++];
        this.ytMoreLoading = true;
        this.notifyYtGrid();
        this.xhrGet(PROXY_URL + "/api/youtube/search?limit=12&q=" + encodeURIComponent(query), function(st, txt) {
            self.ytMoreLoading = false;
            if (self.activeTab !== 0) return;
            if (st === 200) {
                try {
                    var found = self.mapYtArray(JSON.parse(txt), false);
                    var seen = {};
                    for (var i = 0; i < self.items.length; i++) {
                        if (self.items[i].videoId) seen[self.items[i].videoId] = true;
                    }
                    for (var j = 0; j < found.length; j++) {
                        var id = found[j].videoId;
                        if (id && !seen[id] && self.items.length < 60) {
                            seen[id] = true;
                            self.items.push(found[j]);
                        }
                    }
                } catch (e) {}
            }
            if (self.items.length >= 60 || self.ytMoreIdx >= self.ytMoreQueries.length) self.ytMoreExhausted = true;
            self.notifyYtGrid();
        });
    },

    notifyYtGrid: function() {
        if (typeof UI !== "undefined" && UI.renderAppGrid && UI.screen === "app" && this.activeTab === 0) {
            UI.renderAppGrid();
            UI.updateAppGridScroll();
            UI.refreshFocus();
        }
    },

    loadTab: function(tabIdx, query) {
        var self = this;
        var grid = document.getElementById("cardsGrid");
        if (grid) {
            grid.style.top = "0px";
            grid.innerHTML = '<div class="empty-msg">Carregando...</div>';
        }
        this.items = [];
        this.cardIdx = 0;
        this.ytMoreQueries = [];
        this.ytMoreIdx = 0;
        this.ytMoreLoading = false;
        this.ytMoreExhausted = true;

        if (tabIdx === 0) {
            var ytQ = (query || "").replace(/^\s+|\s+$/g, "");
            if (!ytQ) {
                this.setStatusText("Para Voce", "Carregando...");
                this.xhrTabGet(PROXY_URL + "/api/youtube/feed?limit=24", function(st, txt) {
                    if (self.activeTab !== 0) return;
                    if (st === 200) {
                        try {
                            var data = JSON.parse(txt);
                            var arr = data.items || [];
                            self.setStatusText("Para Voce", "");
                            var mapped = self.mapYtArray(arr, false);
                            self.trayFeedItems = self.mapYtArray(arr, true);
                            if (mapped.length > 0) self.startYtMoreLoading(false);
                            self.setItems(mapped, "Nenhum video encontrado.");
                        } catch (e) { self.setItems([], "Erro ao ler recomendacoes."); }
                    } else {
                        self.setItems([], "Erro HTTP " + st + " no proxy :7833");
                    }
                });
                return;
            }
            this.setStatusText("YouTube: " + ytQ, "Buscando...");
            this.xhrTabGet(PROXY_URL + "/api/youtube/search?limit=20&q=" + encodeURIComponent(ytQ), function(st, txt) {
                if (self.activeTab !== 0) return;
                if (st === 200) {
                    try {
                        var arr = JSON.parse(txt);
                        var mappedSearch = self.mapYtArray(arr, false);
                        self.setItems(mappedSearch, "Nenhum video encontrado.");
                        if (mappedSearch.length > 0) self.startYtMoreLoading(false, ytQ);
                    } catch (e) { self.setItems([], "Erro ao ler resposta."); }
                } else {
                    self.setItems([], "Erro HTTP " + st + " no proxy :7833");
                }
            });
        } else if (tabIdx === 1) {
            var selfCats = this;
            Main.xhrGet(PROXY_URL + "/api/iptv/categories?_t=" + new Date().getTime(), function(cst, ctxt) {
                if (cst !== 200) return;
                try {
                    var cd = JSON.parse(ctxt) || {};
                    var raw = cd.categories || [];
                    var names = ["Todas"];
                    for (var ri = 0; ri < raw.length; ri++) names.push(raw[ri].name);
                    selfCats.iptvCategories = names;
                    selfCats.iptvCategoryCounts = raw;
                    if (selfCats.activeTab === 1 && typeof UI !== "undefined" && UI.screen === "app" && UI.app.iptvView !== "cat") {
                        UI.renderApp(true);
                    }
                } catch (eca) {}
            });
            var catName = this.iptvCategories[this.iptvCatIdx] || "Todas";
            var qualName = this.iptvQualities[this.iptvQualIdx] || "Todas";
            var filterUrl = PROXY_URL + "/api/iptv/channels?compact=1&limit=300&q=" + encodeURIComponent(query || "");
            if (catName !== "Todas") filterUrl += "&cat=" + encodeURIComponent(catName);
            if (qualName !== "Todas") filterUrl += "&qual=" + encodeURIComponent(qualName);
            if (this.hideUnstable) filterUrl += "&hide_unstable=1";

            var cleanCatTitle = catName.replace(/\s*-\s*$/, "");
            var titleIptv = query ? ('IPTV: "' + query + '"') : ("IPTV: " + cleanCatTitle);
            if (qualName !== "Todas") titleIptv += " (" + qualName + ")";
            this.setStatusText(titleIptv, "Carregando canais...");
            this.xhrTabGet(filterUrl, function(st, txt) {
                if (self.activeTab !== 1) return;
                if (st === 200) {
                    try {
                        var data = JSON.parse(txt);
                        var rawCats = data.categories || [];
                        // Compact responses deliberately omit categories; the
                        // dedicated /categories call owns them. Never reset to
                        // ["Todas"] here or the row grid disappears.
                        if (rawCats.length) {
                            var cats = ["Todas"];
                            for (var ci = 0; ci < rawCats.length; ci++) {
                                cats.push(rawCats[ci].name);
                            }
                            self.iptvCategories = cats;
                            self.iptvCategoryCounts = rawCats;
                            var selPos = cats.indexOf(catName);
                            self.iptvCatIdx = (selPos !== -1) ? selPos : 0;
                            if (self.focusZone !== "filters") {
                                self.filterFocusIdx = self.iptvCatIdx;
                            } else if (self.filterFocusIdx >= cats.length) {
                                self.filterFocusIdx = 0;
                            }
                        }
                        if (typeof data.favorites_count === "number") {
                            self.iptvFavoritesCount = data.favorites_count;
                        }

                        var stats = data.stats || {};
                        if (stats.iptv_version) {
                            self.knownIptvVersion = stats.iptv_version;
                            self.pendingUpdate = false;
                        }

                        var mapped = self.mapIptvArray(data.channels || []);
                        var emptyIptvMsg = query
                            ? ('Nenhum canal para "' + query + '". Clique em Limpar na barra acima.')
                            : ((catName === "Favoritos")
                                ? "Nenhum favorito ainda. Assista um canal para ele aparecer aqui."
                                : ("Nenhum canal encontrado. Adicione listas em " + PROXY_URL + "/remote"));
                        self.updateFocusUI();
                        self.setItems(mapped, emptyIptvMsg);
                    } catch (e) { self.setItems([], "Erro ao ler canais IPTV."); }
                } else {
                    self.setItems([], "Erro HTTP " + st + " ao carregar IPTV.");
                }
            });
        } else if (tabIdx === 2) {
            this.setStatusText("Arquivos PC", "Listando arquivos...");
            this.xhrTabGet(PROXY_URL + "/api/local/list?q=" + encodeURIComponent(query || ""), function(st, txt) {
                if (self.activeTab !== 2) return;
                if (st === 200) {
                    try {
                        var data = JSON.parse(txt);
                        var list = data.files || [];
                        var mapped = [];
                        for (var i = 0; i < list.length; i++) {
                            mapped.push({
                                kind: "direct_ts",
                                source: "files",
                                title: list[i].name,
                                sub: list[i].folder + " • " + list[i].sizeMb + " MB",
                                thumb: "",
                                streamUrl: PROXY_URL + list[i].streamPath
                            });
                        }
                        self.setItems(mapped, "Nenhum video encontrado em Videos/Downloads do PC.");
                    } catch (e) { self.setItems([], "Erro ao listar arquivos locais."); }
                } else {
                    self.setItems([], "Erro HTTP " + st + " ao listar arquivos.");
                }
            });
        }
    },

    mapIptvArray: function(list) {
        var mapped = [];
        for (var i = 0; i < list.length; i++) {
            var ch = list[i];
            var cleanGroup = (ch.group || "IPTV").replace(/\s*-\s*$/, "");
            var subTxt = ch.nextProgram
                ? ("Prox: " + ch.nextProgram)
                : (ch.health === "unstable" ? (cleanGroup + " • LENTO") : cleanGroup);
            var epgLine = "";
            if (ch.nowProgram) {
                epgLine = "Agora" + (ch.nowTimeRange ? (" " + ch.nowTimeRange) : "") + ": " + ch.nowProgram;
            }
            mapped.push({
                kind: "direct_ts",
                source: "iptv",
                isVod: (ch.kind ? ch.kind === "vod" : /\.(mp4|mkv|avi|mov|m4v)(\?|$)/i.test(ch.url || "")),
                id: ch.id || "",
                groupKey: ch.groupKey || "",
                fallbacks: ch.fallbacks || [],
                url: ch.url || "",
                tvgId: ch.tvgId || "",
                title: ch.name,
                group: cleanGroup,
                quality: ch.quality || "Auto",
                health: ch.health || "unknown",
                watchSec: ch.watchSec || 0,
                watchLabel: ch.watchLabel || "",
                nowProgram: ch.nowProgram || "",
                nowTimeRange: ch.nowTimeRange || "",
                nextProgram: ch.nextProgram || "",
                epgProgress: ch.epgProgress || 0,
                epgBadge: epgLine,
                sub: subTxt,
                thumb: (ch.watchSec > 0 && ch.id) ? (PROXY_URL + "/api/iptv/thumb/" + ch.id) : (ch.logo ? (PROXY_URL + ch.logo) : (ch.id ? (PROXY_URL + "/api/iptv/thumb/" + ch.id) : "")),
                fallbackThumb: ch.logo ? (PROXY_URL + ch.logo) : "",
                streamUrl: PROXY_URL + ch.streamPath
            });
        }
        return mapped;
    },

    setItems: function(list, emptyMsg) {
        this.items = list || [];
        this.cardIdx = 0;
        this.currentPage = -1;
        this.currentEmptyMsg = emptyMsg || "Nenhum item encontrado.";
        this.renderGridPage();
    },

    renderGridPage: function() {
        var grid = document.getElementById("cardsGrid");
        if (!grid) return;
        var viewport = document.getElementById("gridViewport");
        if (viewport) viewport.className = (this.activeTab === 1 || (this.activeTab === 0 && this.getVisibleYtHistory().length > 0)) ? "grid-viewport with-filters" : "grid-viewport";
        var filterBar = document.getElementById("iptvFilters");
        var historyBar = document.getElementById("ytHistoryBar");
        if (filterBar) filterBar.style.display = (this.activeTab === 1) ? "block" : "none";
        if (historyBar) historyBar.style.display = (this.activeTab === 0 && this.getVisibleYtHistory().length > 0) ? "block" : "none";

        if (this.activeTab === 0) {
            this.currentPage = 0;
            if (this.items.length === 0) {
                this.setStatusText(null, "");
                grid.style.top = "0px";
                grid.innerHTML = '<div class="empty-msg">' + this.esc(this.currentEmptyMsg) + '</div>';
                this.updateFocusUI();
                return;
            }
            this.setStatusText(null, this.ytMoreLoading ? "Carregando mais..." : "");
            var ytHtml = "";
            var ytCols = 4;
            for (var yi = 0; yi < this.items.length; yi++) {
                var yt = this.items[yi];
                var ytMedia = yt.thumb
                    ? '<img class="card-thumb" src="' + this.esc(yt.thumb) + '" alt="" onerror="this.style.display=\'none\';" />'
                    : '<div class="card-tag">PLAY</div>';
                if (yt.published) ytMedia += '<span class="badge-date">' + this.esc(yt.published) + '</span>';
                if (yt.duration) ytMedia += '<span class="badge-dur">' + this.esc(yt.duration) + '</span>';
                if (yt.watched) ytMedia += '<span class="badge-watched">VISTO</span>';
                if (yi % ytCols === 0) ytHtml += '<div class="yt-row">';
                ytHtml += '<div id="card-' + yi + '" class="card yt-card" onclick="Main.playCard(' + yi + ');">' +
                    '<div class="card-thumb-box">' + ytMedia + '</div>' +
                    '<div class="card-title">' + this.esc(yt.title) + '</div>' +
                    '<div class="card-sub">' + this.esc(yt.sub) + '</div></div>';
                if (yi % ytCols === ytCols - 1 || yi === this.items.length - 1) ytHtml += '</div>';
            }
            if (this.ytMoreLoading) {
                ytHtml += '<div class="yt-row yt-skel-row">';
                for (var sk = 0; sk < 4; sk++) ytHtml += '<div class="yt-skel"></div>';
                ytHtml += '</div><div class="yt-more-indicator">Carregando mais videos...</div>';
            } else if (!this.ytMoreExhausted) {
                ytHtml += '<div class="yt-more-indicator">Continue descendo para carregar mais</div>';
            }
            grid.innerHTML = ytHtml;
            this.updateFocusUI();
            return;
        }

        if (this.items.length === 0) {
            this.currentPage = 0;
            this.setStatusText(null, "0 itens");
            grid.style.top = "0px";
            grid.innerHTML = '<div class="empty-msg">' + this.esc(this.currentEmptyMsg) + '</div>';
            this.updateFocusUI();
            return;
        }

        var page = Math.floor(this.cardIdx / this.pageSize);
        var totalPages = Math.ceil(this.items.length / this.pageSize);
        this.currentPage = page;
        this.setStatusText(null, "Pag " + (page + 1) + "/" + totalPages + " (" + this.items.length + " itens)");

        var start = page * this.pageSize;
        var end = Math.min(this.items.length, start + this.pageSize);
        var html = "";
        for (var i = start; i < end; i++) {
            var it = this.items[i];
            var mediaHtml = it.thumb
                ? '<img class="card-thumb" src="' + this.esc(it.thumb) + '" alt="" onerror="this.style.display=\'none\';" />'
                : '<div class="card-tag">PLAY</div>';
            if (it.published) {
                mediaHtml += '<span class="badge-date">' + this.esc(it.published) + '</span>';
            } else if (it.epgBadge) {
                mediaHtml += '<span class="badge-epg">' + this.esc(it.epgBadge) + '</span>';
            }
            if (it.duration) {
                mediaHtml += '<span class="badge-dur">' + this.esc(it.duration) + '</span>';
            }
            if (it.watchLabel) {
                mediaHtml += '<span class="badge-fav">&#9733; ' + this.esc(it.watchLabel) + '</span>';
            }
            if (it.watched) {
                mediaHtml += '<span class="badge-watched">VISTO</span>';
            }
            html += '<div id="card-' + i + '" class="card" onclick="Main.playCard(' + i + ');">' +
                '<div class="card-thumb-box">' + mediaHtml + '</div>' +
                '<div class="card-title">' + this.esc(it.title) + '</div>' +
                '<div class="card-sub">' + this.esc(it.sub) + '</div>' +
                '</div>';
        }
        grid.style.top = "0px";
        grid.innerHTML = html;
        this.updateFocusUI();
    },

    scrollYtCardIntoView: function() {
        if (this.activeTab !== 0) return;
        var grid = document.getElementById("cardsGrid");
        var card = document.getElementById("card-" + this.cardIdx);
        var vp = document.getElementById("gridViewport");
        if (!grid || !card || !vp) return;
        var row = card.parentNode;
        var rowTop = row.offsetTop;
        var rowBottom = rowTop + row.offsetHeight;
        var viewportTop = -parseInt(grid.style.top || "0", 10);
        var viewportBottom = viewportTop + vp.clientHeight;
        if (rowTop < viewportTop) grid.style.top = (-rowTop) + "px";
        else if (rowBottom > viewportBottom) grid.style.top = (-(rowBottom - vp.clientHeight)) + "px";
    },

    updateFocusUI: function() {
        var browse = document.getElementById("browseView");
        if (browse) browse.className = (this.activeTab === 0) ? "browse-view yt-theme" : "browse-view";
        if (this.activeTab === 0) {
            var yCard;
            for (var yi = 0; yi < this.items.length; yi++) {
                yCard = document.getElementById("card-" + yi);
                if (yCard) yCard.className = (this.focusZone === "grid" && yi === this.cardIdx) ? "card yt-card focused" : "card yt-card";
            }
            this.scrollYtCardIntoView();
        }
        var tab;
        for (var ti = 0; ti < 4; ti++) {
            tab = document.getElementById("tab-" + ti);
            if (!tab) continue;
            var tabCls = "tab tab-" + ti;
            if (ti === this.activeTab) tabCls += " active";
            if (this.focusZone === "tabs" && ti === this.tabFocusIdx) tabCls += " focused";
            tab.className = tabCls;
        }
        var targetPage = this.items.length > 0 ? Math.floor(this.cardIdx / this.pageSize) : 0;
        if (this.activeTab !== 0 && this.items.length > 0 && targetPage !== this.currentPage) {
            this.renderGridPage();
            return;
        }
        var i;
        var inp = document.getElementById("searchInput");
        var bBtn = document.getElementById("backspaceBtn");
        var sBtn = document.getElementById("searchBtn");
        var cBtn = document.getElementById("clearBtn");
        var rBtn = document.getElementById("refreshBtn");
        if (inp) inp.className = (this.focusZone === "search" && this.searchFocusIdx === 0) ? "search-input focused" : "search-input";
        if (bBtn) bBtn.className = (this.focusZone === "search" && this.searchFocusIdx === 1) ? "search-btn focused" : "search-btn";
        if (sBtn) sBtn.className = (this.focusZone === "search" && this.searchFocusIdx === 2) ? "search-btn search-go focused" : "search-btn search-go";
        if (cBtn) cBtn.className = (this.focusZone === "search" && this.searchFocusIdx === 3) ? "search-btn focused" : "search-btn";
        if (rBtn) rBtn.className = (this.focusZone === "search" && this.searchFocusIdx === 4) ? "search-btn focused" : "search-btn";

        var fBar = document.getElementById("iptvFilters");
        var ytBar = document.getElementById("ytHistoryBar");
        var vp = document.getElementById("gridViewport");
        if (fBar && vp) {
            if (this.activeTab === 1) {
                if (ytBar) ytBar.style.display = "none";
                fBar.style.display = "block";
                vp.className = "grid-viewport with-filters";
                this.renderIptvCategoryBar(fBar);
            } else if (this.activeTab === 0 && ytBar) {
                fBar.style.display = "none";
                var visHist = this.getVisibleYtHistory();
                if (visHist.length > 0) {
                    if (this.ytHistoryIdx >= visHist.length) this.ytHistoryIdx = 0;
                    var yHtml = '<span class="yt-hist-lbl">Recentes:</span>';
                    for (var hi = 0; hi < visHist.length; hi++) {
                        var term = visHist[hi];
                        var shortLbl = (term.length > 18) ? (term.substring(0, 16) + "..") : term;
                        var hCls = (this.focusZone === "ytHistory" && this.ytHistoryIdx === hi) ? "filter-chip focused" : "filter-chip";
                        yHtml += '<span class="' + hCls + '" onclick="Main.selectYtHistoryChip(' + hi + ');">' + this.esc(shortLbl) + '</span>';
                    }
                    ytBar.innerHTML = yHtml;
                    ytBar.style.display = "block";
                    vp.className = "grid-viewport with-filters";
                } else {
                    ytBar.style.display = "none";
                    vp.className = "grid-viewport";
                }
            } else {
                fBar.style.display = "none";
                if (ytBar) ytBar.style.display = "none";
                vp.className = "grid-viewport";
            }
        }

        if (this.activeTab === 0) return;
        var pStart = this.currentPage >= 0 ? (this.currentPage * this.pageSize) : 0;
        var pEnd = Math.min(this.items.length, pStart + this.pageSize);
        for (i = pStart; i < pEnd; i++) {
            var c = document.getElementById("card-" + i);
            if (c) {
                c.className = (this.focusZone === "grid" && i === this.cardIdx) ? "card focused" : "card";
            }
        }
    },

    formatCatPillLabel: function(name) {
        var s = String(name || "").replace(/\s*-\s*$/, "").replace(/^\s+|\s+$/g, "");
        if (s.length > 20) s = s.substring(0, 18) + "..";
        return s || "Todas";
    },

    calcCatPillWidth: function(name) {
        var lbl = this.formatCatPillLabel(name);
        if (name === "Favoritos" || name.toLowerCase().indexOf("premiere") !== -1) lbl = "* " + lbl;
        return Math.max(66, (lbl.length * 8) + 32);
    },

    renderIptvCategoryBar: function(fBar) {
        var cats = this.iptvCategories || ["Todas"];
        var total = cats.length;
        if (total === 0) return;

        if (this.filterFocusIdx < 0) this.filterFocusIdx = 0;
        if (this.filterFocusIdx >= total) this.filterFocusIdx = total - 1;
        if (this.iptvCatIdx >= total) this.iptvCatIdx = 0;

        var targetIdx = (this.focusZone === "filters") ? this.filterFocusIdx : this.iptvCatIdx;
        if (this.iptvCatScrollStart < 0) this.iptvCatScrollStart = 0;
        if (this.iptvCatScrollStart >= total) this.iptvCatScrollStart = 0;
        if (targetIdx < this.iptvCatScrollStart) {
            this.iptvCatScrollStart = targetIdx;
        }

        var maxStripPx = 846;
        // Slide window start forward cleanly until focused pill fits inside the 846px line
        while (this.iptvCatScrollStart < targetIdx) {
            var used = 0;
            var fitsTarget = false;
            for (var k = this.iptvCatScrollStart; k < total; k++) {
                var w = this.calcCatPillWidth(cats[k]);
                if (k > this.iptvCatScrollStart && (used + w) > maxStripPx) break;
                used += w;
                if (k === targetIdx) {
                    fitsTarget = true;
                    break;
                }
            }
            if (fitsTarget) break;
            this.iptvCatScrollStart++;
        }

        var visStart = this.iptvCatScrollStart;
        var visEnd = visStart;
        var accW = 0;
        for (var j = visStart; j < total; j++) {
            var pw = this.calcCatPillWidth(cats[j]);
            if (j > visStart && (accW + pw) > maxStripPx) break;
            accW += pw;
            visEnd = j + 1;
        }

        var leftCls = (visStart > 0) ? "cat-arrow" : "cat-arrow dim";
        var rightCls = (visEnd < total) ? "cat-arrow" : "cat-arrow dim";
        var html = '<span class="' + leftCls + '" onclick="Main.scrollIptvCat(-1);">&#9664;</span>';
        for (var ci = visStart; ci < visEnd; ci++) {
            var rawCat = cats[ci];
            var pCls = "cat-pill";
            var isFavPin = (rawCat === "Favoritos" || rawCat.toLowerCase().indexOf("premiere") !== -1);
            if (isFavPin) pCls += " fav-pin";
            if (ci === this.iptvCatIdx) pCls += " active";
            if (this.focusZone === "filters" && ci === this.filterFocusIdx) pCls += " focused";
            var lbl = this.formatCatPillLabel(rawCat);
            var prefix = isFavPin ? "&#9733; " : "";
            html += '<span class="' + pCls + '" onclick="Main.selectIptvCategory(' + ci + ');">' + prefix + this.esc(lbl) + '</span>';
        }
        html += '<span class="' + rightCls + '" onclick="Main.scrollIptvCat(1);">&#9654;</span>';
        fBar.innerHTML = html;
    },

    selectIptvCategory: function(idx) {
        if (!this.iptvCategories || idx < 0 || idx >= this.iptvCategories.length) return;
        this.iptvCatIdx = idx;
        this.filterFocusIdx = idx;
        this.updateFocusUI();
        if (this.activeTab === 1) this.reloadCurrentTab();
    },

    scrollIptvCat: function(dir) {
        var total = this.iptvCategories ? this.iptvCategories.length : 0;
        if (total <= 1) return;
        if (dir < 0) {
            this.iptvCatScrollStart = Math.max(0, this.iptvCatScrollStart - 3);
            this.filterFocusIdx = this.iptvCatScrollStart;
        } else {
            this.iptvCatScrollStart = Math.min(total - 1, this.iptvCatScrollStart + 3);
            this.filterFocusIdx = this.iptvCatScrollStart;
        }
        this.focusZone = "filters";
        this.updateFocusUI();
    },

    cycleCategory: function() {
        if (this.iptvCategories.length <= 1) return;
        this.iptvCatIdx = (this.iptvCatIdx + 1) % this.iptvCategories.length;
        this.filterFocusIdx = this.iptvCatIdx;
        this.updateFocusUI();
        if (this.activeTab === 1) this.reloadCurrentTab();
    },

    cycleQuality: function() {
        this.iptvQualIdx = (this.iptvQualIdx + 1) % this.iptvQualities.length;
        this.updateFocusUI();
        if (this.activeTab === 1) this.reloadCurrentTab();
    },

    toggleHideUnstable: function() {
        this.hideUnstable = !this.hideUnstable;
        this.updateFocusUI();
        if (this.activeTab === 1) this.reloadCurrentTab();
    },

    toggleIptvFavorites: function() {
        var curCat = this.iptvCategories[this.iptvCatIdx] || "Todas";
        if (curCat === "Favoritos") {
            this.iptvCatIdx = 0;
        } else {
            var favIdx = this.iptvCategories.indexOf("Favoritos");
            if (favIdx === -1) {
                this.iptvCategories.splice(1, 0, "Favoritos");
                favIdx = 1;
            }
            this.iptvCatIdx = favIdx;
        }
        this.filterFocusIdx = this.iptvCatIdx;
        this.updateFocusUI();
        if (this.activeTab === 1) this.reloadCurrentTab();
    },

    applyPendingUpdate: function() {
        this.pendingUpdate = false;
        if (this.activeTab !== 1) {
            this.selectTab(1);
        } else {
            this.reloadCurrentTab();
        }
    },

    sendChannelFeedback: function(evtName, kbpsVal, notifyVal) {
        if (!this.currentChannelMeta || !this.currentChannelMeta.url) return;
        this.xhrPost(PROXY_URL + "/api/iptv/feedback", {
            id: this.currentChannelMeta.id || "",
            url: this.currentChannelMeta.url || "",
            name: this.currentChannelMeta.title || "",
            event: evtName,
            kbps: kbpsVal || 0,
            notify: (typeof notifyVal === "boolean") ? notifyVal : true
        });
    },

    markCurrentChannelBad: function() {
        var fbList = (this.currentChannelMeta && this.currentChannelMeta.fallbacks) || [];
        if (this.fallbackIdx < fbList.length && this.playFallback()) return;
        var rmUrl = (this.currentChannelMeta && this.currentChannelMeta.url) ? this.currentChannelMeta.url : "";
        var rmId = (this.currentChannelMeta && this.currentChannelMeta.id) ? this.currentChannelMeta.id : "";
        if (rmUrl) {
            this.sendChannelFeedback("mark_bad", 0, false);
        }
        this.offlinePromptOpen = false;
        this.stopPlayback(true);
        // Remove channel immediately from active browse grid so it vanishes instantly
        if (this.activeTab === 1 && this.items && this.items.length > 0 && (rmId || rmUrl)) {
            var kept = [];
            for (var i = 0; i < this.items.length; i++) {
                var it = this.items[i];
                if ((rmId && it.id === rmId) || (rmUrl && it.url === rmUrl)) continue;
                kept.push(it);
            }
            if (kept.length !== this.items.length) {
                var nextIdx = Math.min(this.cardIdx, Math.max(0, kept.length - 1));
                this.items = kept;
                this.cardIdx = nextIdx;
                this.currentPage = -1;
            }
        }
        this.reloadCurrentTab();
        if (typeof UI !== "undefined") {
            if (UI.app && UI.app.catItems) UI.app.catItems = [];
            UI.refreshFocus();
        }
    },

    playCard: function(idx) {
        var it = this.items[idx];
        if (!it) return;
        this.playOrigin = "app";
        this.cardIdx = idx;
        this.playItemObj(it);
    },

    extractVideoId: function(url) {
        if (!url) return "";
        var m = String(url).match(/[?&]v=([A-Za-z0-9_-]{11})/);
        if (m && m[1]) return m[1];
        var m2 = String(url).match(/youtu\.be\/([A-Za-z0-9_-]{11})/);
        return (m2 && m2[1]) ? m2[1] : "";
    },

    normTitle: function(s) {
        return String(s || "").toLowerCase()
            .replace(/[áàãâä]/g, "a").replace(/[éèêë]/g, "e")
            .replace(/[íìîï]/g, "i").replace(/[óòôõö]/g, "o")
            .replace(/[úùûü]/g, "u").replace(/ç/g, "c")
            .replace(/[^\w\s\u00c0-\u00ff]/g, " ")
            .replace(/\s+/g, " ").replace(/^\s+|\s+$/g, "");
    },

    fetchRelatedFor: function(it, targetKey) {
        var self = this;
        var keyNow = targetKey || ((it.url || "") + "::" + (it.title || ""));
        this.relatedForKey = keyNow;
        this.relatedItems = [];
        this.relatedLoading = false;
        this.relatedExhausted = false;
        this.relatedSeedVid = it.videoId || this.extractVideoId(it.url);
        this.relatedIsMusic = (it.kind === "cast_music");
        var vid = it.videoId || this.extractVideoId(it.url);
        if (!vid && !it.title) return;
        var curTitleNorm = this.normTitle(it.title || "");

        if (it.kind === "cast_music" && vid) {
            this.xhrGet(PROXY_URL + "/api/music/related?limit=15&videoId=" + encodeURIComponent(vid), function(st, txt) {
                if (st === 200) {
                    try {
                        var arr = JSON.parse(txt);
                        var out = [];
                        var seen = {};
                        for (var i = 0; i < arr.length; i++) {
                            var tr = arr[i];
                            if (!tr.videoId || tr.videoId === vid) continue;
                            var tn = self.normTitle(tr.title || "");
                            if (curTitleNorm && tn === curTitleNorm) continue;
                            if (seen[tr.videoId] || (tn && seen["t:" + tn])) continue;
                            seen[tr.videoId] = true;
                            seen["t:" + tn] = true;
                            out.push({
                                kind: "cast_music",
                                isRelated: true,
                                videoId: tr.videoId,
                                title: tr.title,
                                sub: "Recomendado • " + (tr.artist || "Musica"),
                                url: "https://music.youtube.com/watch?v=" + tr.videoId
                            });
                        }
                        self.relatedItems = out;
                        if (self.sideMenuOpen) self.renderSideMenu();
                    } catch (e) {}
                }
            });
        } else {
            var rUrl = PROXY_URL + "/api/youtube/related?limit=15&video_id=" + encodeURIComponent(vid) + "&q=" + encodeURIComponent(it.title || "");
            this.xhrGet(rUrl, function(st, txt) {
                if (st === 200) {
                    try {
                        var arr = JSON.parse(txt);
                        var out = [];
                        var seen = {};
                        for (var i = 0; i < arr.length; i++) {
                            var rv = arr[i];
                            if (!rv.url) continue;
                            if (vid && rv.videoId === vid) continue;
                            var tn = self.normTitle(rv.title || "");
                            if (curTitleNorm && tn === curTitleNorm) continue;
                            if ((rv.videoId && seen[rv.videoId]) || (tn && seen["t:" + tn])) continue;
                            if (rv.videoId) seen[rv.videoId] = true;
                            seen["t:" + tn] = true;
                            var rPub = rv.published || "";
                            var rDur = rv.duration || "";
                            var rCh = rv.channel || "YouTube";
                            var rSub = [rCh];
                            if (rPub) rSub.push(rPub);
                            else if (rDur) rSub.push(rDur);
                            out.push({
                                kind: "cast_video",
                                isRelated: true,
                                videoId: rv.videoId || "",
                                title: rv.title,
                                channel: rCh,
                                duration: rDur,
                                published: rPub,
                                thumb: rv.thumbnail ? (PROXY_URL + rv.thumbnail) : "",
                                sub: rSub.join(" • "),
                                url: rv.url
                            });
                        }
                        self.relatedItems = out;
                        if (self.sideMenuOpen) self.renderSideMenu();
                    } catch (e) {}
                }
            });
        }
    },

    fetchMoreRelated: function() {
        var self = this;
        if (this.relatedLoading || this.relatedExhausted) return;
        var items = this.relatedItems || [];
        var seed = null;
        for (var i = items.length - 1; i >= 0; i--) {
            var v = items[i].videoId || this.extractVideoId(items[i].url);
            if (v) { seed = v; break; }
        }
        if (!seed) { this.relatedExhausted = true; return; }
        this.relatedLoading = true;
        this.renderSideMenu();
        var cb = function(st, txt) {
            self.relatedLoading = false;
            if (st === 200) {
                try {
                    var arr = JSON.parse(txt) || [];
                    var seenVid = {};
                    var seenTitle = {};
                    for (var k = 0; k < self.relatedItems.length; k++) {
                        var ek = self.relatedItems[k];
                        var ev = ek.videoId || self.extractVideoId(ek.url);
                        if (ev) seenVid[ev] = true;
                        var et = self.normTitle(ek.title || "");
                        if (et) seenTitle[et] = true;
                    }
                    var added = 0;
                    for (var j = 0; j < arr.length; j++) {
                        var rv = arr[j];
                        var vid2 = rv.videoId || "";
                        if (!vid2 || seenVid[vid2]) continue;
                        var tn = self.normTitle(rv.title || "");
                        if (tn && seenTitle[tn]) continue;
                        if (self.relatedIsMusic) {
                            self.relatedItems.push({
                                kind: "cast_music",
                                isRelated: true,
                                videoId: vid2,
                                title: rv.title,
                                sub: "Recomendado • " + (rv.artist || "Musica"),
                                url: "https://music.youtube.com/watch?v=" + vid2
                            });
                        } else {
                            var rPub = rv.published || "";
                            var rDur = rv.duration || "";
                            var rCh = rv.channel || "YouTube";
                            var rSub = [rCh];
                            if (rPub) rSub.push(rPub);
                            else if (rDur) rSub.push(rDur);
                            self.relatedItems.push({
                                kind: "cast_video",
                                isRelated: true,
                                videoId: vid2,
                                title: rv.title,
                                channel: rCh,
                                duration: rDur,
                                published: rPub,
                                thumb: rv.thumbnail ? (PROXY_URL + rv.thumbnail) : "",
                                sub: rSub.join(" • "),
                                url: rv.url || ("https://www.youtube.com/watch?v=" + vid2)
                            });
                        }
                        seenVid[vid2] = true;
                        if (tn) seenTitle[tn] = true;
                        added++;
                    }
                    if (added === 0) self.relatedExhausted = true;
                } catch (e) { self.relatedExhausted = true; }
            }
            if (self.sideMenuOpen) self.renderSideMenu();
        };
        if (this.relatedIsMusic) {
            this.xhrGet(PROXY_URL + "/api/music/related?limit=15&videoId=" + encodeURIComponent(seed), cb);
        } else {
            this.xhrGet(PROXY_URL + "/api/youtube/related?limit=15&video_id=" + encodeURIComponent(seed), cb);
        }
    },

    playNextRecommended: function() {
        var self = this;
        if (this.castHasNext) {
            this.showLoadingPanel("FILA", "Carregando proximo da playlist...", "AUTO", "AVANCANDO NA PLAYLIST...");
            this.xhrPost(PROXY_URL + "/next", {}, function() {
                self.pollStatusNow();
            });
            return true;
        }
        var curUrl = this.activeCastItem ? (this.activeCastItem.url || "") : "";
        var curTitleNorm = this.normTitle(this.activeCastItem ? (this.activeCastItem.title || "") : "");
        var histUrl = {};
        var histTitle = {};
        for (var h = 0; h < (this.castHistory || []).length; h++) {
            var hh = this.castHistory[h];
            if (hh && hh.url) histUrl[hh.url] = true;
            if (hh) histTitle[this.normTitle(hh.title || "")] = true;
        }
        while (this.relatedItems && this.relatedItems.length > 0) {
            var nextRec = this.relatedItems.shift();
            if (!nextRec || !nextRec.url) continue;
            if (nextRec.url === curUrl) continue;
            var nt = this.normTitle(nextRec.title || "");
            if (curTitleNorm && nt === curTitleNorm) continue;
            if (histUrl[nextRec.url] || (nt && histTitle[nt])) continue;
            this.playItemObj(nextRec);
            return true;
        }
        if (this.items && this.items.length > 1) {
            var nextIdx = (this.cardIdx + 1) % this.items.length;
            this.playCard(nextIdx);
            return true;
        }
        return false;
    },

    fetchCastQueue: function() {
        var self = this;
        this.xhrGet(PROXY_URL + "/queue?_t=" + (new Date().getTime()), function(st, txt) {
            if (st === 200) {
                try {
                    var qd = JSON.parse(txt);
                    var items = qd.items || [];
                    var mapped = [];
                    for (var i = 0; i < items.length; i++) {
                        mapped.push({
                            kind: (items[i].media_type === "music") ? "cast_music" : "cast_video",
                            isQueue: true,
                            queueIndex: i,
                            title: items[i].title || items[i].url,
                            sub: "Playlist (" + (i + 1) + "/" + items.length + ")",
                            url: items[i].url
                        });
                    }
                    self.castQueueItems = mapped;
                    if (self.sideMenuOpen) self.renderSideMenu();
                } catch (e) {}
            }
        });
    },

    playItemObj: function(it, skipHistoryPush) {
        if (!it) return;
        if (it.kind === "direct_ts") {
            if (this.isPlaying && this.currentStreamUrl && this.isResumableItem(this.currentChannelMeta)) {
                this.saveResumePosition(true);
            }
            var wasCast = this.castMode;
        if (this.activeCastKey) {
            this.dismissedCastKey = this.activeCastKey;
        }
        this.pollSeq++;
        this.castMode = false;
            this.fallbackIdx = 0;
            this.switchingFallback = false;
            this.relatedItems = [];
            this.activeCastItem = null;
            this.vodEndedOnce = false;
            this.vodResumeAt = null;
            var resumeAt = 0;
            if (this.isResumableItem(it)) {
                resumeAt = this.getResumePosition(it, it.streamUrl);
                if (resumeAt > 0) this.showVolToast("Retomando de " + this.fmtTime(resumeAt));
            }
            var badgeLbl = (it.source === "files" || String(it.streamUrl || "").indexOf("/local_stream") !== -1) ? "ARQUIVO" : (it.isVod ? "SOB DEMANDA" : "AO VIVO");
            this.openPlayer(badgeLbl, it.title || "Canal", it.streamUrl, it, false, resumeAt);
        } else {
            var mediaType = (it.kind === "cast_music") ? "music" : "video";
            if (!skipHistoryPush && this.activeCastItem && this.activeCastItem.url && this.activeCastItem.url !== it.url) {
                this.castHistory.push(this.activeCastItem);
                if (this.castHistory.length > 15) this.castHistory.shift();
            }
            this.activeCastItem = it;
            this.activeCastKey = "";
            this.dismissedCastKey = "";
            this.castStopPending = false;
            if (this.castStopTimer) {
                clearTimeout(this.castStopTimer);
                this.castStopTimer = null;
            }
            this.pollSeq++;
            this.castMode = true;
            this.castSeekOffset = 0;
            this.castDuration = 0;
            this.pendingSeekTarget = null;
            this.currentChannelMeta = null;
            this.showPlayerShell(mediaType.toUpperCase(), it.title, "EXTRAINDO STREAM...", "AUTO");
            this.showLoadingPanel(mediaType.toUpperCase(), it.title, "AUTO", "EXTRAINDO URL DO YOUTUBE...");
            if (this.videoEl) {
                try { this.videoEl.pause(); this.videoEl.src = ""; this.videoEl.removeAttribute("src"); this.videoEl.load(); } catch (evc) {}
            }
            var targetKey = (it.url || "") + "::" + (it.title || "");
            this.fetchRelatedFor(it, targetKey);
            this.castPlayPending = true;
            this.castPlayPendingTs = new Date().getTime();
            var self = this;
            this.xhrPost(PROXY_URL + "/cast", {
                url: it.url,
                type: mediaType,
                title: it.title,
                play_now: true,
                replace_queue: !it.isQueue
            }, function() {
                self.pollStatusNow();
            });
        }
    },

    showLoadingPanel: function(badge, title, qual, stateMsg) {
        var panel = document.getElementById("playerLoadingPanel");
        if (!panel) return;
        this.offlinePromptOpen = false;
        panel.className = "loading-panel";
        if (this.sideMenuOpen) {
            this._loadingWasOpen = true;
            panel.style.display = "none";
        } else {
            this._loadingWasOpen = false;
            panel.style.display = "block";
        }
        var bEl = document.getElementById("loadBadge");
        if (bEl) {
            bEl.className = "osd-badge";
            bEl.innerHTML = this.esc(badge || "VIDEO");
        }
        var offAct = document.getElementById("loadOfflineActions");
        if (offAct) offAct.style.display = "none";
        var sEl = document.getElementById("loadState");
        if (sEl) sEl.style.color = "#38bdf8";
        document.getElementById("loadQual").innerHTML = this.esc(qual || "AUTO");
        document.getElementById("loadTitle").innerHTML = this.esc(title || "Stream");
        if (sEl) sEl.innerHTML = this.esc(stateMsg || "CONECTANDO...");
        this.updateLoadingMetrics(this.lastProxyStats);
    },

    showOfflinePrompt: function(reasonMsg) {
        if (this.castMode || !this.currentChannelMeta) return;
        if (this.offlinePromptOpen) return;
        this.offlinePromptOpen = true;
        this.isPlaying = false;
        this.streamEnded = true;
        if (this.osdTimer) {
            clearTimeout(this.osdTimer);
            this.osdTimer = null;
        }
        if (this.liveRetryTimer) {
            clearTimeout(this.liveRetryTimer);
            this.liveRetryTimer = null;
        }
        this.liveRetryCount = 99;
        if (this.videoEl) {
            try { this.videoEl.pause(); this.videoEl.src = ""; this.videoEl.removeAttribute("src"); this.videoEl.load(); } catch (evOff) {}
        }
        var panel = document.getElementById("playerLoadingPanel");
        if (panel) {
            panel.className = "loading-panel offline";
            panel.style.display = "block";
        }
        var bEl = document.getElementById("loadBadge");
        if (bEl) {
            bEl.className = "osd-badge offline";
            bEl.innerHTML = "OFFLINE";
        }
        var sEl = document.getElementById("loadState");
        if (sEl) {
            sEl.style.color = "#f87171";
            sEl.innerHTML = "CANAL OFFLINE / SEM SINAL";
        }
        document.getElementById("loadTitle").innerHTML = this.esc(this.currentStreamTitle || "Canal");
        var fill = document.getElementById("loadBarFill");
        if (fill) fill.style.width = "0%";
        var met = document.getElementById("loadMetrics");
        if (met) met.innerHTML = this.esc(reasonMsg || "Este canal nao respondeu.");
        var hint = document.getElementById("loadHint");
        if (hint) hint.innerHTML = "Aperte OK para tirar da lista, ou CH+/- para o proximo canal.";
        var offAct = document.getElementById("loadOfflineActions");
        if (offAct) offAct.style.display = "block";
        var osdSt = document.getElementById("osdState");
        if (osdSt) osdSt.innerHTML = "OFFLINE";
        this.showOsd();
    },

    hideLoadingPanel: function() {
        this.offlinePromptOpen = false;
        this._loadingWasOpen = false;
        var panel = document.getElementById("playerLoadingPanel");
        if (panel) {
            panel.className = "loading-panel";
            panel.style.display = "none";
        }
        var offAct = document.getElementById("loadOfflineActions");
        if (offAct) offAct.style.display = "none";
    },

    updateLoadingMetrics: function(stats) {
        var panel = document.getElementById("playerLoadingPanel");
        if (!panel || panel.style.display === "none") return;
        if (this.offlinePromptOpen) return;

        var bufPct = 0;
        var speedTxt = "--";
        var elapsed = ((new Date().getTime()) - (this.playStartTs || new Date().getTime())) / 1000.0;
        if (elapsed < 0) elapsed = 0;

        if (!this.hasStartedPlaying && !this.castMode && this.currentChannelMeta) {
            if (stats && stats.offline_cid && stats.offline_cid === this.currentChannelMeta.id) {
                this.showOfflinePrompt(stats.offline_reason || "Canal offline ou fora do ar.");
                return;
            }
            if (elapsed >= 11.5 && (!stats || !stats.active || stats.bytes_sent === 0)) {
                this.showOfflinePrompt("Tempo esgotado sem sinal do servidor.");
                return;
            }
        }

        if (stats && stats.active) {
            bufPct = stats.buffer_pct || 0;
            if (stats.kbps && stats.kbps > 0) {
                var kbSec = Math.round(stats.kbps / 8);
                speedTxt = (stats.mbps >= 1 ? (stats.mbps + " Mbps") : (Math.round(stats.kbps) + " kbps")) + " (" + kbSec + " KB/s)";
            } else {
                speedTxt = "0 kbps";
            }
            if (stats.state === "stalled") {
                document.getElementById("loadState").innerHTML = "CONEXAO INSTAVEL...";
            } else if (stats.state === "streaming" && !this.hasStartedPlaying) {
                document.getElementById("loadState").innerHTML = "PREENCHENDO BUFFER NA TV...";
            } else if (!this.hasStartedPlaying && stats.bytes_sent === 0) {
                document.getElementById("loadState").innerHTML = (elapsed >= 4) ? ("CONECTANDO AO SERVIDOR (" + Math.round(elapsed) + "s)...") : "ABRINDO CANAL...";
            }
        } else if (!this.hasStartedPlaying) {
            document.getElementById("loadState").innerHTML = "ABRINDO CANAL...";
        }

        if (this.videoEl && this.videoEl.buffered) {
            try {
                var b = this.videoEl.buffered;
                if (b.length > 0) {
                    var ahead = b.end(b.length - 1) - (this.videoEl.currentTime || 0);
                    if (ahead > 0) {
                        var domPct = Math.min(100, Math.round((ahead / 3.0) * 100));
                        if (domPct > bufPct) bufPct = domPct;
                    }
                }
            } catch (eb) {}
        }

        var fill = document.getElementById("loadBarFill");
        if (fill) fill.style.width = Math.max(6, Math.min(100, bufPct)) + "%";
        var met = document.getElementById("loadMetrics");
        if (met) met.innerHTML = "Buffer: " + bufPct + "%  |  Velocidade: " + speedTxt + "  |  " + elapsed.toFixed(1) + "s";

        var hint = document.getElementById("loadHint");
        if (hint) {
            if (this.currentChannelMeta) {
                hint.innerHTML = "VERMELHO: Tirar da lista (OFF) | VOLTAR: Fechar player";
            } else {
                hint.innerHTML = "Aguardando video iniciar... | VOLTAR: Fechar player";
            }
        }
    },

    isLiveChannel: function() {
        if (this.castMode || !this.currentChannelMeta) return false;
        if (this.currentChannelMeta.isVod) return false;
        if (this.currentChannelMeta.source === "files") return false;
        if (String(this.currentStreamUrl || "").indexOf("/local_stream") !== -1) return false;
        return true;
    },

    isOsdVisible: function() {
        var osd = document.getElementById("playerOsd");
        return !!(osd && osd.style.display !== "none");
    },

    osdBottomIds: function() {
        return this.isLiveChannel()
            ? ["osdChPrevBtn", "osdPauseBtn", "osdChNextBtn", "osdStopBtn", "osdEpgBtn", "osdFavBtn"]
            : ["osdChPrevBtn", "osdPauseBtn", "osdChNextBtn", "osdStopBtn"];
    },

    updateOsdFocusUI: function() {
        var isLive = this.isLiveChannel();
        var epgBtn = document.getElementById("osdEpgBtn");
        var favBtn = document.getElementById("osdFavBtn");
        if (epgBtn) epgBtn.style.display = isLive ? "inline-block" : "none";
        if (favBtn) favBtn.style.display = isLive ? "inline-block" : "none";

        var ids = this.osdBottomIds();
        if (this.osdFocusIdx < 0 || this.osdFocusIdx >= ids.length) this.osdFocusIdx = 1;
        if (this.osdFocusIdx >= ids.length) this.osdFocusIdx = 0;

        var vBtn = document.getElementById("osdVoltarBtn");
        if (vBtn) {
            vBtn.className = "mc-po-voltar" + (this.osdFocusRow === "top" ? " focused" : "");
        }

        var isFav = !!(this.currentChannelMeta && this.currentChannelMeta.isFavorite);
        var allBottom = ["osdChPrevBtn", "osdPauseBtn", "osdChNextBtn", "osdStopBtn", "osdEpgBtn", "osdFavBtn"];
        for (var i = 0; i < allBottom.length; i++) {
            var el = document.getElementById(allBottom[i]);
            if (!el) continue;
            var base = String(el.className || "").replace(/\s*focused/g, "").replace(/\s*fav-on/g, "");
            if (allBottom[i] === "osdFavBtn" && isFav) base += " fav-on";
            if (this.osdFocusRow === "bottom" && ids[this.osdFocusIdx] === allBottom[i]) {
                base += " focused";
            }
            el.className = base;
        }
    },

    moveOsdFocus: function(delta) {
        if (this.osdFocusRow === "top") {
            this.osdFocusRow = "bottom";
        } else {
            var ids = this.osdBottomIds();
            if (ids.length > 0) {
                this.osdFocusIdx = (this.osdFocusIdx + delta + ids.length) % ids.length;
            }
        }
        this.showEpgOverlay();
        this.updateOsdFocusUI();
    },

    activateOsdControl: function() {
        if (this.osdFocusRow === "top") {
            this.stopPlayback(true);
            return;
        }
        var ids = this.osdBottomIds();
        var id = ids[this.osdFocusIdx] || "osdPauseBtn";
        if (id === "osdChPrevBtn") this.zapRelative(-1);
        else if (id === "osdPauseBtn") this.togglePlayPause();
        else if (id === "osdChNextBtn") this.zapRelative(1);
        else if (id === "osdStopBtn") this.stopPlayback(true);
        else if (id === "osdEpgBtn") this.openEpgGuide();
        else if (id === "osdFavBtn") this.toggleChannelFavorite();
    },

    toggleChannelFavorite: function() {
        if (!this.isLiveChannel() || !this.currentChannelMeta) return;
        var meta = this.currentChannelMeta;
        var urlParam = meta.url || "";
        var b64Match = (!urlParam && meta.streamUrl) ? String(meta.streamUrl).match(/[?&]b64=([^&]+)/) : null;
        var b64Param = (b64Match && b64Match[1]) ? decodeURIComponent(b64Match[1]) : "";
        var self = this;
        var targetId = meta.id || "";
        var targetStream = meta.streamUrl || "";
        this.xhrPost(PROXY_URL + "/api/iptv/favorites", {
            action: "toggle",
            cid: meta.id || "",
            url: urlParam,
            b64: b64Param,
            name: meta.title || "",
            group: meta.group || ""
        }, function(st, txt) {
            if (st !== 200) {
                self.showVolToast("Erro ao salvar favorito");
                return;
            }
            try {
                var res = JSON.parse(txt || "{}");
                var cur = self.currentChannelMeta;
                if (!cur || (cur.id || "") !== targetId || (cur.streamUrl || "") !== targetStream) return;
                cur.isFavorite = !!res.is_favorite;
                if (res.cid && !cur.id) cur.id = res.cid;
                if (cur.isFavorite) {
                    cur.watchSec = Math.max(cur.watchSec || 0, 60);
                    if (!cur.watchLabel) cur.watchLabel = "1m";
                } else {
                    cur.watchSec = 0;
                    cur.watchLabel = "";
                }
                if (self.trayIptvCatCache && self.trayIptvCatCache["Favoritos"]) {
                    delete self.trayIptvCatCache["Favoritos"];
                }
                if (self.trayPaginated && self.trayPaginated["iptv_fav"]) {
                    delete self.trayPaginated["iptv_fav"];
                }
                if (typeof UI !== "undefined" && UI.home) {
                    UI.home.loaded = 0;
                }
                self.updateOsdFocusUI();
                if (self.isOsdVisible()) self.showOsd();
                if (self.epgGuideOpen) self.renderEpgGuide();
                self.showVolToast(cur.isFavorite ? "Adicionado aos Favoritos" : "Removido dos Favoritos");
            } catch (e) {}
        });
    },

    openEpgGuide: function() {
        if (!this.isLiveChannel()) {
            this.openSideMenu();
            return;
        }
        this.closeSideMenu();
        var osd = document.getElementById("playerOsd");
        if (osd) osd.style.display = "none";
        this.epgGuideOpen = true;
        this.epgGuideBtnIdx = 0;
        this.epgGuideScroll = 0;
        var panel = document.getElementById("epgGuidePanel");
        if (panel) panel.style.display = "block";
        this.renderEpgGuide();
        var meta = this.currentChannelMeta;
        if (meta && (!meta.epgFetchedAt || !meta.epgSchedule || meta.epgSchedule.length === 0)) {
            this.fetchIptvEpg(meta, true);
        }
    },

    closeEpgGuide: function() {
        this.epgGuideOpen = false;
        var panel = document.getElementById("epgGuidePanel");
        if (panel) panel.style.display = "none";
    },

    refreshChannelEpgGuide: function() {
        var meta = this.currentChannelMeta;
        if (!meta) return;
        this.showVolToast("Atualizando guia EPG...");
        var self = this;
        this.xhrPost(PROXY_URL + "/api/iptv/epg/refresh", {}, function() {
            if (self.currentChannelMeta === meta) {
                meta.epgFetchedAt = 0;
                self.fetchIptvEpg(meta, true);
            }
        });
    },

    getEpgGuideSlots: function(meta) {
        if (!meta) return [];
        if (meta.epgSchedule && meta.epgSchedule.length > 0) return meta.epgSchedule;
        var out = [];
        if (meta.nowProgram) {
            out.push({
                title: meta.nowProgram,
                time_range: meta.nowTimeRange || "",
                desc: meta.epgDesc || "",
                progress_pct: meta.epgProgress || 0,
                is_now: true
            });
        }
        if (meta.nextProgram) {
            out.push({
                title: meta.nextProgram,
                time_range: "",
                desc: "",
                progress_pct: 0,
                is_now: false
            });
        }
        return out;
    },

    renderEpgGuide: function() {
        var panel = document.getElementById("epgGuidePanel");
        if (!panel || !this.epgGuideOpen) return;
        var meta = this.currentChannelMeta || {};
        var chEl = document.getElementById("epgGuideChannel");
        if (chEl) chEl.innerHTML = this.esc(meta.title || "Canal");
        var metaEl = document.getElementById("epgGuideMeta");
        if (metaEl) {
            var mParts = [];
            if (meta.group) mParts.push(meta.group);
            if (meta.quality && meta.quality !== "Auto") mParts.push(meta.quality);
            metaEl.innerHTML = this.esc(mParts.join(" • "));
        }
        var slots = this.getEpgGuideSlots(meta);
        var listEl = document.getElementById("epgGuideList");
        if (listEl) {
            if (slots.length === 0) {
                listEl.innerHTML = '<div class="mc-epg-empty">' +
                    (meta.epgFetchedAt ? "Guia EPG indisponivel para este canal no momento." : "Carregando programacao EPG...") +
                    '</div>';
            } else {
                var maxVis = 3;
                if (this.epgGuideScroll > Math.max(0, slots.length - maxVis)) {
                    this.epgGuideScroll = Math.max(0, slots.length - maxVis);
                }
                if (this.epgGuideScroll < 0) this.epgGuideScroll = 0;
                var end = Math.min(slots.length, this.epgGuideScroll + maxVis);
                var html = "";
                for (var i = this.epgGuideScroll; i < end; i++) {
                    var sl = slots[i];
                    var isNow = !!sl.is_now;
                    var tag = isNow ? "AGORA" : (i === 1 && slots[0].is_now ? "A SEGUIR" : "PROGRAMA");
                    html += '<div class="mc-epg-slot' + (isNow ? ' now' : '') + '">' +
                        '<div class="mc-epg-slot-top">' +
                        '<span class="mc-epg-slot-tag">' + tag + '</span>' +
                        '<span class="mc-epg-slot-time">' + this.esc(sl.time_range || (sl.start_hm ? (sl.start_hm + (sl.stop_hm ? ("-" + sl.stop_hm) : "")) : "")) + '</span>' +
                        '</div>' +
                        '<div class="mc-epg-slot-title">' + this.esc(sl.title || "Programa") + '</div>' +
                        (sl.desc ? ('<div class="mc-epg-slot-desc">' + this.esc(sl.desc) + '</div>') : '') +
                        (isNow ? ('<div class="mc-epg-prog"><div class="mc-epg-prog-fill" style="width:' + Math.min(100, Math.max(0, sl.progress_pct || 0)) + '%;"></div></div>') : '') +
                        '</div>';
                }
                listEl.innerHTML = html;
            }
        }
        var favBtn = document.getElementById("epgBtnFav");
        var favLbl = document.getElementById("epgBtnFavLabel");
        var isFav = !!meta.isFavorite;
        if (favLbl) favLbl.innerHTML = isFav ? "Nos Favoritos" : "Favoritar";
        var btnIds = ["epgBtnFav", "epgBtnTray", "epgBtnRefresh", "epgBtnClose"];
        for (var bi = 0; bi < btnIds.length; bi++) {
            var bEl = document.getElementById(btnIds[bi]);
            if (!bEl) continue;
            var cls = "mc-epg-btn" + (bi === 3 ? " last" : "");
            if (bi === 0 && isFav) cls += " fav-on";
            if (bi === this.epgGuideBtnIdx) cls += " focused";
            bEl.className = cls;
        }
        if (favBtn && isFav && this.epgGuideBtnIdx !== 0) {
            favBtn.className = "mc-epg-btn fav-on";
        }
    },

    showPlayerShell: function(badge, title, stateLabel, qualLabel) {
        this.view = "player";
        this.osdFocusRow = "bottom";
        this.osdFocusIdx = 1;
        this.closeEpgGuide();
        var mviews = document.getElementsByClassName ? document.getElementsByClassName("mc-view") : null;
        if (mviews && mviews.length) {
            for (var mvi = 0; mvi < mviews.length; mvi++) mviews[mvi].style.display = "none";
        } else {
            document.getElementById("browseView").style.display = "none";
        }
        document.getElementById("playerView").style.display = "block";
        var typeEl = document.getElementById("osdType");
        typeEl.innerHTML = this.esc(badge || "VIDEO");
        var b = String(badge || "").toUpperCase();
        typeEl.className = "mc-badge-live" +
            (b.indexOf("YOUTUBE") !== -1 ? " mc-badge-yt" :
             (b.indexOf("MÚSICA") !== -1 || b.indexOf("MUSICA") !== -1 ? " mc-badge-yellow" :
              (b.indexOf("AO VIVO") !== -1 ? "" : " mc-badge-blue")));
        document.getElementById("osdTitle").innerHTML = this.esc(title || "Reproduzindo");
        document.getElementById("osdState").innerHTML = this.esc(stateLabel || "");
        document.getElementById("osdState").className = "mc-po-status";
        var meta = this.currentChannelMeta;
        var chEl = document.getElementById("osdChannel");
        if (chEl) {
            var chName = (meta && (meta.title || meta.name)) || "";
            if (!chName && this.castMode && this.activeCastItem) chName = this.activeCastItem.channel || "";
            chEl.innerHTML = this.esc(chName || "");
        }
        var metaEl = document.getElementById("osdMeta");
        if (metaEl) {
            var qual = (meta && meta.quality) ? meta.quality : (qualLabel || "");
            var dur = (this.castMode && this.activeCastItem && this.activeCastItem.duration) ? (" • " + this.activeCastItem.duration) : "";
            metaEl.innerHTML = this.esc((qual || "AUTO") + dur);
        }
        var pEl = document.getElementById("osdProgress");
        if (pEl) {
            var pct0 = (meta && this.isLiveChannel() && typeof meta.epgProgress === "number" && meta.epgProgress > 0) ? Math.min(100, meta.epgProgress) : 0;
            pEl.style.width = pct0 + "%";
        }
        var tEl0 = document.getElementById("osdTime");
        if (tEl0 && this.isLiveChannel()) tEl0.innerHTML = "";
        var liveR = document.getElementById("osdLiveRight");
        if (liveR) {
            liveR.innerHTML = this.isLiveChannel() ? this.esc((meta && meta.nowTimeRange) ? meta.nowTimeRange : "AO VIVO") : (this.castMode ? "YOUTUBE" : "ARQUIVO");
        }
        var epgEl = document.getElementById("osdEpg");
        if (epgEl) epgEl.innerHTML = "";
        if (meta && typeof meta.isFavorite !== "boolean") {
            meta.isFavorite = !!(meta.watchSec > 0 || meta.watchLabel);
        }
        this.updateOsdFocusUI();
        this.showOsd();
    },

    renderOsdEpg: function(nowTitle, nowRange, nextStr, progressPct, emptyFallback) {
        var epgEl = document.getElementById("osdEpg");
        if (!epgEl) return;
        if (this.castMode || !this.isLiveChannel()) {
            epgEl.innerHTML = "";
            return;
        }
        var parts = [];
        if (nowTitle) {
            parts.push("Agora" + (nowRange ? (" (" + nowRange + ")") : "") + ": " + nowTitle);
        }
        if (nextStr) {
            parts.push("A seguir: " + nextStr);
        }
        epgEl.innerHTML = parts.length ? this.esc(parts.join("  •  ")) : (emptyFallback ? this.esc(emptyFallback) : "");
        var pEl = document.getElementById("osdProgress");
        if (pEl) {
            var pct = (typeof progressPct === "number" && isFinite(progressPct) && progressPct >= 0)
                ? Math.min(100, progressPct) : 0;
            pEl.style.width = pct + "%";
        }
        var liveR = document.getElementById("osdLiveRight");
        if (liveR) {
            liveR.innerHTML = nowRange ? this.esc(nowRange) : "AO VIVO";
        }
    },

    fetchIptvEpg: function(meta, showFallback) {
        if (!meta || this.castMode || !this.isLiveChannel()) return;
        this.renderOsdEpg(
            meta.nowProgram || "",
            meta.nowTimeRange || "",
            meta.nextProgram || "",
            (typeof meta.epgProgress === "number") ? meta.epgProgress : -1,
            showFallback ? "Carregando guia EPG..." : ""
        );
        var urlParam = meta.url || "";
        var b64Match = (!urlParam && meta.streamUrl) ? String(meta.streamUrl).match(/[?&]b64=([^&]+)/) : null;
        var b64Param = (b64Match && b64Match[1]) ? decodeURIComponent(b64Match[1]) : "";
        var tvgParam = meta.tvgId || "";
        var nameParam = meta.title || "";
        if (!urlParam && !b64Param && !tvgParam && !nameParam) return;
        var targetUrl = urlParam;
        var targetId = meta.id || "";
        var targetStream = meta.streamUrl || "";
        var self = this;
        var reqUrl = PROXY_URL + "/api/iptv/epg?url=" + encodeURIComponent(urlParam) +
            "&b64=" + encodeURIComponent(b64Param) +
            "&tvg_id=" + encodeURIComponent(tvgParam) +
            "&name=" + encodeURIComponent(nameParam);
        this.xhrGet(reqUrl, function(st, txt) {
            var curMeta = self.currentChannelMeta;
            if (self.castMode || !curMeta) return;
            if ((curMeta.url || "") !== targetUrl || (curMeta.id || "") !== targetId || (curMeta.streamUrl || "") !== targetStream) return;
            if (st === 200) {
                try {
                    var res = JSON.parse(txt);
                    var nObj = res.now || null;
                    var nxObj = res.next || null;
                    var nowT = nObj ? (nObj.title || "") : "";
                    var nowR = nObj ? (nObj.time_range || "") : "";
                    var nextT = (nxObj && nxObj.title) ? (nxObj.title + (nxObj.start_hm ? (" (" + nxObj.start_hm + ")") : "")) : "";
                    var progPct = (nObj && typeof nObj.progress_pct === "number") ? nObj.progress_pct : -1;
                    curMeta.nowProgram = nowT || curMeta.nowProgram || "";
                    curMeta.nowTimeRange = nowR || curMeta.nowTimeRange || "";
                    curMeta.nextProgram = nextT || curMeta.nextProgram || "";
                    curMeta.epgDesc = nObj ? (nObj.desc || "") : "";
                    if (res.schedule && res.schedule.length > 0) {
                        curMeta.epgSchedule = res.schedule;
                    }
                    if (typeof res.is_favorite === "boolean") {
                        curMeta.isFavorite = res.is_favorite;
                        self.updateOsdFocusUI();
                    }
                    if (progPct >= 0) curMeta.epgProgress = progPct;
                    curMeta.epgFetchedAt = new Date().getTime();
                    if (nowT || nextT) {
                        self.renderOsdEpg(nowT, nowR, nextT, progPct, "");
                    } else if (showFallback) {
                        var fb = (curMeta.group ? (curMeta.group + " • ") : "") + "Guia EPG indisponivel para este canal";
                        self.renderOsdEpg("", "", "", -1, fb);
                    }
                    if (self.epgGuideOpen) self.renderEpgGuide();
                } catch (e) {}
            }
        });
    },

    showEpgOverlay: function() {
        if (!this.isLiveChannel()) return;
        this.showOsd();
        var meta = this.currentChannelMeta;
        if (!meta) return;
        this.renderOsdEpg(
            meta.nowProgram || "",
            meta.nowTimeRange || "",
            meta.nextProgram || "",
            (typeof meta.epgProgress === "number") ? meta.epgProgress : -1,
            meta.epgFetchedAt ? ((meta.group ? (meta.group + " • ") : "") + "Guia EPG indisponivel para este canal") : "Carregando guia EPG..."
        );
        var nowMs = new Date().getTime();
        if (!meta.epgFetchedAt || (nowMs - meta.epgFetchedAt) > 60000) {
            this.fetchIptvEpg(meta, true);
        }
    },

    isResumableItem: function(meta) {
        if (!meta) return false;
        if (meta.source === "files") return true;
        return !!meta.isVod;
    },

    streamUrlWithStart: function(url, startSec) {
        var raw = String(url || "");
        var qIdx = raw.indexOf("?");
        var base = qIdx === -1 ? raw : raw.slice(0, qIdx);
        var params = qIdx === -1 ? [] : raw.slice(qIdx + 1).split("&");
        var out = [];
        for (var i = 0; i < params.length; i++) {
            var p = params[i];
            if (!p) continue;
            if (p.indexOf("start=") === 0) continue;
            out.push(p);
        }
        var start = Math.round(Number(startSec) || 0);
        if (start > 0) out.push("start=" + start);
        return base + (out.length ? "?" + out.join("&") : "");
    },

    startFromUrl: function(url) {
        var m = String(url || "").match(/[?&]start=(\d+)/);
        return m ? parseInt(m[1], 10) : 0;
    },

    resumeKeyFor: function(meta, streamUrl) {
        if (meta && meta.id) return "id:" + String(meta.id);
        if (meta && meta.url) return "url:" + String(meta.url);
        return "src:" + this.streamUrlWithStart(streamUrl || "", 0);
    },

    loadResumeMap: function() {
        var raw = "";
        try { raw = readPrefKey("meutv_resume_v1"); } catch (e) {}
        if (!raw) return {};
        try {
            var obj = JSON.parse(raw);
            if (obj && typeof obj === "object") return obj;
        } catch (e2) {}
        return {};
    },

    getResumePosition: function(meta, streamUrl) {
        var key = this.resumeKeyFor(meta, streamUrl);
        var map = this.loadResumeMap();
        var e = map[key];
        if (!e || typeof e !== "object") return 0;
        var pos = parseFloat(e.p || 0);
        var ts = parseInt(e.u || 0, 10);
        var age = (new Date().getTime()) - ts;
        if (!(pos > 10) || !isFinite(pos)) return 0;
        if (ts > 0 && age > 30 * 24 * 3600 * 1000) return 0;
        return pos;
    },

    saveResumePosition: function(force) {
        if (this.view !== "player" || this.castMode || !this.videoEl) return;
        var meta = this.currentChannelMeta;
        if (!this.isResumableItem(meta)) return;
        var rawCur = this.videoEl.currentTime || 0;
        var pos = (this.directSeekOffset || 0) + rawCur;
        if (!(pos > 8) || !isFinite(pos)) return;
        var map = this.loadResumeMap();
        var key = this.resumeKeyFor(meta, this.currentStreamUrl);
        var prev = map[key] || {};
        var now = new Date().getTime();
        if (!force && prev.u && (now - parseInt(prev.u, 10)) < 4500) return;
        map[key] = { p: Math.round(pos), u: now };
        var keys = [];
        for (var k in map) if (Object.prototype.hasOwnProperty.call(map, k)) keys.push(k);
        if (keys.length > 60) {
            keys.sort(function(a, b) {
                return (parseInt(map[b].u || 0, 10)) - (parseInt(map[a].u || 0, 10));
            });
            for (var i = 60; i < keys.length; i++) delete map[keys[i]];
        }
        try { writePrefKey("meutv_resume_v1", JSON.stringify(map)); } catch (e) {}
    },

    fetchMediaDuration: function(meta) {
        if (!meta || this.castMode) return;
        var url = meta.url || "";
        if (!url) return;
        var b64 = this.safeB64(url);
        if (!b64) return;
        var self = this;
        this.xhrGet(PROXY_URL + "/api/iptv/duration?b64=" + encodeURIComponent(b64), function(st, txt) {
            if (st !== 200) return;
            var d = 0;
            try { d = parseFloat((JSON.parse(txt) || {}).duration || 0); } catch (e) {}
            if (d > 0 && self.currentChannelMeta && (self.currentChannelMeta.url || "") === url) {
                self.mediaDuration = d;
            }
        });
    },

    clearResumePosition: function(meta, streamUrl) {
        var map = this.loadResumeMap();
        var key = this.resumeKeyFor(meta || this.currentChannelMeta, streamUrl || this.currentStreamUrl);
        if (!map[key]) return;
        delete map[key];
        try { writePrefKey("meutv_resume_v1", JSON.stringify(map)); } catch (e) {}
    },

    openPlayer: function(badge, title, streamUrl, meta, keepRetries, startOffset) {
        if (this.liveRetryTimer) {
            clearTimeout(this.liveRetryTimer);
            this.liveRetryTimer = null;
        }
        if (this.directSeekTimer) {
            clearTimeout(this.directSeekTimer);
            this.directSeekTimer = null;
        }
        this.pendingDirectSeek = null;
        var playOffset = 0;
        if (typeof startOffset === "number" && isFinite(startOffset)) {
            playOffset = Math.max(0, Math.round(startOffset));
        } else {
            playOffset = this.startFromUrl(streamUrl);
        }
        this.directSeekOffset = this.castMode ? 0 : playOffset;
        this.lastResumeSaveTs = 0;
        if (!keepRetries) {
            this.liveRetryCount = 0;
        }
        this.currentChannelMeta = meta || null;
        this.mediaDuration = 0;
        if (!this.castMode && this.isResumableItem(meta)) this.fetchMediaDuration(meta);
        this.currentStreamBadge = badge || "VIDEO";
        this.currentStreamTitle = title || "Stream";
        this.currentStreamUrl = streamUrl || "";
        this.streamEnded = false;
        this.playStartTs = new Date().getTime();
        this.hasStartedPlaying = false;
        this.stallCount = 0;
        this.reportedOk = false;
        this.reportedSlow = false;
        this.lastProxyStats = null;
        var qual = (meta && meta.quality) ? meta.quality : "AUTO";
        this.showPlayerShell(badge, title, "CARREGANDO...", qual);
        if (meta && !this.castMode) {
            if (this.trayIptvCatCache && this.trayIptvCatCache["Favoritos"]) {
                delete this.trayIptvCatCache["Favoritos"];
            }
            if (this.trayPaginated && this.trayPaginated["iptv_fav"]) {
                delete this.trayPaginated["iptv_fav"];
            }
            this.fetchIptvEpg(meta, false);
        }
        this.showLoadingPanel(badge, title, qual, "CONECTANDO AO STREAM...");
        this.isPlaying = true;
        this.isPaused = false;
        var playUrl = streamUrl || "";
        if (!this.castMode) playUrl = this.streamUrlWithStart(playUrl, playOffset);
        if (IS_WEB_PREVIEW && playUrl.indexOf("fmt=mp4") === -1 && (playUrl.indexOf("/stream.ts") !== -1 || playUrl.indexOf("/cast_stream.ts") !== -1)) {
            playUrl += (playUrl.indexOf("?") === -1 ? "?" : "&") + "fmt=mp4";
        }
        var sep = (playUrl.indexOf("?") === -1) ? "?_t=" : "&_t=";
        var fullUrl = playUrl + sep + (new Date().getTime());
        logToPC("play_url=" + fullUrl);
        if (this.videoEl) {
            try { this.videoEl.pause(); } catch (e0) {}
            try { if (this.swVolume < 1.0) this.videoEl.volume = this.swVolume; } catch (ev0) {}
            this.videoEl.src = fullUrl;
            try { this.videoEl.load(); } catch (e1) {}
            try { this.videoEl.play(); } catch (e2) { logToPC("play_err=" + e2); }
        }
        this.pollStatusNow();
    },

    playFallback: function() {
        var meta = this.currentChannelMeta || {};
        var list = meta.fallbacks || [];
        if (this.castMode || !list.length || this.fallbackIdx >= list.length) return false;
        var fb = list[this.fallbackIdx++];
        var resumeAt = 0;
        if (this.isResumableItem(meta)) {
            resumeAt = (this.directSeekOffset || 0) + (this.videoEl ? (this.videoEl.currentTime || 0) : 0);
            if (!(resumeAt > 3) || !isFinite(resumeAt)) resumeAt = 0;
        }
        this.switchingFallback = true;
        this.offlinePromptOpen = false;
        if (this.videoEl) {
            try { this.videoEl.pause(); this.videoEl.src = ""; this.videoEl.removeAttribute("src"); } catch (e) {}
        }
        var title = fb.name || this.currentStreamTitle || "Canal";
        this.showLoadingPanel(
            this.currentStreamBadge || "VIDEO",
            title,
            meta.quality || "AUTO",
            "TENTANDO URL ALTERNATIVA " + this.fallbackIdx + "/" + list.length + "..."
        );
        var nextMeta = {};
        for (var k in meta) if (Object.prototype.hasOwnProperty.call(meta, k)) nextMeta[k] = meta[k];
        nextMeta.fallbacks = list;
        nextMeta.isVod = !!meta.isVod;
        this.openPlayer(this.currentStreamBadge || "VIDEO", title, PROXY_URL + fb.streamPath, nextMeta, false, resumeAt);
        return true;
    },

    reconnectLiveStream: function(fromUser) {
        if (!this.currentStreamUrl || this.view !== "player") return;
        if (this.liveRetryTimer) {
            clearTimeout(this.liveRetryTimer);
            this.liveRetryTimer = null;
        }
        var terminalEnd = !this.isPlaying;
        if (fromUser) {
            this.liveRetryCount = 0;
            this.vodEndedOnce = false;
            this.vodResumeAt = null;
        }
        var resumeAt = 0;
        if (!terminalEnd && this.isResumableItem(this.currentChannelMeta)) {
            resumeAt = (this.directSeekOffset || 0) + (this.videoEl ? (this.videoEl.currentTime || 0) : 0);
            if (!(resumeAt > 3) || !isFinite(resumeAt)) resumeAt = 0;
        }
        if (terminalEnd && this.isResumableItem(this.currentChannelMeta)) {
            // OK pressed after "FIM DO FILME" restarts intentionally from 0.
            this.clearResumePosition(this.currentChannelMeta, this.currentStreamUrl);
            this.directSeekOffset = 0;
            resumeAt = 0;
        }
        this.streamEnded = false;
        this.openPlayer(
            this.currentStreamBadge,
            this.currentStreamTitle,
            this.currentStreamUrl,
            this.currentChannelMeta,
            true,
            resumeAt
        );
    },

    stopPlayback: function(notifyServer) {
        this.saveResumePosition(true);
        if (this.liveRetryTimer) {
            clearTimeout(this.liveRetryTimer);
            this.liveRetryTimer = null;
        }
        if (this.seekDebounceTimer) {
            clearTimeout(this.seekDebounceTimer);
            this.seekDebounceTimer = null;
        }
        if (this.directSeekTimer) {
            clearTimeout(this.directSeekTimer);
            this.directSeekTimer = null;
        }
        this.pendingDirectSeek = null;
        this.isPlaying = false;
        this.isPaused = false;
        this.streamEnded = false;
        this.liveRetryCount = 0;
        this.currentStreamUrl = "";
        this.directSeekOffset = 0;
        this.vodEndedOnce = false;
        this.vodResumeAt = null;
        if (this.activeCastKey) {
            this.dismissedCastKey = this.activeCastKey;
        }
        this.activeCastKey = "";
        this.relatedForKey = "";
        this.activeCastItem = null;
        this.castHistory = [];
        this.castSeekOffset = 0;
        this.castDuration = 0;
        this.pendingSeekTarget = null;
        var wasCast = this.castMode;
        this.pollSeq++;
        this.castMode = false;
        this.castHasNext = false;
        this.castQueueCount = 0;
        this.castQueueIndex = -1;
        this.castQueueItems = [];
        this.currentChannelMeta = null;
        this.closeEpgGuide();
        this.closeSideMenu();
        this.hideLoadingPanel();
        if (this.videoEl) {
            try { this.videoEl.pause(); } catch (e1) {}
            this.videoEl.src = "";
            try { this.videoEl.removeAttribute("src"); } catch (e2) {}
            try { this.videoEl.load(); } catch (e3) {}
        }
        if (notifyServer) {
            this.castStopPending = true;
            if (this.castStopTimer) clearTimeout(this.castStopTimer);
            var selfStop = this;
            this.castStopTimer = setTimeout(function() {
                selfStop.castStopPending = false;
                selfStop.castStopTimer = null;
            }, 4000);
            this.xhrPost(PROXY_URL + "/stop", {}, function() {
                if (selfStop.castStopTimer) {
                    clearTimeout(selfStop.castStopTimer);
                    selfStop.castStopTimer = null;
                }
                selfStop.castStopPending = false;
            });
        }
        this.view = "browse";
        document.getElementById("playerView").style.display = "none";
        if (typeof UI !== "undefined" && UI.restoreAfterPlayer) {
            UI.restoreAfterPlayer();
        } else {
            document.getElementById("browseView").style.display = "block";
        }
        if (wasCast) {
            this.trayFeedItems = null;
            if (this.activeTab === 0 && (!this.tabQueries[0] || this.tabQueries[0] === "")) {
                this.loadTab(0, "");
            }
        }
        this.focusAnchor();
        this.updateFocusUI();
    },

    togglePlayPause: function() {
        if (!this.videoEl) return;
        if (!this.castMode && (this.streamEnded || this.videoEl.ended)) {
            this.reconnectLiveStream(true);
            return;
        }
        if (this.isPaused) {
            try { this.videoEl.play(); } catch (e1) {}
            this.isPaused = false;
            this.setOsdPlayState(false);
        } else {
            try { this.videoEl.pause(); } catch (e2) {}
            this.isPaused = true;
            this.setOsdPlayState(true);
        }
        if (this.castMode) {
            this.xhrPost(PROXY_URL + "/playpause", {});
        }
        this.showOsd();
    },

    setOsdPlayState: function(paused) {
        var st = document.getElementById("osdState");
        if (st) {
            st.innerHTML = paused ? "PAUSADO" : "REPRODUZINDO";
            st.className = "mc-po-status" + (paused ? " paused" : "");
        }
        var lbl = document.getElementById("osdPlayLabel");
        if (lbl) lbl.innerHTML = paused ? "Reproduzir" : "Pausar";
        var btn = document.getElementById("osdPauseBtn");
        if (btn) {
            var use = btn.getElementsByTagName("use")[0];
            if (use) use.setAttribute("xlink:href", paused ? "#i-play" : "#i-pause");
        }
    },

    applyCastSeek: function(targetSec) {
        if (this.view !== "player" || !this.castMode) return;
        this.castSeekOffset = Math.max(0, Math.round(targetSec || 0));
        this.pendingSeekTarget = null;
        var seekUrl = PROXY_URL + "/cast_stream.ts?start=" + this.castSeekOffset;
        this.openPlayer(this.currentStreamBadge, this.currentStreamTitle, seekUrl, this.currentChannelMeta, false);
    },

    seekBy: function(deltaSec) {
        if (!this.videoEl) return;
        if (this.isLiveChannel()) {
            this.showEpgOverlay();
            return;
        }
        if (this.castMode) {
            var basePos = (this.pendingSeekTarget !== null)
                ? this.pendingSeekTarget
                : ((this.castSeekOffset || 0) + (this.videoEl.currentTime || 0));
            var target = Math.max(0, Math.round(basePos + deltaSec));
            if (this.castDuration && this.castDuration > 5) {
                target = Math.min(this.castDuration - 3, target);
            }
            this.pendingSeekTarget = target;
            var dirLbl = (deltaSec >= 0 ? ("AVANCAR +" + deltaSec + "s") : ("VOLTAR " + deltaSec + "s"));
            var stEl = document.getElementById("osdState");
            if (stEl) stEl.innerHTML = dirLbl + " (" + this.fmtTime(target) + ")";
            var tEl = document.getElementById("osdTime");
            if (tEl && this.castDuration > 0) {
                tEl.innerHTML = this.fmtTime(target) + " / " + this.fmtTime(this.castDuration);
            }
            var pEl = document.getElementById("osdProgress");
            if (pEl && this.castDuration > 0) {
                pEl.style.width = Math.min(100, (target / this.castDuration) * 100) + "%";
            }
            this.showOsd();
            if (this.seekDebounceTimer) clearTimeout(this.seekDebounceTimer);
            var self = this;
            this.seekDebounceTimer = setTimeout(function() {
                self.seekDebounceTimer = null;
                if (self.pendingSeekTarget !== null) {
                    self.applyCastSeek(self.pendingSeekTarget);
                }
            }, 450);
            return;
        }
        var basePos = (this.pendingDirectSeek !== null)
            ? this.pendingDirectSeek
            : ((this.directSeekOffset || 0) + (this.videoEl.currentTime || 0));
        var nextT = basePos + deltaSec;
        if (nextT < 0) nextT = 0;
        var durNow = (this.mediaDuration > 0) ? this.mediaDuration : (this.videoEl.duration || 0);
        if (isFinite(durNow) && durNow > 0) {
            var absEnd = (this.mediaDuration > 0)
                ? durNow - 3
                : ((this.directSeekOffset || 0) + durNow - 3);
            if (nextT > absEnd) nextT = Math.max(0, absEnd);
        }
        // Always reopen the relay at the requested absolute offset. Seeking
        // inside the proxied MPEG-TS live pipe is unreliable and Chrome may
        // re-request from byte 0, which made the OSD fall back to 0.
        this.pendingDirectSeek = Math.round(nextT);
        this.vodEndedOnce = false;
        this.vodResumeAt = null;
        var dirLbl = (deltaSec >= 0 ? ("AVANCAR +" + deltaSec + "s") : ("VOLTAR " + deltaSec + "s"));
        var stEl = document.getElementById("osdState");
        if (stEl) stEl.innerHTML = dirLbl + " (" + this.fmtTime(this.pendingDirectSeek) + ")";
        var tEl = document.getElementById("osdTime");
        if (tEl) tEl.innerHTML = this.fmtTime(this.pendingDirectSeek);
        var pEl = document.getElementById("osdProgress");
        if (pEl) {
            var knownDur = (this.mediaDuration > 0) ? this.mediaDuration : (this.videoEl.duration || 0);
            if (isFinite(knownDur) && knownDur > 0) {
                if (!(this.mediaDuration > 0)) knownDur += (this.directSeekOffset || 0);
                pEl.style.width = Math.min(100, (this.pendingDirectSeek / knownDur) * 100) + "%";
            }
        }
        this.showOsd();
        if (this.directSeekTimer) clearTimeout(this.directSeekTimer);
        var self = this;
        this.directSeekTimer = setTimeout(function() {
            self.directSeekTimer = null;
            var target = self.pendingDirectSeek;
            self.pendingDirectSeek = null;
            if (target === null || !self.currentStreamUrl) return;
            self.openPlayer(
                self.currentStreamBadge,
                self.currentStreamTitle,
                self.currentStreamUrl,
                self.currentChannelMeta,
                false,
                target
            );
        }, 450);
    },

    showOsd: function() {
        var osd = document.getElementById("playerOsd");
        if (osd) osd.style.display = "block";
        this.updateOsdFocusUI();
        if (this.osdTimer) clearTimeout(this.osdTimer);
        this.osdTimer = setTimeout(function() {
            var el = document.getElementById("playerOsd");
            if (el && Main.view === "player" && !Main.isPaused && !Main.epgGuideOpen) {
                el.style.display = "none";
            }
        }, 6000);
    },

    openKeyboard: function(target) {
        var modal = document.getElementById("tvKeyboard");
        if (!modal) return;
        this.kbTarget = target || "global";
        this.usbTypedInSearch = false;
        if (this.kbTarget === "tray") {
            this.kbText = this.traySearchQuery || "";
            if (this.sideMenuTimer) {
                clearTimeout(this.sideMenuTimer);
                this.sideMenuTimer = null;
            }
            var kbt = document.getElementById("kbTitle");
            if (kbt) kbt.innerHTML = this.castMode ? "BUSCAR NO YOUTUBE" : "BUSCAR CANAIS / EPG";
        } else {
            var inp = document.getElementById("searchInput");
            this.kbText = inp ? (inp.value || "") : "";
        }
        this.kbOpen = true;
        this.kbRow = 3;
        this.kbCol = 0;
        this.focusAnchor();
        modal.style.display = "block";
        this.renderKeyboard();
    },

    openKeyboardForTray: function() {
        this.openKeyboard("tray");
    },

    closeKeyboard: function(syncValue, keepTarget) {
        var wasTray = (this.kbTarget === "tray");
        this.kbOpen = false;
        var modal = document.getElementById("tvKeyboard");
        if (modal) modal.style.display = "none";
        if (syncValue && !wasTray) {
            var inp = document.getElementById("searchInput");
            if (inp) inp.value = this.kbText;
        }
        if (!keepTarget && wasTray) {
            this.kbTarget = "global";
            if (this.sideMenuOpen) this.resetSideMenuTimer();
        }
        this.focusAnchor();
        if (!wasTray) {
            this.updateFocusUI();
        }
    },

    renderKeyboard: function() {
        var prev = document.getElementById("kbPreview");
        if (prev) {
            prev.innerHTML = (this.kbText ? this.esc(this.kbText) : '<span style="color:#64748b;">Digite...</span>') + "_";
        }

        var topBox = document.getElementById("kbTopActions");
        if (topBox) {
            var topRow = this.kbRows[0];
            var topHtml = "";
            for (var t = 0; t < topRow.length; t++) {
                var tk = topRow[t];
                var tCls = "kb-key top-act";
                var tLabel = "";
                if (tk === "APAGAR") {
                    tCls += " top-back";
                    tLabel = "Apagar";
                } else if (tk === "BUSCAR") {
                    tCls += " top-go";
                    tLabel = '<svg class="search-svg" width="13" height="13" viewBox="0 0 24 24"><circle cx="10" cy="10" r="7" stroke="#ffffff" stroke-width="3" fill="none"/><line x1="15.5" y1="15.5" x2="21" y2="21" stroke="#ffffff" stroke-width="3"/></svg>Buscar';
                } else {
                    tCls += " top-clear";
                    tLabel = "Limpar";
                }
                if (this.kbRow === 0 && t === this.kbCol) tCls += " focused";
                topHtml += '<span class="' + tCls + '" onclick="Main.pressKbKey(0,' + t + ');">' + tLabel + '</span>';
            }
            topBox.innerHTML = topHtml;
        }

        var grid = document.getElementById("kbGrid");
        if (!grid) return;

        var html = "";
        for (var r = 1; r < this.kbRows.length; r++) {
            var row = this.kbRows[r];
            html += '<div class="kb-row">';
            for (var c = 0; c < row.length; c++) {
                var key = row[c];
                var cls = "kb-key";
                if (r === 1) cls += " pill";
                else if (key === "ESPACO") cls += " space";
                if (r === this.kbRow && c === this.kbCol) cls += " focused";
                html += '<span class="' + cls + '" onclick="Main.pressKbKey(' + r + ',' + c + ');">' + this.esc(key) + '</span>';
            }
            html += '</div>';
        }
        grid.innerHTML = html;
    },

    pressKbKey: function(r, c) {
        var row = this.kbRows[r];
        if (!row) return;
        var key = row[c];
        if (!key) return;
        this.kbRow = r;
        this.kbCol = c;

        if (r === 1) {
            this.kbText = key.toLowerCase();
            this.closeKeyboard(true, true);
            this.submitSearch();
            return;
        }
        if (key === "APAGAR") {
            if (this.kbText.length > 0) {
                this.kbText = this.kbText.substring(0, this.kbText.length - 1);
            }
        } else if (key === "LIMPAR") {
            this.kbText = "";
        } else if (key === "ESPACO") {
            this.kbText += " ";
        } else if (key === "BUSCAR") {
            this.closeKeyboard(true, true);
            this.submitSearch();
            return;
        } else {
            this.kbText += key.toLowerCase();
        }
        this.renderKeyboard();
    },

    submitTraySearch: function(rawQ) {
        this.kbTarget = "global";
        var q = String(rawQ || "").replace(/^\s+|\s+$/g, "");
        this.traySearchQuery = q;
        if (!this.sideMenuOpen) {
            this.openSideMenu();
        }
        var targetId = this.castMode ? "yt_tray_search" : "iptv_search";
        if (this.trayPaginated && this.trayPaginated[targetId]) {
            delete this.trayPaginated[targetId];
        }
        if (this.castMode && q && this.trayQueryCache) {
            delete this.trayQueryCache[q];
        }
        var secs = this.buildTraySections(targetId);
        var foundIdx = 0;
        for (var i = 0; i < secs.length; i++) {
            if (secs[i].id === targetId) { foundIdx = i; break; }
        }
        this.trayRowOffset = 0;
        this.sideMenuIdx = 0;
        this.trayFocusArea = q ? "cards" : "sections";
        this.selectTraySection(foundIdx, !!q, true);
    },

    buildTraySections: function(preserveId) {
        var curId = preserveId || ((this.traySections && this.traySections[this.traySectionIdx]) ? this.traySections[this.traySectionIdx].id : "");
        var hasCurrentList = (this.playOrigin === "app") && !!(this.items && this.items.length > 0);
        var sq = this.traySearchQuery || "";
        var searchLabel = sq ? ("Buscar: " + (sq.length > 14 ? (sq.substring(0, 12) + "..") : sq)) : "Buscar";
        var secs = [];
        if (this.castMode) {
            secs.push({ id: "related", label: "Recomendados", kind: "related", query: "" });
            secs.push({ id: "feed", label: "Para Voce", kind: "feed", query: "" });
            secs.push({ id: "yt_tray_search", label: searchLabel, kind: "yt_tray_search", query: sq });
            if (hasCurrentList && this.activeTab === 0) {
                secs.push({ id: "results", label: "Busca Atual", kind: "results", query: "" });
            }
            if (this.castQueueItems && this.castQueueItems.length > 1) {
                secs.push({ id: "playlist", label: "Playlist (" + this.castQueueItems.length + ")", kind: "playlist", query: "" });
            }
            var added = 0;
            for (var i = 0; i < this.ytHistory.length && added < 5; i++) {
                var q = String(this.ytHistory[i] || "");
                if (!q) continue;
                var shortQ = (q.length > 15) ? (q.substring(0, 13) + "..") : q;
                secs.push({
                    id: "ytq:" + q,
                    label: shortQ,
                    kind: "yt_search",
                    query: q
                });
                added++;
            }
        } else {
            if (hasCurrentList) {
                var lbl = (this.activeTab === 2) ? "Arquivos PC" : "Lista Atual";
                secs.push({ id: "current", label: lbl, kind: "current", query: "" });
            }
            if (!hasCurrentList || this.activeTab !== 2) {
                secs.push({ id: "iptv_fav", label: "Favoritos", kind: "iptv_fav", query: "Favoritos" });
                secs.push({ id: "iptv_search", label: searchLabel, kind: "iptv_search", query: sq });
                if (hasCurrentList) {
                    var addedCats = 0;
                    var cats = this.iptvCategories || [];
                    for (var ci = 0; ci < cats.length && addedCats < 5; ci++) {
                        var cname = String(cats[ci] || "");
                        if (!cname || cname === "Todas" || cname === "Favoritos") continue;
                        var shortC = (cname.length > 15) ? (cname.substring(0, 13) + "..") : cname;
                        secs.push({
                            id: "iptv_cat:" + cname,
                            label: shortC,
                            kind: "iptv_cat",
                            query: cname
                        });
                        addedCats++;
                    }
                }
            }
        }

        this.traySections = secs;
        if (curId) {
            for (var k = 0; k < secs.length; k++) {
                if (secs[k].id === curId) {
                    this.traySectionIdx = k;
                    break;
                }
            }
        }
        if (this.traySectionIdx >= secs.length) {
            this.traySectionIdx = 0;
        }
        return secs;
    },

    getActiveTraySection: function() {
        if (!this.traySections || this.traySections.length === 0) {
            this.buildTraySections();
        }
        return this.traySections[this.traySectionIdx] || { id: "iptv_fav", label: "Favoritos", kind: "iptv_fav", query: "Favoritos" };
    },

    getSideItems: function() {
        var sec = this.getActiveTraySection();
        if (sec.kind === "playlist") {
            return this.castQueueItems || [];
        }
        if (sec.kind === "related") {
            if (this.relatedItems && this.relatedItems.length > 0) return this.relatedItems;
            return (this.playOrigin === "app" && this.activeTab === 0 && this.items) ? this.items : [];
        }
        if (sec.kind === "feed") {
            return this.trayFeedItems || [];
        }
        if (sec.kind === "yt_search" || sec.kind === "yt_tray_search") {
            var yq = sec.query || "";
            return (yq && this.trayQueryCache && this.trayQueryCache[yq]) ? this.trayQueryCache[yq] : [];
        }
        if (sec.kind === "iptv_fav" || sec.kind === "iptv_cat" || sec.kind === "iptv_search") {
            var st = (this.trayPaginated && this.trayPaginated[sec.id]) ? this.trayPaginated[sec.id] : null;
            return st ? (st.items || []) : [];
        }
        return this.items || [];
    },

    fetchTrayChannelsPage: function(sec, offset) {
        if (!sec) return;
        if (!this.trayPaginated) this.trayPaginated = {};
        var st = this.trayPaginated[sec.id];
        if (!st || offset === 0) {
            st = { items: [], total: 0, hasMore: false, loading: false, query: sec.query || "" };
            this.trayPaginated[sec.id] = st;
        }
        if (st.loading) return;
        if (sec.kind === "iptv_search" && !sec.query) return;

        st.loading = true;
        if (offset === 0) this.trayLoading = true;
        var reqUrl = PROXY_URL + "/api/iptv/channels?compact=1&offset=" + offset + "&limit=20";
        if (sec.kind === "iptv_fav") {
            reqUrl += "&cat=" + encodeURIComponent("Favoritos");
        } else if (sec.kind === "iptv_cat") {
            reqUrl += "&cat=" + encodeURIComponent(sec.query || "");
        } else if (sec.kind === "iptv_search") {
            reqUrl += "&q=" + encodeURIComponent(sec.query || "");
        }
        var self = this;
        var stateRef = st;
        this.xhrGet(reqUrl + "&_t=" + (new Date().getTime()), function(code, txt) {
            if (!self.trayPaginated || self.trayPaginated[sec.id] !== stateRef) return;
            stateRef.loading = false;
            self.trayLoading = false;
            if (code === 200) {
                try {
                    var res = JSON.parse(txt);
                    var batch = self.mapIptvArray(res.channels || []);
                    if (offset === 0) stateRef.items = batch;
                    else {
                        for (var bi = 0; bi < batch.length; bi++) {
                            stateRef.items.push(batch[bi]);
                        }
                    }
                    stateRef.total = (typeof res.total === "number") ? res.total : stateRef.items.length;
                    stateRef.hasMore = !!res.has_more;
                    if (sec.kind === "iptv_fav") {
                        self.trayIptvCatCache["Favoritos"] = stateRef.items;
                    }
                } catch (e) {}
            }
            if (self.sideMenuOpen) self.renderSideMenu();
        });
    },

    maybeLazyLoadTray: function() {
        var sec = this.getActiveTraySection();
        if (!sec) return;
        if (sec.kind === "related") {
            if (this.relatedLoading || this.relatedExhausted) return;
            var relTotal = this.relatedItems ? this.relatedItems.length : 0;
            if (relTotal === 0) return;
            var relRow = Math.floor(this.sideMenuIdx / 4);
            var relRows = Math.ceil(relTotal / 4);
            if (relRow >= relRows - 1 || this.sideMenuIdx >= relTotal - 4) {
                this.fetchMoreRelated();
            }
            return;
        }
        if (sec.kind !== "iptv_fav" && sec.kind !== "iptv_cat" && sec.kind !== "iptv_search") return;
        var st = this.trayPaginated ? this.trayPaginated[sec.id] : null;
        if (!st || st.loading || !st.hasMore) return;
        var total = st.items ? st.items.length : 0;
        var focusedRow = Math.floor(this.sideMenuIdx / 4);
        var totalRows = Math.ceil(total / 4);
        if (focusedRow >= totalRows - 2 || this.sideMenuIdx >= total - 8) {
            this.fetchTrayChannelsPage(sec, total);
        }
    },

    onTraySectionClick: function(idx) {
        if (!this.traySections || idx < 0 || idx >= this.traySections.length) return;
        var sec = this.traySections[idx];
        if (sec && (sec.kind === "iptv_search" || sec.kind === "yt_tray_search")) {
            this.traySectionIdx = idx;
            this.openKeyboardForTray();
            return;
        }
        this.selectTraySection(idx, true);
    },

    selectTraySection: function(idx, dropToCards, forceFetch) {
        if (!this.traySections || idx < 0 || idx >= this.traySections.length) return;
        this.traySectionIdx = idx;
        this.sideMenuIdx = 0;
        this.trayRowOffset = 0;
        var sec = this.traySections[idx];
        var self = this;

        if (sec.kind === "current" || sec.kind === "results") {
            if (!this.castMode && sec.kind === "current" && this.items && this.cardIdx >= 0 && this.cardIdx < this.items.length) {
                this.sideMenuIdx = this.cardIdx;
            }
        }

        if (sec.kind === "feed") {
            if (!this.trayFeedItems) {
                this.trayLoading = true;
                if (dropToCards) this.trayFocusArea = "cards";
                this.renderSideMenu();
                this.resetSideMenuTimer();
                this.xhrGet(PROXY_URL + "/api/youtube/feed?limit=16", function(st, txt) {
                    self.trayLoading = false;
                    if (st === 200) {
                        try {
                            var data = JSON.parse(txt);
                            self.trayFeedItems = self.mapYtArray(data.items || [], true);
                        } catch (e) {}
                    }
                    if (self.sideMenuOpen) self.renderSideMenu();
                });
                return;
            }
        }

        if (sec.kind === "yt_search" || sec.kind === "yt_tray_search") {
            var chosenId = sec.id;
            var qStr = sec.query;
            if (!qStr) {
                this.trayLoading = false;
                if (dropToCards && !forceFetch) {
                    this.openKeyboardForTray();
                    return;
                }
                this.renderSideMenu();
                this.resetSideMenuTimer();
                return;
            }
            if (sec.kind === "yt_search") this.saveYtSearchTerm(qStr);
            this.buildTraySections(chosenId);
            if (forceFetch || !this.trayQueryCache[qStr]) {
                this.trayLoading = true;
                if (dropToCards) this.trayFocusArea = "cards";
                this.renderSideMenu();
                this.resetSideMenuTimer();
                this.xhrGet(PROXY_URL + "/api/youtube/search?limit=16&q=" + encodeURIComponent(qStr), function(st, txt) {
                    self.trayLoading = false;
                    if (st === 200) {
                        try {
                            var arr = JSON.parse(txt);
                            self.trayQueryCache[qStr] = self.mapYtArray(arr, true);
                        } catch (e) {}
                    }
                    if (self.sideMenuOpen) self.renderSideMenu();
                });
                return;
            }
        }

        if (sec.kind === "iptv_fav" || sec.kind === "iptv_cat" || sec.kind === "iptv_search") {
            if (sec.kind === "iptv_search" && !sec.query) {
                this.trayLoading = false;
                if (dropToCards && !forceFetch) {
                    this.openKeyboardForTray();
                    return;
                }
                this.renderSideMenu();
                this.resetSideMenuTimer();
                return;
            }
            var cachedState = this.trayPaginated ? this.trayPaginated[sec.id] : null;
            if (forceFetch || !cachedState || (!cachedState.loading && cachedState.items.length === 0 && cachedState.total === 0)) {
                if (dropToCards) this.trayFocusArea = "cards";
                this.fetchTrayChannelsPage(sec, 0);
                this.renderSideMenu();
                this.resetSideMenuTimer();
                return;
            }
        }

        this.trayLoading = false;
        if (dropToCards) this.trayFocusArea = "cards";
        this.renderSideMenu();
        this.resetSideMenuTimer();
    },

    openSideMenu: function() {
        var tray = document.getElementById("bottomTray");
        if (!tray) return;
        this.sideMenuOpen = true;
        this.trayFocusArea = "cards";
        this.trayLoading = false;
        this.trayRowOffset = 0;
        this.traySectionIdx = 0;
        this.traySections = [];
        var hasCurrentList = (this.playOrigin === "app") && !!(this.items && this.items.length > 0);
        var defaultSecId = this.castMode ? "related" : (hasCurrentList ? "current" : "iptv_fav");
        this.buildTraySections(defaultSecId);
        var osd = document.getElementById("playerOsd");
        if (osd) osd.style.display = "none";
        var lp = document.getElementById("playerLoadingPanel");
        this._loadingWasOpen = !!(lp && lp.style.display !== "none" && !this.offlinePromptOpen);
        if (this._loadingWasOpen && lp) lp.style.display = "none";
        tray.style.display = "block";
        this.selectTraySection(this.traySectionIdx, true);
    },

    closeSideMenu: function() {
        this.sideMenuOpen = false;
        this.trayLoading = false;
        this.trayRowOffset = 0;
        if (this.sideMenuTimer) {
            clearTimeout(this.sideMenuTimer);
            this.sideMenuTimer = null;
        }
        var tray = document.getElementById("bottomTray");
        if (tray) {
            tray.style.display = "none";
            tray.className = "bottom-tray mc-tray rows-1";
        }
        var lp = document.getElementById("playerLoadingPanel");
        if (this._loadingWasOpen && !this.hasStartedPlaying && this.isPlaying && !this.offlinePromptOpen && lp) {
            lp.style.display = "block";
        }
        this._loadingWasOpen = false;
    },

    resetSideMenuTimer: function() {
        if (this.sideMenuTimer) clearTimeout(this.sideMenuTimer);
        this.sideMenuTimer = setTimeout(function() {
            if (Main.view === "player" && Main.sideMenuOpen && !Main.kbOpen) {
                Main.closeSideMenu();
            }
        }, 15000);
    },

    trayCardIcon: function(it) {
        if (it.kind === "cast_music") return "music";
        if (it.kind === "cast_video") return "youtube";
        if (it.source === "files") return "folder";
        return "tv";
    },

    isTrayItemCurrent: function(it, idx, activeSec) {
        if (!it) return false;
        if (it.isQueue) return (it.queueIndex === this.castQueueIndex);
        if (this.castMode) {
            return !!(this.activeCastItem && it.url && it.url === this.activeCastItem.url);
        }
        var cur = this.currentChannelMeta;
        if (cur) {
            if (it.id && cur.id && it.id === cur.id) return true;
            if (it.streamUrl && cur.streamUrl && it.streamUrl === cur.streamUrl) return true;
        }
        return (activeSec && activeSec.kind === "current" && idx === this.cardIdx);
    },

    renderSideMenu: function() {
        var trayEl = document.getElementById("bottomTray");
        var secEl = document.getElementById("traySections");
        var cardsEl = document.getElementById("trayCards");
        var countEl = document.getElementById("trayCounter");
        var titleEl = document.getElementById("trayTitle");
        var hintEl = document.getElementById("trayHint");
        if (!cardsEl) return;

        var secs = this.buildTraySections();
        var activeSec = this.getActiveTraySection();

        if (secEl) {
            var sHtml = "";
            for (var si = 0; si < secs.length; si++) {
                var secObj = secs[si];
                var sCls = "tray-sec-btn";
                var isSearchSec = (secObj.kind === "iptv_search" || secObj.kind === "yt_tray_search");
                if (secObj.kind === "iptv_fav") sCls += " fav";
                if (isSearchSec) sCls += " search-pill";
                if (si === this.traySectionIdx) sCls += " active";
                if (this.trayFocusArea === "sections" && si === this.traySectionIdx) sCls += " focused";
                var iconHtml = isSearchSec ? '<svg class="ic"><use xlink:href="#i-search"></use></svg>' : '';
                sHtml += '<span class="' + sCls + '" onclick="Main.onTraySectionClick(' + si + ');">' + iconHtml + this.esc(secObj.label) + '</span>';
            }
            secEl.innerHTML = sHtml;
        }

        var list = this.getSideItems();
        var total = list.length;
        var pagSt = (this.trayPaginated && this.trayPaginated[activeSec.id]) ? this.trayPaginated[activeSec.id] : null;
        var totalKnown = (pagSt && typeof pagSt.total === "number" && pagSt.total > total) ? pagSt.total : total;
        var isLoadingInit = (this.trayLoading || (pagSt && pagSt.loading)) && total === 0;
        var isLoadingMore = !!(pagSt && pagSt.loading && total > 0);

        if (titleEl) {
            var countDisp = totalKnown ? (" (" + totalKnown + ")") : "";
            titleEl.innerHTML = this.esc(activeSec.label.toUpperCase()) + countDisp;
        }
        if (hintEl) {
            hintEl.innerHTML = (this.trayFocusArea === "sections")
                ? "ESQ/DIR: Secao | OK: Abrir/Buscar | BAIXO: Lista | CIMA/VOLTAR: Fechar"
                : "SETAS: Navegar | OK: Tocar | AMARELO: Buscar | VOLTAR: Fechar";
        }

        if (isLoadingInit) {
            if (trayEl) trayEl.className = "bottom-tray mc-tray rows-1";
            var waitMsg = this.castMode ? "Buscando videos no YouTube..." : "Carregando canais...";
            cardsEl.innerHTML = '<div class="mc-tray-empty">' + waitMsg + '</div>';
            if (countEl) countEl.innerHTML = "...";
            return;
        }

        if (total === 0) {
            if (trayEl) trayEl.className = "bottom-tray mc-tray rows-1";
            var isSearchEmpty = (activeSec.kind === "iptv_search" || activeSec.kind === "yt_tray_search");
            var emptyTray = "";
            if (isSearchEmpty) {
                emptyTray = activeSec.query
                    ? ('Nenhum resultado para "' + this.esc(activeSec.query) + '".')
                    : "Pesquise canais, programas ou conteudos sem sair do video.";
                emptyTray += '<div><span class="mc-tray-empty-btn" onclick="Main.openKeyboardForTray();">Digitar busca</span></div>';
            } else if (activeSec.kind === "iptv_fav") {
                emptyTray = "Nenhum canal favorito ainda. Use Buscar ou assista um canal para marcar!";
            } else {
                emptyTray = "Sem itens nesta secao. Use CIMA para trocar de aba ou buscar.";
            }
            cardsEl.innerHTML = '<div class="mc-tray-empty">' + emptyTray + '</div>';
            if (countEl) countEl.innerHTML = "0 / 0";
            return;
        }

        if (this.sideMenuIdx < 0) this.sideMenuIdx = 0;
        if (this.sideMenuIdx >= total) this.sideMenuIdx = total - 1;

        var cols = 4;
        var maxVisibleRows = 3;
        var totalRows = Math.ceil(total / cols);
        var focusedRow = Math.floor(this.sideMenuIdx / cols);

        if (this.trayFocusArea === "sections" && focusedRow === 0) {
            this.trayRowOffset = 0;
        } else {
            if (focusedRow < this.trayRowOffset) this.trayRowOffset = focusedRow;
            if (focusedRow >= this.trayRowOffset + maxVisibleRows) {
                this.trayRowOffset = focusedRow - maxVisibleRows + 1;
            }
        }
        var maxStartRow = Math.max(0, totalRows - maxVisibleRows);
        if (this.trayRowOffset > maxStartRow) this.trayRowOffset = maxStartRow;
        if (this.trayRowOffset < 0) this.trayRowOffset = 0;

        var visibleRows = (this.trayFocusArea === "sections" && this.trayRowOffset === 0)
            ? 1
            : ((this.trayRowOffset > 0) ? Math.min(maxVisibleRows, totalRows) : Math.min(maxVisibleRows, Math.max(1, focusedRow + 1)));
        if (trayEl) trayEl.className = "bottom-tray mc-tray rows-" + visibleRows;

        var startRow = this.trayRowOffset;
        var endRow = Math.min(totalRows, startRow + visibleRows);
        var html = "";

        for (var r = startRow; r < endRow; r++) {
            var rowCls = "mc-tray-row" + (r === endRow - 1 ? " last-row" : "");
            html += '<div class="' + rowCls + '">';
            var rowStart = r * cols;
            var rowEnd = Math.min(total, rowStart + cols);
            for (var i = rowStart; i < rowEnd; i++) {
                var it = list[i];
                var colIdx = i - rowStart;
                var isCur = this.isTrayItemCurrent(it, i, activeSec);
                var cls = "mc-tray-card" + ((colIdx === cols - 1) ? " last" : "");
                if (isCur) cls += " current";
                if (this.trayFocusArea === "cards" && i === this.sideMenuIdx) cls += " focused";

                var media = '<div class="mc-card-iconbg"></div>';
                if (it.fallbackThumb && it.fallbackThumb !== it.thumb) {
                    media += '<div class="mc-card-img" style="background-image:url(&quot;' + this.esc(it.fallbackThumb) + '&quot;);"></div>';
                }
                if (it.thumb) {
                    media += '<div class="mc-card-img" style="background-image:url(&quot;' + this.esc(it.thumb) + '&quot;);"></div>';
                } else if (!it.fallbackThumb) {
                    media += '<div class="mc-card-icon"><svg class="ic"><use xlink:href="#i-' + this.trayCardIcon(it) + '"></use></svg></div>';
                }
                media += '<div class="mc-card-shade"></div>';

                var badges = "";
                if (isCur) {
                    badges += '<span class="mc-card-badge playing">&#9654; NO AR</span>';
                } else if (it.kind === "cast_video") {
                    badges += '<span class="mc-card-badge yt">YOUTUBE</span>';
                } else if (it.kind === "cast_music") {
                    badges += '<span class="mc-card-badge">MUSICA</span>';
                } else if (it.source === "files") {
                    badges += '<span class="mc-card-badge">ARQUIVO</span>';
                } else {
                    badges += '<span class="mc-card-badge live">AO VIVO</span>';
                }

                if (it.watchLabel) {
                    badges += '<span class="mc-card-badge fav">&#9733; ' + this.esc(it.watchLabel) + '</span>';
                } else if (it.duration) {
                    badges += '<span class="mc-card-badge dur">' + this.esc(it.duration) + '</span>';
                } else if (it.quality && it.quality !== "Auto") {
                    badges += '<span class="mc-card-badge dur">' + this.esc(it.quality) + '</span>';
                }

                var subTxt = it.nowProgram ? ("Agora: " + it.nowProgram) : (it.sub || "");
                html += '<div class="' + cls + '" onclick="Main.selectSideItem(' + i + ');">' +
                    media + badges +
                    '<div class="mc-card-text">' +
                    '<div class="mc-card-title">' + this.esc(it.title || "Sem titulo") + '</div>' +
                    '<div class="mc-card-sub">' + this.esc(subTxt) + '</div>' +
                    '</div></div>';
            }
            html += '</div>';
        }
        cardsEl.innerHTML = html;
        if (countEl) {
            var isRelatedSec = (activeSec.kind === "related");
            var moreArrow = (endRow < totalRows || (pagSt && pagSt.hasMore) || (isRelatedSec && !this.relatedExhausted)) ? "  ↓" : "";
            var loadingTxt = (isLoadingMore || (isRelatedSec && this.relatedLoading)) ? " • Carregando..." : moreArrow;
            countEl.innerHTML = (this.sideMenuIdx + 1) + " / " + totalKnown + loadingTxt;
        }
        this.maybeLazyLoadTray();
    },

    selectSideItem: function(idx) {
        var sec = this.getActiveTraySection();
        var list = this.getSideItems();
        if (idx < 0 || idx >= list.length) return;
        this.closeSideMenu();
        var chosen = list[idx];
        if (chosen.isQueue) {
            var self = this;
            this.showLoadingPanel("FILA", chosen.title, "AUTO", "CARREGANDO ITEM DA PLAYLIST...");
            this.xhrPost(PROXY_URL + "/queue/play", {index: chosen.queueIndex}, function() {
                self.pollStatusNow();
            });
            return;
        }
        if ((sec.kind === "current" || sec.kind === "results") && this.playOrigin === "app") {
            this.cardIdx = idx;
        }
        if (typeof UI !== "undefined" && UI.rememberIptv && chosen.kind === "direct_ts" && chosen.source !== "files") {
            UI.rememberIptv(chosen);
        }
        this.playItemObj(chosen);
    },

    zapRelative: function(delta) {
        var self = this;
        if (this.castMode && this.castQueueCount > 1) {
            this.closeSideMenu();
            this.xhrPost(PROXY_URL + (delta >= 0 ? "/next" : "/previous"), {}, function() {
                self.pollStatusNow();
            });
            return;
        }
        if (this.castMode) {
            this.closeSideMenu();
            if (delta > 0) {
                this.playNextRecommended();
            } else if (this.castHistory && this.castHistory.length > 0) {
                var prevVid = this.castHistory.pop();
                this.playItemObj(prevVid, true);
            } else if (this.playOrigin === "app" && this.items && this.items.length > 1) {
                var prevIdx = (this.cardIdx - 1 + this.items.length) % this.items.length;
                this.playCard(prevIdx);
            }
            return;
        }
        if (this.playOrigin !== "app") {
            var favSt = this.trayPaginated && this.trayPaginated["iptv_fav"];
            var favList = (favSt && favSt.items && favSt.items.length > 0)
                ? favSt.items
                : ((typeof UI !== "undefined" && UI.home && UI.home.favorites && UI.home.favorites.length > 0) ? UI.mapFavs(UI.home.favorites) : []);
            if (!favList || favList.length === 0) return;
            var curIdx = -1;
            var curMeta = this.currentChannelMeta;
            for (var fi = 0; fi < favList.length; fi++) {
                if (curMeta && ((curMeta.id && favList[fi].id === curMeta.id) || (curMeta.streamUrl && favList[fi].streamUrl === curMeta.streamUrl))) {
                    curIdx = fi;
                    break;
                }
            }
            var nextFavIdx = (curIdx === -1) ? 0 : ((curIdx + delta + favList.length) % favList.length);
            var nextFav = favList[nextFavIdx];
            if (!nextFav) return;
            this.closeSideMenu();
            if (typeof UI !== "undefined" && UI.rememberIptv) UI.rememberIptv(nextFav);
            this.playItemObj(nextFav);
            return;
        }
        if (!this.items || this.items.length === 0) return;
        var nextIdx = (this.cardIdx + delta + this.items.length) % this.items.length;
        this.closeSideMenu();
        this.playCard(nextIdx);
    },

    fmtTime: function(sec) {
        if (isNaN(sec) || sec < 0) return "0:00";
        var total = Math.floor(sec);
        var h = Math.floor(total / 3600);
        var m = Math.floor((total % 3600) / 60);
        var s = total % 60;
        if (h > 0) {
            return h + ":" + (m < 10 ? "0" : "") + m + ":" + (s < 10 ? "0" : "") + s;
        }
        return m + ":" + (s < 10 ? "0" : "") + s;
    },

    bindVideoEvents: function() {
        var self = this;
        if (!this.videoEl) return;
        this.videoEl.addEventListener("canplay", function() {
            logToPC("video_canplay");
            self.hideLoadingPanel();
        });
        this.videoEl.addEventListener("playing", function() {
            logToPC("video_playing");
            self.hasStartedPlaying = true;
            self.streamEnded = false;
            self.isPaused = false;
            self.hideLoadingPanel();
            document.getElementById("osdState").innerHTML = "REPRODUZINDO";
        });
        this.videoEl.addEventListener("stalled", function() {
            logToPC("video_stalled");
            if (self.isPlaying && !self.isPaused) {
                self.showLoadingPanel(
                    document.getElementById("loadBadge").innerHTML,
                    document.getElementById("osdTitle").innerHTML,
                    document.getElementById("loadQual").innerHTML,
                    "CONEXAO LENTA / AGUARDANDO DADOS..."
                );
            }
        });
        this.videoEl.addEventListener("waiting", function() {
            document.getElementById("osdState").innerHTML = "BUFFERING...";
            if (self.hasStartedPlaying && !self.isPaused) {
                self.stallCount++;
                self.showLoadingPanel(
                    document.getElementById("loadBadge").innerHTML,
                    document.getElementById("osdTitle").innerHTML,
                    document.getElementById("loadQual").innerHTML,
                    "REBUFFERING (TRAVOU " + self.stallCount + "x)..."
                );
                if (self.stallCount >= 2 && !self.reportedSlow) {
                    self.reportedSlow = true;
                    var kbps = (self.lastProxyStats && self.lastProxyStats.kbps) ? self.lastProxyStats.kbps : 0;
                    self.sendChannelFeedback("stall", kbps);
                }
            }
        });
        this.videoEl.addEventListener("error", function() {
            var code = self.videoEl.error ? self.videoEl.error.code : "?";
            logToPC("video_err=" + code);
            var gotBytes = (self.lastProxyStats && self.lastProxyStats.bytes_sent > 0);
            if (!self.castMode && (!gotBytes || !IS_WEB_PREVIEW)) {
                if (!self.playFallback()) self.showOfflinePrompt("Canal offline ou sem resposta (" + code + ").");
                return;
            }
            if (IS_WEB_PREVIEW) {
                document.getElementById("osdState").innerHTML = "CODEC NAO SUPORTADO NO PC";
                self.showLoadingPanel(
                    document.getElementById("loadBadge").innerHTML,
                    document.getElementById("osdTitle").innerHTML,
                    document.getElementById("loadQual").innerHTML,
                    "SIMULADOR WEB: Chrome nao decodifica este codec (ex: H.265); na TV roda normal | VOLTAR p/ sair"
                );
                self.showOsd();
                return;
            }
            if (!self.playFallback()) self.showOfflinePrompt("Erro de reproducao (" + code + ").");
        });
        this.videoEl.addEventListener("timeupdate", function() {
            var rawCur = self.videoEl.currentTime || 0;
            var curBase = self.castMode ? (self.castSeekOffset || 0) : (self.directSeekOffset || 0);
            var cur = curBase + rawCur;
            var rawDur = self.videoEl.duration || 0;
            var dur = (self.castMode && self.castDuration > 0) ? self.castDuration : rawDur;
            if (!self.castMode && isFinite(rawDur) && rawDur > 0) {
                // The relay starts at the saved/seek offset, so WebKit reports
                // the remaining time as duration. Show the absolute position.
                dur = curBase + rawDur;
            }
            if (!self.castMode && self.mediaDuration > 0) {
                dur = self.mediaDuration;
            }
            if (rawCur > 0.2 && !self.offlinePromptOpen) {
                self.hasStartedPlaying = true;
                self.hideLoadingPanel();
            }
            if (rawCur >= 15 && self.stallCount === 0 && !self.reportedOk && self.currentChannelMeta && !self.offlinePromptOpen) {
                self.reportedOk = true;
                self.liveRetryCount = 0;
                var kbps = (self.lastProxyStats && self.lastProxyStats.kbps) ? self.lastProxyStats.kbps : 0;
                self.sendChannelFeedback("ok", kbps);
            }
            // Live TS/HLS currentTime/duration can be negative or Infinity.
            // The EPG bar (renderOsdEpg) owns the live progress indicator.
            if (self.isLiveChannel()) return;
            if (self.isResumableItem(self.currentChannelMeta)) {
                var nowMs = new Date().getTime();
                if ((nowMs - (self.lastResumeSaveTs || 0)) >= 5000) {
                    self.lastResumeSaveTs = nowMs;
                    self.saveResumePosition(false);
                }
            }
            var tEl = document.getElementById("osdTime");
            var pEl = document.getElementById("osdProgress");
            if (tEl) tEl.innerHTML = self.fmtTime(cur) + " / " + (dur > 0 && isFinite(dur) ? self.fmtTime(dur) : "--:--");
            if (pEl && dur > 0 && isFinite(dur)) {
                pEl.style.width = Math.min(100, (cur / dur) * 100) + "%";
            }
        });
        this.videoEl.addEventListener("ended", function() {
            if (self.streamEnded) return;
            self.streamEnded = true;
            logToPC("video_ended");
            if (self.castMode) {
                self.playNextRecommended();
                return;
            }
            if (self.isPlaying && self.currentStreamUrl) {
                if (!self.hasStartedPlaying && (!self.lastProxyStats || self.lastProxyStats.bytes_sent === 0)) {
                    if (!self.playFallback()) self.showOfflinePrompt("Canal offline ou fora do ar.");
                    return;
                }
                var isVod = self.isResumableItem(self.currentChannelMeta);
                if (isVod) {
                    var rawEndDur = self.videoEl.duration || 0;
                    var rawEndCur = self.videoEl.currentTime || 0;
                    var pos = (self.directSeekOffset || 0) + (self.videoEl.currentTime || 0);
                    if (!(pos > 0) || !isFinite(pos)) pos = self.directSeekOffset || 0;
                    var nearNaturalEnd = (self.mediaDuration > 0 && pos >= self.mediaDuration - 20)
                        || (isFinite(rawEndDur) && rawEndDur > 0 && rawEndCur >= rawEndDur - 3);
                    var endedAtResume = (self.vodResumeAt !== null && Math.abs(pos - self.vodResumeAt) < 25);
                    if (nearNaturalEnd || (self.vodEndedOnce && endedAtResume)) {
                        // The resumed stream ended almost immediately: this was
                        // the real end of the film, not another mid-film drop.
                        self.clearResumePosition(self.currentChannelMeta, self.currentStreamUrl);
                        self.isPlaying = false;
                        document.getElementById("osdState").innerHTML = "FIM DO FILME";
                        self.showLoadingPanel(
                            self.currentStreamBadge,
                            self.currentStreamTitle,
                            (self.currentChannelMeta && self.currentChannelMeta.quality) ? self.currentChannelMeta.quality : "AUTO",
                            "FIM DO FILME - VOLTAR P/ SAIR | CIMA/BAIXO: TROCAR"
                        );
                        self.showOsd();
                        return;
                    }
                    if (!self.vodEndedOnce && pos > 8) {
                        self.vodEndedOnce = true;
                        self.vodResumeAt = pos;
                        self.saveResumePosition(true);
                        document.getElementById("osdState").innerHTML = "RETOMANDO...";
                        self.showLoadingPanel(
                            self.currentStreamBadge,
                            self.currentStreamTitle,
                            (self.currentChannelMeta && self.currentChannelMeta.quality) ? self.currentChannelMeta.quality : "AUTO",
                            "RETOMANDO DE " + self.fmtTime(pos) + "..."
                        );
                        self.showOsd();
                        if (self.liveRetryTimer) clearTimeout(self.liveRetryTimer);
                        self.liveRetryTimer = setTimeout(function() {
                            self.liveRetryTimer = null;
                            if (self.view === "player" && self.isPlaying && !self.castMode) {
                                self.reconnectLiveStream(false);
                            }
                        }, 800);
                        return;
                    }
                    if (!self.playFallback()) {
                        self.isPlaying = false;
                        document.getElementById("osdState").innerHTML = "FIM DO FILME";
                        self.showLoadingPanel(
                            self.currentStreamBadge,
                            self.currentStreamTitle,
                            (self.currentChannelMeta && self.currentChannelMeta.quality) ? self.currentChannelMeta.quality : "AUTO",
                            "FIM DO FILME - VOLTAR P/ SAIR | CIMA/BAIXO: TROCAR"
                        );
                        self.showOsd();
                    }
                    return;
                }
                var playedSec = ((new Date().getTime()) - (self.playStartTs || 0)) / 1000.0;
                var maxAutoRetries = (self.hasStartedPlaying && playedSec >= 12) ? 3 : 1;
                if (self.liveRetryCount < maxAutoRetries) {
                    self.liveRetryCount++;
                    document.getElementById("osdState").innerHTML = "RECONECTANDO...";
                    self.showLoadingPanel(
                        self.currentStreamBadge,
                        self.currentStreamTitle,
                        (self.currentChannelMeta && self.currentChannelMeta.quality) ? self.currentChannelMeta.quality : "AUTO",
                        "SINAL INTERROMPIDO - RECONECTANDO (" + self.liveRetryCount + "/" + maxAutoRetries + ")..."
                    );
                    self.showOsd();
                    if (self.liveRetryTimer) clearTimeout(self.liveRetryTimer);
                    self.liveRetryTimer = setTimeout(function() {
                        self.liveRetryTimer = null;
                        if (self.view === "player" && self.isPlaying && !self.castMode) {
                            self.reconnectLiveStream(false);
                        }
                    }, 1500);
                } else if (!self.playFallback()) {
                    document.getElementById("osdState").innerHTML = "SINAL ENCERROU";
                    self.showLoadingPanel(
                        self.currentStreamBadge,
                        self.currentStreamTitle,
                        (self.currentChannelMeta && self.currentChannelMeta.quality) ? self.currentChannelMeta.quality : "AUTO",
                        "TRANSMISSAO INTERROMPIDA - OK P/ RECONECTAR | CIMA/BAIXO: TROCAR"
                    );
                    self.showOsd();
                }
            }
        });
    },

    pollStatusNow: function() {
        if (this.pollTimer) clearTimeout(this.pollTimer);
        this.pollStatus();
    },

    pollStatus: function() {
        var self = this;
        if (this.pollTimer) {
            clearTimeout(this.pollTimer);
            this.pollTimer = null;
        }
        var mySeq = ++this.pollSeq;
        this.xhrGet(PROXY_URL + "/status?_t=" + (new Date().getTime()), function(st, txt) {
            if (mySeq !== self.pollSeq) return;
            if (st === 200) {
                self.pollFailCount = 0;
                if (!self.proxyOnline) {
                    self.applyProxyUrl(PROXY_URL, false);
                }
                try {
                    var data = JSON.parse(txt);
                    if (data.stream_stats) {
                        self.lastProxyStats = data.stream_stats;
                        if (self.view === "player") {
                            self.updateLoadingMetrics(data.stream_stats);
                        }
                    }
                    if (data.iptv_version) {
                        if (self.knownIptvVersion === 0) {
                            self.knownIptvVersion = data.iptv_version;
                        } else if (data.iptv_version > self.knownIptvVersion && !self.pendingUpdate) {
                            self.pendingUpdate = true;
                            self.showVolToast(data.iptv_event || "Lista IPTV atualizada!");
                        }
                    }
                    if (data.status === "extracting" && self.view === "player" && self.castMode) {
                        document.getElementById("osdState").innerHTML = "EXTRAINDO...";
                        document.getElementById("loadState").innerHTML = "EXTRAINDO STREAM DO YOUTUBE...";
                    } else if (data.status === "error" && self.castMode) {
                        document.getElementById("osdState").innerHTML = "ERRO: " + self.esc(data.error || "falha");
                        document.getElementById("loadState").innerHTML = "ERRO: " + self.esc(data.error || "falha");
                        self.showOsd();
                    } else if (data.status === "ready" || data.status === "playing") {
                        if (self.castStopPending) {
                            // Wait for in-flight /stop confirmation before reacting to server status
                        } else if (self.view === "player" && !self.castMode && self.isPlaying) {
                            // Never hijack active live IPTV / local file playback
                        } else {
                            self.castHasNext = !!data.has_next;
                            var prevQc = self.castQueueCount;
                            self.castQueueCount = data.queue_count || 0;
                            self.castQueueIndex = (typeof data.queue_index === "number") ? data.queue_index : -1;
                            if (self.castQueueCount > 1 && self.castQueueCount !== prevQc) {
                                self.fetchCastQueue();
                            }
                            if (data.duration && data.duration > 0) {
                                self.castDuration = data.duration;
                            }
                            var key = String(data.cast_epoch || 0) + "::" + (data.original_url || "") + "::" + (data.title || "");
                            if (key && key !== self.activeCastKey && key !== self.dismissedCastKey) {
                                self.activeCastKey = key;
                                self.castMode = true;
                                self.castPlayPending = false;
                                self.playOrigin = "cast";
                                self.castSeekOffset = 0;
                                self.castDuration = data.duration || 0;
                                self.pendingSeekTarget = null;
                                if (!self.activeCastItem || self.activeCastItem.url !== (data.original_url || "")) {
                                    self.activeCastItem = {
                                        kind: (data.media_type === "music") ? "cast_music" : "cast_video",
                                        url: data.original_url || "",
                                        title: data.title || ""
                                    };
                                }
                                if (self.castQueueCount > 1) self.fetchCastQueue();
                                if (self.relatedForKey !== key || !self.relatedItems || self.relatedItems.length === 0) {
                                    self.fetchRelatedFor({
                                        kind: (data.media_type === "music") ? "cast_music" : "cast_video",
                                        url: data.original_url || "",
                                        title: data.title || ""
                                    }, key);
                                }
                                self.openPlayer((data.media_type || "video").toUpperCase(), data.title || "Cast", PROXY_URL + "/cast_stream.ts", null);
                            }
                        }
                    } else if (data.status === "idle" && self.castMode && self.view === "player") {
                        var pendingMs = (new Date().getTime()) - (self.castPlayPendingTs || 0);
                        if (self.castPlayPending && pendingMs < 10000) {
                            // Transient idle during an autoplay/extract transition; keep waiting.
                        } else {
                            self.stopPlayback(false);
                        }
                    }
                } catch (e) {}
            } else {
                self.pollFailCount++;
                if (self.pollFailCount >= 3) {
                    self.proxyOnline = false;
                    if (!self.isDiscovering) {
                        self.setProxyBadge(false, "Proxy Offline");
                    }
                    var elapsed = new Date().getTime() - self.lastDiscoveryTs;
                    var canAutoScan = (self.view === "browse" && self.pollFailCount >= 3)
                        || (self.view === "player" && !self.isPlaying && self.pollFailCount >= 6);
                    if (canAutoScan && !self.isDiscovering && elapsed > 30000) {
                        self.resolveProxy(false, function(ok) {
                            if (ok) {
                                self.initEventStream();
                                if (self.items.length === 0) {
                                    self.reloadCurrentTab();
                                }
                            }
                        });
                    }
                }
            }
            var nextDelay = (self.view === "player") ? 1000 : 2500;
            self.pollTimer = setTimeout(function() { self.pollStatus(); }, nextDelay);
        });
    },

    onKeyDown: function(e) {
        var code = e ? e.keyCode : 0;
        var KEY_LEFT = (tvKey && tvKey.KEY_LEFT) ? tvKey.KEY_LEFT : 4;
        var KEY_RIGHT = (tvKey && tvKey.KEY_RIGHT) ? tvKey.KEY_RIGHT : 5;
        var KEY_UP = (tvKey && tvKey.KEY_UP) ? tvKey.KEY_UP : 29460;
        var KEY_DOWN = (tvKey && tvKey.KEY_DOWN) ? tvKey.KEY_DOWN : 29461;
        var KEY_ENTER = (tvKey && tvKey.KEY_ENTER) ? tvKey.KEY_ENTER : 29443;
        var KEY_RETURN = (tvKey && tvKey.KEY_RETURN) ? tvKey.KEY_RETURN : 88;
        var KEY_EXIT = (tvKey && tvKey.KEY_EXIT) ? tvKey.KEY_EXIT : 45;
        var KEY_STOP = (tvKey && tvKey.KEY_STOP) ? tvKey.KEY_STOP : 70;
        var KEY_PLAY = (tvKey && tvKey.KEY_PLAY) ? tvKey.KEY_PLAY : 71;
        var KEY_PAUSE = (tvKey && tvKey.KEY_PAUSE) ? tvKey.KEY_PAUSE : 74;
        var KEY_PLAY_PAUSE = (tvKey && tvKey.KEY_PLAY_PAUSE) ? tvKey.KEY_PLAY_PAUSE : 10252;
        var KEY_RED = (tvKey && tvKey.KEY_RED) ? tvKey.KEY_RED : 403;
        var KEY_GREEN = (tvKey && tvKey.KEY_GREEN) ? tvKey.KEY_GREEN : 404;
        var KEY_YELLOW = (tvKey && tvKey.KEY_YELLOW) ? tvKey.KEY_YELLOW : 405;
        var KEY_BLUE = (tvKey && tvKey.KEY_BLUE) ? tvKey.KEY_BLUE : 406;
        var KEY_VOL_UP = (tvKey && tvKey.KEY_VOL_UP) ? tvKey.KEY_VOL_UP : ((tvKey && tvKey.KEY_VOLUP) ? tvKey.KEY_VOLUP : 7);
        var KEY_VOL_DOWN = (tvKey && tvKey.KEY_VOL_DOWN) ? tvKey.KEY_VOL_DOWN : ((tvKey && tvKey.KEY_VOLDOWN) ? tvKey.KEY_VOLDOWN : 11);
        var KEY_MUTE = (tvKey && tvKey.KEY_MUTE) ? tvKey.KEY_MUTE : 449;

        var isVolUp = (code === KEY_VOL_UP || code === 7 || code === 175 || code === 447);
        var isVolDown = (code === KEY_VOL_DOWN || code === 11 || code === 174 || code === 448);
        var isMute = (code === KEY_MUTE || (tvKey ? code === 27 : false) || code === 173 || code === 449);

        if (isVolUp) {
            this.adjustVolume(1);
            return false;
        }
        if (isVolDown) {
            this.adjustVolume(-1);
            return false;
        }
        if (isMute) {
            this.toggleMute();
            return false;
        }

        var isLeft = (code === KEY_LEFT || code === 37 || code === 4);
        var isRight = (code === KEY_RIGHT || code === 39 || code === 5);
        var isUp = (code === KEY_UP || code === 38 || code === 29460);
        var isDown = (code === KEY_DOWN || code === 40 || code === 29461);
        var isEnter = (code === KEY_ENTER || code === 13 || code === 29443);
        var isReturn = (code === KEY_RETURN || code === 88 || code === 10009 || (!tvKey && code === 27));
        var isExit = (code === KEY_EXIT || code === 45 || code === 10182);
        var isRed = (code === KEY_RED || code === 403 || code === 108 || (!tvKey && code === 112));
        var isGreen = (code === KEY_GREEN || code === 404 || code === 20 || (!tvKey && code === 113));
        var isYellow = (code === KEY_YELLOW || code === 405 || code === 21 || (!tvKey && code === 114));
        var isBlue = (code === KEY_BLUE || code === 406 || code === 22 || (!tvKey && code === 115));
        var KEY_CH_UP = (tvKey && tvKey.KEY_CH_UP) ? tvKey.KEY_CH_UP : 68;
        var KEY_CH_DOWN = (tvKey && tvKey.KEY_CH_DOWN) ? tvKey.KEY_CH_DOWN : 65;
        var isChUp = (code === KEY_CH_UP || code === 68 || code === 427);
        var isChDown = (code === KEY_CH_DOWN || code === 65 || code === 428);

        // On-Screen Keyboard modal navigation (works over browse, settings, search, or player tray)
        if (this.kbOpen) {
            if (isReturn) {
                this.closeKeyboard(true);
                return false;
            }
            if (isYellow || code === 8 || code === 46) {
                if (this.kbText.length > 0) {
                    this.kbText = this.kbText.substring(0, this.kbText.length - 1);
                    this.renderKeyboard();
                }
                return false;
            }
            if (isRed) {
                this.kbText = "";
                this.renderKeyboard();
                return false;
            }
            if (isGreen || code === KEY_PLAY || code === 71 || code === 415) {
                this.closeKeyboard(true, true);
                this.submitSearch();
                return false;
            }
            if (isUp) {
                if (this.kbRow > 0) {
                    if (this.kbRow === 1) {
                        this.kbRow = 0;
                        this.kbCol = (this.kbCol >= 5) ? 2 : ((this.kbCol === 3 || this.kbCol === 4) ? 1 : 0);
                    } else {
                        this.kbRow--;
                        this.kbCol = Math.min(this.kbCol, this.kbRows[this.kbRow].length - 1);
                    }
                    this.renderKeyboard();
                }
                return false;
            }
            if (isDown) {
                if (this.kbRow < this.kbRows.length - 1) {
                    if (this.kbRow === 0) {
                        this.kbRow = 1;
                        this.kbCol = (this.kbCol === 2) ? 5 : ((this.kbCol === 1) ? 3 : 2);
                    } else {
                        this.kbRow++;
                        this.kbCol = Math.min(this.kbCol, this.kbRows[this.kbRow].length - 1);
                    }
                    this.renderKeyboard();
                }
                return false;
            }
            if (isLeft) {
                if (this.kbCol > 0) this.kbCol--;
                else this.kbCol = this.kbRows[this.kbRow].length - 1;
                this.renderKeyboard();
                return false;
            }
            if (isRight) {
                this.kbCol = (this.kbCol + 1) % this.kbRows[this.kbRow].length;
                this.renderKeyboard();
                return false;
            }
            if (isEnter) {
                this.pressKbKey(this.kbRow, this.kbCol);
                return false;
            }
            if (code >= 65 && code <= 90) {
                this.kbText += String.fromCharCode(code + 32);
                this.renderKeyboard();
                return false;
            }
            if (code >= 48 && code <= 57) {
                this.kbText += String.fromCharCode(code);
                this.renderKeyboard();
                return false;
            }
            if (code === 32) {
                this.kbText += " ";
                this.renderKeyboard();
                return false;
            }
            return false;
        }

        if (this.view === "player") {
            if (isRed) {
                this.closeSideMenu();
                this.markCurrentChannelBad();
                return false;
            }
            if (isChUp) {
                this.zapRelative(1);
                return false;
            }
            if (isChDown) {
                this.zapRelative(-1);
                return false;
            }
            if (this.epgGuideOpen) {
                if (isReturn) {
                    this.closeEpgGuide();
                    return false;
                }
                if (isLeft) {
                    this.epgGuideBtnIdx = (this.epgGuideBtnIdx + 3) % 4;
                    this.renderEpgGuide();
                    return false;
                }
                if (isRight) {
                    this.epgGuideBtnIdx = (this.epgGuideBtnIdx + 1) % 4;
                    this.renderEpgGuide();
                    return false;
                }
                if (isUp) {
                    if (this.epgGuideScroll > 0) {
                        this.epgGuideScroll--;
                        this.renderEpgGuide();
                    }
                    return false;
                }
                if (isDown) {
                    var gSlots = this.getEpgGuideSlots(this.currentChannelMeta);
                    if (this.epgGuideScroll + 3 < gSlots.length) {
                        this.epgGuideScroll++;
                        this.renderEpgGuide();
                    }
                    return false;
                }
                if (isEnter) {
                    if (this.epgGuideBtnIdx === 0) this.toggleChannelFavorite();
                    else if (this.epgGuideBtnIdx === 1) { this.closeEpgGuide(); this.openSideMenu(); }
                    else if (this.epgGuideBtnIdx === 2) this.refreshChannelEpgGuide();
                    else this.closeEpgGuide();
                    return false;
                }
                return false;
            }
            if (this.sideMenuOpen) {
                var sideList = this.getSideItems();
                var curSec = this.getActiveTraySection();
                if (isReturn) {
                    this.closeSideMenu();
                    return false;
                }
                if (isYellow) {
                    this.openKeyboardForTray();
                    return false;
                }
                if (this.trayFocusArea === "sections") {
                    var secCount = (this.traySections && this.traySections.length) ? this.traySections.length : 0;
                    if (isLeft && secCount > 0) {
                        var nextSecL = (this.traySectionIdx > 0) ? (this.traySectionIdx - 1) : (secCount - 1);
                        this.selectTraySection(nextSecL, false);
                    } else if (isRight && secCount > 0) {
                        var nextSecR = (this.traySectionIdx + 1) % secCount;
                        this.selectTraySection(nextSecR, false);
                    } else if (isDown) {
                        if (curSec && (curSec.kind === "iptv_search" || curSec.kind === "yt_tray_search") && sideList.length === 0) {
                            this.openKeyboardForTray();
                            return false;
                        }
                        if (sideList.length > 0) {
                            this.trayFocusArea = "cards";
                            this.renderSideMenu();
                        }
                        this.resetSideMenuTimer();
                    } else if (isEnter) {
                        if (curSec && (curSec.kind === "iptv_search" || curSec.kind === "yt_tray_search")) {
                            this.openKeyboardForTray();
                            return false;
                        }
                        this.selectTraySection(this.traySectionIdx, true);
                    } else if (isUp) {
                        this.closeSideMenu();
                    }
                    return false;
                }
                if (isLeft) {
                    if (sideList.length > 0 && this.sideMenuIdx > 0) {
                        this.sideMenuIdx--;
                        this.renderSideMenu();
                    }
                    this.resetSideMenuTimer();
                    return false;
                }
                if (isRight) {
                    if (sideList.length > 0 && this.sideMenuIdx < sideList.length - 1) {
                        this.sideMenuIdx++;
                        this.renderSideMenu();
                    }
                    this.resetSideMenuTimer();
                    return false;
                }
                if (isUp) {
                    if (this.sideMenuIdx >= 4) {
                        this.sideMenuIdx -= 4;
                    } else {
                        this.trayFocusArea = "sections";
                    }
                    this.renderSideMenu();
                    this.resetSideMenuTimer();
                    return false;
                }
                if (isDown) {
                    if (sideList.length > 0) {
                        if (this.sideMenuIdx + 4 < sideList.length) {
                            this.sideMenuIdx += 4;
                            this.renderSideMenu();
                        } else if (Math.floor(this.sideMenuIdx / 4) < Math.floor((sideList.length - 1) / 4)) {
                            this.sideMenuIdx = sideList.length - 1;
                            this.renderSideMenu();
                        }
                    }
                    this.resetSideMenuTimer();
                    return false;
                }
                if (isEnter) {
                    if (sideList.length > 0) {
                        this.selectSideItem(this.sideMenuIdx);
                    } else if (curSec && (curSec.kind === "iptv_search" || curSec.kind === "yt_tray_search")) {
                        this.openKeyboardForTray();
                    }
                    return false;
                }
                if (code === KEY_STOP || code === 413) {
                    this.stopPlayback(true);
                    return false;
                }
                if (isExit && widgetAPI && widgetAPI.sendExitEvent) {
                    this.stopPlayback(true);
                    widgetAPI.sendExitEvent();
                    return false;
                }
                return false;
            }
            if (isReturn || code === KEY_STOP || code === 413) {
                this.stopPlayback(true);
                return false;
            }
            if (this.offlinePromptOpen && isEnter) {
                this.markCurrentChannelBad();
                return false;
            }
            if (code === KEY_PLAY || code === KEY_PAUSE || code === KEY_PLAY_PAUSE || code === 32 || code === 415) {
                this.togglePlayPause();
                return false;
            }
            if (isEnter) {
                if (this.isOsdVisible() && this.isLiveChannel()) {
                    this.activateOsdControl();
                } else {
                    this.togglePlayPause();
                }
                return false;
            }
            if (isLeft || code === 412) {
                if (this.isLiveChannel()) {
                    if (this.isOsdVisible()) {
                        this.moveOsdFocus(-1);
                    } else {
                        this.osdFocusRow = "bottom";
                        this.osdFocusIdx = 1;
                        this.showEpgOverlay();
                    }
                } else {
                    this.seekBy(-10);
                }
                return false;
            }
            if (isRight || code === 417) {
                if (this.isLiveChannel()) {
                    if (this.isOsdVisible()) {
                        this.moveOsdFocus(1);
                    } else {
                        this.osdFocusRow = "bottom";
                        this.osdFocusIdx = 1;
                        this.showEpgOverlay();
                    }
                } else {
                    this.seekBy(10);
                }
                return false;
            }
            if (isUp) {
                if (this.isOsdVisible() && this.isLiveChannel() && this.osdFocusRow === "bottom") {
                    this.osdFocusRow = "top";
                    this.showOsd();
                } else {
                    this.openSideMenu();
                }
                return false;
            }
            if (isDown) {
                if (this.isOsdVisible() && this.isLiveChannel() && this.osdFocusRow === "top") {
                    this.osdFocusRow = "bottom";
                    this.showOsd();
                } else {
                    this.openSideMenu();
                }
                return false;
            }
            if (isExit && widgetAPI && widgetAPI.sendExitEvent) {
                this.stopPlayback(true);
                widgetAPI.sendExitEvent();
                return false;
            }
            return false;
        }

        // Physical USB keyboard typing directly from Browse view
        var isAlphaNum = ((code >= 65 && code <= 90) || (code >= 48 && code <= 57) || (code >= 96 && code <= 105));
        if (isAlphaNum) {
            var inpK = document.getElementById("searchInput");
            if (inpK) {
                var ch = (code >= 96) ? String.fromCharCode(code - 48) : ((code >= 65) ? String.fromCharCode(code + 32) : String.fromCharCode(code));
                inpK.value = (inpK.value || "") + ch;
                this.usbTypedInSearch = true;
                this.focusZone = "search";
                this.searchFocusIdx = 0;
                this.updateFocusUI();
            }
            return false;
        }

        // Browse view color & page shortcuts
        if (isChUp && this.items.length > 0) {
            this.focusZone = "grid";
            this.cardIdx = Math.max(0, this.cardIdx - (this.activeTab === 0 ? 8 : this.pageSize));
            this.updateFocusUI();
            return false;
        }
        if (isChDown && this.items.length > 0) {
            this.focusZone = "grid";
            this.cardIdx = Math.min(this.items.length - 1, this.cardIdx + (this.activeTab === 0 ? 8 : this.pageSize));
            if (this.activeTab === 0 && this.cardIdx >= this.items.length - 4) this.loadNextYtMore();
            this.updateFocusUI();
            return false;
        }
        if (isBlue) {
            if (this.pendingUpdate) {
                this.applyPendingUpdate();
                return false;
            }
            if (this.activeTab === 1) {
                this.toggleIptvFavorites();
                return false;
            }
        }
        if (this.activeTab === 1) {
            if (isRed) { this.toggleIptvFavorites(); return false; }
            if (isGreen) { this.cycleQuality(); return false; }
            if (isYellow) { this.toggleHideUnstable(); return false; }
        } else if (isYellow) {
            this.openKeyboard();
            return false;
        }

        if (isExit && widgetAPI && widgetAPI.sendExitEvent) {
            widgetAPI.sendExitEvent();
            return false;
        }

        if (this.focusZone === "search" && this.searchFocusIdx === 0) {
            if (isDown) {
                this.focusAnchor();
                this.usbTypedInSearch = false;
                if (this.activeTab === 1) {
                    this.focusZone = "filters";
                    this.filterFocusIdx = this.iptvCatIdx || 0;
                } else if (this.activeTab === 0 && this.getVisibleYtHistory().length > 0) {
                    this.focusZone = "ytHistory";
                    this.ytHistoryIdx = 0;
                } else {
                    this.focusZone = (this.items.length > 0) ? "grid" : "tabs";
                }
                this.updateFocusUI();
                return false;
            }
            if (isUp) {
                this.focusAnchor();
                this.usbTypedInSearch = false;
                this.focusZone = "tabs";
                this.updateFocusUI();
                return false;
            }
            if (isRight) {
                this.focusAnchor();
                this.usbTypedInSearch = false;
                this.searchFocusIdx = 1;
                this.updateFocusUI();
                return false;
            }
            if (isEnter) {
                if (this.usbTypedInSearch) {
                    this.submitSearch();
                } else {
                    this.openKeyboard();
                }
                return false;
            }
            if (code === 8 || code === 46) {
                this.backspaceSearch();
                return false;
            }
            if (code === 32) {
                var inpS = document.getElementById("searchInput");
                if (inpS) {
                    inpS.value = (inpS.value || "") + " ";
                    this.usbTypedInSearch = true;
                }
                return false;
            }
            if (isReturn) {
                this.focusAnchor();
                this.usbTypedInSearch = false;
                this.focusZone = "tabs";
                this.updateFocusUI();
                return false;
            }
            return false;
        }

        if (isReturn) {
            if (this.focusZone === "grid" || this.focusZone === "filters" || this.focusZone === "ytHistory") {
                this.focusZone = "tabs";
                this.updateFocusUI();
            } else if (widgetAPI && widgetAPI.sendReturnEvent) {
                widgetAPI.sendReturnEvent();
            }
            return false;
        }

        if (this.focusZone === "tabs") {
            if (isLeft) {
                this.tabFocusIdx = (this.tabFocusIdx + 3) % 4;
                this.updateFocusUI();
            } else if (isRight) {
                this.tabFocusIdx = (this.tabFocusIdx + 1) % 4;
                this.updateFocusUI();
            } else if (isEnter) {
                this.selectTab(this.tabFocusIdx);
            } else if (isDown) {
                this.focusZone = "search";
                this.searchFocusIdx = 0;
                this.usbTypedInSearch = false;
                this.updateFocusUI();
                var inp = document.getElementById("searchInput");
                if (inp && inp.focus) { try { inp.focus(); } catch (e1) {} }
            }
            return false;
        }

        if (this.focusZone === "search") {
            if (isLeft) {
                this.searchFocusIdx = Math.max(0, this.searchFocusIdx - 1);
                this.updateFocusUI();
                if (this.searchFocusIdx === 0) {
                    var inp2 = document.getElementById("searchInput");
                    if (inp2 && inp2.focus) { try { inp2.focus(); } catch (e2) {} }
                }
            } else if (isRight) {
                this.searchFocusIdx = Math.min(4, this.searchFocusIdx + 1);
                this.updateFocusUI();
            } else if (isUp) {
                this.focusZone = "tabs";
                this.updateFocusUI();
            } else if (isDown) {
                if (this.activeTab === 1) {
                    this.focusZone = "filters";
                    this.filterFocusIdx = this.iptvCatIdx || 0;
                    this.updateFocusUI();
                } else if (this.activeTab === 0 && this.getVisibleYtHistory().length > 0) {
                    this.focusZone = "ytHistory";
                    this.ytHistoryIdx = 0;
                    this.updateFocusUI();
                } else if (this.items.length > 0) {
                    this.focusZone = "grid";
                    this.updateFocusUI();
                }
            } else if (isEnter) {
                if (this.searchFocusIdx === 1) this.backspaceSearch();
                else if (this.searchFocusIdx === 2) this.submitSearch();
                else if (this.searchFocusIdx === 3) this.clearSearch();
                else if (this.searchFocusIdx === 4) this.reloadCurrentTab();
            }
            return false;
        }

        if (this.focusZone === "ytHistory") {
            var visH = this.getVisibleYtHistory();
            if (isLeft && visH.length > 0) {
                this.ytHistoryIdx = (this.ytHistoryIdx > 0) ? (this.ytHistoryIdx - 1) : (visH.length - 1);
                this.updateFocusUI();
            } else if (isRight && visH.length > 0) {
                this.ytHistoryIdx = (this.ytHistoryIdx + 1) % visH.length;
                this.updateFocusUI();
            } else if (isUp) {
                this.focusZone = "search";
                this.searchFocusIdx = 1;
                this.updateFocusUI();
            } else if (isDown) {
                if (this.items.length > 0) {
                    this.focusZone = "grid";
                    this.updateFocusUI();
                }
            } else if (isEnter) {
                this.selectYtHistoryChip(this.ytHistoryIdx);
            }
            return false;
        }

        if (this.focusZone === "filters") {
            var catTotal = (this.iptvCategories && this.iptvCategories.length) ? this.iptvCategories.length : 1;
            if (isLeft) {
                if (this.filterFocusIdx > 0) this.filterFocusIdx--;
                this.updateFocusUI();
            } else if (isRight) {
                if (this.filterFocusIdx < catTotal - 1) this.filterFocusIdx++;
                this.updateFocusUI();
            } else if (isUp) {
                this.focusZone = "search";
                this.searchFocusIdx = 1;
                this.updateFocusUI();
            } else if (isDown) {
                if (this.items.length > 0) {
                    this.focusZone = "grid";
                    this.updateFocusUI();
                }
            } else if (isEnter) {
                this.selectIptvCategory(this.filterFocusIdx);
            }
            return false;
        }

        if (this.focusZone === "grid") {
            var gridCols = (this.activeTab === 0) ? 4 : 3;
            if (isLeft) {
                if (this.cardIdx > 0) this.cardIdx--;
                this.updateFocusUI();
            } else if (isRight) {
                if (this.cardIdx < this.items.length - 1) this.cardIdx++;
                if (this.activeTab === 0 && this.cardIdx >= this.items.length - 4) this.loadNextYtMore();
                this.updateFocusUI();
            } else if (isUp) {
                if (this.cardIdx >= gridCols) {
                    this.cardIdx -= gridCols;
                } else if (this.activeTab === 1) {
                    this.focusZone = "filters";
                    this.filterFocusIdx = this.iptvCatIdx || 0;
                } else if (this.activeTab === 0 && this.getVisibleYtHistory().length > 0) {
                    this.focusZone = "ytHistory";
                    this.ytHistoryIdx = 0;
                } else {
                    this.focusZone = "search";
                    this.searchFocusIdx = 1;
                }
                this.updateFocusUI();
            } else if (isDown) {
                if (this.cardIdx + gridCols < this.items.length) {
                    this.cardIdx += gridCols;
                    if (this.activeTab === 0 && this.cardIdx >= this.items.length - 4) this.loadNextYtMore();
                    this.updateFocusUI();
                } else if (Math.floor(this.cardIdx / gridCols) < Math.floor((this.items.length - 1) / gridCols)) {
                    this.cardIdx = this.items.length - 1;
                    if (this.activeTab === 0) this.loadNextYtMore();
                    this.updateFocusUI();
                } else if (this.activeTab === 0) {
                    this.loadNextYtMore();
                }
            } else if (isEnter) {
                this.playCard(this.cardIdx);
            }
            return false;
        }
        return false;
    }
};

window.onShow = function() {
    logToPC("meutv_onshow");
    try {
        if (widgetAPI && widgetAPI.sendReadyEvent) widgetAPI.sendReadyEvent();
    } catch (e) {}
};
