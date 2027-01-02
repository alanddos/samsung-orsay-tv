/* MeuTV - App Unificado Samsung Orsay (Strict ES5 for Maple2012 / WebKit 537) */

var PROXY_URL = "http://192.168.100.217:7833";
var LOG_URL = "http://192.168.100.217:7833/log";
var DEFAULT_PROXY_URL = PROXY_URL;
var DEFAULT_LOG_URL = LOG_URL;
if (typeof window !== "undefined" && window.MEUTV_BOOT_PROXY) {
    PROXY_URL = String(window.MEUTV_BOOT_PROXY);
    LOG_URL = PROXY_URL + "/log";
    DEFAULT_PROXY_URL = PROXY_URL;
    DEFAULT_LOG_URL = LOG_URL;
}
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
if (IS_WEB_PREVIEW && !PREVIEW_PROXY && window.location && window.location.host) {
    var _webProto = String(window.location.protocol || "http:");
    var _webHost = String(window.location.host || "");
    var _localHost = String(window.location.hostname || "");
    var _webOrigin = _webProto + "//" + _webHost;
    PROXY_URL = _webOrigin;
    LOG_URL = _webOrigin + "/log";
    DEFAULT_PROXY_URL = _webOrigin;
    DEFAULT_LOG_URL = LOG_URL;
    if (_localHost === "localhost" || _localHost === "127.0.0.1") {
        PREVIEW_PROXY = _webProto + "//" + _localHost + ":7833";
        PROXY_URL = PREVIEW_PROXY;
        LOG_URL = PREVIEW_PROXY + "/log";
        DEFAULT_PROXY_URL = PREVIEW_PROXY;
        DEFAULT_LOG_URL = LOG_URL;
    }
}

var _orsayPrefsCache = null;

function _loadOrsayPrefs() {
    if (_orsayPrefsCache !== null) return _orsayPrefsCache;
    _orsayPrefsCache = {};
    try {
        if (typeof FileSystem !== "undefined" && typeof curWidget !== "undefined" && curWidget && curWidget.id) {
            var fs = new FileSystem();
            var dir = String(curWidget.id || "");
            if (dir && (!fs.isValidCommonPath || fs.isValidCommonPath(dir))) {
                var f = fs.openCommonFile(dir + "/meutv_prefs.json", "r");
                if (f) {
                    var raw = f.readAll();
                    fs.closeCommonFile(f);
                    if (raw) {
                        var parsed = JSON.parse(String(raw));
                        if (parsed && typeof parsed === "object") _orsayPrefsCache = parsed;
                    }
                }
            }
        }
    } catch (eo) {}
    return _orsayPrefsCache;
}

function _writeOrsayPref(key, val) {
    try {
        if (typeof FileSystem === "undefined" || typeof curWidget === "undefined" || !curWidget || !curWidget.id) return;
        var dir = String(curWidget.id || "");
        if (!dir) return;
        var cache = _loadOrsayPrefs();
        var sKey = String(key || "");
        var sVal = (val === null || typeof val === "undefined") ? "" : String(val);
        if (String(cache[sKey] || "") === sVal) return;
        cache[sKey] = sVal;
        var fs = new FileSystem();
        if (fs.isValidCommonPath && fs.createCommonDir && !fs.isValidCommonPath(dir)) {
            fs.createCommonDir(dir);
        }
        var f = fs.openCommonFile(dir + "/meutv_prefs.json", "w");
        if (f) {
            f.writeAll(JSON.stringify(cache));
            fs.closeCommonFile(f);
        }
    } catch (eo) {}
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
    try {
        var op = _loadOrsayPrefs();
        if (op && Object.prototype.hasOwnProperty.call(op, key) && op[key]) {
            var ov = String(op[key]);
            try {
                if (typeof localStorage !== "undefined" && localStorage && localStorage.setItem) {
                    localStorage.setItem(key, ov);
                }
            } catch (em1) {}
            try {
                if (typeof curWidget !== "undefined" && curWidget && curWidget.setPreference) {
                    curWidget.setPreference(key, ov);
                }
            } catch (em2) {}
            return ov;
        }
    } catch (e3) {}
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
    _writeOrsayPref(key, val);
}

var DEVICE_ID = "";

function isValidDeviceId(val) {
    return /^[A-Za-z0-9][A-Za-z0-9_-]{0,63}$/.test(String(val || ""));
}

/* Optional ?device=<id> override (web simulator / multi-device testing). */
var PREVIEW_DEVICE_ID = "";
try {
    var _devQs = String((typeof window !== "undefined" && window.location && window.location.search) || "");
    var _devPm = _devQs.match(/[?&]device=([^&]+)/);
    if (_devPm && _devPm[1]) {
        var _devVal = decodeURIComponent(_devPm[1].replace(/\+/g, " "));
        if (isValidDeviceId(_devVal) && _devVal !== "default") PREVIEW_DEVICE_ID = _devVal;
    }
} catch (_devErr) {}

function generateDeviceId() {
    var prefix = IS_WEB_PREVIEW ? "web-" : "tv-";
    var chars = "abcdefghijklmnopqrstuvwxyz0123456789";
    var rand = "";
    for (var i = 0; i < 12; i++) {
        rand += chars.charAt(Math.floor(Math.random() * chars.length));
    }
    var stamp = (new Date().getTime()).toString(36);
    var candidate = prefix + stamp + "-" + rand;
    if (candidate.length > 64) candidate = candidate.substring(0, 64);
    return candidate;
}

function detectDeviceLabel() {
    if (!IS_WEB_PREVIEW) {
        if (typeof tizen !== "undefined" && tizen) return "Smart TV Samsung (Tizen)";
        return "Smart TV Samsung";
    }
    try {
        var ua = String((typeof navigator !== "undefined" && navigator && navigator.userAgent) || "");
        var browser = "Navegador";
        if (ua.indexOf("OPR/") !== -1 || ua.indexOf("Opera") !== -1) browser = "Opera";
        else if (ua.indexOf("Edg/") !== -1) browser = "Edge";
        else if (ua.indexOf("Firefox/") !== -1) browser = "Firefox";
        else if (ua.indexOf("CriOS/") !== -1 || ua.indexOf("Chrome/") !== -1) browser = "Chrome";
        else if (ua.indexOf("Safari/") !== -1) browser = "Safari";

        var osName = "";
        if (/Android/i.test(ua)) osName = "Android";
        else if (/iPhone/i.test(ua)) osName = "iPhone";
        else if (/iPad/i.test(ua)) osName = "iPad";
        else if (/Windows/i.test(ua)) osName = "Windows";
        else if (/Macintosh|Mac OS/i.test(ua)) osName = "Mac";
        else if (/Linux/i.test(ua)) osName = "Linux";

        var host = (window.location && window.location.hostname) ? String(window.location.hostname) : "";
        var via = (host && /^\d{1,3}(\.\d{1,3}){3}$/.test(host)) ? "LAN" : (host ? "Web" : "");
        if (osName && via) return browser + " (" + osName + " • " + via + ")";
        if (osName) return browser + " (" + osName + ")";
        return browser;
    } catch (e) {
        return "Navegador";
    }
}

function getDeviceId() {
    if (PREVIEW_DEVICE_ID && isValidDeviceId(PREVIEW_DEVICE_ID)) {
        DEVICE_ID = PREVIEW_DEVICE_ID;
        return DEVICE_ID;
    }
    if (DEVICE_ID && isValidDeviceId(DEVICE_ID)) return DEVICE_ID;
    var saved = "";
    try { saved = readPrefKey("meutv_device_id"); } catch (e1) {}
    if (isValidDeviceId(saved) && saved !== "default") {
        DEVICE_ID = saved;
        return DEVICE_ID;
    }
    DEVICE_ID = generateDeviceId();
    try { writePrefKey("meutv_device_id", DEVICE_ID); } catch (e2) {}
    return DEVICE_ID;
}

function deviceQueryParam() {
    return "device=" + encodeURIComponent(getDeviceId());
}

function appendDeviceParam(url) {
    var raw = String(url || "");
    if (!raw) return raw;
    if (/[?&]device=/.test(raw)) return raw;
    return raw + (raw.indexOf("?") === -1 ? "?" : "&") + deviceQueryParam();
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
        var src = LOG_URL + "?m=" + encodeURIComponent(String(msg)) + "&t=" + (new Date().getTime());
        if (typeof Main !== "undefined" && Main && Main.sessionToken && typeof PROXY_URL === "string" && PROXY_URL && src.indexOf(PROXY_URL) === 0) {
            src += "&st=" + encodeURIComponent(Main.sessionToken);
        }
        img.src = src;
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
    iptvQualities: ["Todas", "4K", "1080p", "720p", "480p", "SD", "estaveis"],
    iptvQualIdx: 0,
    iptvMediaType: "",
    iptvAudio: "",
    iptvNoHevc: false,
    iptvGenre: "",
    iptvYear: "",
    iptvMinRating: "",
    iptvSort: "",
    iptvOnlyEpg: false,
    iptvFilterFacets: null,
    iptvFilterFacetsAt: 0,
    iptvFavoritesCount: 0,
    hideUnstable: false,
    nightMode: false,
    procMode: "auto",
    _serverNightActive: false,
    knownIptvVersion: 0,
    _remoteAckSeq: 0,
    _lastHeartbeatTs: 0,
    _lastHeartbeatSig: "",
    pendingUpdate: false,
    knownAppVersion: (typeof window !== "undefined" && window.MEUTV_APP_VERSION) ? String(window.MEUTV_APP_VERSION) : "",
    pendingAppUpdate: false,
    pendingAppVersion: "",
    _appReloadTimer: null,
    currentChannelMeta: null,
    offlinePromptOpen: false,
    vodErrorOpen: false,
    vodErrorResumeAt: 0,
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
    serverReconnecting: false,
    lastPlaybackTime: -1,
    lastPlaybackProgressTs: 0,
    _stallReconnectPending: false,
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
    pendingNativeSeek: null,
    mediaDuration: 0,
    mediaDurationUrl: "",
    lastResumeSaveTs: 0,
    vodEndedOnce: false,
    vodResumeAt: null,
    vodRetryCount: 0,
    _vodNaturallyEnded: false,
    _autoNextTimer: null,
    _osdHover: false,
    _lastMouseOsdTs: 0,
    _progressDragging: false,
    _volumeDragging: false,
    _playerWheelAccum: 0,
    _playerWheelSign: 0,
    _playerWheelTs: 0,
    _playerWheelCooldownUntil: 0,
    _vodBufferSig: null,
    _resettingVideo: false,
    _playerWheelHitTopTs: 0,
    _liveSessionStarted: false,
    _pauseBufferTimer: null,
    _pauseBufferBusy: false,
    _pauseBufferPos: null,
    _pauseBufferDisplayPos: null,
    _pauseBufferNudgeTimer: null,
    _pauseBufferRestoreTimer: null,
    _pauseBufferCanvas: null,
    _pauseBufferWasMuted: false,
    _pauseBufferForcedMute: false,
    _pauseBufferRestoring: false,
    _pauseBufferMaxAhead: 180,
    _pauseBufferLastEnd: 0,
    _pauseBufferLastGrowTs: 0,
    seriesEpisodes: [],
    episodeMirrors: [],
    _mirrorsLoaded: false,
    _mirrorsFetchSeq: 0,
    seriesShowTitle: "",
    seriesGroup: "",
    seriesLoading: false,
    seriesPendingDelta: 0,
    seriesFetchSeq: 0,
    fallbackIdx: 0,
    switchingFallback: false,
    castHasNext: false,
    castQueueCount: 0,
    castQueueIndex: -1,
    castQueueItems: [],
    castPlayPending: false,
    castPlayPendingTs: 0,
    castRetryCount: 0,
    castRetryTimer: null,
    castLastRecoverTs: 0,
    castLastPosition: 0,
    castErrorOpen: false,
    castResumeOnOpen: 0,
    lastCastServerStatus: "",
    _castRecastTs: 0,
    _keepCastResumeNext: false,
    _castPlayingSince: 0,
    _castLastRawTime: null,
    _castLastProgressTs: 0,
    _nativeSeekClearTimer: null,
    _nativeSeekInFlight: null,
    _playSeq: 0,
    _offloadActive: false,
    _offloadData: null,
    _offloadLeaseToken: "",
    _offloadSources: [],
    _offloadSourceIndex: 0,
    _offloadEngine: null,
    _offloadAttemptSeq: 0,
    _offloadCurrentAttempt: 0,
    _offloadWatchdogTimer: null,
    _offloadPrebufTimer: null,
    _mseSession: null,
    _stallWaitTimer: null,
    _liveStallTimes: null,
    _liveStallSince: 0,
    _offloadStartTs: 0,
    _offloadSourceStartTs: 0,
    _offloadForcingProxy: false,
    _offloadNavAway: false,
    _vendorScriptWaiters: null,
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
        this.bindPlayerMouseEvents();
        this.registerKeys();
        if (typeof window !== "undefined" && window.addEventListener) {
            window.addEventListener("resize", function() { Main.fitTizenViewport(); });
            window.addEventListener("pagehide", function() {
                Main.saveResumePosition(true);
                if (!Main._offloadNavAway) Main._releaseOffloadLease(true);
            });
            window.addEventListener("beforeunload", function() {
                Main.saveResumePosition(true);
                if (!Main._offloadNavAway) Main._releaseOffloadLease(true);
            });
            var onFsChange = function() { Main.syncPlayerFullscreenUI(); };
            try { document.addEventListener("fullscreenchange", onFsChange); } catch (efs1) {}
            try { document.addEventListener("webkitfullscreenchange", onFsChange); } catch (efs2) {}
            try {
                document.addEventListener("visibilitychange", function() {
                    if (!document.hidden && Main.view === "player" && Main.isPlaying) {
                        Main.pushRemoteHeartbeat(true);
                    }
                });
            } catch (evis) {}
        }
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

        this.fitTizenViewport();
        this.focusAnchor();
        this.loadSessionToken();
        this.loadNightMode();
        this.loadProcMode();
        this.loadLocalYtHistory();
        this.updateFocusUI();
        this.updateRemoteHint();

        var self = this;
        this.resolveProxy(true, function(found) {
            if (found) {
                logToPC("meutv_v2_onload proxy=" + PROXY_URL + " device=" + getDeviceId());
                self.fetchAccessInfo(function(info) {
                    if (info && info.auth_required && !info.authenticated) {
                        self.saveSessionToken("");
                        self.authChecked = true;
                        self.authGateActive = true;
                        if (typeof UI !== "undefined" && UI.openAccessGate) {
                            UI.openAccessGate(info);
                        }
                        return;
                    }
                    if (info && info.auth_required && info.authenticated && !self.sessionToken) {
                        self.ensureStreamToken(function() {
                            self.completeAuthenticatedBoot();
                        });
                        return;
                    }
                    self.completeAuthenticatedBoot();
                });
            } else {
                self.authChecked = true;
                self.authGateActive = false;
                if (typeof UI !== "undefined" && UI.onProxyReady) {
                    UI.onProxyReady(false);
                } else {
                    self.setStatusText("YouTube - Desconectado", "Proxy offline");
                    self.setItems([], "Servidor MeuTV (:7833) nao encontrado na rede. Confira se o Zenfone/PC esta ligado e clique em Atualizar.");
                }
            }
            self.pollStatus();
        });
    },

    completeAuthenticatedBoot: function() {
        this.authChecked = true;
        this.authGateActive = false;
        this.registerDevice();
        this.syncYtHistoryFromServer();
        this.syncResumesFromServer();
        if (typeof UI !== "undefined" && UI.onProxyReady) {
            UI.onProxyReady(true);
        } else {
            var tabIdx = this.activeTab;
            var initQ = (this.tabQueries && this.tabQueries[tabIdx]) ? this.tabQueries[tabIdx] : "";
            this.loadTab(tabIdx, initQ);
        }
        this.initEventStream();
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
            this.evtSource = new EventSource(this.withSessionUrl(PROXY_URL + "/api/iptv/events"));
            this.evtSource.addEventListener("hello", function(ev) {
                try {
                    var info = JSON.parse(ev.data || "{}");
                    if (info.iptv_version) self.onIptvVersionSignal(info.iptv_version, "");
                    if (info.app_version) self.onAppVersionSignal(info.app_version, info.app_event || "");
                } catch (eh) {}
            });
            this.evtSource.addEventListener("iptv_update", function(ev) {
                try {
                    var payload = JSON.parse(ev.data || "{}");
                    if (payload.iptv_version) {
                        self.onIptvVersionSignal(payload.iptv_version, payload.iptv_event || "Lista IPTV atualizada no PC!");
                    }
                    if (payload.app_version) {
                        self.onAppVersionSignal(payload.app_version, payload.app_event || "");
                    }
                } catch (ep) {}
            });
            this.evtSource.addEventListener("app_update", function(ev) {
                try {
                    var ap = JSON.parse(ev.data || "{}");
                    if (ap.app_version) {
                        self.onAppVersionSignal(ap.app_version, ap.app_event || "Nova versão do app disponível");
                    }
                } catch (ea) {}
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

    isNightModeAvailable: function() {
        return String(this.procMode || "auto").toLowerCase() !== "client";
    },

    isNightModeActive: function() {
        return this.isNightModeAvailable() && !!this.nightMode;
    },

    canUseClientNightAudio: function() {
        var isTizenDev = (typeof IS_TIZEN !== "undefined" && IS_TIZEN);
        if (!IS_WEB_PREVIEW || isTizenDev || typeof window === "undefined") return false;
        return !!(window.AudioContext || window.webkitAudioContext);
    },

    isServerNightMode: function() {
        return this.isNightModeActive() && !this.canUseClientNightAudio();
    },

    _isSameOriginMediaUrl: function(url) {
        var s = String(url || "");
        if (!s) return false;
        if (s.indexOf("blob:") === 0 || s.charAt(0) === "/") return true;
        try {
            if (typeof window !== "undefined" && window.location && window.location.origin) {
                return s.indexOf(window.location.origin + "/") === 0 || s === window.location.origin;
            }
        } catch (eo) {}
        return false;
    },

    _syncWebAudioNightState: function(urlHint) {
        if (!this.canUseClientNightAudio() || !this.videoEl) return;
        var v = this.videoEl;
        var curSrc = String(urlHint || (v.currentSrc || v.src || ""));
        var wa = this._webAudioNight;
        var wantActive = !!this.isNightModeActive();
        if (!wa) {
            // Never attach MediaElementSource on cross-origin URLs lacking CORS or while Night Mode is off.
            if (!wantActive || !this._isSameOriginMediaUrl(curSrc)) return;
            try {
                var Ctx = window.AudioContext || window.webkitAudioContext;
                var ctx = new Ctx();
                var srcNode = ctx.createMediaElementSource(v);
                var bypassGain = ctx.createGain();
                var compGain = ctx.createGain();
                var hp = ctx.createBiquadFilter();
                hp.type = "highpass";
                hp.frequency.value = 85;
                var comp = ctx.createDynamicsCompressor();
                comp.threshold.value = -24;
                comp.knee.value = 12;
                comp.ratio.value = 6;
                comp.attack.value = 0.003;
                comp.release.value = 0.22;
                var outGain = ctx.createGain();
                outGain.gain.value = 1.35;

                srcNode.connect(bypassGain);
                bypassGain.connect(ctx.destination);

                srcNode.connect(hp);
                hp.connect(comp);
                comp.connect(outGain);
                outGain.connect(compGain);
                compGain.connect(ctx.destination);

                wa = {
                    ctx: ctx,
                    video: v,
                    bypassGain: bypassGain,
                    compGain: compGain
                };
                this._webAudioNight = wa;
            } catch (ewa) {
                return;
            }
        }
        try {
            if (wa.ctx && wa.ctx.state === "suspended" && typeof wa.ctx.resume === "function") {
                wa.ctx.resume();
            }
            var useComp = wantActive && (!curSrc || this._isSameOriginMediaUrl(curSrc));
            if (wa.bypassGain && wa.bypassGain.gain) wa.bypassGain.gain.value = useComp ? 0 : 1;
            if (wa.compGain && wa.compGain.gain) wa.compGain.gain.value = useComp ? 1 : 0;
        } catch (ewb) {}
    },

    loadNightMode: function() {
        var saved = "";
        try { saved = readPrefKey("meutv_night_mode"); } catch (e) {}
        this.nightMode = (saved === "1" || saved === "true");
        this.syncNightModeUI();
    },

    syncNightModeUI: function() {
        var avail = this.isNightModeAvailable();
        var active = this.isNightModeActive();
        var btn = document.getElementById("osdNightBtn");
        if (btn) {
            btn.style.display = avail ? "inline-block" : "none";
            var cls = "mc-po-ctl" + (active ? " night-on" : "");
            if (String(btn.className || "").indexOf("focused") !== -1) cls += " focused";
            if (btn.className !== cls) btn.className = cls;
            btn.title = active
                ? (this.canUseClientNightAudio()
                    ? "Modo Noturno ativado no áudio do navegador (N)"
                    : "Modo Noturno ativado: falas equilibradas e explosões reduzidas no proxy (N)")
                : "Modo Noturno desativado (N)";
        }
        var lbl = document.getElementById("osdNightLabel");
        if (lbl) {
            lbl.innerHTML = active ? "Noturno ON" : "Noturno";
        }
    },

    toggleNightMode: function() {
        if (!this.isNightModeAvailable()) {
            this.showVolToast("Modo Noturno indisponível no modo Cliente");
            return;
        }
        this.nightMode = !this.nightMode;
        try { writePrefKey("meutv_night_mode", this.nightMode ? "1" : "0"); } catch (e) {}
        this.syncNightModeUI();
        this.updateOsdFocusUI();
        this.showVolToast(this.nightMode ? "Modo Noturno: ATIVADO" : "Modo Noturno: DESATIVADO");
        logToPC("night_mode=" + (this.nightMode ? "1" : "0"));
        if (this.view !== "player" || !this.isPlaying || this.castMode) return;
        if (this._offloadActive) {
            if (this.nightMode) this._fallbackOffloadToProxy("night_mode");
            return;
        }
        this._syncWebAudioNightState();
        var wantServerNight = !!this.isServerNightMode();
        if (wantServerNight !== !!this._serverNightActive) {
            var pos = this.isLiveChannel() ? 0 : this.getVodResumePosition();
            this.openPlayer(
                this.currentStreamBadge,
                this.currentStreamTitle,
                this.currentStreamUrl,
                this.currentChannelMeta,
                true,
                pos
            );
        }
    },

    loadProcMode: function() {
        var saved = "";
        try { saved = String(readPrefKey("meutv_proc_mode") || "").toLowerCase(); } catch (e) {}
        if (saved !== "auto" && saved !== "client" && saved !== "server") saved = "auto";
        this.procMode = saved;
        this.syncNightModeUI();
    },

    getProcModeLabel: function(mode) {
        var m = String(mode || this.procMode || "auto").toLowerCase();
        if (m === "client") return "Cliente (PC/TV)";
        if (m === "server") return "Servidor (TV)";
        return "Automático";
    },

    cycleProcMode: function() {
        var cur = String(this.procMode || "auto").toLowerCase();
        var next = (cur === "auto") ? "client" : (cur === "client" ? "server" : "auto");
        this.procMode = next;
        this._procModeServerControlled = true;
        this._procModeLocalTs = (new Date()).getTime();
        try { writePrefKey("meutv_proc_mode", next); } catch (e) {}
        this._hevcOk = null;
        this.syncNightModeUI();
        if (this.view === "player") this.updateOsdFocusUI();
        this.showVolToast("Processamento: " + this.getProcModeLabel(next));
        logToPC("proc_mode=" + next);
        this.xhrPost(PROXY_URL + "/api/device/register", {
            device_id: getDeviceId(),
            client: (typeof IS_TIZEN !== "undefined" && IS_TIZEN) ? "tizen" : (IS_WEB_PREVIEW ? "web" : "tv"),
            proc_mode: next,
            set_proc_mode: true
        }, function() {});
        if (this.view !== "player" || !this.isPlaying || this.castMode || !this.currentStreamUrl) return;
        var pos = this.isLiveChannel() ? 0 : this.getVodResumePosition();
        this._disableOffloadForCurrent = false;
        this.openPlayer(
            this.currentStreamBadge,
            this.currentStreamTitle,
            this.currentStreamUrl,
            this.currentChannelMeta,
            true,
            pos
        );
    },

    syncServerProcMode: function(mode, source) {
        var m = String(mode || "").toLowerCase();
        var s = String(source || "").toLowerCase();
        if (m !== "auto" && m !== "client" && m !== "server") return;
        if (this._procModeLocalTs && ((new Date()).getTime() - this._procModeLocalTs) < 4000) return;
        if (s === "device" || s === "account") {
            this._procModeServerControlled = true;
        } else if (!this._procModeServerControlled) {
            return;
        } else if (s === "default") {
            this._procModeServerControlled = false;
        } else {
            return;
        }
        if (m === this.procMode) return;
        this.procMode = m;
        this._hevcOk = null;
        try { writePrefKey("meutv_proc_mode", m); } catch (e) {}
        this.syncNightModeUI();
        if (this.view === "player") this.updateOsdFocusUI();
        logToPC("proc_mode_sync=" + m + " src=" + s);
        if (typeof UI !== "undefined" && UI.screen === "settings" && UI.settings && UI.settings.tab === "iptv" && UI.renderSettingsPanel) {
            UI.renderSettingsPanel();
        }
        if (this.view === "player" && this.isPlaying && !this.castMode && this.currentStreamUrl) {
            var pos = this.isLiveChannel() ? 0 : this.getVodResumePosition();
            this._disableOffloadForCurrent = false;
            this.showVolToast("Processamento: " + this.getProcModeLabel(m));
            this.openPlayer(
                this.currentStreamBadge,
                this.currentStreamTitle,
                this.currentStreamUrl,
                this.currentChannelMeta,
                true,
                pos
            );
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

    getVolumeUiState: function() {
        var ap = this.audioPlugin;
        var vol = Math.round((typeof this.swVolume === "number" ? this.swVolume : 1.0) * 100);
        var muted = !!(this.videoEl && this.videoEl.muted);
        if (ap) {
            try {
                if (typeof ap.GetVolume === "function") {
                    var hv = ap.GetVolume();
                    if (typeof hv === "number" && !isNaN(hv) && hv >= 0) vol = Math.round(hv);
                }
                if (typeof ap.GetSystemMute === "function") {
                    muted = !!ap.GetSystemMute();
                }
            } catch (e) {}
        }
        if (!(vol >= 0) || !isFinite(vol)) vol = 0;
        if (vol > 100) vol = 100;
        return { volume: vol, muted: muted };
    },

    syncVolumeUI: function() {
        var st = this.getVolumeUiState();
        var slider = document.getElementById("osdVolumeSlider");
        if (slider && String(slider.value) !== String(st.volume)) {
            slider.value = st.volume;
        }
        var isMute = !!(st.muted || st.volume === 0);
        var use = document.getElementById("osdMuteIcon");
        if (use) {
            var href = isMute ? "#i-mute" : "#i-volume";
            if (use.getAttribute("xlink:href") !== href) {
                use.setAttribute("xlink:href", href);
                use.setAttribute("href", href);
            }
        }
        var btn = document.getElementById("osdMuteBtn");
        if (btn) {
            var cls = "mc-po-icon" + (isMute ? " muted" : "");
            if (String(btn.className || "").indexOf("focused") !== -1) cls += " focused";
            if (btn.className !== cls) btn.className = cls;
            btn.title = st.muted ? "Ativar som" : "Mudo";
        }
    },

    setVolumePercent: function(pct) {
        pct = Math.round(Number(pct));
        if (!isFinite(pct)) pct = 100;
        if (pct < 0) pct = 0;
        if (pct > 100) pct = 100;
        this.swVolume = pct / 100;
        if (this.videoEl) {
            try {
                this.videoEl.volume = this.swVolume;
                this.videoEl.muted = (pct === 0);
            } catch (e) {}
        }
        this.syncVolumeUI();
        return pct;
    },

    onVolumeSliderInput: function(val) {
        this._volumeDragging = true;
        var pct = this.setVolumePercent(val);
        var st = this.getVolumeUiState();
        this.showVolToast(st.muted ? "Mudo" : ("Volume: " + pct + "%"));
    },

    onVolumeSliderChange: function(val) {
        this._volumeDragging = false;
        var pct = this.setVolumePercent(val);
        logToPC("vol_sw=" + pct);
        this.pushRemoteHeartbeat(true);
    },

    onVolumeSliderDown: function() {
        this._volumeDragging = true;
        this.showOsd();
    },

    onVolumeSliderUp: function() {
        this._volumeDragging = false;
        this.syncVolumeUI();
        if (this.view === "player") this.showOsd();
        this.pushRemoteHeartbeat(true);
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
                this.syncVolumeUI();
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
            var curPct = Math.round((typeof this.swVolume === "number" ? this.swVolume : 1.0) * 100);
            var nextPct = Math.max(0, Math.min(100, curPct + (delta > 0 ? 10 : -10)));
            this.setVolumePercent(nextPct);
            this.showVolToast("Volume: " + nextPct + "%");
            logToPC("vol_sw=" + nextPct);
        }
        this.pushRemoteHeartbeat(true);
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
                this.syncVolumeUI();
                this.showVolToast(next ? "Mudo" : ("Som" + volTxt));
                logToPC("mute_hw=" + next);
                this.pushRemoteHeartbeat(true);
                return;
            } catch (e) {}
        }
        if (this.videoEl) {
            try {
                var nextMuted = !this.videoEl.muted;
                if (!nextMuted && (!(this.videoEl.volume > 0) || (this.swVolume || 0) <= 0)) {
                    this.swVolume = 0.1;
                    this.videoEl.volume = 0.1;
                }
                this.videoEl.muted = nextMuted;
                if (!nextMuted) this.swVolume = this.videoEl.volume || this.swVolume || 1;
                this.syncVolumeUI();
                this.showVolToast(this.videoEl.muted ? "Mudo" : ("Volume: " + Math.round((this.videoEl.volume || 1) * 100) + "%"));
                logToPC("mute_sw=" + this.videoEl.muted);
                this.pushRemoteHeartbeat(true);
            } catch (ev) {}
        }
    },

    isTizenTv: function() {
        return (typeof tizen !== "undefined" && !!tizen);
    },

    fitTizenViewport: function() {
        try {
            if (!this.isTizenTv()) return;
            var w = window.innerWidth || 0;
            var h = window.innerHeight || 0;
            if (!(w > 980 || h > 560)) return;
            var sc = Math.min(w / 960, h / 540);
            if (!(sc > 0.1) || !isFinite(sc)) return;
            var left = Math.max(0, Math.round((w - 960 * sc) / 2));
            var top = Math.max(0, Math.round((h - 540 * sc) / 2));
            var de = document.documentElement;
            var b = document.body;
            if (de) {
                de.style.width = "100%";
                de.style.height = "100%";
                de.style.backgroundColor = "#000000";
            }
            if (b) {
                b.style.position = "absolute";
                b.style.left = left + "px";
                b.style.top = top + "px";
                b.style.webkitTransformOrigin = "0 0";
                b.style.transformOrigin = "0 0";
                b.style.webkitTransform = "scale(" + sc + ")";
                b.style.transform = "scale(" + sc + ")";
            }
        } catch (ef) {}
    },

    exitTvApp: function() {
        try {
            if (widgetAPI && widgetAPI.sendExitEvent) {
                widgetAPI.sendExitEvent();
                return;
            }
        } catch (e1) {}
        try {
            if (typeof tizen !== "undefined" && tizen && tizen.application && tizen.application.getCurrentApplication) {
                tizen.application.getCurrentApplication().exit();
                return;
            }
        } catch (e2) {}
    },

    registerKeys: function() {
        if (pluginAPI && pluginAPI.registKey) {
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
        }
        try {
            if (typeof tizen !== "undefined" && tizen && tizen.tvinputdevice) {
                var tizenKeys = [
                    "0", "1", "2", "3", "4", "5", "6", "7", "8", "9",
                    "ColorF0Red", "ColorF1Green", "ColorF2Yellow", "ColorF3Blue",
                    "ChannelUp", "ChannelDown",
                    "MediaPlay", "MediaPause", "MediaPlayPause", "MediaStop",
                    "MediaRewind", "MediaFastForward", "MediaTrackPrevious", "MediaTrackNext",
                    "Info", "Exit", "VolumeUp", "VolumeDown", "VolumeMute"
                ];
                if (typeof tizen.tvinputdevice.registerKeyBatch === "function") {
                    try { tizen.tvinputdevice.registerKeyBatch(tizenKeys); } catch (eb) {}
                } else if (typeof tizen.tvinputdevice.registerKey === "function") {
                    for (var ti = 0; ti < tizenKeys.length; ti++) {
                        try { tizen.tvinputdevice.registerKey(tizenKeys[ti]); } catch (et) {}
                    }
                }
            }
        } catch (etAll) {}
    },

    esc: function(s) {
        if (!s) return "";
        return String(s)
            .replace(/&/g, "&amp;")
            .replace(/</g, "&lt;")
            .replace(/>/g, "&gt;")
            .replace(/"/g, "&quot;");
    },

    setAuthHeaders: function(xhr) {
        try { xhr.setRequestHeader("X-Device-Id", getDeviceId()); } catch (eh0) {}
        if (this.sessionToken) {
            try { xhr.setRequestHeader("Authorization", "Bearer " + this.sessionToken); } catch (eh1) {}
        }
    },

    withSessionUrl: function(url) {
        var u = String(url || "");
        if (!u || !this.sessionToken) return u;
        if (typeof PROXY_URL !== "string" || !PROXY_URL || u.indexOf(PROXY_URL) !== 0) return u;
        if (/[?&]st=/.test(u)) return u;
        return u + (u.indexOf("?") === -1 ? "?" : "&") + "st=" + encodeURIComponent(this.sessionToken);
    },

    handleUnauthorized: function(url, st, txt) {
        if (st !== 401 || !txt) return false;
        if (String(url || "").indexOf("/api/access/") !== -1) return false;
        try {
            var d = JSON.parse(txt);
            if (d && d.error === "auth_required") {
                this.handleAuthRequired();
                return true;
            }
        } catch (e) {}
        return false;
    },

    handleAuthRequired: function() {
        if (this.authGateActive) return;
        this.saveSessionToken("");
        this.authChecked = true;
        this.authGateActive = true;
        this.accessInfo = { authenticated: false, auth_required: true, role: "", name: "", account_profile: "" };
        if (this.evtSource) {
            try { this.evtSource.close(); } catch (e) {}
            this.evtSource = null;
        }
        if (this.view === "player" || this.isPlaying) {
            this.stopPlayback(false);
        }
        if (typeof UI !== "undefined" && UI.openAccessGate) {
            UI.openAccessGate(this.accessInfo);
        }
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
        this.setAuthHeaders(xhr);
        xhr.timeout = 20000;
        xhr.onreadystatechange = function() {
            if (xhr.readyState === 4) {
                if (mySeq !== self.activeTabSeq) return;
                self.activeTabXhr = null;
                self.handleUnauthorized(url, xhr.status, xhr.responseText);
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

    xhrGet: function(url, cb, timeoutMs) {
        var self = this;
        var xhr = new XMLHttpRequest();
        var done = false;
        function finish(st, txt) {
            if (done) return;
            done = true;
            self.handleUnauthorized(url, st, txt);
            if (cb) cb(st, txt);
        }
        xhr.open("GET", url, true);
        this.setAuthHeaders(xhr);
        xhr.timeout = timeoutMs || 25000;
        xhr.onreadystatechange = function() {
            if (xhr.readyState === 4) {
                finish(xhr.status, xhr.responseText);
            }
        };
        xhr.ontimeout = function() { finish(0, ""); };
        xhr.onerror = function() { finish(0, ""); };
        try { xhr.send(null); } catch (e) { finish(0, ""); }
    },

    safeB64: function(str) {
        try {
            if (typeof btoa !== "undefined") return btoa(str);
        } catch (e) {}
        return "";
    },

    xhrPost: function(url, payload, cb) {
        var self = this;
        var xhr = new XMLHttpRequest();
        xhr.open("POST", url, true);
        xhr.timeout = 15000;
        this.setAuthHeaders(xhr);
        xhr.setRequestHeader("Content-Type", "application/json");
        xhr.onreadystatechange = function() {
            if (xhr.readyState === 4) {
                self.handleUnauthorized(url, xhr.status, xhr.responseText);
                if (cb) cb(xhr.status, xhr.responseText);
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
        if (changed) {
            this.loadSessionToken(cleanUrl);
        }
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
        // Always prioritize configured DEFAULT_PROXY_URL ahead of cached/runtime IPs so
        // a temporary restart never keeps the TV pinned to a wrong LAN server.
        addUnique(DEFAULT_PROXY_URL);
        addUnique(PROXY_URL);
        addUnique(saved);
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

            if (!isBoot || PREVIEW_PROXY || !extractSubnetPrefix(DEFAULT_PROXY_URL)) {
                self.isDiscovering = false;
                self.proxyOnline = false;
                self.setProxyBadge(false, isBoot ? "Proxy Offline" : "Reconectando...");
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

    sessionToken: "",
    authChecked: false,
    authGateActive: false,
    accessInfo: { authenticated: false, auth_required: false, role: "", name: "", account_profile: "" },
    lastResumeSyncTs: 0,

    _normalizeProxyKey: function(u) {
        return String(u || PROXY_URL || "").replace(/^\s+|\s+$/g, "").replace(/\/+$/, "").toLowerCase();
    },

    _readTokenMap: function() {
        var map = {};
        try {
            var raw = readPrefKey("meutv_session_tokens_by_proxy");
            if (raw) {
                var parsed = JSON.parse(raw);
                if (parsed && typeof parsed === "object") map = parsed;
            }
        } catch (e) {}
        return map;
    },

    loadSessionToken: function(proxyUrlOpt) {
        var pKey = this._normalizeProxyKey(proxyUrlOpt || PROXY_URL);
        var map = this._readTokenMap();
        var clean = "";
        if (pKey && Object.prototype.hasOwnProperty.call(map, pKey) && map[pKey]) {
            clean = String(map[pKey]).replace(/^\s+|\s+$/g, "");
        } else {
            var hasMappedEntries = false;
            for (var mk in map) {
                if (Object.prototype.hasOwnProperty.call(map, mk) && map[mk]) { hasMappedEntries = true; break; }
            }
            var savedProxy = this._normalizeProxyKey(readPrefKey("meutv_proxy_url") || DEFAULT_PROXY_URL);
            var defProxy = this._normalizeProxyKey(DEFAULT_PROXY_URL || "");
            if (!savedProxy || savedProxy === pKey || (!hasMappedEntries && pKey === defProxy)) {
                var legacy = readPrefKey("meutv_session_token");
                clean = legacy ? String(legacy).replace(/^\s+|\s+$/g, "") : "";
            }
        }
        this.sessionToken = clean;
        return this.sessionToken;
    },

    ensureStreamToken: function(cb) {
        if (this.sessionToken) {
            if (cb) cb(this.sessionToken);
            return;
        }
        var self = this;
        this.xhrPost(PROXY_URL + "/api/access/stream-token", {}, function(st, txt) {
            var d = null;
            try { d = JSON.parse(txt || "{}"); } catch (e) {}
            if (st === 200 && d && d.ok && d.session_token) {
                self.saveSessionToken(d.session_token);
                if (cb) cb(self.sessionToken);
                return;
            }
            if (cb) cb("");
        });
    },

    saveSessionToken: function(tok, proxyUrlOpt) {
        var clean = tok ? String(tok).replace(/^\s+|\s+$/g, "") : "";
        var pKey = this._normalizeProxyKey(proxyUrlOpt || PROXY_URL);
        var curKey = this._normalizeProxyKey(PROXY_URL);
        var map = this._readTokenMap();
        if (pKey) {
            if (clean) map[pKey] = clean;
            else if (Object.prototype.hasOwnProperty.call(map, pKey)) delete map[pKey];
            writePrefKey("meutv_session_tokens_by_proxy", JSON.stringify(map));
        }
        if (!proxyUrlOpt || pKey === curKey) {
            this.sessionToken = clean;
            writePrefKey("meutv_session_token", clean);
        }
    },

    fetchAccessInfo: function(cb) {
        var self = this;
        this.xhrGet(PROXY_URL + "/api/access/me?_t=" + (new Date().getTime()), function(st, txt) {
            if (st === 200) {
                try {
                    var info = JSON.parse(txt || "{}") || {};
                    self.accessInfo = info;
                    if (typeof UI !== "undefined" && UI.onAccessInfoUpdated) {
                        UI.onAccessInfoUpdated(info);
                    }
                } catch (e) {}
            }
            if (cb) cb(self.accessInfo);
        }, 4000);
    },

    submitAccessCode: function(code, cb) {
        var clean = String(code || "").replace(/^\s+|\s+$/g, "");
        if (!clean) {
            if (cb) cb(false, "Digite o código de acesso.");
            return;
        }
        var self = this;
        var payload = {
            code: clean,
            device_id: getDeviceId(),
            client: IS_WEB_PREVIEW ? "web" : "tv"
        };
        this.xhrPost(PROXY_URL + "/api/access/enter", payload, function(st, txt) {
            var d = null;
            try { d = JSON.parse(txt || "{}"); } catch (e) {}
            if (st === 200 && d && d.ok) {
                if (d.session_token) self.saveSessionToken(d.session_token);
                self.accessInfo = {
                    authenticated: true,
                    auth_required: true,
                    id: d.id || "",
                    role: d.role || "family",
                    name: d.name || "",
                    plan: d.plan || "",
                    account_profile: d.account_profile || "",
                    device_id: getDeviceId()
                };
                if (typeof UI !== "undefined" && UI.onAccessInfoUpdated) {
                    UI.onAccessInfoUpdated(self.accessInfo);
                }
                self.completeAuthenticatedBoot();
                if (cb) cb(true, self.accessInfo);
                return;
            }
            var msg = (d && (d.message || d.error)) ? String(d.message || d.error) : "Código inválido ou servidor indisponível.";
            if (cb) cb(false, msg);
        });
    },

    logoutAccess: function(cb) {
        var self = this;
        this.xhrPost(PROXY_URL + "/api/access/logout", {}, function() {
            self.saveSessionToken("");
            self.authChecked = true;
            self.authGateActive = true;
            self.accessInfo = { authenticated: false, auth_required: true, role: "", name: "", account_profile: "" };
            if (self.evtSource) {
                try { self.evtSource.close(); } catch (e) {}
                self.evtSource = null;
            }
            if (typeof UI !== "undefined" && UI.resetAccountState) UI.resetAccountState();
            if (typeof UI !== "undefined" && UI.openAccessGate) UI.openAccessGate(self.accessInfo);
            if (cb) cb();
        });
    },

    registerDevice: function() {
        var self = this;
        var payload = {
            device_id: getDeviceId(),
            client: (typeof IS_TIZEN !== "undefined" && IS_TIZEN) ? "tizen" : (IS_WEB_PREVIEW ? "web" : "tv"),
            default_name: detectDeviceLabel(),
            claim_legacy: true
        };
        this.xhrPost(PROXY_URL + "/api/device/register", payload, function(st, txt) {
            if (st !== 200 || !txt) return;
            try {
                var d = JSON.parse(txt);
                if (d && d.effective_proc_mode) {
                    self.syncServerProcMode(d.effective_proc_mode, d.proc_mode_source || "");
                }
            } catch (e) {}
        });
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
        this.fitTizenViewport();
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
                thumb: it.thumbnail ? this.withSessionUrl(PROXY_URL + it.thumbnail) : "",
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
        } else if (tabIdx === 1 && typeof UI !== "undefined" && UI.hasActiveIptvView && UI.hasActiveIptvView() && !query) {
            UI.renderApp(true);
            return;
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
            filterUrl += this.buildIptvFilterQuery();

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

    isVodItem: function(url, kind, group) {
        if (kind === "vod") return true;
        if (kind === "live" || kind === "radio") return false;
        var u = String(url || "");
        if (/\.(mp4|mkv|avi|mov|m4v)(\?|$)/i.test(u)) return true;
        if (/\/(series|movie)\//i.test(u)) return true;
        return false;
    },

    seriesShowKey: function(title) {
        return String(title || "")
            .replace(/\s*[ST]\d{1,2}\s*E\d{1,3}.*$/i, "")
            .replace(/\s+\d{1,2}\s*x\s*\d{1,3}.*$/i, "")
            .replace(/\s*\b(ep\.?|epis[oó]dio)\s*\d+.*$/i, "")
            .replace(/\s*\(\s*\d{4}\s*\)/, "")
            .replace(/\s+/g, " ")
            .replace(/[\s\-–—:|•]+$/, "")
            .trim();
    },

    episodeSortKey: function(title) {
        var t = String(title || "");
        var m = t.match(/\b[ST](\d{1,2})\s*E(\d{1,4})\b/i);
        if (m) return [parseInt(m[1], 10), parseInt(m[2], 10)];
        m = t.match(/\b(\d{1,2})\s*x\s*(\d{1,4})\b/i);
        if (m) return [parseInt(m[1], 10), parseInt(m[2], 10)];
        var sMatch = t.match(/(?:\b(?:season|temporada|temp\.?)\s*(\d{1,2})\b|\b(\d{1,2})\s*[ªaº]?\s*temp(?:orada)?\b)/i);
        var expS = sMatch ? parseInt(sMatch[1] || sMatch[2], 10) : 0;
        m = t.match(/(?:ep\.?|epis[oó]dio)\s*(\d{1,4})/i);
        if (m) return [expS > 0 ? expS : 1, parseInt(m[1], 10)];
        return [99, 9999];
    },

    sortEpisodes: function(list) {
        var dec = [];
        for (var i = 0; i < list.length; i++) {
            dec.push({ it: list[i], k: this.episodeSortKey(list[i].title || ""), i: i });
        }
        dec.sort(function(a, b) {
            if (a.k[0] !== b.k[0]) return a.k[0] - b.k[0];
            if (a.k[1] !== b.k[1]) return a.k[1] - b.k[1];
            return a.i - b.i;
        });
        var out = [];
        for (var j = 0; j < dec.length; j++) out.push(dec[j].it);
        return out;
    },

    cloneChannelWithPrimary: function(primary, backup) {
        var fbs = [];
        var seen = {};
        function pushFb(obj) {
            if (!obj || !obj.streamPath) return;
            var u = obj.url || obj.streamPath;
            if (!u || seen[u] || u === (primary.url || primary.streamPath)) return;
            seen[u] = true;
            fbs.push({
                id: obj.id || "",
                url: obj.url || "",
                name: obj.name || obj.title || primary.title || "",
                group: obj.group || primary.group || "",
                quality: obj.quality || "",
                health: obj.health || "unknown",
                logo: obj.logo || "",
                streamPath: obj.streamPath
            });
        }
        var pFbs = primary.fallbacks || [];
        for (var i = 0; i < pFbs.length; i++) pushFb(pFbs[i]);
        if (backup) {
            var sp = backup.streamPath || (backup.streamUrl ? backup.streamUrl.replace(PROXY_URL, "") : "");
            if (sp) {
                pushFb({
                    id: backup.id || "",
                    url: backup.url || "",
                    name: backup.title || backup.name || "",
                    group: backup.group || "",
                    quality: backup.quality || "",
                    health: backup.health || "unknown",
                    logo: backup.fallbackThumb || "",
                    streamPath: sp
                });
            }
            var bFbs = backup.fallbacks || [];
            for (var j = 0; j < bFbs.length; j++) pushFb(bFbs[j]);
        }
        primary.fallbacks = fbs;
        return primary;
    },

    dedupeAndSortEpisodes: function(list, preferredProv) {
        var out = [];
        var byKey = {};
        var pref = String(preferredProv || "");
        for (var i = 0; i < (list || []).length; i++) {
            var ep = list[i];
            if (!ep) continue;
            var ek = this.episodeSortKey(ep.title || "");
            var epShowNorm = this.normTitle(this.seriesShowKey(ep.title || "") || "");
            var tk = (ek[0] < 99 && epShowNorm)
                ? (epShowNorm + "|s" + ek[0] + "e" + ek[1])
                : (this.normTitle(ep.title || "") || ep.url || ep.id || ("#" + i));
            var existingIdx = byKey[tk];
            if (typeof existingIdx !== "number") {
                byKey[tk] = out.length;
                out.push(ep);
            } else {
                var prev = out[existingIdx];
                var prevPref = !!(pref && this.providerLabel(prev, prev.streamUrl) === pref);
                var curPref = !!(pref && this.providerLabel(ep, ep.streamUrl) === pref);
                var prevBad = (prev.health === "bad");
                var curGood = (ep.health !== "bad");
                var curWins = (curPref && !prevPref) || ((curPref === prevPref) && prevBad && curGood);
                if (curWins) {
                    out[existingIdx] = this.cloneChannelWithPrimary(ep, prev);
                } else {
                    this.cloneChannelWithPrimary(prev, ep);
                }
            }
        }
        return this.sortEpisodes(out);
    },

    isSeriesEpisode: function(meta) {
        if (!meta || this.castMode || meta.source === "files") return false;
        var title = String(meta.title || "");
        var hasEp = /(?:[ST]\d{1,2}\s*E\d{1,4}|\b\d{1,2}\s*x\s*\d{1,4}|\b(?:ep\.?|epis[oó]dio)\s*\d+)/i.test(title);
        if (!hasEp) return false;
        if (meta.isVod || meta.kind === "series" || meta.mediaType === "series") return true;
        if (/s[eé]rie|series|novela|anime|dorama/i.test(meta.group || "")) return true;
        if (/\/series\//i.test(meta.url || meta.streamUrl || "")) return true;
        return false;
    },

    cleanDisplayTitle: function(title) {
        var s = String(title || "").replace(/\s+/g, " ").replace(/^\s+|\s+$/g, "");
        return s.replace(/^[+\-•]+\s+/, "") || s;
    },

    parseEpisodeTitle: function(rawTitle) {
        var s = String(rawTitle || "").replace(/\s+/g, " ").replace(/^\s+|\s+$/g, "");
        if (!s) return null;
        var clean = s.replace(/^[+\-•]+\s+/, "").replace(/^\s+|\s+$/g, "");
        var m, prefix = "", season = 0, episode = 0, rest = "";

        m = clean.match(/\b([ST])(\d{1,2})\s*E(\d{1,4})\b/i);
        if (m) {
            season = parseInt(m[2], 10);
            episode = parseInt(m[3], 10);
            prefix = clean.slice(0, m.index);
            rest = clean.slice(m.index + m[0].length);
        } else {
            m = clean.match(/\b(\d{1,2})\s*x\s*(\d{1,4})\b/i);
            if (m) {
                season = parseInt(m[1], 10);
                episode = parseInt(m[2], 10);
                prefix = clean.slice(0, m.index);
                rest = clean.slice(m.index + m[0].length);
            } else {
                var sMatch = clean.match(/(?:\b(?:season|temporada|temp\.?)\s*(\d{1,2})\b|\b(\d{1,2})\s*[ªaº]?\s*temp(?:orada)?\b)/i);
                var expSeason = sMatch ? parseInt(sMatch[1] || sMatch[2], 10) : 0;
                m = clean.match(/\b(?:ep\.?|epis[oó]dio)\s*(\d{1,4})\b/i);
                if (m) {
                    season = expSeason;
                    episode = parseInt(m[1], 10);
                    prefix = clean.slice(0, m.index);
                    if (sMatch && sMatch.index < m.index) {
                        prefix = clean.slice(0, sMatch.index);
                    }
                    rest = clean.slice(m.index + m[0].length);
                }
            }
        }
        if (!m || !episode) return null;

        var showName = prefix.replace(/[\s\-–—:|•(\[]+$/, "").replace(/^\s+|\s+$/g, "");
        var epName = rest
            .replace(/^[\s\-–—:|•\])]+/, "")
            .replace(/^(?:[\[(](?:LEG|DUB|DUAL|HD|FHD|4K|UHD|SD|\d{3,4}p)[\])]\s*)+/i, "")
            .replace(/^[\s\-–—:|•\])]+/, "")
            .replace(/\s+/g, " ")
            .replace(/^\s+|\s+$/g, "");
        if (/^(?:[\[(](?:LEG|DUB|DUAL|HD|FHD|4K|UHD|SD|\d{3,4}p)[\])]\s*)+$/i.test(epName)) {
            epName = "";
        }
        if (epName && showName && this.normTitle(epName) === this.normTitle(showName)) {
            epName = "";
        }

        var padS = (season > 0) ? ((season < 10 ? "0" : "") + season) : "";
        var padE = (episode < 10 ? "0" : "") + episode;
        var code = season > 0 ? ("S" + padS + "E" + padE) : ("Ep. " + padE);
        return {
            showName: showName || clean,
            season: season,
            episode: episode,
            padE: padE,
            code: code,
            epName: epName
        };
    },

    formatCardDisplay: function(it, insideShow) {
        if (!it) return { title: "Sem título", sub: "", epBadge: "", ep: null };
        var rawTitle = it.title || "Sem título";
        var baseSub = it.nowProgram || it.sub || "";
        if (it.isShow) {
            var showParts = [];
            if (baseSub) showParts.push(baseSub);
            if (it.year > 0) showParts.push(String(it.year));
            if (it.tmdbGenre) {
                var sg = String(it.tmdbGenre).split("/");
                var sgClean = [];
                for (var sgi = 0; sgi < sg.length && sgClean.length < 2; sgi++) {
                    var tok = String(sg[sgi] || "").replace(/^\s+|\s+$/g, "");
                    if (tok && tok.toLowerCase() !== "animação") sgClean.push(tok);
                }
                if (sgClean.length) showParts.push(sgClean.join(" · "));
            } else if (it.rating > 0) {
                showParts.push("★ " + it.rating);
            }
            return {
                title: this.cleanDisplayTitle(rawTitle) || "Sem título",
                sub: showParts.join(" · "),
                epBadge: "",
                ep: null
            };
        }
        if (it && it._isMirror) {
            var mProv = it.provider || this.providerLabel(it, it.streamUrl);
            var mRes = this.getResumePosition(it, it.streamUrl, true);
            var mSubParts = [];
            if (mRes > 3) mSubParts.push("Retomar de " + this.fmtTime(mRes));
            else if (it.isCurrent) mSubParts.push("Reproduzindo agora");
            if (it.quality && it.quality !== "Auto") mSubParts.push(it.quality);
            var mEp = this.parseEpisodeTitle(rawTitle);
            if (!mEp && it.year > 0 && rawTitle.indexOf(String(it.year)) === -1) mSubParts.push(String(it.year));
            if (mEp && mEp.epName) mSubParts.push(mEp.code + " · " + mEp.epName);
            else if (mEp) mSubParts.push(mEp.code + " · " + mEp.showName);
            else if (rawTitle) mSubParts.push(this.cleanDisplayTitle(rawTitle));
            return {
                title: (mProv ? (mProv.toUpperCase() + " · ") : "") + (it.group || "Servidor"),
                sub: mSubParts.join(" · "),
                epBadge: mProv ? mProv.toUpperCase() : (it.quality || "AUTO"),
                ep: null
            };
        }
        var isEp = !!(insideShow || this.isSeriesEpisode(it) || it.kind === "series" || it.mediaType === "series");
        var ep = isEp ? this.parseEpisodeTitle(rawTitle) : null;
        if (ep) {
            if (insideShow) {
                var epTitle = ep.epName
                    ? ep.epName
                    : ("Episódio " + ep.padE);
                var subParts = [ep.code];
                if (it.rating > 0) subParts.push("★ " + it.rating);
                if (it.year > 0) subParts.push(String(it.year));
                else if (it.group) subParts.push(it.group);
                else if (it.sub) subParts.push(it.sub);
                return {
                    title: epTitle,
                    sub: subParts.join(" · "),
                    epBadge: ep.code,
                    ep: ep
                };
            }
            return {
                title: ep.showName,
                sub: ep.code + (ep.epName ? (" · " + ep.epName) : (it.sub ? (" · " + it.sub) : "")),
                epBadge: "SÉRIE · " + ep.code,
                ep: ep
            };
        }
        var vodSub = baseSub;
        if (it.isVod && !it.nowProgram) {
            var vp = [];
            if (it.rating > 0) vp.push("★ " + it.rating);
            if (baseSub) vp.push(baseSub);
            if (vp.length) vodSub = vp.join(" · ");
        }
        return {
            title: this.cleanDisplayTitle(rawTitle) || "Sem título",
            sub: vodSub,
            epBadge: "",
            ep: null
        };
    },

    matchesChannelMeta: function(a, b) {
        if (!a || !b) return false;
        if (a.id && b.id && a.id === b.id) return true;
        if (a.url && b.url && a.url === b.url) return true;
        if (a.streamUrl && b.streamUrl && a.streamUrl === b.streamUrl) return true;
        var fbs = a.fallbacks || [];
        for (var i = 0; i < fbs.length; i++) {
            if ((b.id && fbs[i].id === b.id) || (b.url && fbs[i].url === b.url)) return true;
        }
        var na = this.normTitle(a.title || "");
        var nb = this.normTitle(b.title || "");
        return !!(na && nb && na === nb);
    },

    findSeriesEpisodeIndex: function(list, meta, allowEpOrderFallback) {
        if (!list || !list.length || !meta) return -1;
        var i;
        for (i = 0; i < list.length; i++) {
            if ((meta.id && list[i].id === meta.id) || (meta.url && list[i].url === meta.url)) return i;
        }
        for (i = 0; i < list.length; i++) {
            if (this.matchesChannelMeta(list[i], meta)) return i;
        }
        if (allowEpOrderFallback !== false && this.isSeriesEpisode(meta)) {
            var mKey = this.episodeSortKey(meta.title || "");
            var mShow = this.normTitle(this.seriesShowKey(meta.title || ""));
            var mProv = this.providerLabel(meta, meta.streamUrl || "");
            if (mKey[0] < 99 && mShow) {
                for (i = 0; i < list.length; i++) {
                    var lShow = this.normTitle(this.seriesShowKey(list[i].title || ""));
                    if (lShow !== mShow) continue;
                    var lKey = this.episodeSortKey(list[i].title || "");
                    if (lKey[0] !== mKey[0] || lKey[1] !== mKey[1]) continue;
                    var lProv = this.providerLabel(list[i], list[i].streamUrl || "");
                    if (!mProv || !lProv || lProv === mProv || list === this.seriesEpisodes) return i;
                }
            }
        }
        return -1;
    },

    ensureSeriesEpisodes: function(meta, cb) {
        if (!this.isSeriesEpisode(meta)) {
            this.seriesEpisodes = [];
            this.seriesShowTitle = "";
            this.seriesGroup = "";
            this.seriesProvider = "";
            if (cb) cb([]);
            return;
        }
        var showKey = this.seriesShowKey(meta.title || "");
        if (!showKey) {
            if (cb) cb([]);
            return;
        }
        var showNorm = this.normTitle(showKey);
        var group = String(meta.group || "").replace(/\s*-\s*$/, "").trim();
        var groupNorm = this.normTitle(group);
        var targetProv = this.providerLabel(meta, meta.streamUrl || this.currentStreamUrl);
        if (
            this.seriesEpisodes && this.seriesEpisodes.length > 0 &&
            this.normTitle(this.seriesShowTitle) === showNorm &&
            (!groupNorm || this.normTitle(this.seriesGroup || "") === groupNorm) &&
            (!targetProv || !this.seriesProvider || this.seriesProvider === targetProv)
        ) {
            if (this.findSeriesEpisodeIndex(this.seriesEpisodes, meta) !== -1) {
                if (cb) cb(this.seriesEpisodes);
                return;
            }
        }
        var filterBatch = function(self, arr, strictCurMatch) {
            var allShow = [];
            var groupMatched = [];
            for (var i = 0; i < (arr || []).length; i++) {
                var ep = arr[i];
                if (!ep || self.normTitle(self.seriesShowKey(ep.title || "")) !== showNorm) continue;
                allShow.push(ep);
                if (!groupNorm || !ep.group || self.normTitle(ep.group) === groupNorm) {
                    groupMatched.push(ep);
                }
            }
            var pool = groupMatched.length ? groupMatched : (strictCurMatch ? [] : allShow);
            if (!pool.length) return [];
            if (targetProv) {
                var provPool = [];
                for (var pi = 0; pi < pool.length; pi++) {
                    if (self.providerLabel(pool[pi], pool[pi].streamUrl) === targetProv) {
                        provPool.push(pool[pi]);
                    }
                }
                if (provPool.length) pool = provPool;
                else if (strictCurMatch) return [];
            }
            if (strictCurMatch && self.findSeriesEpisodeIndex(pool, meta) === -1) {
                return [];
            }
            return self.dedupeAndSortEpisodes(pool, targetProv);
        };
        // Seed immediately only if Main.items holds THIS server/group's episodes.
        if (this.items && this.items.length > 0) {
            var seeded = filterBatch(this, this.items, true);
            if (seeded.length > 1) {
                this.seriesShowTitle = showKey;
                this.seriesGroup = group;
                this.seriesProvider = targetProv;
                this.seriesEpisodes = seeded;
                this.updateOsdFocusUI();
                if (cb) cb(seeded);
                return;
            }
        }
        var self = this;
        var seq = ++this.seriesFetchSeq;
        this.seriesShowTitle = showKey;
        this.seriesGroup = group;
        this.seriesProvider = targetProv;
        this.seriesLoading = true;
        var searchQ = this.cleanDisplayTitle(showKey) || showKey;
        function fetchPass(useGroup) {
            var url = PROXY_URL + "/api/iptv/channels?compact=1&limit=500&offset=0&_t=" + new Date().getTime();
            if (useGroup && group) url += "&cat=" + encodeURIComponent(group);
            url += "&q=" + encodeURIComponent(searchQ);
            self.xhrGet(url, function(st, txt) {
                if (seq !== self.seriesFetchSeq) return;
                var eps = [];
                if (st === 200) {
                    try {
                        var d = JSON.parse(txt) || {};
                        var batch = self.mapIptvArray(d.channels || []);
                        eps = filterBatch(self, batch, false);
                    } catch (e) {}
                }
                if (!eps.length && useGroup && group) {
                    fetchPass(false);
                    return;
                }
                self.seriesLoading = false;
                if (eps.length) {
                    self.seriesEpisodes = eps;
                    self.updateOsdFocusUI();
                    if (self.sideMenuOpen) self.renderSideMenu();
                } else {
                    self.seriesEpisodes = [];
                }
                if (cb) cb(self.seriesEpisodes);
            });
        }
        fetchPass(!!group);
    },

    getAdjacentSeriesEpisode: function(delta) {
        if (!this.seriesEpisodes || !this.seriesEpisodes.length || !this.currentChannelMeta) return null;
        var curIdx = this.findSeriesEpisodeIndex(this.seriesEpisodes, this.currentChannelMeta);
        if (curIdx === -1) return null;
        var nextIdx = curIdx + delta;
        if (nextIdx < 0 || nextIdx >= this.seriesEpisodes.length) return { boundary: true, index: curIdx, total: this.seriesEpisodes.length };
        return { episode: this.seriesEpisodes[nextIdx], index: nextIdx, total: this.seriesEpisodes.length };
    },

    playSeriesEpisodeByOffset: function(delta) {
        var self = this;
        var meta = this.currentChannelMeta;
        if (!this.isSeriesEpisode(meta)) return false;
        function applyList() {
            var res = self.getAdjacentSeriesEpisode(delta);
            if (!res) {
                self.showVolToast("Lista de episódios indisponível");
                return;
            }
            if (res.boundary) {
                self.showVolToast(delta > 0 ? "Último episódio da série" : "Primeiro episódio da série");
                return;
            }
            self.closeSideMenu();
            if (self.playOrigin === "app" && self.items && self.items.length) {
                var idxInItems = self.findSeriesEpisodeIndex(self.items, res.episode);
                if (idxInItems !== -1) self.cardIdx = idxInItems;
            }
            var outPos = self.getVodDisplayPosition ? (self.getVodDisplayPosition() || 0) : 0;
            var outDur = (self.mediaDuration > 0 && isFinite(self.mediaDuration)) ? self.mediaDuration : 0;
            if (delta > 0 && outDur > 180 && self._isNearEndCredits(outPos, outDur)) {
                self._skipNextResumeSave = true;
                self._vodNaturallyEnded = true;
                self.clearResumePosition(meta, self.currentStreamUrl, true);
            }
            if (res.episode && res.episode._switchStartOffset !== undefined) {
                try { delete res.episode._switchStartOffset; } catch (esw) { res.episode._switchStartOffset = 0; }
            }
            if (typeof UI !== "undefined" && UI.rememberIptv) UI.rememberIptv(res.episode);
            self.playItemObj(res.episode);
        }
        if (this.seriesEpisodes && this.seriesEpisodes.length > 0 && this.findSeriesEpisodeIndex(this.seriesEpisodes, meta) !== -1) {
            applyList();
        } else {
            this.showVolToast(delta > 0 ? "Carregando próximo episódio..." : "Carregando episódio anterior...");
            this.ensureSeriesEpisodes(meta, function() {
                if (self.currentChannelMeta === meta) applyList();
            });
        }
        return true;
    },

    buildIptvFilterQuery: function(opts) {
        opts = opts || {};
        var qstr = "";
        var qualName = opts.qual != null ? opts.qual : (this.iptvQualities[this.iptvQualIdx] || "Todas");
        var mtype = opts.type != null ? opts.type : (this.iptvMediaType || "");
        var audio = opts.audio != null ? opts.audio : (this.iptvAudio || "");
        var noHevc = opts.noHevc != null ? !!opts.noHevc : !!this.iptvNoHevc;
        var genre = opts.skipGenre ? "" : (opts.genre != null ? opts.genre : (this.iptvGenre || ""));
        var year = opts.skipYear ? "" : (opts.year != null ? opts.year : (this.iptvYear || ""));
        var minRating = opts.skipRating ? "" : (opts.minRating != null ? opts.minRating : (this.iptvMinRating || ""));
        var sortMode = opts.skipSort ? "" : (opts.sort != null ? opts.sort : (this.iptvSort || ""));
        var onlyEpg = opts.epg != null ? !!opts.epg : !!this.iptvOnlyEpg;
        if (opts.cat && opts.cat !== "Todas") qstr += "&cat=" + encodeURIComponent(opts.cat);
        if (qualName && qualName !== "Todas") qstr += "&qual=" + encodeURIComponent(qualName);
        if (!opts.skipType && mtype) qstr += "&type=" + encodeURIComponent(mtype);
        if (audio) qstr += "&audio=" + encodeURIComponent(audio);
        if (noHevc) qstr += "&no_hevc=1";
        if (genre) qstr += "&genre=" + encodeURIComponent(genre);
        if (year) qstr += "&year=" + encodeURIComponent(year);
        if (minRating) qstr += "&min_rating=" + encodeURIComponent(minRating);
        if (sortMode) qstr += "&sort=" + encodeURIComponent(sortMode);
        if (!opts.skipEpg && onlyEpg && (!mtype || mtype === "live")) qstr += "&epg=1";
        if (this.hideUnstable) qstr += "&hide_unstable=1";
        return qstr;
    },

    loadIptvFilterFacets: function(opts, cb) {
        if (typeof opts === "function") {
            cb = opts;
            opts = {};
        }
        opts = opts || {};
        if (!this.iptvScopedFacetsCache) this.iptvScopedFacetsCache = {};
        var qs = this.buildIptvFilterQuery(opts);
        if (opts.facet) qs += "&facet=" + encodeURIComponent(opts.facet);
        var now = new Date().getTime();
        var cached = this.iptvScopedFacetsCache[qs];
        if (cached && (now - cached.at) < 120000) {
            if (typeof cb === "function") cb(cached.data);
            return;
        }
        var self = this;
        this.xhrGet(PROXY_URL + "/api/iptv/filters?_t=" + now + qs, function(st, txt) {
            var data = {};
            if (st === 200) {
                try {
                    data = JSON.parse(txt) || {};
                    self.iptvScopedFacetsCache[qs] = { at: new Date().getTime(), data: data };
                    if (!qs) {
                        self.iptvFilterFacets = data;
                        self.iptvFilterFacetsAt = new Date().getTime();
                    }
                } catch (e) {}
            }
            if (typeof cb === "function") cb(data);
        });
    },

    mapIptvArray: function(list) {
        var mapped = [];
        for (var i = 0; i < list.length; i++) {
            var ch = list[i];
            var cleanGroup = (ch.group || "IPTV").replace(/\s*-\s*$/, "");
            var extraMeta = [];
            if (ch.year) extraMeta.push(String(ch.year));
            if (ch.audio === "leg") extraMeta.push("LEG");
            else if (ch.audio === "dual") extraMeta.push("DUAL");
            else if (ch.audio === "dub") extraMeta.push("DUB");
            if (ch.codec === "hevc") extraMeta.push("HEVC");
            var metaLabel = cleanGroup + (extraMeta.length ? (" • " + extraMeta.join(" • ")) : "");
            var subTxt = ch.nextProgram
                ? ("Prox: " + ch.nextProgram)
                : (ch.health === "unstable" ? (metaLabel + " • LENTO") : metaLabel);
            var epgLine = "";
            if (ch.nowProgram) {
                epgLine = "Agora" + (ch.nowTimeRange ? (" " + ch.nowTimeRange) : "") + ": " + ch.nowProgram;
            }
            mapped.push({
                kind: "direct_ts",
                source: "iptv",
                mediaType: ch.mediaType || (this.isVodItem(ch.url || "", ch.kind || "", cleanGroup) ? "movie" : "live"),
                audio: ch.audio || "",
                codec: ch.codec || "",
                year: ch.year || 0,
                genre: ch.genre || "",
                isVod: this.isVodItem(ch.url || "", ch.kind || "", cleanGroup),
                id: ch.id || "",
                groupKey: ch.groupKey || "",
                isShow: !!ch.isShow,
                showKey: ch.showKey || "",
                count: parseInt(ch.count, 10) || 0,
                episodesCount: parseInt(ch.episodesCount, 10) || 0,
                stub: !!ch.stub,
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
                duration: ch.duration || "",
                durationSecs: ch.durationSecs || 0,
                rating: ch.rating || 0,
                plot: ch.plot || "",
                tmdbGenre: ch.tmdbGenre || "",
                trailerId: ch.trailerId || "",
                releaseDate: ch.releaseDate || "",
                backdrop: ch.backdrop ? this.withSessionUrl(PROXY_URL + ch.backdrop) : "",
                thumb: (ch.watchSec > 0 && ch.id) ? this.withSessionUrl(PROXY_URL + "/api/iptv/thumb/" + ch.id) : (ch.logo ? this.withSessionUrl(PROXY_URL + ch.logo) : (ch.id ? this.withSessionUrl(PROXY_URL + "/api/iptv/thumb/" + ch.id) : "")),
                fallbackThumb: ch.logo ? this.withSessionUrl(PROXY_URL + ch.logo) : "",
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
            var dispG = this.formatCardDisplay(it, false);
            html += '<div id="card-' + i + '" class="card" onclick="Main.playCard(' + i + ');">' +
                '<div class="card-thumb-box">' + mediaHtml + '</div>' +
                '<div class="card-title">' + this.esc(dispG.title) + '</div>' +
                '<div class="card-sub">' + this.esc(dispG.sub) + '</div>' +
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

    cycleIptvAudio: function() {
        var order = ["", "dub", "leg"];
        var idx = order.indexOf(this.iptvAudio || "");
        this.iptvAudio = order[(idx + 1) % order.length];
        if (this.activeTab === 1) this.reloadCurrentTab();
    },

    toggleNoHevc: function() {
        this.iptvNoHevc = !this.iptvNoHevc;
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

    onIptvVersionSignal: function(ver, evtMsg) {
        if (!ver) return;
        if (this.knownIptvVersion === 0) {
            this.knownIptvVersion = ver;
            return;
        }
        if (ver === this.knownIptvVersion) return;
        this.knownIptvVersion = ver;
        this.trayIptvCatCache = {};
        this.trayPaginated = {};
        if (typeof UI !== "undefined") {
            if (UI.home) UI.home.loaded = 0;
            if (this.view !== "player") {
                this.pendingUpdate = false;
                if (UI.screen === "home" || (UI.screen === "app" && UI.app && UI.app.iptvView !== "cat")) {
                    if (UI.loadHome) UI.loadHome(true);
                } else {
                    this.pendingUpdate = true;
                }
                if (evtMsg) this.showVolToast(evtMsg);
                return;
            }
        }
        this.pendingUpdate = true;
        if (evtMsg) this.showVolToast(evtMsg);
    },

    _readAppReloadGuard: function() {
        try {
            if (typeof sessionStorage === "undefined" || !sessionStorage.getItem) return null;
            var raw = sessionStorage.getItem("meutv_app_reload_guard");
            if (!raw) return null;
            var parts = String(raw).split("|");
            return {
                ver: String(parts[0] || ""),
                ts: parseInt(parts[1] || "0", 10) || 0,
                cnt: parseInt(parts[2] || "0", 10) || 0
            };
        } catch (e) {
            return null;
        }
    },

    _canAutoReloadForVersion: function(ver) {
        var g = this._readAppReloadGuard();
        if (!g) return true;
        var age = (new Date()).getTime() - g.ts;
        if (age < 0) age = 0;
        if (g.ver && g.ver === ver && age < 600000) return false;
        if (age < 60000 && g.cnt >= 2) return false;
        return true;
    },

    _markAutoReloadForVersion: function(ver) {
        try {
            if (typeof sessionStorage === "undefined" || !sessionStorage.setItem) return;
            var now = (new Date()).getTime();
            var g = this._readAppReloadGuard();
            var cnt = (g && (now - g.ts) < 60000) ? (g.cnt + 1) : 1;
            sessionStorage.setItem("meutv_app_reload_guard", String(ver || "") + "|" + now + "|" + cnt);
        } catch (e) {}
    },

    onAppVersionSignal: function(ver, evtMsg) {
        var nextVer = String(ver || "");
        if (!nextVer) return;
        if (!this.knownAppVersion) {
            this.knownAppVersion = nextVer;
            return;
        }
        if (nextVer === this.knownAppVersion) return;
        if (this.pendingAppUpdate && this.pendingAppVersion === nextVer) return;
        if (!this._canAutoReloadForVersion(nextVer)) {
            this.knownAppVersion = nextVer;
            this.pendingAppUpdate = false;
            return;
        }
        this.pendingAppUpdate = true;
        this.pendingAppVersion = nextVer;

        var activelyWatching = (this.view === "player" && this.isPlaying);
        var activeEl = (typeof document !== "undefined") ? document.activeElement : null;
        var typing = !!(activeEl && (activeEl.tagName === "INPUT" || activeEl.tagName === "TEXTAREA"));
        if (activelyWatching || this.authGateActive || typing) {
            if (evtMsg || activelyWatching) {
                this.showVolToast("Nova atualização do app (aplicada ao sair do vídeo)");
            }
            return;
        }
        var self = this;
        this.showVolToast("Nova atualização do MeuTV — atualizando...");
        if (this._appReloadTimer) clearTimeout(this._appReloadTimer);
        this._appReloadTimer = setTimeout(function() {
            self._appReloadTimer = null;
            if (self.view === "player" && self.isPlaying) return;
            self.applyPendingAppUpdate();
        }, 1500);
    },

    applyPendingAppUpdate: function() {
        var targetVer = String(this.pendingAppVersion || "");
        this.pendingAppUpdate = false;
        if (this._appReloadTimer) {
            clearTimeout(this._appReloadTimer);
            this._appReloadTimer = null;
        }
        if (targetVer) {
            this._markAutoReloadForVersion(targetVer);
        }
        if (typeof window !== "undefined" && window.location && window.location.reload) {
            window.location.reload();
        }
    },

    applyPendingUpdate: function() {
        this.pendingUpdate = false;
        if (typeof UI !== "undefined" && UI.loadHome) {
            UI.loadHome(true);
            if (UI.screen === "app") UI.renderApp(true);
            return;
        }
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

    playCard: function(idx, keepOrigin) {
        var it = this.items[idx];
        if (!it) return;
        if (!keepOrigin) this.playOrigin = "app";
        this.cardIdx = idx;
        this.playItemObj(it);
    },

    seedPlaybackQueue: function(it, list, opts) {
        opts = opts || {};
        var clean = [];
        var raw = list || [];
        var foundIdx = -1;
        for (var i = 0; i < raw.length; i++) {
            var x = raw[i];
            if (!x || x.isSeeAll || x.isMoreCats || x.isShow) continue;
            if (foundIdx === -1 && it && (x === it || (it.id && x.id === it.id) || (it.url && x.url === it.url) || (it.streamUrl && x.streamUrl === it.streamUrl))) {
                foundIdx = clean.length;
            }
            clean.push(x);
        }
        if (foundIdx === -1 && it) {
            foundIdx = 0;
            clean.unshift(it);
        }
        if (it && (it.kind === "cast_video" || it.kind === "cast_music" || it.source === "youtube")) {
            this.activeTab = 0;
            this.iptvListTitle = "";
        } else if (it && it.source === "files") {
            this.activeTab = 2;
            this.iptvListTitle = "Arquivos PC";
        } else {
            this.activeTab = 1;
            this.iptvListTitle = String(opts.group || (it && it.group) || "");
        }
        this.items = clean;
        this.cardIdx = (foundIdx >= 0) ? foundIdx : 0;
        var seq = (this._catQueueSeq = (this._catQueueSeq || 0) + 1);
        var cat = String(opts.group || (it && it.group) || "").replace(/^\s+|\s+$/g, "");
        if (!it || this.isSeriesEpisode(it) || it.source === "files" || it.kind === "cast_video" || it.kind === "cast_music" || it.source === "youtube") {
            return;
        }
        if (!cat || cat.toLowerCase() === "favoritos" || opts.skipCategoryFetch) return;
        var self = this;
        var isLiveItem = !it.isVod && !this.isSeriesEpisode(it);
        var filterOpts = isLiveItem
            ? { skipType: true, skipGenre: true, skipYear: true, skipRating: true }
            : { skipType: true };
        var filterQs = (opts.useAppFilters && this.buildIptvFilterQuery) ? this.buildIptvFilterQuery(filterOpts) : "";
        var url = PROXY_URL + "/api/iptv/channels?compact=1&limit=300&offset=0&cat=" + encodeURIComponent(cat) + filterQs + "&_t=" + new Date().getTime();
        this.xhrGet(url, function(st, txt) {
            if (seq !== self._catQueueSeq || self.currentChannelMeta !== it || self.view !== "player" || self.castMode) return;
            if (st !== 200) return;
            try {
                var d = JSON.parse(txt) || {};
                var mapped = self.mapIptvArray(d.channels || []);
                if (!mapped.length) return;
                var idx = -1;
                for (var j = 0; j < mapped.length; j++) {
                    if ((it.id && mapped[j].id === it.id) || (it.url && mapped[j].url === it.url) || (it.groupKey && mapped[j].groupKey === it.groupKey)) {
                        idx = j;
                        break;
                    }
                }
                if (idx === -1) {
                    var nIt = self.normTitle(it.title || "");
                    for (var k = 0; k < mapped.length; k++) {
                        if (nIt && self.normTitle(mapped[k].title || "") === nIt) { idx = k; break; }
                    }
                }
                if (idx === -1) {
                    mapped.unshift(it);
                    idx = 0;
                }
                self.items = mapped;
                self.cardIdx = idx;
                self.iptvListTitle = cat;
                if (self.sideMenuOpen) {
                    var actSec = self.getActiveTraySection();
                    self.buildTraySections(actSec ? actSec.id : "");
                    self.renderSideMenu();
                }
            } catch (e) {}
        });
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
                                thumb: rv.thumbnail ? self.withSessionUrl(PROXY_URL + rv.thumbnail) : "",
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
                                thumb: rv.thumbnail ? self.withSessionUrl(PROXY_URL + rv.thumbnail) : "",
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
        this.xhrGet(PROXY_URL + "/queue?device=" + encodeURIComponent(getDeviceId()) + "&_t=" + (new Date().getTime()), function(st, txt) {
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
        var isDirectStream = (it.kind === "direct_ts") ||
            (it.source === "iptv" || it.source === "files") ||
            (!!it.streamUrl && (String(it.streamUrl).indexOf("/stream.ts") !== -1 || String(it.streamUrl).indexOf("/local_stream") !== -1));
        if (isDirectStream) {
            if (!it.kind) it.kind = "direct_ts";
            var skipOutgoingSave = !!this._skipNextResumeSave;
            this._skipNextResumeSave = false;
            if (!skipOutgoingSave && this.isPlaying && this.currentStreamUrl && this.isResumableItem(this.currentChannelMeta)) {
                this.saveResumePosition(true);
            }
            var wasCast = this.castMode;
        if (this.activeCastKey) {
            this.dismissedCastKey = this.activeCastKey;
        }
        this.pollSeq++;
        this.castMode = false;
            if (this.castRetryTimer) {
                clearTimeout(this.castRetryTimer);
                this.castRetryTimer = null;
            }
            this.castErrorOpen = false;
            this.castResumeOnOpen = 0;
            this._keepCastResumeNext = false;
            this._castRecastTs = 0;
            this.castRetryCount = 0;
            this.castLastRecoverTs = 0;
            this.castLastPosition = 0;
            this.lastCastServerStatus = "";
            this.fallbackIdx = 0;
            this.switchingFallback = false;
            this._liveSessionStarted = false;
            this.relatedItems = [];
            this.activeCastItem = null;
            this.vodEndedOnce = false;
            this.vodResumeAt = null;
            this.vodRetryCount = 0;
            this._vodNaturallyEnded = false;
            this.directSeekOffset = 0;
            this.pendingNativeSeek = null;
            this.pendingDirectSeek = null;
            if (this._autoNextTimer) {
                clearTimeout(this._autoNextTimer);
                this._autoNextTimer = null;
            }
            var switchOff = (it && typeof it._switchStartOffset === "number" && isFinite(it._switchStartOffset) && it._switchStartOffset > 0)
                ? Math.round(it._switchStartOffset)
                : 0;
            if (!(switchOff > 0)) {
                this.mediaDuration = 0;
                this.mediaDurationUrl = "";
            }
            if (it && it._switchStartOffset !== undefined) {
                try { delete it._switchStartOffset; } catch (esw) { it._switchStartOffset = 0; }
            }
            var resumeAt = 0;
            if (this.isResumableItem(it)) {
                resumeAt = Math.max(this.getResumePosition(it, it.streamUrl), switchOff);
                if (switchOff > 0) {
                    var swProv = it.provider || this.providerLabel(it, it.streamUrl);
                    this.showVolToast((swProv ? (swProv.toUpperCase() + " · ") : "") + "Retomando de " + this.fmtTime(resumeAt));
                } else if (resumeAt > 0) {
                    this.showVolToast("Retomando de " + this.fmtTime(resumeAt));
                }
            }
            var badgeLbl = (it.source === "files" || String(it.streamUrl || "").indexOf("/local_stream") !== -1) ? "ARQUIVO" : (this.isSeriesEpisode(it) ? "SÉRIE" : (it.isVod ? "SOB DEMANDA" : "AO VIVO"));
            this.openPlayer(badgeLbl, it.title || "Canal", it.streamUrl, it, false, resumeAt);
        } else {
            var mediaType = (it.kind === "cast_music") ? "music" : "video";
            if (!skipHistoryPush && this.activeCastItem && this.activeCastItem.url && this.activeCastItem.url !== it.url) {
                this.castHistory.push(this.activeCastItem);
                if (this.castHistory.length > 15) this.castHistory.shift();
            }
            var keepCastResume = !!this._keepCastResumeNext;
            this._keepCastResumeNext = false;
            if (this.castRetryTimer) {
                clearTimeout(this.castRetryTimer);
                this.castRetryTimer = null;
            }
            this.activeCastItem = it;
            this.activeCastKey = "";
            this.dismissedCastKey = "";
            this.castStopPending = false;
            if (this.castStopTimer) {
                clearTimeout(this.castStopTimer);
                this.castStopTimer = null;
            }
            this.castErrorOpen = false;
            if (!keepCastResume) {
                this.castResumeOnOpen = 0;
                this.castRetryCount = 0;
                this.castLastRecoverTs = 0;
                this.castLastPosition = 0;
            }
            this.lastCastServerStatus = "extracting";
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
                if (IS_WEB_PREVIEW) {
                    try {
                        var _ytUnlockP = this.videoEl.play();
                        if (_ytUnlockP && typeof _ytUnlockP.catch === "function") _ytUnlockP.catch(function() {});
                    } catch (evu) {}
                    if (this._webAudioNight && this._webAudioNight.ctx && this._webAudioNight.ctx.state === "suspended" && typeof this._webAudioNight.ctx.resume === "function") {
                        try { this._webAudioNight.ctx.resume(); } catch (ewaRes) {}
                    }
                }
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
        this.vodErrorOpen = false;
        this.castErrorOpen = false;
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
        var vodAct = document.getElementById("loadVodActions");
        if (vodAct) vodAct.style.display = "none";
        var sEl = document.getElementById("loadState");
        if (sEl) sEl.style.color = "#38bdf8";
        document.getElementById("loadQual").innerHTML = this.esc(qual || "AUTO");
        document.getElementById("loadTitle").innerHTML = this.esc(title || "Stream");
        if (sEl) sEl.innerHTML = this.esc(stateMsg || "CONECTANDO...");
        this.updateLoadingMetrics(this.lastProxyStats);
    },

    showOfflinePrompt: function(reasonMsg) {
        if (this.castMode || !this.currentChannelMeta) return;
        if (!this.isLiveChannel()) {
            this.showVodError(reasonMsg);
            return;
        }
        if (this.serverReconnecting) return;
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
        var vodAct = document.getElementById("loadVodActions");
        if (vodAct) vodAct.style.display = "none";
        var osdSt = document.getElementById("osdState");
        if (osdSt) osdSt.innerHTML = "OFFLINE";
        this.showOsd();
    },

    getVodResumePosition: function() {
        if (this._pauseBufferBusy && this._pauseBufferDisplayPos !== null && isFinite(this._pauseBufferDisplayPos)) {
            return (this._pauseBufferDisplayPos > 3) ? this._pauseBufferDisplayPos : 0;
        }
        if (this.castMode) {
            var cRaw = this.videoEl ? (this.videoEl.currentTime || 0) : 0;
            var cRes = (this.castSeekOffset || 0) + (isFinite(cRaw) ? cRaw : 0);
            return (isFinite(cRes) && cRes > 3) ? cRes : 0;
        }
        var raw = 0;
        if (this.videoEl && isFinite(this.videoEl.currentTime)) raw = this.videoEl.currentTime || 0;
        if (this.pendingNativeSeek && isFinite(this.pendingNativeSeek) && this.pendingNativeSeek > 0 && !(raw > 1)) {
            raw = Math.max(0, this.pendingNativeSeek - (this.directSeekOffset || 0));
        }
        var cur = (this.directSeekOffset || 0) + raw;
        var res = Math.max(isFinite(cur) ? cur : 0, (this.vodResumeAt && isFinite(this.vodResumeAt)) ? this.vodResumeAt : 0);
        if (!(res > 3) || !isFinite(res)) return 0;
        return res;
    },

    getCastResumePosition: function() {
        if (this.pendingSeekTarget !== null && typeof this.pendingSeekTarget === "number" && isFinite(this.pendingSeekTarget)) {
            return Math.max(0, this.pendingSeekTarget);
        }
        var raw = 0;
        if (this.videoEl && isFinite(this.videoEl.currentTime)) raw = this.videoEl.currentTime || 0;
        var pos = (this.castSeekOffset || 0) + raw;
        if ((!(pos > 0.5) || !isFinite(pos)) && this.castLastPosition > 0.5) pos = this.castLastPosition;
        if (!isFinite(pos) || pos < 0) pos = 0;
        return pos;
    },

    showCastError: function(reasonMsg) {
        if (!this.castMode || this.view !== "player") return;
        this.castErrorOpen = true;
        this.isPlaying = false;
        this.isPaused = false;
        this._castPlayingSince = 0;
        if (this.castRetryTimer) {
            clearTimeout(this.castRetryTimer);
            this.castRetryTimer = null;
        }
        if (this.videoEl) {
            this._resettingVideo = true;
            try { this.videoEl.pause(); this.videoEl.removeAttribute("src"); this.videoEl.load(); } catch (ecErr) {}
            this._resettingVideo = false;
        }
        var panel = document.getElementById("playerLoadingPanel");
        if (panel) {
            panel.className = "loading-panel vod-error";
            panel.style.display = "block";
        }
        var bEl = document.getElementById("loadBadge");
        if (bEl) { bEl.className = "osd-badge"; bEl.innerHTML = "YOUTUBE"; }
        var qEl = document.getElementById("loadQual");
        if (qEl) qEl.innerHTML = "AUTO";
        var tEl = document.getElementById("loadTitle");
        if (tEl) tEl.innerHTML = this.esc(this.currentStreamTitle || "YouTube");
        var sEl = document.getElementById("loadState");
        if (sEl) {
            sEl.style.color = "#fbbf24";
            sEl.innerHTML = "YOUTUBE INTERROMPIDO";
        }
        var fill = document.getElementById("loadBarFill");
        if (fill) fill.style.width = "0%";
        var met = document.getElementById("loadMetrics");
        if (met) met.innerHTML = this.esc(reasonMsg || "Conexao com o YouTube foi interrompida.");
        var hint = document.getElementById("loadHint");
        if (hint) hint.innerHTML = "OK: tentar novamente | VOLTAR: sair";
        var offAct = document.getElementById("loadOfflineActions");
        if (offAct) offAct.style.display = "none";
        var vodAct = document.getElementById("loadVodActions");
        if (vodAct) vodAct.style.display = "block";
        var osdSt = document.getElementById("osdState");
        if (osdSt) osdSt.innerHTML = "YOUTUBE INTERROMPIDO";
        this.showOsd();
    },

    recoverCastStream: function(reason, skipDelay, manual) {
        if (!this.castMode || this.view !== "player" || !this.isPlaying) return false;
        if (this.isPaused) return false;
        if (this.serverReconnecting) return true;
        if (this.castRetryTimer) return true;
        if (this.castErrorOpen && !manual) return false;
        var now = (new Date()).getTime();
        var maxRetries = 12;
        if (!manual && this.castRetryCount >= maxRetries) {
            this.showCastError("Nao foi possivel reconectar ao YouTube depois de " + maxRetries + " tentativas (" + (reason || "erro") + ").");
            return false;
        }
        if (manual) {
            this.castRetryCount = 0;
            this.castLastRecoverTs = 0;
        }
        var sinceLast = now - (this.castLastRecoverTs || 0);
        if (!manual && !skipDelay && sinceLast < 1200) {
            var selfCooldown = this;
            this.castRetryTimer = setTimeout(function() {
                selfCooldown.castRetryTimer = null;
                if (selfCooldown.view === "player" && selfCooldown.castMode && selfCooldown.isPlaying && !selfCooldown.isPaused) {
                    selfCooldown.recoverCastStream(reason, true, false);
                }
            }, (1200 - sinceLast) + 60);
            return true;
        }
        var pos = this.getCastResumePosition();
        if (pos > 0.5) this.castLastPosition = pos;
        this.castRetryCount++;
        this.castLastRecoverTs = now;
        this.castErrorOpen = false;
        this.castSeekOffset = Math.floor(pos);
        this.pendingSeekTarget = null;
        this._castPlayingSince = 0;
        var self = this;
        var delay = (manual || skipDelay) ? 60 : Math.min(4000, 350 + this.castRetryCount * 300);
        var osdSt = document.getElementById("osdState");
        if (osdSt) osdSt.innerHTML = "RECONECTANDO YOUTUBE...";
        this.showLoadingPanel(
            "YOUTUBE",
            this.currentStreamTitle || "YouTube",
            "AUTO",
            "RECONECTANDO YOUTUBE (" + this.castRetryCount + "/" + maxRetries + ")" +
                (pos > 1 ? (" - RETOMANDO DE " + this.fmtTime(pos)) : "") + "..."
        );
        this.showOsd();
        this.castRetryTimer = setTimeout(function() {
            self.castRetryTimer = null;
            if (self.view !== "player" || !self.castMode || !self.isPlaying || self.isPaused) return;
            var seekPos = Math.max(0, Math.floor(self.castSeekOffset || 0));
            if (seekPos > 0.5) self.castLastPosition = seekPos;
            self.castSeekOffset = seekPos;
            if (self.lastCastServerStatus === "idle" || self.lastCastServerStatus === "error") {
                logToPC("cast_recast needed reason=" + (reason || "") + " server=" + self.lastCastServerStatus + " start=" + seekPos);
                self.restartCastPlayback("server_" + self.lastCastServerStatus, seekPos);
                return;
            }
            var url = appendDeviceParam(PROXY_URL + "/cast_stream.ts?start=" + seekPos);
            logToPC("cast_recover reason=" + (reason || "") + " start=" + seekPos + " try=" + self.castRetryCount);
            self.openPlayer("YOUTUBE", self.currentStreamTitle || "YouTube", url, null, true);
        }, delay);
        return true;
    },

    retryCastError: function() {
        if (!this.castMode || this.view !== "player") return;
        var pos = this.getCastResumePosition();
        this.castErrorOpen = false;
        this.isPlaying = true;
        this.isPaused = false;
        this.streamEnded = false;
        this.castLastPosition = pos;
        this.castRetryCount = 0;
        this.castLastRecoverTs = 0;
        if (this.lastCastServerStatus === "error" || this.lastCastServerStatus === "idle" || this.lastCastServerStatus === "extracting") {
            this.restartCastPlayback("manual_retry", pos);
            return;
        }
        this.recoverCastStream("manual", true, true);
    },

    retryLoadPanelError: function() {
        if (this.castErrorOpen && this.castMode) {
            this.retryCastError();
            return;
        }
        if (this.vodErrorOpen && !this.castMode) {
            this.retryVodError();
            return;
        }
        if (this.isPaused) {
            this.togglePlayPause();
        } else if (this.streamEnded || (this.videoEl && this.videoEl.ended)) {
            this.reconnectLiveStream(true);
        }
    },

    restartCastPlayback: function(reason, resumePos) {
        if (!this.castMode || !this.activeCastItem || !this.activeCastItem.url) return false;
        var pos = 0;
        if (typeof resumePos === "number" && isFinite(resumePos) && resumePos > 0.5) pos = Math.max(0, Math.floor(resumePos));
        else pos = Math.max(0, Math.floor(this.getCastResumePosition()));
        this.castResumeOnOpen = pos;
        this._keepCastResumeNext = true;
        this.castErrorOpen = false;
        this._castRecastTs = (new Date()).getTime();
        this.streamEnded = false;
        this.isPlaying = true;
        this.isPaused = false;
        logToPC("cast_recast reason=" + (reason || "") + " start=" + pos + " try=" + this.castRetryCount);
        this.playItemObj(this.activeCastItem, true);
        return true;
    },

    checkCastPlaybackStall: function() {
        if (!this.castMode || !this.videoEl || this.view !== "player" || !this.isPlaying || this.isPaused) return;
        if (this.serverReconnecting || this.castErrorOpen || this.castRetryTimer || this.offlinePromptOpen) return;
        if (this.streamEnded) return;
        var now = (new Date()).getTime();
        if (this.castPlayPending && ((now - (this.castPlayPendingTs || 0)) < 12000)) return;
        var raw = isFinite(this.videoEl.currentTime) ? (this.videoEl.currentTime || 0) : 0;
        var globalPos = (this.castSeekOffset || 0) + raw;
        var progressed = false;
        if (this._castLastRawTime === null || this._castLastRawTime === undefined) {
            this._castLastRawTime = raw;
        } else if (Math.abs(raw - this._castLastRawTime) > 0.15) {
            this._castLastRawTime = raw;
            progressed = true;
        }
        if (progressed) {
            this._castLastProgressTs = now;
            if (globalPos > 0.5) this.castLastPosition = globalPos;
        }
        if (!this._castLastProgressTs) this._castLastProgressTs = now;
        var started = !!(this.hasStartedPlaying || raw > 0.25);
        if (started && !this._castPlayingSince) this._castPlayingSince = now;
        if (started && this._castPlayingSince && (now - this._castPlayingSince) >= 4000 && this.castRetryCount > 0) {
            this.castRetryCount = 0;
            this.castLastRecoverTs = 0;
        }
        if (!started) {
            var waitElapsed = now - (this.playStartTs || now);
            if (waitElapsed >= 2500 && !this._vodPrebufPending && this.videoEl.readyState >= 2) {
                if (this._webAudioNight && this._webAudioNight.ctx && this._webAudioNight.ctx.state === "suspended" && typeof this._webAudioNight.ctx.resume === "function") {
                    try { this._webAudioNight.ctx.resume(); } catch (ewa2) {}
                }
                if (this.videoEl.paused) {
                    this._playVideoSafe(this.videoEl, this._vodPrebufToken);
                } else {
                    this._alignVideoBufferedStart(this.videoEl);
                }
            }
            if (waitElapsed < 18000) return;
            logToPC("cast_start_timeout");
            this._castLastProgressTs = now;
            this.recoverCastStream("start_timeout", false, false);
            return;
        }
        var stalledFor = now - this._castLastProgressTs;
        if (stalledFor < 10000) return;
        logToPC("cast_stall ms=" + Math.round(stalledFor));
        this._castLastProgressTs = now;
        this.recoverCastStream("stall", false, false);
    },

    handleVodPlaybackFailure: function(reasonMsg, code) {
        if (this.castMode || !this.isPlaying || !this.currentStreamUrl) return false;
        if (!this.isResumableItem(this.currentChannelMeta)) return false;
        if (this.vodErrorOpen) return true;
        var errPos = this.getVodResumePosition();
        if (!(errPos > 3) || !isFinite(errPos)) errPos = 0;
        if (errPos > 3) {
            this.vodResumeAt = errPos;
            this.saveResumePosition(true);
        }
        var isErrCode = (code === 3 || code === 4);
        var canRetryDirectFirst = (
            this.vodRetryCount === 0 &&
            this.hasStartedPlaying &&
            errPos > 15 &&
            this.isDirectBrowserVodStream(this.currentStreamUrl, this.currentChannelMeta)
        );
        if (!this.castMode && isErrCode && !canRetryDirectFirst && !this._triedRemuxFallback && this.currentStreamUrl.indexOf("remux=1") === -1 && !this._offloadActive) {
            this._triedRemuxFallback = true;
            var remuxUrl = this.currentStreamUrl + (this.currentStreamUrl.indexOf("?") === -1 ? "?" : "&") + "remux=1";
            logToPC("vod_remux_fallback code=" + code + " pos=" + Math.round(errPos));
            this.openPlayer(this.currentStreamBadge, this.currentStreamTitle, remuxUrl, this.currentChannelMeta, true, errPos);
            return true;
        }
        if (errPos > 3 && this.vodRetryCount < 3) {
            this.vodRetryCount++;
            this.vodResumeAt = errPos;
            this.saveResumePosition(true);
            var stEl = document.getElementById("osdState");
            if (stEl) stEl.innerHTML = "RETOMANDO...";
            this.showLoadingPanel(
                this.currentStreamBadge,
                this.currentStreamTitle,
                (this.currentChannelMeta && this.currentChannelMeta.quality) ? this.currentChannelMeta.quality : "AUTO",
                (reasonMsg || "ERRO NO STREAM") + " - RETOMANDO DE " + this.fmtTime(errPos) + " (" + this.vodRetryCount + "/3)..."
            );
            this.showOsd();
            var self = this;
            if (this.liveRetryTimer) clearTimeout(this.liveRetryTimer);
            this.liveRetryTimer = setTimeout(function() {
                self.liveRetryTimer = null;
                if (self.view === "player" && self.isPlaying && !self.castMode) {
                    self.reconnectLiveStream(false);
                }
            }, 1200);
            return true;
        }
        if (this.playFallback()) return true;
        this.showVodError((reasonMsg || "Falha ao carregar o video") + (errPos > 3 ? (" em " + this.fmtTime(errPos)) : ""));
        return true;
    },

    showVodError: function(reasonMsg) {
        if (this.castMode || !this.currentChannelMeta) return;
        if (this.serverReconnecting || this.offlinePromptOpen) return;
        if (this.vodErrorOpen) {
            var met0 = document.getElementById("loadMetrics");
            if (met0 && reasonMsg) met0.innerHTML = this.esc(reasonMsg);
            return;
        }
        var resume = this.getVodResumePosition();
        this.vodErrorOpen = true;
        this.vodErrorResumeAt = resume;
        this.isPlaying = false;
        this.isPaused = false;
        this.streamEnded = false;
        this._vodPrebufToken = (this._vodPrebufToken || 0) + 1;
        this.stopPausedBufferFill(false);
        if (this.liveRetryTimer) {
            clearTimeout(this.liveRetryTimer);
            this.liveRetryTimer = null;
        }
        if (resume > 3) {
            this.vodResumeAt = resume;
            this.saveResumePosition(true);
        }
        if (this.videoEl) {
            this._resettingVideo = true;
            try { this.videoEl.pause(); this.videoEl.removeAttribute("src"); this.videoEl.load(); } catch (evVodErr) {}
            this._resettingVideo = false;
        }
        var panel = document.getElementById("playerLoadingPanel");
        if (panel) {
            panel.className = "loading-panel vod-error";
            panel.style.display = "block";
        }
        var bEl = document.getElementById("loadBadge");
        if (bEl) {
            bEl.className = "osd-badge";
            bEl.innerHTML = this.esc(this.currentStreamBadge || "VIDEO");
        }
        var qEl = document.getElementById("loadQual");
        if (qEl) qEl.innerHTML = this.esc((this.currentChannelMeta && this.currentChannelMeta.quality) ? this.currentChannelMeta.quality : "AUTO");
        var tEl = document.getElementById("loadTitle");
        if (tEl) tEl.innerHTML = this.esc(this.currentStreamTitle || "Video");
        var sEl = document.getElementById("loadState");
        if (sEl) {
            sEl.style.color = "#fbbf24";
            sEl.innerHTML = "FALHA AO CARREGAR O VIDEO";
        }
        var fill = document.getElementById("loadBarFill");
        if (fill) fill.style.width = "0%";
        var met = document.getElementById("loadMetrics");
        if (met) met.innerHTML = this.esc(reasonMsg || "Nao foi possivel carregar este video.");
        var hint = document.getElementById("loadHint");
        if (hint) hint.innerHTML = "OK: tentar novamente | VOLTAR: sair";
        var offAct = document.getElementById("loadOfflineActions");
        if (offAct) offAct.style.display = "none";
        var vodAct = document.getElementById("loadVodActions");
        if (vodAct) vodAct.style.display = "block";
        var osdSt = document.getElementById("osdState");
        if (osdSt) osdSt.innerHTML = "ERRO NO VIDEO";
        this.showOsd();
    },

    retryVodError: function() {
        if (this.castMode || !this.currentChannelMeta) return;
        if (this.view !== "player") return;
        this.stopPausedBufferFill(false);
        var resume = (this.vodErrorResumeAt && this.vodErrorResumeAt > 3) ? this.vodErrorResumeAt : this.getVodResumePosition();
        if (!(resume > 3) || !isFinite(resume)) resume = 0;
        this.vodErrorOpen = false;
        this.vodErrorResumeAt = 0;
        this.fallbackIdx = 0;
        this.vodRetryCount = 0;
        this.liveRetryCount = 0;
        this.vodEndedOnce = false;
        this._vodNaturallyEnded = false;
        this._triedRemuxFallback = false;
        this.isPlaying = true;
        this.isPaused = false;
        this.streamEnded = false;
        var retryUrl = this.currentStreamUrl || "";
        if (!retryUrl) return;
        if (retryUrl.indexOf("remux=1") !== -1) {
            var qi = retryUrl.indexOf("?");
            if (qi !== -1) {
                var parts = retryUrl.slice(qi + 1).split("&");
                var kept = [];
                for (var pi = 0; pi < parts.length; pi++) {
                    if (parts[pi] && parts[pi] !== "remux=1") kept.push(parts[pi]);
                }
                retryUrl = retryUrl.slice(0, qi) + (kept.length ? ("?" + kept.join("&")) : "");
            }
        }
        this.showVolToast(resume > 3 ? ("Tentando novamente de " + this.fmtTime(resume)) : "Tentando novamente...");
        this.openPlayer(
            this.currentStreamBadge || "VIDEO",
            this.currentStreamTitle || "Video",
            retryUrl,
            this.currentChannelMeta,
            false,
            resume
        );
    },

    hideLoadingPanel: function() {
        this.offlinePromptOpen = false;
        this.vodErrorOpen = false;
        this.castErrorOpen = false;
        this._loadingWasOpen = false;
        var panel = document.getElementById("playerLoadingPanel");
        if (panel) {
            panel.className = "loading-panel";
            panel.style.display = "none";
        }
        var offAct = document.getElementById("loadOfflineActions");
        if (offAct) offAct.style.display = "none";
        var vodAct = document.getElementById("loadVodActions");
        if (vodAct) vodAct.style.display = "none";
    },

    setReconnectPanelMessage: function(stateMsg, metricsMsg) {
        var panel = document.getElementById("playerLoadingPanel");
        if (!panel) return;
        this.offlinePromptOpen = false;
        this.vodErrorOpen = false;
        this.castErrorOpen = false;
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
            bEl.innerHTML = this.esc(this.currentStreamBadge || "VIDEO");
        }
        var qEl = document.getElementById("loadQual");
        if (qEl) {
            qEl.innerHTML = this.esc((this.currentChannelMeta && this.currentChannelMeta.quality) ? this.currentChannelMeta.quality : "AUTO");
        }
        var tEl = document.getElementById("loadTitle");
        if (tEl) tEl.innerHTML = this.esc(this.currentStreamTitle || "Stream");
        var offAct = document.getElementById("loadOfflineActions");
        if (offAct) offAct.style.display = "none";
        var vodAct = document.getElementById("loadVodActions");
        if (vodAct) vodAct.style.display = "none";
        var sEl = document.getElementById("loadState");
        if (sEl) {
            sEl.style.color = "#fbbf24";
            sEl.innerHTML = this.esc(stateMsg || "RECONECTANDO...");
        }
        var fill = document.getElementById("loadBarFill");
        if (fill) fill.style.width = "8%";
        var met = document.getElementById("loadMetrics");
        if (met) met.innerHTML = this.esc(metricsMsg || "Aguardando servidor...");
        var hint = document.getElementById("loadHint");
        if (hint) hint.innerHTML = this.currentChannelMeta
            ? "VERMELHO: Tirar da lista (OFF) | VOLTAR: Fechar player"
            : "Aguardando video iniciar... | VOLTAR: Fechar player";
        var osdSt = document.getElementById("osdState");
        if (osdSt) osdSt.innerHTML = "RECONECTANDO...";
        this.showOsd();
    },

    enterServerReconnect: function() {
        var was = this.serverReconnecting;
        this.serverReconnecting = true;
        this.liveRetryCount = 0;
        if (this.liveRetryTimer) {
            clearTimeout(this.liveRetryTimer);
            this.liveRetryTimer = null;
        }
        if (this.castRetryTimer) {
            clearTimeout(this.castRetryTimer);
            this.castRetryTimer = null;
        }
        if (!this.isDiscovering) this.setProxyBadge(false, "Reconectando...");
        if (this.view === "player" && this.isPlaying) {
            this.streamEnded = false;
            if (!was && this.videoEl) {
                try { this.videoEl.pause(); } catch (er1) {}
            }
            this.setReconnectPanelMessage(
                "SERVIDOR RECONECTANDO...",
                "Conexao com o servidor caiu (reinicio ou rede). Vou reconectar o canal automaticamente."
            );
        }
    },

    onServerRecovered: function() {
        if (!this.serverReconnecting) return;
        this.serverReconnecting = false;
        this.liveRetryCount = 0;
        this.lastPlaybackTime = -1;
        this.lastPlaybackProgressTs = new Date().getTime();
        if (this.view === "player" && this.isPlaying && this.castMode) {
            var recastRecent = this._castRecastTs && ((new Date().getTime()) - this._castRecastTs) < 15000;
            if (recastRecent || (this.castPlayPending && ((new Date().getTime()) - (this.castPlayPendingTs || 0)) < 10000) || this.castRetryTimer) {
                return;
            }
            this.setReconnectPanelMessage(
                "SERVIDOR VOLTOU - RECONECTANDO YOUTUBE...",
                "Conexao restabelecida. Retomando o YouTube automaticamente..."
            );
            var selfCast = this;
            this.castRetryTimer = setTimeout(function() {
                selfCast.castRetryTimer = null;
                if (selfCast.view === "player" && selfCast.isPlaying && selfCast.castMode && !selfCast.serverReconnecting) {
                    selfCast.recoverCastStream("server_recovered", true, false);
                }
            }, 500);
        } else if (this.view === "player" && this.isPlaying && !this.castMode && this.currentStreamUrl) {
            this.setReconnectPanelMessage(
                "SERVIDOR VOLTOU - RECONECTANDO STREAM...",
                "Conexao restabelecida. Retomando o canal automaticamente..."
            );
            var self = this;
            if (this.liveRetryTimer) clearTimeout(this.liveRetryTimer);
            this.liveRetryTimer = setTimeout(function() {
                self.liveRetryTimer = null;
                if (self.view === "player" && self.isPlaying && !self.castMode && !self.serverReconnecting) {
                    self.reconnectLiveStream(false);
                }
            }, 600);
        } else if (this.view !== "player") {
            this.registerDevice();
            if (typeof UI !== "undefined" && UI.hasActiveIptvView && UI.hasActiveIptvView()) {
                if (UI.refreshVisibleAppRows) UI.refreshVisibleAppRows();
            } else {
                this.reloadCurrentTab();
            }
        }
    },

    handleLiveInterruption: function(reasonMsg) {
        if (this.castMode || !this.isPlaying || !this.currentStreamUrl) return false;
        if (this.isResumableItem(this.currentChannelMeta)) return false;
        if (this.serverReconnecting) return true;
        if (!this.proxyOnline || this.pollFailCount >= 2) {
            this.enterServerReconnect();
            return true;
        }
        var playedSec = ((new Date().getTime()) - (this.playStartTs || 0)) / 1000.0;
        var maxAutoRetries = (this.hasStartedPlaying || this._liveSessionStarted || playedSec >= 12) ? 5 : 3;
        if (this.liveRetryCount >= maxAutoRetries) {
            if (!this.proxyOnline || this.pollFailCount >= 1) {
                this.enterServerReconnect();
                return true;
            }
            return false;
        }
        this.liveRetryCount++;
        this.setReconnectPanelMessage(
            "SINAL INTERROMPIDO - RECONECTANDO (" + this.liveRetryCount + "/" + maxAutoRetries + ")...",
            reasonMsg || "Tentando reconectar o canal automaticamente..."
        );
        var self = this;
        if (this.liveRetryTimer) clearTimeout(this.liveRetryTimer);
        this.liveRetryTimer = setTimeout(function() {
            self.liveRetryTimer = null;
            if (self.view === "player" && self.isPlaying && !self.castMode && !self.serverReconnecting) {
                self.reconnectLiveStream(false);
            }
        }, 2000);
        return true;
    },

    checkPlaybackStall: function() {
        if (this.view !== "player" || !this.isPlaying || this.isPaused) return;
        if (this.castMode) {
            this.checkCastPlaybackStall();
            return;
        }
        if (this.serverReconnecting || this.offlinePromptOpen || this.liveRetryTimer) return;
        if (!this.videoEl) return;
        var now = new Date().getTime();
        var self = this;
        if (!this.hasStartedPlaying) {
            var waitStart = this.playStartTs || 0;
            var isMseOrRemux = !!(this._mseSession || (this.currentStreamUrl && this.currentStreamUrl.indexOf("remux=1") !== -1));
            if (isMseOrRemux && this._mseSession && !this._mseSession.aborted && (now - (this._mseSession.lastDataTs || 0)) < 8000) {
                return;
            }
            var initTimeoutMs = isMseOrRemux ? 24000 : 15000;
            if (waitStart > 0 && (now - waitStart) > initTimeoutMs && !this._stallReconnectPending) {
                this._stallReconnectPending = true;
                var releaseInitStall = function() {
                    setTimeout(function() { self._stallReconnectPending = false; }, 4000);
                };
                if (this._offloadActive && !this._offloadForcingProxy) {
                    this._handleOffloadDirectError(this.isLiveChannel() ? "live_start_timeout" : "vod_start_timeout");
                } else if (!this.proxyOnline || this.pollFailCount >= 2) {
                    this.enterServerReconnect();
                } else if (this.isLiveChannel()) {
                    if (!this.handleLiveInterruption("Sinal sem video; reconectando...")) {
                        if (!this.playFallback()) this.showOfflinePrompt("Canal sem resposta.");
                    }
                } else if (this.isResumableItem(this.currentChannelMeta)) {
                    if (!this.handleVodPlaybackFailure("SEM RESPOSTA DO STREAM", 4)) {
                        if (!this.playFallback()) this.showVodError("Stream indisponivel ou sem resposta.");
                    }
                }
                releaseInitStall();
            }
            return;
        }
        var cur = this.videoEl.currentTime;
        if (!isFinite(cur)) return;
        if (this.isLiveChannel() && this._offloadActive && !this._offloadForcingProxy && !this._stallReconnectPending) {
            if (this._shouldFallbackChronicLiveStall(now)) {
                this._stallReconnectPending = true;
                this._handleOffloadDirectError("live_chronic_stall");
                setTimeout(function() { self._stallReconnectPending = false; }, 4000);
                return;
            }
        }
        if (cur !== this.lastPlaybackTime) {
            this.lastPlaybackTime = cur;
            this.lastPlaybackProgressTs = now;
            return;
        }
        if (!this.lastPlaybackProgressTs) {
            this.lastPlaybackProgressTs = now;
            return;
        }
        if (this.isLiveChannel()) {
            var liveStallLimit = (this._offloadActive && !this._offloadForcingProxy) ? 8000 : 20000;
            if ((now - this.lastPlaybackProgressTs) < liveStallLimit || this._stallReconnectPending) return;
            this._stallReconnectPending = true;
            if (this._offloadActive && !this._offloadForcingProxy) {
                this._handleOffloadDirectError("live_stall");
            } else if (!this.proxyOnline || this.pollFailCount >= 2) {
                this.enterServerReconnect();
            } else if (!this.handleLiveInterruption("Sinal travou sem progredir; reconectando...")) {
                if (!this.playFallback()) this.showOfflinePrompt("Sinal travou sem responder.");
            }
            setTimeout(function() { self._stallReconnectPending = false; }, 4000);
            return;
        }
        if (!this.isResumableItem(this.currentChannelMeta)) return;
        if (this.streamEnded || this.videoEl.ended || this._vodPrebufPending) return;
        var mseSess = this._mseSession;
        var mseActive = !!(mseSess && !mseSess.aborted && mseSess.lastDataTs && (now - mseSess.lastDataTs) < 15000);
        var vodStallLimit = mseActive ? 35000 : ((this.videoEl.readyState <= 2 && this.videoEl.networkState === 2) ? 25000 : 18000);
        if ((now - this.lastPlaybackProgressTs) < vodStallLimit || this._stallReconnectPending) return;
        this._stallReconnectPending = true;
        var releaseStallFlag = function() {
            setTimeout(function() { self._stallReconnectPending = false; }, 4000);
        };
        if (this._offloadActive && !this._offloadForcingProxy) {
            this._handleOffloadDirectError("vod_stall");
            releaseStallFlag();
            return;
        }
        if (!this.proxyOnline || this.pollFailCount >= 2) {
            this.enterServerReconnect();
            releaseStallFlag();
            return;
        }
        if (this.vodRetryCount >= 3) {
            if (!this.playFallback()) {
                document.getElementById("osdState").innerHTML = "STREAM TRAVOU";
                this.showLoadingPanel(
                    this.currentStreamBadge,
                    this.currentStreamTitle,
                    (this.currentChannelMeta && this.currentChannelMeta.quality) ? this.currentChannelMeta.quality : "AUTO",
                    "STREAM TRAVOU - OK P/ RETOMAR | VOLTAR P/ SAIR"
                );
                this.showOsd();
            }
            releaseStallFlag();
            return;
        }
        var stuckPos = (this.directSeekOffset || 0) + cur;
        if (!(stuckPos > 3) || !isFinite(stuckPos)) {
            stuckPos = (this.vodResumeAt && this.vodResumeAt > 3) ? this.vodResumeAt : 0;
        }
        this.vodRetryCount++;
        if (stuckPos > 3) this.vodResumeAt = stuckPos;
        this.saveResumePosition(true);
        document.getElementById("osdState").innerHTML = "RETOMANDO...";
        this.showLoadingPanel(
            this.currentStreamBadge,
            this.currentStreamTitle,
            (this.currentChannelMeta && this.currentChannelMeta.quality) ? this.currentChannelMeta.quality : "AUTO",
            (stuckPos > 3 ? ("STREAM TRAVOU - RETOMANDO DE " + this.fmtTime(stuckPos)) : "STREAM TRAVOU - RECONECTANDO") + " (" + this.vodRetryCount + "/3)..."
        );
        this.showOsd();
        if (this.liveRetryTimer) clearTimeout(this.liveRetryTimer);
        this.liveRetryTimer = setTimeout(function() {
            self.liveRetryTimer = null;
            if (self.view === "player" && self.isPlaying && !self.castMode && !self.serverReconnecting) {
                self.reconnectLiveStream(false);
            }
        }, 900);
        setTimeout(function() { self._stallReconnectPending = false; }, 4000);
    },

    updateLoadingMetrics: function(stats) {
        var panel = document.getElementById("playerLoadingPanel");
        if (!panel || panel.style.display === "none") return;
        if (this.offlinePromptOpen || this.vodErrorOpen || this.serverReconnecting || this.liveRetryTimer) return;

        var bufPct = 0;
        var speedTxt = "--";
        var elapsed = ((new Date().getTime()) - (this.playStartTs || new Date().getTime())) / 1000.0;
        if (elapsed < 0) elapsed = 0;

        if (!this.hasStartedPlaying && !this.castMode && this.currentChannelMeta && this.isLiveChannel()) {
            var activeWithBytes = !!(stats && stats.active && stats.bytes_sent > 0);
            var videoReady = !!(this.videoEl && this.videoEl.readyState >= 2);
            if (!this._offloadActive && !activeWithBytes && !videoReady) {
                if (stats && stats.offline_cid && stats.offline_cid === this.currentChannelMeta.id && elapsed >= 3.5) {
                    var offReason = stats.offline_reason || "Canal offline ou fora do ar.";
                    if (this.handleLiveInterruption(offReason)) return;
                    if (!this.playFallback()) this.showOfflinePrompt(offReason);
                    return;
                }
                if (elapsed >= 22.0 && (!stats || !stats.active || stats.bytes_sent === 0)) {
                    if (this.handleLiveInterruption("Servidor demorou para responder; reconectando...")) return;
                    if (!this.playFallback()) this.showOfflinePrompt("Tempo esgotado sem sinal do servidor.");
                    return;
                }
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
        var ids = ["osdChPrevBtn", "osdPauseBtn", "osdChNextBtn", "osdFullscreenBtn"];
        if (this.isNightModeAvailable()) ids.push("osdNightBtn");
        if (this.isLiveChannel()) {
            ids.push("osdEpgBtn", "osdFavBtn");
            return ids;
        }
        if (!this.castMode && this.currentChannelMeta && this.currentChannelMeta.source === "iptv") {
            ids.push("osdEpgBtn");
        }
        return ids;
    },

    isPlayerFullscreen: function() {
        try {
            if (typeof window !== "undefined" && window.parent && window.parent !== window && typeof window.parent.isFullscreenActive === "function") {
                return !!window.parent.isFullscreenActive();
            }
        } catch (e1) {}
        if (typeof document !== "undefined") {
            if (document.fullscreenElement || document.webkitFullscreenElement || document.mozFullScreenElement || document.msFullscreenElement) {
                return true;
            }
        }
        return !!this.videoZoomFill;
    },

    applyVideoZoomFill: function(enabled) {
        this.videoZoomFill = !!enabled;
        var els = [this.videoEl, document.getElementById("pauseBufferCanvas")];
        for (var i = 0; i < els.length; i++) {
            var el = els[i];
            if (!el) continue;
            var cls = String(el.className || "").replace(/\s*zoom-fill/g, "");
            if (this.videoZoomFill) cls = (cls ? cls + " " : "") + "zoom-fill";
            el.className = cls;
        }
    },

    syncPlayerFullscreenUI: function() {
        var fsBtn = document.getElementById("osdFullscreenBtn");
        var fsIcon = document.getElementById("osdFullscreenIcon");
        var active = this.isPlayerFullscreen();
        if (fsIcon) {
            var want = active ? "#i-fullscreen-exit" : "#i-fullscreen";
            if (fsIcon.getAttribute("xlink:href") !== want) fsIcon.setAttribute("xlink:href", want);
            if (fsIcon.getAttribute("href") !== want) fsIcon.setAttribute("href", want);
        }
        if (fsBtn) {
            var base = String(fsBtn.className || "").replace(/\s*fs-on/g, "");
            if (active) base += " fs-on";
            fsBtn.className = base;
            fsBtn.title = active ? "Sair da tela cheia (F)" : (IS_WEB_PREVIEW ? "Tela cheia (F)" : "Ajustar tela / Preencher (F)");
        }
    },

    togglePlayerFullscreen: function() {
        var self = this;
        try {
            if (typeof window !== "undefined" && window.parent && window.parent !== window && typeof window.parent.toggleFullscreen === "function") {
                window.parent.toggleFullscreen();
                setTimeout(function() { self.syncPlayerFullscreenUI(); }, 80);
                return;
            }
        } catch (e1) {}
        if (IS_WEB_PREVIEW && typeof document !== "undefined") {
            var fsEl = document.fullscreenElement || document.webkitFullscreenElement || document.mozFullScreenElement || document.msFullscreenElement;
            if (fsEl) {
                var ex = document.exitFullscreen || document.webkitExitFullscreen || document.mozCancelFullScreen || document.msExitFullscreen;
                if (ex) {
                    try { ex.call(document); } catch (e2) {}
                    setTimeout(function() { self.syncPlayerFullscreenUI(); }, 80);
                    return;
                }
            } else {
                var target = document.getElementById("playerView") || document.documentElement;
                var req = target && (target.requestFullscreen || target.webkitRequestFullscreen || target.mozRequestFullScreen || target.msRequestFullscreen);
                if (req) {
                    try {
                        var pr = req.call(target);
                        if (pr && typeof pr.then === "function") {
                            pr.then(function() { self.syncPlayerFullscreenUI(); }, function() {
                                self.applyVideoZoomFill(!self.videoZoomFill);
                                self.syncPlayerFullscreenUI();
                                self.showVolToast(self.videoZoomFill ? "Tela: Preencher" : "Tela: Original");
                            });
                            return;
                        }
                        setTimeout(function() { self.syncPlayerFullscreenUI(); }, 80);
                        return;
                    } catch (e3) {}
                }
            }
        }
        this.applyVideoZoomFill(!this.videoZoomFill);
        this.syncPlayerFullscreenUI();
        this.showVolToast(this.videoZoomFill ? "Tela: Preencher" : "Tela: Original");
    },

    updateOsdFocusUI: function() {
        var isLive = this.isLiveChannel();
        var isVodIptv = !isLive && !this.castMode && !!(this.currentChannelMeta && this.currentChannelMeta.source === "iptv");
        var isSeries = !isLive && this.isSeriesEpisode(this.currentChannelMeta);
        var epgBtn = document.getElementById("osdEpgBtn");
        var favBtn = document.getElementById("osdFavBtn");
        if (epgBtn) {
            epgBtn.style.display = (isLive || isVodIptv) ? "inline-block" : "none";
            var epgTxt = isLive ? "Guia EPG" : "Sinopse";
            epgBtn.title = epgTxt;
            var epgSpan = epgBtn.getElementsByTagName("span")[0];
            if (epgSpan) epgSpan.innerHTML = epgTxt;
        }
        if (favBtn) favBtn.style.display = isLive ? "inline-block" : "none";

        var prevBtn = document.getElementById("osdChPrevBtn");
        var nextBtn = document.getElementById("osdChNextBtn");
        var prevTxt = isSeries ? "Episódio anterior" : (isLive ? "Canal anterior" : "Anterior");
        var nextTxt = isSeries ? "Próximo episódio" : (isLive ? "Próximo canal" : "Próximo");
        if (prevBtn) prevBtn.title = prevTxt;
        if (nextBtn) nextBtn.title = nextTxt;
        var prevLbl = document.getElementById("osdChPrevLabel");
        var nextLbl = document.getElementById("osdChNextLabel");
        if (prevLbl) prevLbl.innerHTML = isSeries ? "Ep. ant." : (isLive ? "CH-" : "Anterior");
        if (nextLbl) nextLbl.innerHTML = isSeries ? "Próx. ep." : (isLive ? "CH+" : "Próximo");

        var barEl = document.getElementById("osdProgressBar");
        if (barEl) {
            var barCls = "mc-po-progress" + (isLive ? "" : " seekable");
            if (barEl.className !== barCls) barEl.className = barCls;
        }
        var liveR = document.getElementById("osdLiveRight");
        if (liveR && !isLive) {
            if (this.castMode) liveR.innerHTML = "YOUTUBE";
            else if (isSeries) {
                var epIdx = this.findSeriesEpisodeIndex(this.seriesEpisodes, this.currentChannelMeta);
                liveR.innerHTML = (epIdx !== -1 && this.seriesEpisodes.length > 0)
                    ? ("EP " + (epIdx + 1) + "/" + this.seriesEpisodes.length)
                    : "SÉRIE";
            } else if (this.currentChannelMeta && this.currentChannelMeta.isVod) {
                liveR.innerHTML = "SOB DEMANDA";
            } else {
                liveR.innerHTML = "ARQUIVO";
            }
        }

        var ids = this.osdBottomIds();
        if (this.osdFocusIdx < 0 || this.osdFocusIdx >= ids.length) this.osdFocusIdx = 1;
        if (this.osdFocusIdx >= ids.length) this.osdFocusIdx = 0;

        var vBtn = document.getElementById("osdVoltarBtn");
        if (vBtn) {
            vBtn.className = "mc-po-voltar" + (this.osdFocusRow === "top" ? " focused" : "");
        }

        var isFav = !!(this.currentChannelMeta && this.currentChannelMeta.isFavorite);
        var allBottom = ["osdChPrevBtn", "osdPauseBtn", "osdChNextBtn", "osdFullscreenBtn", "osdNightBtn", "osdEpgBtn", "osdFavBtn"];
        for (var i = 0; i < allBottom.length; i++) {
            var el = document.getElementById(allBottom[i]);
            if (!el) continue;
            var base = String(el.className || "").replace(/\s*focused/g, "").replace(/\s*fav-on/g, "").replace(/\s*night-on/g, "").replace(/\s*fs-on/g, "");
            if (allBottom[i] === "osdFavBtn" && isFav) base += " fav-on";
            if (allBottom[i] === "osdNightBtn" && this.isNightModeActive()) base += " night-on";
            if (allBottom[i] === "osdFullscreenBtn" && this.isPlayerFullscreen()) base += " fs-on";
            if (this.osdFocusRow === "bottom" && ids[this.osdFocusIdx] === allBottom[i]) {
                base += " focused";
            }
            el.className = base;
        }
        this.syncNightModeUI();
        this.syncPlayerFullscreenUI();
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
        else if (id === "osdFullscreenBtn") this.togglePlayerFullscreen();
        else if (id === "osdNightBtn") this.toggleNightMode();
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
                self.pushRemoteHeartbeat(true);
            } catch (e) {}
        });
    },

    openEpgGuide: function() {
        if (!this.isLiveChannel()) {
            if (!this.castMode && this.currentChannelMeta && this.currentChannelMeta.source === "iptv" && window.UI && UI.openItemDetails) {
                var osd = document.getElementById("playerOsd");
                if (osd) osd.style.display = "none";
                UI.openItemDetails(this.currentChannelMeta);
                return;
            }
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
        var meta = this.currentChannelMeta;
        var epOsd = (!this.castMode && meta && this.isSeriesEpisode(meta)) ? this.parseEpisodeTitle(meta.title || title) : null;
        var isLiveNow = !this.castMode && this.isLiveChannel();
        var dispTitle;
        if (epOsd) {
            dispTitle = epOsd.epName
                ? (epOsd.code + " · " + epOsd.epName)
                : (epOsd.season > 0 ? ("Temporada " + epOsd.season + " · Episódio " + epOsd.padE) : ("Episódio " + epOsd.padE));
        } else {
            dispTitle = this.cleanDisplayTitle(title || "Reproduzindo");
        }
        document.getElementById("osdTitle").innerHTML = this.esc(dispTitle || "Reproduzindo");
        document.getElementById("osdState").innerHTML = this.esc(stateLabel || "");
        document.getElementById("osdState").className = "mc-po-status";
        var chEl = document.getElementById("osdChannel");
        if (chEl) {
            var chName = "";
            if (epOsd) {
                chName = epOsd.showName;
            } else if (this.castMode) {
                chName = (this.activeCastItem && this.activeCastItem.channel) ? this.activeCastItem.channel : "";
            } else if (isLiveNow) {
                chName = this.cleanDisplayTitle((meta && (meta.title || meta.name)) || "");
            } else {
                chName = (meta && meta.group) ? meta.group : "";
            }
            if (chName && dispTitle && this.normTitle(chName) === this.normTitle(dispTitle)) {
                chName = "";
            }
            chEl.innerHTML = this.esc(chName || "");
            chEl.style.display = chName ? "" : "none";
        }
        this.updateOsdMeta(meta, qualLabel);
        var pEl = document.getElementById("osdProgress");
        if (pEl) {
            var pct0 = (meta && this.isLiveChannel() && typeof meta.epgProgress === "number" && meta.epgProgress > 0) ? Math.min(100, meta.epgProgress) : 0;
            pEl.style.width = pct0 + "%";
        }
        var bufEl = document.getElementById("osdBuffer");
        if (bufEl) bufEl.innerHTML = "";
        this._vodBufferSig = "";
        var tEl0 = document.getElementById("osdTime");
        if (tEl0 && this.isLiveChannel()) tEl0.innerHTML = "";
        var liveR = document.getElementById("osdLiveRight");
        if (liveR) {
            liveR.innerHTML = this.isLiveChannel() ? this.esc((meta && meta.nowTimeRange) ? meta.nowTimeRange : "AO VIVO") : (this.castMode ? "YOUTUBE" : "ARQUIVO");
        }
        var epgEl = document.getElementById("osdEpg");
        if (epgEl) {
            if (epOsd) {
                epgEl.innerHTML = this.esc((meta && meta.group) ? meta.group : "");
            } else {
                epgEl.innerHTML = "";
            }
        }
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

    supportsBrowserHevc: function() {
        if (this.procMode === "server" && !(typeof IS_TIZEN !== "undefined" && IS_TIZEN)) {
            return false;
        }
        if (typeof this._hevcOk === "boolean") return this._hevcOk;
        var ok = false;
        if (!IS_WEB_PREVIEW || (typeof IS_TIZEN !== "undefined" && IS_TIZEN)) {
            this._hevcOk = true;
            return true;
        }
        try {
            if (typeof document !== "undefined" && document.createElement) {
                var v = document.createElement("video");
                if (v && typeof v.canPlayType === "function") {
                    if (v.canPlayType('video/mp4; codecs="hvc1.1.6.L93.B0"') ||
                        v.canPlayType('video/mp4; codecs="hvc1.2.4.L150.90"') ||
                        v.canPlayType('video/mp4; codecs="hvc1.2.4.L153.B0"') ||
                        v.canPlayType('video/mp4; codecs="hev1.1.6.L93.B0"')) {
                        ok = true;
                    }
                }
            }
        } catch (e1) {}
        if (!ok && typeof window !== "undefined" && window.MediaSource && typeof window.MediaSource.isTypeSupported === "function") {
            try {
                if (window.MediaSource.isTypeSupported('video/mp4; codecs="hvc1.1.6.L93.B0"') ||
                    window.MediaSource.isTypeSupported('video/mp4; codecs="hvc1.2.4.L150.90"') ||
                    window.MediaSource.isTypeSupported('video/mp4; codecs="hev1.1.6.L93.B0"')) {
                    ok = true;
                }
            } catch (e2) {}
        }
        this._hevcOk = ok;
        return ok;
    },

    isDirectBrowserVodStream: function(streamUrl, meta) {
        if (this.castMode || !meta) return false;
        if (this.isServerNightMode()) return false;
        if (meta.source === "files") return false;
        var su = String(streamUrl || "");
        if (su.indexOf("/stream.ts") === -1 && su.indexOf("/stream.mp4") === -1) return false;
        if (su.indexOf("/cast_stream") !== -1) return false;
        if (/[?&]remux=1(?:&|$)/.test(su)) return false;
        var mu = String(meta.url || "");
        if (!mu || /[?&]remux=1(?:&|$)/.test(mu)) return false;
        return IS_WEB_PREVIEW
            ? /\.(?:mp4|m4v|webm|mov)(?:\?.*)?$/i.test(mu)
            : /\.(?:mp4|m4v|mov)(?:\?.*)?$/i.test(mu);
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

    canonicalEpisodeKey: function(meta) {
        if (!meta || !meta.title || !this.isSeriesEpisode(meta)) return "";
        var ep = this.parseEpisodeTitle(meta.title || "");
        if (!ep || !ep.episode) return "";
        var showBase = String(ep.showName || "").replace(/\s*\(\s*\d{4}\s*\)\s*$/, "");
        var showNorm = this.normTitle(showBase);
        if (!showNorm) return "";
        return "ep:" + showNorm + "|s" + (ep.season || 0) + "e" + ep.episode;
    },

    resumeKeysFor: function(meta, streamUrl, exactOnly) {
        var keys = [];
        var seen = {};
        function add(k) {
            if (!k || seen[k]) return;
            seen[k] = true;
            keys.push(k);
        }
        if (meta && meta.canonicalResumeKey) add(meta.canonicalResumeKey);
        if (meta && meta.id) add("id:" + String(meta.id));
        if (meta && meta.url) add("url:" + String(meta.url));
        var fbs = (meta && meta.fallbacks) ? meta.fallbacks : [];
        for (var i = 0; i < fbs.length; i++) {
            if (fbs[i] && fbs[i].id) add("id:" + String(fbs[i].id));
            if (fbs[i] && fbs[i].url) add("url:" + String(fbs[i].url));
        }
        if (meta && this.isResumableItem(meta) && meta.title) {
            var nt = this.normTitle(meta.title);
            if (nt) add("vod:" + nt);
        }
        if (!exactOnly) {
            var epKey = this.canonicalEpisodeKey(meta);
            if (epKey) add(epKey);
        }
        if (!keys.length) {
            add("src:" + this.streamUrlWithStart(streamUrl || "", 0));
        }
        return keys;
    },

    resumeKeyFor: function(meta, streamUrl) {
        return this.resumeKeysFor(meta, streamUrl)[0];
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

    _isNearEndCredits: function(pos, dur) {
        if (!(pos > 0) || !isFinite(pos) || !(dur > 180) || !isFinite(dur)) return false;
        var rem = dur - pos;
        if (rem <= 115) return true;
        if (dur <= 3600 && pos >= dur * 0.91) return true;
        return pos >= dur * 0.96;
    },

    getResumePosition: function(meta, streamUrl, exactOnly) {
        var keys = this.resumeKeysFor(meta, streamUrl, exactOnly);
        var map = this.loadResumeMap();
        var now = new Date().getTime();
        var metaDur = meta ? (parseFloat(meta.durationSecs || 0) || this.parseDurationSeconds(meta.duration) || 0) : 0;
        var bestPos = 0;
        var bestTs = -1;
        var bestIdx = 9999;
        for (var i = 0; i < keys.length; i++) {
            var e = map[keys[i]];
            if (!e || typeof e !== "object") continue;
            var pos = parseFloat(e.p || 0);
            var ts = parseInt(e.u || 0, 10) || 0;
            var age = now - ts;
            if (!(pos > 5) || !isFinite(pos)) continue;
            if (ts > 0 && age > 30 * 24 * 3600 * 1000) continue;
            var edur = parseFloat(e.d || 0) || metaDur;
            if (this._isNearEndCredits(pos, edur)) continue;
            if (bestPos <= 0 || ts > bestTs + 2000 || (Math.abs(ts - bestTs) <= 2000 && i < bestIdx)) {
                bestPos = pos;
                bestTs = ts;
                bestIdx = i;
            }
        }
        return bestPos;
    },

    saveResumePosition: function(force) {
        if (this.view !== "player" || this.castMode || !this.videoEl) return;
        if (this._vodNaturallyEnded) return;
        var meta = this.currentChannelMeta;
        if (!this.isResumableItem(meta)) return;
        var pos = 0;
        if (this._pauseBufferBusy && this._pauseBufferDisplayPos !== null && isFinite(this._pauseBufferDisplayPos)) {
            pos = this._pauseBufferDisplayPos;
        } else {
            var rawCur = this.videoEl.currentTime || 0;
            pos = (this.directSeekOffset || 0) + rawCur;
        }
        if ((!(pos > 3) || !isFinite(pos)) && this.vodResumeAt > 3 && isFinite(this.vodResumeAt)) {
            pos = this.vodResumeAt;
        }
        if (!(pos > 3) || !isFinite(pos)) return;
        var map = this.loadResumeMap();
        var keys = this.resumeKeysFor(meta, this.currentStreamUrl);
        var primary = keys[0];
        var prev = map[primary] || {};
        var now = new Date().getTime();
        if (!force && prev.u && (now - parseInt(prev.u, 10)) < 4500) return;
        var entry = {
            p: Math.round(pos),
            u: now,
            d: (this.mediaDuration > 0 && isFinite(this.mediaDuration)) ? (Math.round(this.mediaDuration * 10) / 10) : (prev.d || 0)
        };
        map[primary] = entry;
        for (var i = 1; i < keys.length; i++) {
            if (keys[i].indexOf("vod:") === 0 || keys[i].indexOf("id:") === 0 || keys[i].indexOf("ep:") === 0) {
                map[keys[i]] = entry;
            }
        }
        if (entry.d > 0 && pos < entry.d * 0.85) {
            this._removeCompletedKeys(keys);
        }
        var allKeys = [];
        for (var k in map) if (Object.prototype.hasOwnProperty.call(map, k)) allKeys.push(k);
        if (allKeys.length > 80) {
            allKeys.sort(function(a, b) {
                return (parseInt(map[b].u || 0, 10)) - (parseInt(map[a].u || 0, 10));
            });
            for (var j = 80; j < allKeys.length; j++) delete map[allKeys[j]];
        }
        try { writePrefKey("meutv_resume_v1", JSON.stringify(map)); } catch (e) {}
        this.syncSaveResumeToServer(keys, pos, meta, !!force);
    },

    loadCompletedMap: function() {
        var raw = "";
        try { raw = readPrefKey("meutv_completed_v1"); } catch (e) {}
        if (!raw) return {};
        try {
            var obj = JSON.parse(raw);
            if (obj && typeof obj === "object") return obj;
        } catch (e2) {}
        return {};
    },

    _saveCompletedKeys: function(keys, durationSec) {
        if (!keys || !keys.length) return;
        var comp = this.loadCompletedMap();
        var now = new Date().getTime();
        var durVal = (durationSec > 0 && isFinite(durationSec)) ? (Math.round(durationSec * 10) / 10) : 0;
        var rec = { u: now, f: 1 };
        if (durVal > 0) rec.d = durVal;
        for (var i = 0; i < keys.length; i++) {
            var k = keys[i];
            if (!k) continue;
            if (i === 0 || k.indexOf("id:") === 0 || k.indexOf("ep:") === 0 || k.indexOf("vod:") === 0) {
                comp[k] = rec;
            }
        }
        try { writePrefKey("meutv_completed_v1", JSON.stringify(comp)); } catch (e) {}
    },

    _removeCompletedKeys: function(keys) {
        if (!keys || !keys.length) return;
        var comp = this.loadCompletedMap();
        var changed = false;
        for (var i = 0; i < keys.length; i++) {
            if (comp[keys[i]]) {
                delete comp[keys[i]];
                changed = true;
            }
        }
        if (changed) {
            try { writePrefKey("meutv_completed_v1", JSON.stringify(comp)); } catch (e) {}
        }
    },

    parseDurationSeconds: function(val) {
        if (typeof val === "number") return (isFinite(val) && val > 0) ? val : 0;
        var s = String(val || "").replace(/^\s+|\s+$/g, "");
        if (!s) return 0;
        var hm = s.match(/(\d+)\s*h(?:\s*(\d+)\s*m)?/i);
        if (hm) return parseInt(hm[1], 10) * 3600 + (hm[2] ? parseInt(hm[2], 10) * 60 : 0);
        var mm = s.match(/^(\d+)\s*m(?:in)?$/i);
        if (mm) return parseInt(mm[1], 10) * 60;
        var col = s.match(/^(\d+):(\d{1,2})(?::(\d{1,2}))?$/);
        if (col) {
            if (col[3]) return parseInt(col[1], 10) * 3600 + parseInt(col[2], 10) * 60 + parseInt(col[3], 10);
            return parseInt(col[1], 10) * 60 + parseInt(col[2], 10);
        }
        var num = parseFloat(s);
        return (isFinite(num) && num > 15) ? num : 0;
    },

    getItemWatchProgress: function(it, siblingList) {
        if (!it || it.isShow) return null;
        var exactKeys = this.resumeKeysFor(it, it.streamUrl, true);
        var allKeys = this.resumeKeysFor(it, it.streamUrl, false);
        var rmap = this.loadResumeMap();
        var cmap = this.loadCompletedMap();
        var wmap = this._watchedServerMap || {};
        var now = new Date().getTime();

        function findBest(map, keyList, needPos) {
            var best = null;
            var bestTs = -1;
            var bestIdx = 9999;
            for (var i = 0; i < keyList.length; i++) {
                var e = map[keyList[i]];
                if (!e || typeof e !== "object") continue;
                var ts = parseInt(e.u || 0, 10) || 0;
                if (needPos) {
                    var pv = parseFloat(e.p || 0);
                    if (!(pv > 5) || !isFinite(pv)) continue;
                    if (ts > 0 && (now - ts) > 30 * 24 * 3600 * 1000) continue;
                }
                if (!best || ts > bestTs + 2000 || (Math.abs(ts - bestTs) <= 2000 && i < bestIdx)) {
                    best = e;
                    bestTs = ts;
                    bestIdx = i;
                }
            }
            return best;
        }

        var resEntry = findBest(rmap, exactKeys, true) || findBest(rmap, allKeys, true);
        var compEntry = findBest(cmap, exactKeys, false) || findBest(cmap, allKeys, false);
        var watchHint = 0;
        if (it.watchSec > 0) watchHint = parseFloat(it.watchSec) || 0;
        for (var wi = 0; wi < allKeys.length && !(watchHint > 0); wi++) {
            var we = wmap[allKeys[wi]];
            if (we && we.w > 0) watchHint = parseFloat(we.w) || 0;
        }

        var dur = (resEntry && parseFloat(resEntry.d || 0) > 0) ? parseFloat(resEntry.d)
            : ((compEntry && parseFloat(compEntry.d || 0) > 0) ? parseFloat(compEntry.d)
            : (parseFloat(it.durationSecs || 0) || this.parseDurationSeconds(it.duration) || 0));
        if (!(dur > 0) && siblingList && siblingList.length && this.isSeriesEpisode(it)) {
            for (var si = 0; si < siblingList.length; si++) {
                var sib = siblingList[si];
                if (!sib) continue;
                var sd = parseFloat(sib.durationSecs || 0) || this.parseDurationSeconds(sib.duration) || 0;
                if (sd > 60) { dur = sd; break; }
            }
        }

        var pos = resEntry ? (parseFloat(resEntry.p || 0) || 0) : 0;
        if (compEntry && !(pos > 5 && dur > 0 && pos < dur * 0.85)) {
            return { pct: 100, pos: dur, dur: dur, finished: true, label: "VISTO" };
        }
        if (pos > 5) {
            if (dur > 0) {
                var pct = Math.max(4, Math.min(100, Math.round((pos / dur) * 100)));
                if (pct >= 91 || this._isNearEndCredits(pos, dur)) {
                    return { pct: 100, pos: dur, dur: dur, finished: true, label: "VISTO" };
                }
                return { pct: pct, pos: pos, dur: dur, finished: false, label: pct + "%" };
            }
            return { pct: 25, pos: pos, dur: 0, finished: false, label: this.fmtTime(pos) };
        }
        if (watchHint >= 45) {
            var baseDur = dur > 0 ? dur : (this.isSeriesEpisode(it) ? 1440 : 0);
            if (baseDur > 0) {
                var wpct = Math.max(5, Math.min(100, Math.round((watchHint / baseDur) * 100)));
                if (wpct >= 88) {
                    return { pct: 100, pos: baseDur, dur: dur, finished: true, label: "VISTO" };
                }
                return { pct: wpct, pos: watchHint, dur: dur, finished: false, label: wpct + "%" };
            }
        }
        return null;
    },

    cardProgressInfo: function(it, siblingList, disp, insideShow) {
        if (!it || it.isShow) return null;
        var prog = this.getItemWatchProgress(it, siblingList);
        if (!prog || !(prog.pct > 0)) return null;
        var badgeHtml = prog.finished
            ? '<span class="mc-card-badge dur watched">&#10003; VISTO</span>'
            : '';
        var barHtml = '<div class="mc-card-prog"><div class="mc-card-prog-fill' + (prog.finished ? ' done' : '') + '" style="width:' + Math.min(100, prog.pct) + '%;"></div></div>';
        var baseSub = (disp && disp.sub) ? disp.sub : "";
        var subText = baseSub;
        var epCode = (disp && disp.ep && disp.ep.code) ? (disp.ep.code + " · ") : "";
        if (!prog.finished && prog.pos > 5 && typeof this.fmtTime === "function") {
            var pTxt = this.fmtTime(prog.pos) + (prog.dur > 0 ? (" / " + this.fmtTime(prog.dur) + " (" + prog.pct + "%)") : (" · " + prog.label));
            subText = insideShow ? (epCode + pTxt) : (baseSub ? (baseSub + " · " + pTxt) : pTxt);
        } else if (prog.finished && insideShow) {
            subText = epCode + (it.duration ? (it.duration + " · Concluído") : "Concluído");
        }
        return {
            cls: " has-prog",
            prog: prog,
            badgeHtml: badgeHtml,
            barHtml: barHtml,
            subText: subText
        };
    },

    syncResumesFromServer: function(force) {
        if (!PROXY_URL) return;
        var nowSync = new Date().getTime();
        if (force === false && this._lastResumeFetchTs && (nowSync - this._lastResumeFetchTs) < 15000) return;
        this._lastResumeFetchTs = nowSync;
        var self = this;
        this.xhrGet(PROXY_URL + "/api/iptv/resume?_t=" + nowSync, function(st, txt) {
            if (st !== 200) return;
            try {
                var d = JSON.parse(txt || "{}") || {};
                var srv = d.resumes || {};
                var local = self.loadResumeMap();
                var changed = false;
                for (var k in srv) {
                    if (!Object.prototype.hasOwnProperty.call(srv, k)) continue;
                    var se = srv[k];
                    if (!se || typeof se !== "object" || !(parseFloat(se.p || 0) > 3)) continue;
                    var le = local[k];
                    var sTs = parseInt(se.u || 0, 10);
                    var lTs = (le && le.u) ? parseInt(le.u, 10) : 0;
                    var sDur = parseFloat(se.d || 0) || 0;
                    var lDur = (le && le.d) ? (parseFloat(le.d) || 0) : 0;
                    if (!le || sTs > lTs || (sDur > 0 && !(lDur > 0))) {
                        local[k] = { p: Math.round(parseFloat(se.p)), u: sTs || (new Date().getTime()), d: sDur || lDur };
                        changed = true;
                    }
                }
                if (changed) {
                    try { writePrefKey("meutv_resume_v1", JSON.stringify(local)); } catch (e2) {}
                }
                var srvComp = d.completed || {};
                var localComp = self.loadCompletedMap();
                var compChanged = false;
                for (var ck in srvComp) {
                    if (!Object.prototype.hasOwnProperty.call(srvComp, ck)) continue;
                    var ce = srvComp[ck];
                    if (!ce || typeof ce !== "object") continue;
                    var lc = localComp[ck];
                    var cTs = parseInt(ce.u || 0, 10);
                    var lcTs = (lc && lc.u) ? parseInt(lc.u, 10) : 0;
                    if (!lc || cTs > lcTs) {
                        localComp[ck] = ce;
                        compChanged = true;
                    }
                }
                if (compChanged) {
                    try { writePrefKey("meutv_completed_v1", JSON.stringify(localComp)); } catch (ec) {}
                }
                if (d.watched && typeof d.watched === "object") {
                    self._watchedServerMap = d.watched;
                }
                if (typeof UI !== "undefined" && UI.screen === "app" && UI.app && UI.app.tab === 1 && UI.app.iptvView === "cat" && UI.renderCategoryGrid) {
                    UI.renderCategoryGrid();
                    if (UI.refreshFocus) UI.refreshFocus();
                }
                if (self.view === "player" && self.sideMenuOpen && self.renderSideMenu) {
                    self.renderSideMenu();
                }
            } catch (e) {}
        });
    },

    syncSaveResumeToServer: function(keys, pos, meta, isForce) {
        if (!PROXY_URL || !keys || !keys.length) return;
        var now = new Date().getTime();
        if (!this.lastResumeSyncTs) this.lastResumeSyncTs = 0;
        if (!isForce && (now - this.lastResumeSyncTs) < 9500) return;
        this.lastResumeSyncTs = now;
        var syncKeys = [];
        syncKeys.push(keys[0]);
        for (var i = 1; i < keys.length; i++) {
            if (keys[i].indexOf("vod:") === 0 || keys[i].indexOf("id:") === 0 || keys[i].indexOf("ep:") === 0) syncKeys.push(keys[i]);
        }
        var payload = {
            keys: syncKeys,
            pos: Math.round(pos),
            duration: (this.mediaDuration > 0) ? this.mediaDuration : 0,
            title: (meta && meta.title) ? meta.title : "",
            cid: (meta && meta.id) ? meta.id : "",
            url: (meta && meta.url) ? meta.url : (this.currentStreamUrl || ""),
            group: (meta && meta.group) ? meta.group : "",
            logo: (meta && meta.fallbackThumb) ? meta.fallbackThumb : ((meta && meta.logo) ? meta.logo : ""),
            media_type: (meta && this.isSeriesEpisode(meta)) ? "series" : ((meta && meta.isVod) ? "movie" : "")
        };
        if (typeof UI !== "undefined" && UI.home) UI.home.loaded = 0;
        if (typeof navigator !== "undefined" && typeof navigator.sendBeacon === "function" && typeof Blob !== "undefined") {
            try {
                var blob = new Blob([JSON.stringify(payload)], { type: "application/json" });
                if (navigator.sendBeacon(this.withSessionUrl(PROXY_URL + "/api/iptv/resume?" + deviceQueryParam()), blob)) return;
            } catch (eb) {}
        }
        this.xhrPost(PROXY_URL + "/api/iptv/resume", payload, function() {});
    },

    notifyContinueWatching: function(meta, streamUrl, markFinished, posSec) {
        if (!PROXY_URL || !meta || this.castMode) return;
        if (!this.isResumableItem(meta) || meta.source === "files") return;
        var payload = {
            action: markFinished ? "finish" : "touch",
            keys: markFinished ? this.resumeKeysFor(meta, streamUrl) : [],
            title: meta.title || "",
            cid: meta.id || "",
            url: meta.url || streamUrl || "",
            group: meta.group || "",
            logo: meta.fallbackThumb || meta.logo || "",
            duration: (this.mediaDuration > 0) ? this.mediaDuration : 0,
            pos: (typeof posSec === "number" && isFinite(posSec) && posSec > 0) ? Math.round(posSec) : 0,
            media_type: this.isSeriesEpisode(meta) ? "series" : (meta.isVod ? "movie" : "")
        };
        if (typeof UI !== "undefined" && UI.home) UI.home.loaded = 0;
        this.xhrPost(PROXY_URL + "/api/iptv/resume", payload, function() {});
    },

    fetchMediaDuration: function(meta, attempt) {
        if (!meta || this.castMode) return;
        var url = meta.url || "";
        if (!url) return;
        var b64 = this.safeB64(url);
        if (!b64) return;
        var retryIdx = parseInt(attempt || 0, 10) || 0;
        var self = this;
        this.xhrGet(PROXY_URL + "/api/iptv/duration?b64=" + encodeURIComponent(b64), function(st, txt) {
            if (self.view !== "player" || !self.currentChannelMeta || (self.currentChannelMeta.url || "") !== url) return;
            var d = 0;
            if (st === 200) {
                try { d = parseFloat((JSON.parse(txt) || {}).duration || 0); } catch (e) {}
            }
            if (d > 0) {
                self.mediaDuration = d;
                self.mediaDurationUrl = url;
                self.updateVodTimeDisplay();
                return;
            }
            if (!(self.mediaDuration > 0) && retryIdx < 4) {
                var delays = [2500, 5000, 8000, 12000];
                if (self._durationTimer) clearTimeout(self._durationTimer);
                self._durationTimer = setTimeout(function() {
                    self._durationTimer = null;
                    if (self.view === "player" && self.currentChannelMeta && (self.currentChannelMeta.url || "") === url && !(self.mediaDuration > 0)) {
                        var vd = self.videoEl ? self.videoEl.duration : 0;
                        if (isFinite(vd) && vd > 30) {
                            self.mediaDuration = vd;
                            self.mediaDurationUrl = url;
                            self.updateVodTimeDisplay();
                        } else {
                            self.fetchMediaDuration(meta, retryIdx + 1);
                        }
                    }
                }, delays[retryIdx] || 8000);
            }
        });
    },

    clearResumePosition: function(meta, streamUrl, markFinished) {
        var useMeta = meta || this.currentChannelMeta;
        var useUrl = streamUrl || this.currentStreamUrl;
        var map = this.loadResumeMap();
        var keys = this.resumeKeysFor(useMeta, useUrl);
        var changed = false;
        for (var i = 0; i < keys.length; i++) {
            if (map[keys[i]]) {
                delete map[keys[i]];
                changed = true;
            }
        }
        if (changed) {
            try { writePrefKey("meutv_resume_v1", JSON.stringify(map)); } catch (e) {}
        }
        if (markFinished && useMeta && !this.castMode && useMeta.source !== "files") {
            this._saveCompletedKeys(keys, this.mediaDuration || 0);
            this.notifyContinueWatching(useMeta, useUrl, true, 0);
            return;
        }
        if (changed && PROXY_URL && keys && keys.length) {
            this.xhrPost(PROXY_URL + "/api/iptv/resume", { action: "delete", keys: keys }, function() {});
        }
    },

    getTotalSeekDuration: function() {
        if (this.castMode) return (this.castDuration && this.castDuration > 0) ? this.castDuration : 0;
        if (this.mediaDuration > 0) return this.mediaDuration;
        var rd = this.videoEl ? (this.videoEl.duration || 0) : 0;
        if (isFinite(rd) && rd > 0) {
            if (!this.isResumableItem(this.currentChannelMeta) || !IS_WEB_PREVIEW || rd >= 60) {
                return (this.directSeekOffset || 0) + rd;
            }
        }
        return 0;
    },

    beginNativeSeekDisplay: function(target) {
        if (typeof target !== "number" || !isFinite(target)) return;
        this._nativeSeekInFlight = target;
        if (this._nativeSeekClearTimer) clearTimeout(this._nativeSeekClearTimer);
        var self = this;
        var checkSeek = function(delay) {
            self._nativeSeekClearTimer = setTimeout(function() {
                self._nativeSeekClearTimer = null;
                if (self._nativeSeekInFlight === null) return;
                var v = self.videoEl;
                var raw = (v && isFinite(v.currentTime)) ? (v.currentTime || 0) : 0;
                var baseOff = self.castMode ? (self.castSeekOffset || 0) : (self.directSeekOffset || 0);
                var landed = Math.abs((baseOff + raw) - target) <= 1.2;
                if (v && v.seeking && !landed) {
                    // Browser still fetching the target range (slow network / resume):
                    // keep the timeline anchored at the requested position and re-check.
                    if (self.view === "player") checkSeek(4000);
                    return;
                }
                if (!landed) {
                    // Seek did not land (stale source or clamped target): stop forcing
                    // the timeline to the old position so timeupdate/end can progress.
                    self.pendingNativeSeek = null;
                    self.vodResumeAt = null;
                } else if (self.pendingNativeSeek !== null) {
                    self.pendingNativeSeek = null;
                }
                self._nativeSeekInFlight = null;
                if (!self.isLiveChannel() && self.view === "player") self.updateVodTimeDisplay();
            }, delay);
        };
        checkSeek(4000);
    },

    endNativeSeekDisplay: function() {
        if (this._nativeSeekClearTimer) {
            clearTimeout(this._nativeSeekClearTimer);
            this._nativeSeekClearTimer = null;
        }
        this._nativeSeekInFlight = null;
        if (this.pendingNativeSeek !== null) this.pendingNativeSeek = null;
    },

    getVodDisplayPosition: function() {
        if (this._progressDragging && typeof this._dragSeekTarget === "number" && isFinite(this._dragSeekTarget)) {
            return this._dragSeekTarget;
        }
        if (this._pauseBufferBusy && this._pauseBufferDisplayPos !== null && isFinite(this._pauseBufferDisplayPos)) {
            return this._pauseBufferDisplayPos;
        }
        var baseOffset = this.castMode ? (this.castSeekOffset || 0) : (this.directSeekOffset || 0);
        var cur = baseOffset + (this.videoEl ? (this.videoEl.currentTime || 0) : 0);
        if (this._nativeSeekInFlight !== null && typeof this._nativeSeekInFlight === "number" && isFinite(this._nativeSeekInFlight)) {
            if (Math.abs(cur - this._nativeSeekInFlight) > 0.9) return this._nativeSeekInFlight;
        }
        if (this.castMode) {
            return (this.pendingSeekTarget !== null && isFinite(this.pendingSeekTarget)) ? this.pendingSeekTarget : cur;
        }
        if (this.pendingNativeSeek && isFinite(this.pendingNativeSeek) && this.pendingNativeSeek > 0 && !(cur > 1)) {
            return this.pendingNativeSeek;
        }
        if (this.pendingDirectSeek !== null && typeof this.pendingDirectSeek === "number" && isFinite(this.pendingDirectSeek)) {
            return this.pendingDirectSeek;
        }
        return isFinite(cur) ? cur : 0;
    },

    updateVodTimeDisplay: function(overridePos) {
        if (this.isLiveChannel()) return;
        var cur = (typeof overridePos === "number" && isFinite(overridePos))
            ? overridePos
            : this.getVodDisplayPosition();
        if (!isFinite(cur) || cur < 0) cur = 0;
        var dur = this.getTotalSeekDuration();
        var tEl = document.getElementById("osdTime");
        var pEl = document.getElementById("osdProgress");
        if (tEl) tEl.innerHTML = this.fmtTime(cur) + " / " + (dur > 0 && isFinite(dur) ? this.fmtTime(dur) : "--:--");
        if (pEl) {
            var fillPct = (dur > 0 && isFinite(dur)) ? Math.min(100, Math.max(0, (cur / dur) * 100)) : 0;
            pEl.style.width = fillPct.toFixed(4) + "%";
        }
        this.updateVodBufferDisplay(cur);
    },

    updateVodBufferDisplay: function(posOverride) {
        var box = document.getElementById("osdBuffer");
        if (!box) return;
        var clear = function(self) {
            if (self._vodBufferSig !== "") {
                self._vodBufferSig = "";
                box.innerHTML = "";
            }
        };
        if (this.isLiveChannel()) {
            clear(this);
            return;
        }
        var v = this.videoEl;
        var dur = this.getTotalSeekDuration();
        if (!v || !(dur > 0) || !isFinite(dur)) {
            clear(this);
            return;
        }
        var offset = this.castMode ? (this.castSeekOffset || 0) : (this.directSeekOffset || 0);
        var cur = (typeof posOverride === "number" && isFinite(posOverride))
            ? posOverride
            : this.getVodDisplayPosition();
        if (!isFinite(cur) || cur < 0) cur = 0;
        if (cur > dur) cur = dur;
        var ranges = [];
        try {
            var br = v.buffered;
            if (br && br.length) {
                for (var i = 0; i < br.length; i++) {
                    var rs = offset + (br.start(i) || 0);
                    var re = offset + (br.end(i) || 0);
                    if (!isFinite(rs) || !isFinite(re)) continue;
                    if (rs < 0) rs = 0;
                    if (re > dur) re = dur;
                    if (re <= rs + 0.02) continue;
                    ranges.push([rs, re]);
                }
            }
        } catch (e) {}
        ranges.sort(function(a, b) { return a[0] - b[0]; });
        var gapTol = 2.5;
        var merged = [];
        for (var ri = 0; ri < ranges.length; ri++) {
            var rg = ranges[ri];
            if (!merged.length) {
                merged.push([rg[0], rg[1]]);
            } else {
                var last = merged[merged.length - 1];
                if (rg[0] <= last[1] + gapTol) {
                    if (rg[1] > last[1]) last[1] = rg[1];
                } else {
                    merged.push([rg[0], rg[1]]);
                }
            }
        }
        var chainStart = -1;
        var chainEnd = -1;
        for (var mi = 0; mi < merged.length; mi++) {
            var m = merged[mi];
            if (m[1] <= cur + 0.05) continue;
            if (m[0] > cur + gapTol) break;
            chainStart = m[0];
            chainEnd = m[1];
            break;
        }
        var html = "";
        if (chainEnd > cur + 0.05) {
            var segStart = Math.max(0, Math.min(dur, Math.max(cur, chainStart)));
            var sPct = Math.max(0, Math.min(100, (segStart / dur) * 100));
            var ePct = Math.max(0, Math.min(100, (Math.max(chainEnd, segStart) / dur) * 100));
            if (ePct > sPct) {
                html = '<div class="progress-buf-seg" style="left:' + sPct.toFixed(4) + '%;width:' + (ePct - sPct).toFixed(4) + '%;"></div>';
            }
        }
        if (html !== this._vodBufferSig) {
            this._vodBufferSig = html;
            box.innerHTML = html;
        }
    },

    openPlayer: function(badge, title, streamUrl, meta, keepRetries, startOffset) {
        if (typeof UI !== "undefined" && UI.stopHomeLive) UI.stopHomeLive();
        if (this.liveRetryTimer) {
            clearTimeout(this.liveRetryTimer);
            this.liveRetryTimer = null;
        }
        if (this._autoNextTimer) {
            clearTimeout(this._autoNextTimer);
            this._autoNextTimer = null;
        }
        var keepOffloadLease = !!(keepRetries && this._offloadLeaseToken && (this._offloadForcingProxy || (this._disableOffloadForCurrent && String(streamUrl || "").indexOf("lt=") !== -1)));
        this._playSeq = (this._playSeq || 0) + 1;
        this._teardownOffloadEngine();
        if (!keepOffloadLease) this._releaseOffloadLease(false);
        this._offloadActive = false;
        this._offloadForcingProxy = false;
        this._offloadProxyFallback = "";
        this._offloadNavAway = false;
        if (this.proxyOnline) this.serverReconnecting = false;
        this.lastPlaybackTime = -1;
        this.lastPlaybackProgressTs = new Date().getTime();
        this._castLastRawTime = null;
        this._castLastProgressTs = new Date().getTime();
        this._castPlayingSince = 0;
        this._stallReconnectPending = false;
        this._mseRecoverPending = false;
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
        var nativeDirectVod = this.isDirectBrowserVodStream(streamUrl, meta);
        if (this._nativeSeekClearTimer) {
            clearTimeout(this._nativeSeekClearTimer);
            this._nativeSeekClearTimer = null;
        }
        this._nativeSeekInFlight = null;
        this.pendingNativeSeek = null;
        if (nativeDirectVod) {
            // Server proxies the original MP4 with Range support; keep the video
            // element in native timeline (offset 0) and seek in-place once metadata
            // arrives instead of spawning an ffmpeg/fMP4 remux per resume.
            this.directSeekOffset = 0;
            if (playOffset > 0) {
                this.pendingNativeSeek = playOffset;
                this.vodResumeAt = playOffset;
            }
        } else {
            this.directSeekOffset = this.castMode ? 0 : playOffset;
        }
        this.lastResumeSaveTs = 0;
        if (!keepRetries) {
            this.liveRetryCount = 0;
            this._triedRemuxFallback = false;
            this._liveSessionStarted = false;
            this._disableOffloadForCurrent = false;
            this._offloadActive = false;
            this._offloadProxyFallback = "";
        }
        this.stopPausedBufferFill(false);
        if (this.directSeekTimer) {
            clearTimeout(this.directSeekTimer);
            this.directSeekTimer = null;
        }
        this.currentChannelMeta = meta || null;
        var metaUrl = (meta && meta.url) ? meta.url : "";
        if (!metaUrl || metaUrl !== this.mediaDurationUrl) {
            this.mediaDuration = (meta && typeof meta.durationSecs === "number" && meta.durationSecs > 30) ? meta.durationSecs : 0;
            this.mediaDurationUrl = metaUrl;
        }
        if (!this.castMode && this.isResumableItem(meta) && !(this.mediaDuration > 0 && metaUrl === this.mediaDurationUrl)) {
            if (this._durationTimer) { clearTimeout(this._durationTimer); this._durationTimer = null; }
            var metaDur = meta;
            this._durationTimer = setTimeout(function() {
                Main._durationTimer = null;
                if (Main.view === "player" && Main.currentChannelMeta === metaDur && !(Main.mediaDuration > 0)) {
                    var vd = Main.videoEl ? Main.videoEl.duration : 0;
                    if (isFinite(vd) && vd > 30) {
                        Main.mediaDuration = vd;
                        Main.mediaDurationUrl = metaDur.url || "";
                        Main.updateVodTimeDisplay();
                    } else {
                        Main.fetchMediaDuration(metaDur, 0);
                    }
                }
            }, nativeDirectVod ? 8500 : (IS_WEB_PREVIEW ? 1500 : 120));
        }
        if (!this.castMode && meta && meta.kind === "direct_ts" && meta.source !== "files" && typeof UI !== "undefined" && UI.rememberIptv) {
            var rem = {};
            for (var mk in meta) if (Object.prototype.hasOwnProperty.call(meta, mk)) rem[mk] = meta[mk];
            if (!rem.streamUrl && streamUrl) rem.streamUrl = this.streamUrlWithStart(streamUrl, 0);
            UI.rememberIptv(rem);
        }
        this.episodeMirrors = [];
        this._mirrorsLoaded = false;
        this._mirrorsFetchSeq = (this._mirrorsFetchSeq || 0) + 1;
        var openProv = (!this.castMode && meta && meta.source !== "files") ? this.providerLabel(meta, streamUrl) : "";
        if ((this.seriesGroup && meta && meta.group && this.seriesGroup !== meta.group) || (this.seriesProvider && openProv && this.seriesProvider !== openProv)) {
            this.seriesEpisodes = [];
            this.seriesShowTitle = "";
            this.seriesGroup = "";
            this.seriesProvider = "";
        }
        this.updateOsdMeta(meta);
        if (!this.castMode && meta && this.isResumableItem(meta) && meta.source !== "files") {
            this.notifyContinueWatching(meta, streamUrl, false, playOffset);
        }
        if (!this.castMode && meta && meta.source !== "files") {
            this.fetchEpisodeMirrors(meta, false);
        }
        if (!this.castMode && this.isSeriesEpisode(meta)) {
            this.ensureSeriesEpisodes(meta);
        } else if (!this.castMode) {
            this.seriesEpisodes = [];
            this.seriesShowTitle = "";
            this.seriesGroup = "";
            this.seriesProvider = "";
        }
        this.currentStreamBadge = badge || "VIDEO";
        this.currentStreamTitle = title || "Stream";
        this.currentStreamUrl = streamUrl || "";
        this.streamEnded = false;
        this._vodNaturallyEnded = false;
        this.playStartTs = new Date().getTime();
        this.hasStartedPlaying = false;
        this.stallCount = 0;
        this._clearStallWaitTimer();
        this._liveStallTimes = [];
        this.reportedOk = false;
        this.reportedSlow = false;
        this.lastProxyStats = null;
        var qual = (meta && meta.quality) ? meta.quality : "AUTO";
        this.showPlayerShell(badge, title, "CARREGANDO...", qual);
        if (!this.isLiveChannel()) {
            this.updateVodTimeDisplay(this.castMode ? (this.castSeekOffset || 0) : playOffset);
        }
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
        this.castErrorOpen = false;
        this.isPlaying = true;
        this.isPaused = false;
        this._vodPrebufPending = false;
        if (IS_WEB_PREVIEW && this.videoEl && this.videoEl.paused) {
            // Preserve Chrome/Opera sticky user-gesture activation across async /resolve, YT /cast, and VOD prebuffer.
            try {
                var _unlockP = this.videoEl.play();
                if (_unlockP && typeof _unlockP.catch === "function") _unlockP.catch(function() {});
            } catch (eup) {}
            if (this._webAudioNight && this._webAudioNight.ctx && this._webAudioNight.ctx.state === "suspended" && typeof this._webAudioNight.ctx.resume === "function") {
                try { this._webAudioNight.ctx.resume(); } catch (ewaOpen) {}
            }
        }
        if (this.shouldResolveOffload(meta, streamUrl)) {
            this._startOffloadResolve(badge, title, streamUrl, meta, playOffset);
            return;
        }
        this._loadProxyMedia(badge, title, streamUrl, meta, playOffset, nativeDirectVod);
    },

    _resetVideoMediaOnly: function() {
        if (!this.videoEl) return;
        this._vodPrebufToken = (this._vodPrebufToken || 0) + 1;
        this._vodPrebufPending = false;
        this._clearOffloadPrebuf();
        this._clearStallWaitTimer();
        this._teardownMseSession();
        this._resettingVideo = true;
        try { this.videoEl.pause(); } catch (e0) {}
        try { this.videoEl.removeAttribute("src"); } catch (e0a) {}
        try { this.videoEl.load(); } catch (e0b) {}
        this._resettingVideo = false;
    },

    _teardownMseSession: function() {
        var s = this._mseSession;
        if (!s) return;
        this._mseSession = null;
        s.aborted = true;
        s.pausedPump = false;
        if (s.initTimer) {
            try { clearTimeout(s.initTimer); } catch (et) {}
            s.initTimer = null;
        }
        try { if (s.ctrl) s.ctrl.abort(); } catch (ea) {}
        try { if (s.reader && typeof s.reader.cancel === "function") s.reader.cancel(); } catch (ec) {}
        try {
            if (s.ms && s.ms.readyState === "open" && s.sb && !s.sb.updating && typeof s.ms.endOfStream === "function") {
                s.ms.endOfStream();
            }
        } catch (ee) {}
        try {
            if (s.objUrl && typeof URL !== "undefined" && typeof URL.revokeObjectURL === "function") {
                URL.revokeObjectURL(s.objUrl);
            }
        } catch (er) {}
    },

    _kickMsePump: function() {
        var s = this._mseSession;
        if (!s || s.aborted) return;
        if (s.streamDropped) {
            this._checkMseDroppedDrain(s);
            return;
        }
        if (!s.pausedPump || s.reading || typeof s.pump !== "function") return;
        var v = this.videoEl;
        var ahead = v ? this._getVideoBufferedAhead(v) : 0;
        var resumeLim = this.isPaused ? 78 : 52;
        if (ahead < resumeLim) {
            s.pausedPump = false;
            s.pump();
        }
    },

    _checkMseDroppedDrain: function(s) {
        if (!s || s.aborted || this._mseSession !== s || !s.streamDropped) return;
        if (this.view !== "player" || !this.isPlaying || this.serverReconnecting || this.vodErrorOpen) return;
        var v = this.videoEl;
        if (!v || v.error) return;
        var ahead = this._getVideoBufferedAhead(v);
        var dur = this.getTotalSeekDuration();
        var baseOff = this.castMode ? (this.castSeekOffset || 0) : (this.directSeekOffset || 0);
        var bufEndLocal = 0;
        try {
            if (v.buffered && v.buffered.length) {
                bufEndLocal = v.buffered.end(v.buffered.length - 1) || 0;
            }
        } catch (ebEnd) {}
        var nearNaturalEnd = (dur > 0 && isFinite(dur)) ? ((baseOff + bufEndLocal) >= dur - 8) : false;
        if (nearNaturalEnd && s.dropIsEof) {
            try {
                if (s.ms && s.ms.readyState === "open" && (!s.sb || !s.sb.updating)) {
                    s.ms.endOfStream();
                }
            } catch (eeof) {}
            return;
        }
        // Keep playing already-buffered frames silently; only reconnect when buffer
        // nearly drains (<= 2.5s) while actively playing, preserving #osdBuffer until then.
        if (ahead > 2.5 || this.isPaused || this._mseRecoverPending) return;
        this._mseRecoverPending = true;
        var rawPlayed = isFinite(v.currentTime) ? (v.currentTime || 0) : 0;
        var resumePos = baseOff + rawPlayed;
        if (!(resumePos > 3) || !isFinite(resumePos)) resumePos = baseOff;
        logToPC("mse_drain_recover pos=" + Math.round(resumePos) + " ahead=" + ahead.toFixed(1));
        this._teardownMseSession();
        var self = this;
        setTimeout(function() {
            self._mseRecoverPending = false;
            if (self.view !== "player" || !self.isPlaying || self.isPaused || self.serverReconnecting || self.vodErrorOpen) return;
            if (self.castMode) {
                self.streamEnded = false;
                if (resumePos > 0.5) self.castLastPosition = resumePos;
                self.recoverCastStream("mse_drain", false, false);
                return;
            }
            if (!self.hasStartedPlaying || rawPlayed < 10) {
                if (self.handleVodPlaybackFailure("Conexao interrompida no stream", 2)) return;
            }
            if (resumePos > 3) self.vodResumeAt = resumePos;
            self.openPlayer(
                self.currentStreamBadge || "VIDEO",
                self.currentStreamTitle || "Video",
                self.currentStreamUrl,
                self.currentChannelMeta,
                true,
                resumePos
            );
        }, 50);
    },

    _extractFmp4Mime: function(b, moovEnd) {
        if (!b || !(moovEnd > 8)) return "";
        function hex2(n) {
            var h = (n & 255).toString(16);
            return h.length < 2 ? ("0" + h) : h;
        }
        var avc = "";
        var hevc = "";
        var hevcBox = "hvc1";
        var audioCodec = "";
        for (var i = 0; i + 8 <= moovEnd; i++) {
            if (b[i] === 0x61 && b[i + 1] === 0x76 && b[i + 2] === 0x63 && b[i + 3] === 0x43 && b[i + 4] === 1) {
                avc = "avc1." + hex2(b[i + 5]) + hex2(b[i + 6]) + hex2(b[i + 7]);
            } else if (!hevc && b[i] === 0x68 && b[i + 1] === 0x65 && b[i + 2] === 0x76 && b[i + 3] === 0x31) {
                hevcBox = "hev1";
            } else if (!hevc && b[i] === 0x68 && b[i + 1] === 0x76 && b[i + 2] === 0x63 && b[i + 3] === 0x31) {
                hevcBox = "hvc1";
            } else if (b[i] === 0x68 && b[i + 1] === 0x76 && b[i + 2] === 0x63 && b[i + 3] === 0x43 && b[i + 4] === 1 && i + 17 <= moovEnd) {
                var b1 = b[i + 5];
                var spaceArr = ["", "A", "B", "C"];
                var space = spaceArr[(b1 >> 6) & 3] || "";
                var tier = ((b1 >> 5) & 1) ? "H" : "L";
                var pidc = b1 & 31;
                var compatVal = (((b[i + 6] << 24) >>> 0) | (b[i + 7] << 16) | (b[i + 8] << 8) | b[i + 9]) >>> 0;
                var rev = 0;
                for (var bi = 0; bi < 32; bi++) {
                    rev |= compatVal & 1;
                    if (bi < 31) {
                        compatVal >>>= 1;
                        rev <<= 1;
                    }
                }
                var compatHex = (rev >>> 0).toString(16);
                var lidc = b[i + 16];
                var cbytes = [];
                var lastNz = 0;
                for (var ci = 0; ci < 6; ci++) {
                    var cb = b[i + 10 + ci];
                    cbytes.push(cb);
                    if (cb !== 0) lastNz = ci;
                }
                var cstr = "";
                for (var cj = 0; cj <= lastNz; cj++) {
                    cstr += "." + cbytes[cj].toString(16).toUpperCase();
                }
                hevc = hevcBox + "." + space + pidc + "." + compatHex + "." + tier + lidc + cstr;
            } else if (b[i] === 0x6d && b[i + 1] === 0x70 && b[i + 2] === 0x34 && b[i + 3] === 0x61) {
                audioCodec = "mp4a.40.2";
            } else if (!audioCodec && b[i] === 0x4f && b[i + 1] === 0x70 && b[i + 2] === 0x75 && b[i + 3] === 0x73) {
                audioCodec = "opus";
            }
        }
        var vCodec = avc || hevc;
        if (!vCodec) return "";
        return 'video/mp4; codecs="' + vCodec + (audioCodec ? (", " + audioCodec) : "") + '"';
    },

    _findMoovEndOffset: function(b) {
        if (!b) return -1;
        var off = 0;
        while (off + 8 <= b.length) {
            var sz = (((b[off] << 24) >>> 0) + (b[off + 1] << 16) + (b[off + 2] << 8) + b[off + 3]) >>> 0;
            if (sz < 8) return -1;
            if (b[off + 4] === 0x6d && b[off + 5] === 0x6f && b[off + 6] === 0x6f && b[off + 7] === 0x76) {
                return (off + sz <= b.length) ? (off + sz) : -1;
            }
            off += sz;
        }
        return -1;
    },

    _loadFmp4MseStream: function(v, fullUrl, onFallback, onReadyStart) {
        var self = this;
        this._teardownMseSession();
        var MS = window.MediaSource;
        var ctrl = new AbortController();
        var ms = new MS();
        var objUrl = URL.createObjectURL(ms);
        var sess = {
            aborted: false,
            ctrl: ctrl,
            ms: ms,
            sb: null,
            reader: null,
            objUrl: objUrl,
            initTimer: null,
            lastDataTs: (new Date()).getTime(),
            pausedPump: false,
            reading: false,
            streamDropped: false,
            dropIsEof: false,
            pump: null
        };
        this._mseSession = sess;
        var mimeChecked = false;
        var initBuf = new Uint8Array(0);
        var fallbackDone = false;
        function triggerFallback(reason) {
            if (fallbackDone || sess.aborted || self._mseSession !== sess) return;
            fallbackDone = true;
            logToPC("mse_fallback=" + reason);
            self._teardownMseSession();
            if (typeof onFallback === "function") onFallback(reason);
        }
        sess.initTimer = setTimeout(function() {
            if (!mimeChecked && !sess.aborted && self._mseSession === sess) {
                triggerFallback("init_timeout");
            }
        }, 28000);
        v.src = objUrl;
        try { v.load(); } catch (el) {}

        ms.addEventListener("sourceopen", function onSourceOpen() {
            if (sess.aborted || self._mseSession !== sess) return;
            fetch(fullUrl, { signal: ctrl.signal, credentials: "same-origin" }).then(function(resp) {
                if (sess.aborted || self._mseSession !== sess) return;
                if (!resp || !resp.ok || !resp.body || typeof resp.body.getReader !== "function") {
                    triggerFallback("http_" + (resp ? resp.status : 0));
                    return;
                }
                var ctype = String((resp.headers && resp.headers.get && resp.headers.get("Content-Type")) || "").toLowerCase();
                if (ctype && ctype.indexOf("mp4") === -1 && ctype.indexOf("octet-stream") === -1) {
                    triggerFallback("ctype_" + ctype);
                    return;
                }
                var reader = resp.body.getReader();
                sess.reader = reader;

                function appendWithEviction(u8, retried, cb) {
                    if (sess.aborted || self._mseSession !== sess || !sess.sb) return;
                    if (!u8 || !u8.length) { cb(); return; }
                    var sb = sess.sb;
                    var curT = (v && isFinite(v.currentTime)) ? (v.currentTime || 0) : 0;
                    if (!retried && curT > 210 && v.buffered && v.buffered.length) {
                        var bStart = v.buffered.start(0) || 0;
                        if (bStart < curT - 180) {
                            try {
                                var onRmPre = function() {
                                    sb.removeEventListener("updateend", onRmPre);
                                    appendWithEviction(u8, true, cb);
                                };
                                sb.addEventListener("updateend", onRmPre);
                                sb.remove(bStart, curT - 165);
                                return;
                            } catch (erm) {
                                try { sb.removeEventListener("updateend", onRmPre); } catch (er0) {}
                            }
                        }
                    }
                    function onAppEnd() {
                        sb.removeEventListener("updateend", onAppEnd);
                        cb();
                    }
                    sb.addEventListener("updateend", onAppEnd);
                    try {
                        sb.appendBuffer(u8);
                    } catch (eapp) {
                        sb.removeEventListener("updateend", onAppEnd);
                        var isQuota = eapp && (eapp.name === "QuotaExceededError" || eapp.code === 22);
                        if (!retried && isQuota && v.buffered && v.buffered.length) {
                            var rmStart = v.buffered.start(0) || 0;
                            var rmEnd = Math.max(rmStart, curT - 30);
                            if (rmEnd > rmStart + 1) {
                                try {
                                    var onQuotaRm = function() {
                                        sb.removeEventListener("updateend", onQuotaRm);
                                        appendWithEviction(u8, true, cb);
                                    };
                                    sb.addEventListener("updateend", onQuotaRm);
                                    sb.remove(rmStart, rmEnd);
                                    return;
                                } catch (eq2) {
                                    try { sb.removeEventListener("updateend", onQuotaRm); } catch (er1) {}
                                }
                            }
                        }
                        if (!mimeChecked) triggerFallback("append_err");
                        else {
                            try { if (ms.readyState === "open") ms.endOfStream("decode"); } catch (ee0) {}
                        }
                    }
                }

                function pump() {
                    if (sess.aborted || self._mseSession !== sess || sess.reading || sess.streamDropped) return;
                    if (mimeChecked) {
                        var ahead = self._getVideoBufferedAhead(v);
                        var maxAhead = self.isPaused ? 100 : 70;
                        if (ahead > maxAhead) {
                            sess.pausedPump = true;
                            return;
                        }
                    }
                    sess.reading = true;
                    reader.read().then(function(res) {
                        sess.reading = false;
                        if (sess.aborted || self._mseSession !== sess) return;
                        if (res.done) {
                            if (!mimeChecked) {
                                triggerFallback("empty_stream");
                                return;
                            }
                            var baseOff = self.castMode ? (self.castSeekOffset || 0) : (self.directSeekOffset || 0);
                            var dur = self.getTotalSeekDuration();
                            var bufEndLocal = 0;
                            try {
                                if (v.buffered && v.buffered.length) {
                                    bufEndLocal = v.buffered.end(v.buffered.length - 1) || 0;
                                }
                            } catch (eeBuf) {}
                            var nearEof = (dur > 0 && isFinite(dur)) ? ((baseOff + bufEndLocal) >= dur - 8) : (bufEndLocal >= 15);
                            if (nearEof) {
                                if (ms.readyState === "open" && (!sess.sb || !sess.sb.updating)) {
                                    try { ms.endOfStream(); } catch (ee1) {}
                                }
                                return;
                            }
                            sess.streamDropped = true;
                            sess.dropIsEof = true;
                            sess.pausedPump = true;
                            logToPC("mse_early_eof end=" + Math.round(baseOff + bufEndLocal) + "/" + Math.round(dur || 0));
                            self._checkMseDroppedDrain(sess);
                            return;
                        }
                        var chunk = res.value;
                        if (chunk && chunk.length) sess.lastDataTs = (new Date()).getTime();
                        if (!mimeChecked) {
                            var merged = new Uint8Array(initBuf.length + chunk.length);
                            merged.set(initBuf, 0);
                            merged.set(chunk, initBuf.length);
                            initBuf = merged;
                            var mend = self._findMoovEndOffset(initBuf);
                            if (mend === -1) {
                                if (initBuf.length > 262144) {
                                    triggerFallback("no_moov");
                                    return;
                                }
                                pump();
                                return;
                            }
                            var mime = self._extractFmp4Mime(initBuf, mend);
                            if (!mime || typeof MS.isTypeSupported !== "function" || !MS.isTypeSupported(mime)) {
                                triggerFallback("unsupported_" + (mime || "codec"));
                                return;
                            }
                            if (ms.readyState !== "open") {
                                triggerFallback("ms_not_open");
                                return;
                            }
                            try {
                                sess.sb = ms.addSourceBuffer(mime);
                                mimeChecked = true;
                                if (sess.initTimer) {
                                    try { clearTimeout(sess.initTimer); } catch (et2) {}
                                    sess.initTimer = null;
                                }
                            } catch (ems) {
                                triggerFallback("add_sb");
                                return;
                            }
                            var firstBytes = initBuf;
                            initBuf = null;
                            appendWithEviction(firstBytes, false, function() {
                                if (typeof onReadyStart === "function") onReadyStart();
                                pump();
                            });
                            return;
                        }
                        appendWithEviction(chunk, false, pump);
                    }).catch(function() {
                        sess.reading = false;
                        if (sess.aborted || self._mseSession !== sess) return;
                        if (!mimeChecked) {
                            triggerFallback("read_err");
                        } else {
                            sess.streamDropped = true;
                            sess.dropIsEof = false;
                            sess.pausedPump = true;
                            var remAhead = self._getVideoBufferedAhead(v);
                            logToPC("mse_read_drop ahead=" + remAhead.toFixed(1));
                            self._checkMseDroppedDrain(sess);
                        }
                    });
                }

                sess.pump = pump;
                pump();
            }).catch(function() {
                if (sess.aborted || self._mseSession !== sess) return;
                if (!mimeChecked) triggerFallback("fetch_err");
            });
        });
    },

    _clearOffloadPrebuf: function() {
        if (this._offloadPrebufTimer) {
            clearTimeout(this._offloadPrebufTimer);
            this._offloadPrebufTimer = null;
        }
    },

    _clearStallWaitTimer: function() {
        if (this._stallWaitTimer) {
            clearTimeout(this._stallWaitTimer);
            this._stallWaitTimer = null;
        }
        this._liveStallSince = 0;
    },

    _shouldFallbackChronicLiveStall: function(nowMs) {
        if (!this._liveStallTimes || !this._liveStallTimes.length) return false;
        var cutoff = (nowMs || (new Date()).getTime()) - 45000;
        var recent = [];
        for (var i = 0; i < this._liveStallTimes.length; i++) {
            if (this._liveStallTimes[i] >= cutoff) recent.push(this._liveStallTimes[i]);
        }
        this._liveStallTimes = recent;
        return recent.length >= 3;
    },

    _getVideoBufferedAhead: function(v) {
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
        } catch (eb) {}
        return 0;
    },

    _clearOffloadWatchdog: function() {
        if (this._offloadWatchdogTimer) {
            clearTimeout(this._offloadWatchdogTimer);
            this._offloadWatchdogTimer = null;
        }
    },

    _clearOffloadEngine: function() {
        this._clearOffloadWatchdog();
        this._clearOffloadPrebuf();
        this._clearStallWaitTimer();
        var eng = this._offloadEngine;
        this._offloadEngine = null;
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
    },

    _teardownOffloadEngine: function() {
        this._offloadAttemptSeq = (this._offloadAttemptSeq || 0) + 1;
        this._clearOffloadEngine();
    },

    _releaseOffloadLease: function(useBeacon) {
        var tok = this._offloadLeaseToken || "";
        this._offloadLeaseToken = "";
        this._offloadData = null;
        this._offloadSources = [];
        if (!tok) return;
        var url = PROXY_URL + "/api/iptv/lease/release";
        var payload = { lease_token: tok, device_id: getDeviceId() };
        if (useBeacon && typeof navigator !== "undefined" && typeof navigator.sendBeacon === "function" && typeof Blob !== "undefined") {
            try {
                var blob = new Blob([JSON.stringify(payload)], { type: "application/json" });
                if (navigator.sendBeacon(url, blob)) return;
            } catch (e) {}
        }
        this.xhrPost(url, payload, function() {});
    },

    _loadVendorScript: function(kind, cb) {
        if (kind === "hls" && window.Hls) { cb(true); return; }
        if (kind === "mpegts" && window.mpegts) { cb(true); return; }
        if (!this._vendorScriptWaiters) this._vendorScriptWaiters = {};
        var waiters = this._vendorScriptWaiters[kind];
        if (waiters && waiters.loading) {
            waiters.cbs.push(cb);
            return;
        }
        waiters = { loading: true, cbs: [cb] };
        this._vendorScriptWaiters[kind] = waiters;
        var self = this;
        var fname = (kind === "hls") ? "hls.min.js" : "mpegts.min.js";
        var base = (typeof PROXY_URL === "string" && PROXY_URL) ? PROXY_URL : "";
        var url = self.withSessionUrl(base + "/tv-app/vendor/" + fname);
        var s = document.createElement("script");
        s.type = "text/javascript";
        s.async = true;
        s.src = url;
        function done(ok) {
            waiters.loading = false;
            var cbs = waiters.cbs || [];
            waiters.cbs = [];
            if (!ok) self._vendorScriptWaiters[kind] = null;
            for (var i = 0; i < cbs.length; i++) {
                try { cbs[i](ok); } catch (e) {}
            }
        }
        s.onload = function() {
            var ok = (kind === "hls") ? !!window.Hls : !!window.mpegts;
            done(ok);
        };
        s.onerror = function() { done(false); };
        var parent = document.head || document.getElementsByTagName("head")[0] || document.body;
        if (parent) parent.appendChild(s); else done(false);
    },

    shouldResolveOffload: function(meta, streamUrl) {
        var pm = String(this.procMode || "auto").toLowerCase();
        if (pm === "server") return false;
        var isTizenDev = (typeof IS_TIZEN !== "undefined" && IS_TIZEN);
        if (!IS_WEB_PREVIEW && !(pm === "client" && isTizenDev)) return false;
        if (this.castMode || !meta) return false;
        if (this.isNightModeActive()) return false;
        if (this._disableOffloadForCurrent) return false;
        if (meta.source === "files") return false;
        var su = String(streamUrl || "");
        if (su.indexOf("/cast_stream") !== -1 || su.indexOf("/local_stream") !== -1) return false;
        if (/[?&]remux=1(?:&|$)/.test(su)) return false;
        var raw = String(meta.url || "");
        if (!/^https?:\/\//i.test(raw)) return false;
        if (meta.source === "iptv" || meta.kind === "direct_ts" || meta.isVod) return true;
        return false;
    },

    _startOffloadResolve: function(badge, title, streamUrl, meta, playOffset) {
        var self = this;
        var seq = this._playSeq;
        var rawUrl = String((meta && meta.url) || "");
        if (!rawUrl) {
            this._loadProxyMedia(badge, title, streamUrl, meta, playOffset, this.isDirectBrowserVodStream(streamUrl, meta));
            return;
        }
        this._resetVideoMediaOnly();
        var qual = (meta && meta.quality) ? meta.quality : "AUTO";
        this.showLoadingPanel(badge || this.currentStreamBadge || "VIDEO", title || this.currentStreamTitle || "Stream", qual, "CONECTANDO AO STREAM...");
        var rawLogo = String((meta && (meta.logo || meta.fallbackThumb || meta.thumb)) || "");
        var logoIdx = rawLogo.lastIndexOf("/logo?b64=");
        if (logoIdx > 0 && /^https?:\/\//i.test(rawLogo)) {
            rawLogo = rawLogo.substring(logoIdx);
        }
        var inIframe = false;
        try {
            inIframe = !!(typeof window !== "undefined" && window.top && window.top !== window.self);
        } catch (ei) {
            inIframe = true;
        }
        var playHttpsUpgraded = false;
        try {
            var upgTs = parseInt(readPrefKey("meutv_play_https_upgraded") || "0", 10) || 0;
            if (upgTs > 0 && ((new Date()).getTime() - upgTs) < 86400000) playHttpsUpgraded = true;
        } catch (eup) {}
        var payload = {
            url: rawUrl,
            title: title || (meta && meta.title) || "",
            name: (meta && (meta.name || meta.title)) || title || "",
            group: (meta && meta.group) || "",
            logo: rawLogo,
            kind: (meta && meta.kind) || "direct_ts",
            quality: (meta && meta.quality) || "",
            badge: badge || "",
            cid: (meta && meta.id) || "",
            client: (typeof IS_TIZEN !== "undefined" && IS_TIZEN) ? "tizen" : (IS_WEB_PREVIEW ? "web" : "tv"),
            proc_mode: this.procMode || "auto",
            device_id: getDeviceId(),
            start_sec: playOffset || 0,
            is_vod: !!(meta && meta.isVod),
            is_series: (meta && typeof this.isSeriesEpisode === "function") ? !!this.isSeriesEpisode(meta) : false,
            hevc: this.supportsBrowserHevc(),
            in_iframe: inIframe,
            play_https_upgraded: playHttpsUpgraded,
            page_https: (typeof window !== "undefined" && window.location && window.location.protocol === "https:") ? true : false
        };
        this.xhrPost(PROXY_URL + "/api/iptv/resolve", payload, function(st, txt) {
            if (seq !== self._playSeq || self.view !== "player" || self.currentChannelMeta !== meta) return;
            var res = null;
            if (st === 200 && txt) {
                try { res = JSON.parse(txt); } catch (e) {}
            }
            if (!res || !res.ok) {
                logToPC("offload_resolve_failed st=" + st);
                self._loadProxyMedia(badge, title, streamUrl, meta, playOffset, self.isDirectBrowserVodStream(streamUrl, meta));
                return;
            }
            if (res.offload && res.mixed_content && res.play_url) {
                self._offloadNavAway = true;
                self._offloadLeaseToken = res.lease_token || "";
                self._offloadActive = false;
                try {
                    var retHref = (inIframe && typeof window !== "undefined" && window.top && window.top.location)
                        ? String(window.top.location.href || "/tv")
                        : String(window.location.href || "/tv");
                    writePrefKey("meutv_play_return_url", retHref);
                } catch (er) {}
                logToPC("offload_play_page=" + String(res.play_url).split("#")[0]);
                try {
                    if (inIframe && typeof window !== "undefined" && window.top && window.top.location) {
                        window.top.location.href = res.play_url;
                    } else {
                        window.location.href = res.play_url;
                    }
                } catch (e) {
                    try { window.location.href = res.play_url; } catch (e2) {}
                }
                return;
            }
            var proxyUrl = streamUrl;
            if (res.proxy_url) {
                proxyUrl = (String(res.proxy_url).indexOf("http") === 0) ? String(res.proxy_url) : (PROXY_URL + String(res.proxy_url));
            }
            if (res.offload && res.mixed_content && !res.play_url) {
                // HTTPS page + HTTP source without a public HTTP host to hand off to:
                // go straight to the proxy instead of trying blocked mixed content.
                self._releaseOffloadLease(false);
                self._loadProxyMedia(badge, title, proxyUrl, meta, playOffset, self.isDirectBrowserVodStream(proxyUrl, meta));
                return;
            }
            if (res.offload && res.sources && res.sources.length) {
                self._beginOffloadPlayback(res, proxyUrl, badge, title, meta, playOffset);
            } else {
                if (res.reason) logToPC("offload_proxy reason=" + res.reason);
                self.currentStreamUrl = proxyUrl || streamUrl || "";
                self._loadProxyMedia(badge, title, proxyUrl, meta, playOffset, self.isDirectBrowserVodStream(proxyUrl, meta));
            }
        });
    },

    _beginOffloadPlayback: function(res, proxyUrl, badge, title, meta, playOffset) {
        this._offloadData = res;
        this._offloadLeaseToken = String(res.lease_token || "");
        this._offloadSources = res.sources || [];
        this._offloadSourceIndex = 0;
        this._offloadProxyFallback = proxyUrl || this.currentStreamUrl || "";
        this._offloadActive = true;
        this._offloadForcingProxy = false;
        if (res.is_vod) {
            this.directSeekOffset = 0;
            if (playOffset > 0) {
                this.pendingNativeSeek = playOffset;
                this.vodResumeAt = playOffset;
            } else {
                this.pendingNativeSeek = null;
            }
        } else {
            this.directSeekOffset = 0;
            this.pendingNativeSeek = null;
        }
        this._offloadStartTs = (new Date()).getTime();
        this._offloadSourceStartTs = this._offloadStartTs;
        this._liveStallTimes = [];
        this._clearStallWaitTimer();
        logToPC("offload_direct mode=" + (res.mode || "") + " sources=" + this._offloadSources.length);
        this._playOffloadSource(0);
        this.pushRemoteHeartbeat(true);
        this.pollStatusNow();
    },

    _playOffloadSource: function(index) {
        var self = this;
        var lease = this._offloadData || {};
        var sources = lease.sources || this._offloadSources || [];
        if (!this.videoEl) return;
        if (index >= sources.length) { this._fallbackOffloadToProxy("no_more_sources"); return; }
        this._offloadSourceIndex = index;
        var src = sources[index] || {};
        var mode = String(src.mode || "").toLowerCase();
        var url = String(src.url || "");
        if (!url) { this._handleOffloadDirectError("empty_source"); return; }
        if (url.indexOf("/") === 0 && typeof PROXY_URL === "string" && PROXY_URL) {
            url = PROXY_URL + url;
        }
        this._offloadAttemptSeq = (this._offloadAttemptSeq || 0) + 1;
        var attempt = this._offloadAttemptSeq;
        this._offloadCurrentAttempt = attempt;
        this._clearOffloadEngine();
        this._resetVideoMediaOnly();
        this._liveStallTimes = [];
        this._offloadSourceStartTs = (new Date()).getTime();
        var qual = (this.currentChannelMeta && this.currentChannelMeta.quality) ? this.currentChannelMeta.quality : "AUTO";
        var connLabel = (url.indexOf("/api/iptv/") !== -1) ? "CONECTANDO CLIENTE" : "CONECTANDO DIRETO";
        this.showLoadingPanel(this.currentStreamBadge || "VIDEO", this.currentStreamTitle || "Stream", qual, connLabel + " (" + (index + 1) + "/" + sources.length + ")...");
        var fail = function(reason) {
            if (attempt !== self._offloadAttemptSeq) return;
            if (!self._offloadActive || self._offloadForcingProxy) return;
            self._handleOffloadDirectError(reason);
        };
        var wdMs = lease.is_vod ? 10000 : (mode === "hls" ? 15000 : (index > 0 ? 6000 : 8500));
        var startWatchdog = function(ms) {
            self._clearOffloadWatchdog();
            self._offloadWatchdogTimer = setTimeout(function() {
                self._offloadWatchdogTimer = null;
                if (attempt !== self._offloadAttemptSeq || !self._offloadActive) return;
                if (self.view !== "player" || !self.isPlaying) return;
                if (self.hasStartedPlaying) return;
                var v = self.videoEl;
                if (v && isFinite(v.currentTime) && v.currentTime > 0.15) return;
                logToPC("offload_source_timeout mode=" + mode + " idx=" + index);
                fail("source_timeout");
            }, ms || wdMs);
        };
        if (mode === "native") {
            try {
                this.videoEl.src = url;
                this.videoEl.load();
                try { var pr = this.videoEl.play(); if (pr && pr.catch) pr.catch(function() {}); } catch (ep) {}
            } catch (en) { fail("native_error"); return; }
            startWatchdog(wdMs);
            return;
        }
        if (mode === "hls") {
            var startHls = function() {
                if (attempt !== self._offloadAttemptSeq) return;
                var HlsCtor = window.Hls;
                var v = self.videoEl;
                if (HlsCtor && HlsCtor.isSupported && HlsCtor.isSupported()) {
                    try {
                        var hls = new HlsCtor({
                            enableWorker: true,
                            lowLatencyMode: false,
                            maxBufferLength: 45,
                            maxMaxBufferLength: 75,
                            backBufferLength: 20,
                            manifestLoadingMaxRetry: 3,
                            levelLoadingMaxRetry: 3,
                            fragLoadingMaxRetry: 6,
                            fragLoadingRetryDelay: 700
                        });
                        var lastHlsRecoverTs = 0;
                        self._offloadEngine = { kind: "hls", inst: hls };
                        hls.on(HlsCtor.Events.ERROR, function(evt, data) {
                            if (!data) return;
                            var respCode = data.response ? (data.response.code || 0) : 0;
                            if (!self.hasStartedPlaying && data.details === "manifestLoadError" && (index + 1) < sources.length &&
                                (respCode === 0 || respCode === 403 || respCode === 404 || respCode === 410 || respCode === 502)) {
                                fail("hls_fast_" + respCode);
                                return;
                            }
                            if (!data.fatal) return;
                            var now = (new Date()).getTime();
                            if (self.hasStartedPlaying && (now - lastHlsRecoverTs) > 15000 && HlsCtor.ErrorTypes) {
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
                            if (attempt !== self._offloadAttemptSeq) return;
                            try { var hp = v.play(); if (hp && hp.catch) hp.catch(function() {}); } catch (ehp) {}
                        });
                        hls.loadSource(url);
                        hls.attachMedia(v);
                        startWatchdog(wdMs);
                    } catch (eh) { fail("hls_init"); }
                    return;
                }
                try {
                    if (v && v.canPlayType && (v.canPlayType("application/vnd.apple.mpegurl") || v.canPlayType("application/x-mpegurl"))) {
                        v.src = url;
                        v.load();
                        try { var np = v.play(); if (np && np.catch) np.catch(function() {}); } catch (enp) {}
                        startWatchdog(wdMs);
                    } else {
                        fail("hls_unsupported");
                    }
                } catch (eh2) { fail("hls_native_error"); }
            };
            if (window.Hls) startHls();
            else this._loadVendorScript("hls", function(ok) { if (!ok) { fail("hls_script"); return; } startHls(); });
            return;
        }
        if (mode === "mpegts") {
            var startMpegts = function() {
                if (attempt !== self._offloadAttemptSeq) return;
                var M = window.mpegts;
                var v = self.videoEl;
                if (!M || !M.isSupported || !M.isSupported()) { fail("mpegts_unsupported"); return; }
                try {
                    var player = M.createPlayer({
                        type: "mpegts",
                        isLive: !lease.is_vod,
                        url: url,
                        cors: true,
                        hasAudio: true,
                        hasVideo: true
                    }, {
                        enableWorker: false,
                        lazyLoad: false,
                        enableStashBuffer: true,
                        stashInitialSize: 512,
                        autoCleanupSourceBuffer: true
                    });
                    self._offloadEngine = { kind: "mpegts", inst: player };
                    player.on(M.Events.ERROR, function(errType, errDetail) {
                        fail("mpegts_" + errType + "_" + errDetail);
                    });
                    player.attachMediaElement(v);
                    player.load();
                    var beginPlay = function() {
                        try { var mp = player.play(); if (mp && mp.catch) mp.catch(function() {}); } catch (emp) {}
                        try { var vp = v.play(); if (vp && vp.catch) vp.catch(function() {}); } catch (evp) {}
                    };
                    if (!lease.is_vod) {
                        var prebufStart = (new Date()).getTime();
                        var stepLivePrebuf = function() {
                            self._offloadPrebufTimer = null;
                            if (attempt !== self._offloadAttemptSeq || !self._offloadActive || self._offloadForcingProxy) return;
                            if (self.view !== "player" || !self.isPlaying || !self.videoEl) return;
                            var ahead = self._getVideoBufferedAhead(v);
                            var ready = (v.readyState || 0);
                            var elapsed = (new Date()).getTime() - prebufStart;
                            if ((ahead >= 3.2 && ready >= 2) || (elapsed >= 4500 && ahead >= 1.2 && ready >= 2) || elapsed >= 6000) {
                                if (!self.isPaused) beginPlay();
                                return;
                            }
                            self._offloadPrebufTimer = setTimeout(stepLivePrebuf, 100);
                        };
                        stepLivePrebuf();
                    } else {
                        beginPlay();
                    }
                    startWatchdog(wdMs);
                } catch (em) { fail("mpegts_init"); }
            };
            if (window.mpegts) startMpegts();
            else this._loadVendorScript("mpegts", function(ok) { if (!ok) { fail("mpegts_script"); return; } startMpegts(); });
            return;
        }
        this._handleOffloadDirectError("mode_" + mode);
    },

    _handleOffloadDirectError: function(reason) {
        if (!this._offloadActive || this._offloadForcingProxy) return;
        if (this.view !== "player" || !this.isPlaying) return;
        var data = this._offloadData || {};
        var sources = data.sources || this._offloadSources || [];
        var nextIdx = (this._offloadSourceIndex || 0) + 1;
        logToPC("offload_direct_error reason=" + reason + " next=" + nextIdx + "/" + sources.length);
        var resumeAt = 0;
        if (this.isResumableItem(this.currentChannelMeta)) {
            resumeAt = this.getVodResumePosition();
            if (!(resumeAt > 3) || !isFinite(resumeAt)) resumeAt = 0;
        }
        this._offloadAttemptSeq = (this._offloadAttemptSeq || 0) + 1;
        this._clearOffloadEngine();
        if (nextIdx < sources.length) {
            if (resumeAt > 0) {
                if (this._nativeSeekClearTimer) {
                    clearTimeout(this._nativeSeekClearTimer);
                    this._nativeSeekClearTimer = null;
                }
                this._nativeSeekInFlight = null;
                this.directSeekOffset = 0;
                this.pendingNativeSeek = resumeAt;
                this.vodResumeAt = resumeAt;
            }
            this._playOffloadSource(nextIdx);
            return;
        }
        this._fallbackOffloadToProxy(reason || "sources_failed");
    },

    _fallbackOffloadToProxy: function(reason) {
        if (this._offloadForcingProxy) return;
        if (!this._offloadActive && !this._offloadLeaseToken) return;
        this._offloadForcingProxy = true;
        var fallbackProxyUrl = this._offloadProxyFallback || this.currentStreamUrl || "";
        var meta = this.currentChannelMeta;
        var resumeAt = 0;
        if (this.isResumableItem(meta)) {
            resumeAt = this.getVodResumePosition();
            if (!(resumeAt > 3) || !isFinite(resumeAt)) resumeAt = 0;
            if (resumeAt > 0) {
                this.vodResumeAt = resumeAt;
                try { this.saveResumePosition(true); } catch (e) {}
            }
        }
        this._offloadAttemptSeq = (this._offloadAttemptSeq || 0) + 1;
        this._clearOffloadEngine();
        this._offloadActive = false;
        this._offloadProxyFallback = "";
        this._offloadForcingProxy = true;
        this._disableOffloadForCurrent = true;
        // Keep the lease alive while the proxy fallback stream authenticates via
        // ?lt=...; heartbeats send playing.offload=false so the line's direct
        // slot is freed and watch credit comes from the proxy stream instead.
        logToPC("offload_fallback_proxy reason=" + (reason || ""));
        if (!fallbackProxyUrl) {
            this._releaseOffloadLease(false);
            this._offloadForcingProxy = false;
            this.showVodError("Nao foi possivel abrir o stream.");
            return;
        }
        this.openPlayer(this.currentStreamBadge, this.currentStreamTitle, fallbackProxyUrl, meta, true, resumeAt);
    },

    _loadProxyMedia: function(badge, title, streamUrl, meta, playOffset, nativeDirectVod) {
        var selfGuard = this;
        if (!IS_WEB_PREVIEW && !this.sessionToken && this.accessInfo && this.accessInfo.auth_required && !this._streamTokenRetryPending) {
            this._streamTokenRetryPending = true;
            this.ensureStreamToken(function() {
                selfGuard._streamTokenRetryPending = false;
                if (selfGuard.view === "player") {
                    selfGuard._loadProxyMedia(badge, title, streamUrl, meta, playOffset, nativeDirectVod);
                }
            });
            return;
        }
        if (nativeDirectVod) {
            this.directSeekOffset = 0;
            if (playOffset > 0) {
                this.pendingNativeSeek = playOffset;
                this.vodResumeAt = playOffset;
            }
        } else if (!this.castMode) {
            this.directSeekOffset = playOffset || 0;
            this.pendingNativeSeek = null;
        }
        this._offloadActive = false;
        this._offloadProxyFallback = "";
        var playUrl = streamUrl || "";
        if (!this.castMode) playUrl = this.streamUrlWithStart(playUrl, nativeDirectVod ? 0 : (playOffset || 0));
        if (playUrl.indexOf("/stream.ts") !== -1 || playUrl.indexOf("/stream.mp4") !== -1 ||
            playUrl.indexOf("/cast_stream.ts") !== -1 || playUrl.indexOf("/cast_stream.mp4") !== -1) {
            playUrl = appendDeviceParam(playUrl);
        }
        var isTizenDev = (typeof IS_TIZEN !== "undefined" && IS_TIZEN);
        if ((IS_WEB_PREVIEW || isTizenDev || nativeDirectVod) && playUrl.indexOf("fmt=mp4") === -1 && (playUrl.indexOf("/stream.ts") !== -1 || playUrl.indexOf("/cast_stream.ts") !== -1)) {
            playUrl += (playUrl.indexOf("?") === -1 ? "?" : "&") + "fmt=mp4";
        }
        var useServerNight = !!this.isServerNightMode();
        if (useServerNight && playUrl.indexOf("night=1") === -1 && (playUrl.indexOf("/stream.ts") !== -1 || playUrl.indexOf("/stream.mp4") !== -1)) {
            playUrl += (playUrl.indexOf("?") === -1 ? "?" : "&") + "night=1";
        }
        var isVodProxy = (playUrl.indexOf("/stream.ts") !== -1 || playUrl.indexOf("/stream.mp4") !== -1) &&
            ((meta && meta.isVod) || this.isResumableItem(meta));
        if (isVodProxy && this.supportsBrowserHevc() && playUrl.indexOf("hevc=1") === -1) {
            playUrl += (playUrl.indexOf("?") === -1 ? "?" : "&") + "hevc=1";
        }
        this._serverNightActive = useServerNight;
        var sep = (playUrl.indexOf("?") === -1) ? "?_t=" : "&_t=";
        var fullUrl = this.withSessionUrl(playUrl + sep + (new Date().getTime()));
        logToPC("play_url=" + fullUrl);
        this._syncWebAudioNightState(fullUrl);
        if (this.videoEl) {
            // Reset BEFORE minting pbToken: _resetVideoMediaOnly() increments _vodPrebufToken internally,
            // so reading pbToken beforehand caused _playVideoSafe(vid, pbToken) to drop every start attempt!
            this._resetVideoMediaOnly();
            this._vodPrebufToken = (this._vodPrebufToken || 0) + 1;
            var pbToken = this._vodPrebufToken;
            var vid = this.videoEl;
            var self = this;
            try { if (this.swVolume < 1.0) vid.volume = this.swVolume; } catch (ev0) {}
            try { vid.preload = "auto"; } catch (ep0) {}
            var useMseFmp4 = !!(
                IS_WEB_PREVIEW &&
                typeof window.MediaSource === "function" &&
                typeof window.fetch === "function" &&
                typeof window.AbortController === "function" &&
                typeof Uint8Array !== "undefined" &&
                (this.castMode || (!nativeDirectVod && this.isResumableItem(meta)))
            );
            var startDirectSrc = function() {
                if (self.view !== "player" || self.videoEl !== vid || pbToken !== self._vodPrebufToken) return;
                self._teardownMseSession();
                vid.src = fullUrl;
                try { vid.load(); } catch (e1) {}
                if (IS_WEB_PREVIEW && (self.castMode || (!nativeDirectVod && self.isResumableItem(meta)))) {
                    self.startVodPrebuffer(pbToken, badge, title, self.castMode ? "CAST" : ((meta && meta.quality) ? meta.quality : "AUTO"));
                } else if (!self.isPaused) {
                    self._playVideoSafe(vid, pbToken);
                }
            };
            var onMseFallback = function(reason) {
                if (self.view !== "player" || !self.isPlaying || self.videoEl !== vid || pbToken !== self._vodPrebufToken) return;
                self._vodPrebufPending = false;
                var r = String(reason || "");
                // Network / timeout / HTTP failures must try mirror fallback (or cast recover)
                // rather than spawning another duplicate 0-byte proxy FFmpeg on the same broken URL.
                if (r === "init_timeout" || r.indexOf("http_") === 0 || r === "empty_stream") {
                    if (self.castMode) {
                        self.recoverCastStream("mse_" + r, false, false);
                        return;
                    }
                    if (self.playFallback()) return;
                    if (r === "init_timeout" || r === "http_404" || r === "http_403") {
                        self.showVodError("Stream indisponivel ou tempo esgotado.");
                        return;
                    }
                }
                startDirectSrc();
            };
            if (useMseFmp4) {
                var wantMsePrebuf = !!(IS_WEB_PREVIEW && (self.castMode || self.isResumableItem(meta)));
                if (wantMsePrebuf) {
                    this._vodPrebufPending = true;
                }
                this._loadFmp4MseStream(vid, fullUrl, onMseFallback, function() {
                    if (self.view !== "player" || self.videoEl !== vid) return;
                    if (wantMsePrebuf) {
                        self.startVodPrebuffer(pbToken, badge, title, self.castMode ? "CAST" : ((meta && meta.quality) ? meta.quality : "AUTO"));
                    } else if (!self.isPaused) {
                        self._playVideoSafe(vid, pbToken);
                    }
                });
            } else {
                startDirectSrc();
            }
        }
        this.pushRemoteHeartbeat(true);
        this.pollStatusNow();
    },

    _alignVideoBufferedStart: function(vid) {
        if (!vid || vid.seeking || this.pendingNativeSeek) return false;
        try {
            var b = vid.buffered;
            var ct = isFinite(vid.currentTime) ? (vid.currentTime || 0) : 0;
            if (b && b.length > 0 && ct < 0.05) {
                var bStart = b.start(0) || 0;
                if (bStart > ct + 0.02 && bStart < 1.5 && (b.end(0) || 0) > bStart) {
                    vid.currentTime = bStart + 0.005;
                    return true;
                }
            }
        } catch (eb) {}
        return false;
    },

    _playVideoSafe: function(vid, pbToken) {
        var self = this;
        if (!vid || this.videoEl !== vid || this.view !== "player" || !this.isPlaying || this.isPaused || this._pauseBufferBusy) return;
        if (typeof pbToken === "number" && pbToken !== this._vodPrebufToken) return;
        this._alignVideoBufferedStart(vid);
        if (this._webAudioNight && this._webAudioNight.ctx && this._webAudioNight.ctx.state === "suspended" && typeof this._webAudioNight.ctx.resume === "function") {
            try { this._webAudioNight.ctx.resume(); } catch (ewaP) {}
        }
        try {
            var p = vid.play();
            if (p && typeof p.then === "function") {
                p.then(function() {
                    if (self.videoEl === vid && !self.isPaused && self.view === "player") {
                        self.hideLoadingPanel();
                    }
                }, function(err) {
                    if (self.videoEl !== vid || self.view !== "player" || self.isPaused) return;
                    if (typeof pbToken === "number" && pbToken !== self._vodPrebufToken) return;
                    var ename = (err && (err.name || err.message)) || String(err || "play_err");
                    logToPC("play_err=" + ename);
                    if (ename === "NotAllowedError") {
                        self.isPaused = true;
                        self.setOsdPlayState(true);
                        self.showOsd();
                    }
                });
            }
        } catch (eplay) {
            logToPC("play_err=" + eplay);
        }
    },

    startVodPrebuffer: function(token, badge, title, qual) {
        var self = this;
        var startedAt = new Date().getTime();
        var readySince = 0;
        var isCastStream = !!this.castMode;
        var is4kVod = !isCastStream && ((String(qual || "").toUpperCase().indexOf("4K") !== -1) ||
            /4K|UHD|2160/i.test(String(title || this.currentStreamTitle || "")));
        var targetSec = isCastStream ? 1.0 : (is4kVod ? (this._mseSession ? 9.5 : 8.5) : (this._mseSession ? 6.5 : 4.5));
        var maxWaitMs = isCastStream ? 3800 : (is4kVod ? 16000 : (this._mseSession ? 11000 : 5200));
        var maxTotalMs = isCastStream ? 6500 : Math.max(18000, maxWaitMs + 7000);
        this._vodPrebufPending = true;
        function step() {
            var vid = self.videoEl;
            if (!vid || self._vodPrebufToken !== token || self.view !== "player" || !self.isPlaying) {
                self._vodPrebufPending = false;
                return;
            }
            if (vid.error) {
                self._vodPrebufPending = false;
                return;
            }
            var nowTs = new Date().getTime();
            var totalElapsed = nowTs - startedAt;
            var seekingNow = !!(vid.seeking || (self.pendingNativeSeek && self.pendingNativeSeek > 0));
            if (seekingNow && totalElapsed < 14000) {
                var stSeek = document.getElementById("loadState");
                if (stSeek) stSeek.innerHTML = "POSICIONANDO NO PONTO SALVO...";
                setTimeout(step, 140);
                return;
            }
            var ahead = 0;
            try {
                var b = vid.buffered;
                var ct = vid.currentTime || 0;
                if (b && b.length > 0) {
                    for (var i = 0; i < b.length; i++) {
                        if (ct >= b.start(i) - 0.5 && ct <= b.end(i)) {
                            ahead = b.end(i) - ct;
                            break;
                        }
                    }
                    if (!ahead) ahead = Math.max(0, b.end(b.length - 1) - ct);
                }
            } catch (eb) {}
            var ready = (vid.readyState || 0);
            if (!readySince && (ready >= 1 || ahead > 0.1)) readySince = nowTs;
            var readyElapsed = readySince ? (nowTs - readySince) : 0;
            if ((ready >= 2 && ahead >= targetSec) || (!self._mseSession && ready >= 4) || readyElapsed >= maxWaitMs || totalElapsed >= maxTotalMs) {
                self._vodPrebufPending = false;
                if (self.isPaused) {
                    if (self.view === "player" && !self._pauseBufferBusy) self.startPausedBufferFill();
                } else {
                    self._playVideoSafe(vid, token);
                }
                return;
            }
            if (ready >= 1) {
                var pct = Math.min(98, Math.round((ahead / targetSec) * 100));
                var stEl = document.getElementById("loadState");
                if (stEl) stEl.innerHTML = "CARREGANDO BUFFER (" + ahead.toFixed(1) + "s / " + targetSec.toFixed(1) + "s)...";
                var bar = document.getElementById("loadBarFill");
                if (bar) bar.style.width = pct + "%";
            }
            setTimeout(step, 140);
        }
        setTimeout(step, 140);
    },

    playFallback: function() {
        var meta = this.currentChannelMeta || {};
        var list = meta.fallbacks || [];
        if (this.castMode || !list.length || this.fallbackIdx >= list.length) return false;
        var fb = list[this.fallbackIdx++];
        var fbPath = fb.streamPath || "";
        if (!fbPath && fb.url) fbPath = "/stream.ts?b64=" + encodeURIComponent(this.safeB64(fb.url));
        if (!fbPath) return this.playFallback();
        var resumeAt = 0;
        if (this.isResumableItem(meta)) {
            var rawCur = (this.directSeekOffset || 0) + (this.videoEl ? (this.videoEl.currentTime || 0) : 0);
            resumeAt = Math.max(isFinite(rawCur) ? rawCur : 0, (this.vodResumeAt && isFinite(this.vodResumeAt)) ? this.vodResumeAt : 0);
            if (!(resumeAt > 3) || !isFinite(resumeAt)) resumeAt = 0;
        }
        this.switchingFallback = true;
        this.offlinePromptOpen = false;
        this._liveSessionStarted = false;
        this.stopPausedBufferFill(false);
        if (this.videoEl) {
            this._resettingVideo = true;
            try { this.videoEl.pause(); this.videoEl.removeAttribute("src"); this.videoEl.load(); } catch (e) {}
            this._resettingVideo = false;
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
        nextMeta.canonicalResumeKey = meta.canonicalResumeKey || this.resumeKeyFor(meta, this.currentStreamUrl);
        if (fb.url) nextMeta.url = fb.url;
        if (fb.id) nextMeta.id = fb.id;
        nextMeta.streamUrl = PROXY_URL + fbPath;
        nextMeta.fallbacks = list;
        nextMeta.isVod = !!meta.isVod;
        this.mediaDuration = 0;
        this.mediaDurationUrl = "";
        this.openPlayer(this.currentStreamBadge || "VIDEO", title, PROXY_URL + fbPath, nextMeta, false, resumeAt);
        return true;
    },

    _maybeReconnectAfterLongLivePause: function() {
        if (!this.isLiveChannel() || !this._liveResumedLongPauseTs) return false;
        if (((new Date()).getTime() - this._liveResumedLongPauseTs) >= 600000) {
            this._liveResumedLongPauseTs = 0;
            return false;
        }
        this._liveResumedLongPauseTs = 0;
        var st = document.getElementById("osdState");
        if (st) st.innerHTML = "VOLTANDO AO VIVO...";
        this.showLoadingPanel(
            this.currentStreamBadge,
            this.currentStreamTitle,
            (this.currentChannelMeta && this.currentChannelMeta.quality) ? this.currentChannelMeta.quality : "AUTO",
            "PAUSA CONCLUIDA - SINCRONIZANDO AO VIVO..."
        );
        this.reconnectLiveStream(true);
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
            this.vodRetryCount = 0;
        }
        var resumeAt = 0;
        if (!terminalEnd && this.isResumableItem(this.currentChannelMeta)) {
            var curPos = (this.directSeekOffset || 0) + (this.videoEl ? (this.videoEl.currentTime || 0) : 0);
            resumeAt = Math.max(isFinite(curPos) ? curPos : 0, (this.vodResumeAt && isFinite(this.vodResumeAt)) ? this.vodResumeAt : 0);
            if (!(resumeAt > 3) || !isFinite(resumeAt)) resumeAt = 0;
        }
        if (terminalEnd && this.isResumableItem(this.currentChannelMeta)) {
            if (this._vodNaturallyEnded) {
                // OK pressed after natural end restarts intentionally from 0.
                this.clearResumePosition(this.currentChannelMeta, this.currentStreamUrl, true);
                this.directSeekOffset = 0;
                this.vodResumeAt = null;
                resumeAt = 0;
            } else {
                // OK pressed after stream interruption resumes from the last known point.
                this.vodRetryCount = 0;
                resumeAt = Math.max(
                    (this.vodResumeAt && isFinite(this.vodResumeAt)) ? this.vodResumeAt : 0,
                    this.getResumePosition(this.currentChannelMeta, this.currentStreamUrl)
                );
            }
        }
        this.streamEnded = false;
        this._vodNaturallyEnded = false;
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
        this._vodPrebufToken = (this._vodPrebufToken || 0) + 1;
        this._vodPrebufPending = false;
        if (this._durationTimer) {
            clearTimeout(this._durationTimer);
            this._durationTimer = null;
        }
        this.saveResumePosition(true);
        if (this.currentChannelMeta && this.isResumableItem(this.currentChannelMeta) && typeof UI !== "undefined" && UI.home) {
            UI.home.loaded = 0;
            this._vodHomeRefreshPending = true;
        }
        this._playSeq = (this._playSeq || 0) + 1;
        this._offloadAttemptSeq = (this._offloadAttemptSeq || 0) + 1;
        this._clearOffloadEngine();
        if (!this._offloadNavAway) this._releaseOffloadLease(false);
        this._offloadActive = false;
        this._offloadProxyFallback = "";
        this._offloadForcingProxy = false;
        if (this.liveRetryTimer) {
            clearTimeout(this.liveRetryTimer);
            this.liveRetryTimer = null;
        }
        if (this._autoNextTimer) {
            clearTimeout(this._autoNextTimer);
            this._autoNextTimer = null;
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
        this._progressDragging = false;
        this._osdHover = false;
        this.stopPausedBufferFill(false);
        this.isPlaying = false;
        this.isPaused = false;
        this.streamEnded = false;
        this._vodNaturallyEnded = false;
        this._liveSessionStarted = false;
        this._livePauseStartedAt = 0;
        this._liveResumedLongPauseTs = 0;
        this.serverReconnecting = false;
        this.lastPlaybackTime = -1;
        this.lastPlaybackProgressTs = 0;
        this._stallReconnectPending = false;
        this.liveRetryCount = 0;
        this.castErrorOpen = false;
        if (this.castRetryTimer) {
            clearTimeout(this.castRetryTimer);
            this.castRetryTimer = null;
        }
        this.castRetryCount = 0;
        this.castLastRecoverTs = 0;
        this.castLastPosition = 0;
        this.castResumeOnOpen = 0;
        this.lastCastServerStatus = "";
        this._castRecastTs = 0;
        this._keepCastResumeNext = false;
        this._castPlayingSince = 0;
        this._castLastRawTime = null;
        this._castLastProgressTs = 0;
        this.currentStreamUrl = "";
        this.directSeekOffset = 0;
        this.pendingNativeSeek = null;
        if (this._nativeSeekClearTimer) {
            clearTimeout(this._nativeSeekClearTimer);
            this._nativeSeekClearTimer = null;
        }
        this._nativeSeekInFlight = null;
        this.vodErrorResumeAt = 0;
        this.vodEndedOnce = false;
        this.vodResumeAt = null;
        this.vodRetryCount = 0;
        this.seriesEpisodes = [];
        this.seriesShowTitle = "";
        this.seriesGroup = "";
        this.seriesProvider = "";
        this.seriesLoading = false;
        this.seriesFetchSeq++;
        this._catQueueSeq = (this._catQueueSeq || 0) + 1;
        this.applyVideoZoomFill(false);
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
        var stoppedMeta = this.currentChannelMeta;
        if (!wasCast && stoppedMeta && stoppedMeta.url) {
            this.sendChannelFeedback("stop", 0, false);
        }
        this.currentChannelMeta = null;
        this.closeEpgGuide();
        this.closeSideMenu();
        this.hideLoadingPanel();
        if (this.videoEl) {
            this._resettingVideo = true;
            try { this.videoEl.pause(); } catch (e1) {}
            try { this.videoEl.removeAttribute("src"); } catch (e2) {}
            try { this.videoEl.load(); } catch (e3) {}
            this._resettingVideo = false;
        }
        if (notifyServer && (wasCast || (this.accessInfo && this.accessInfo.role === "admin"))) {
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
        if (this.pendingAppUpdate) {
            var selfUpd = this;
            this.showVolToast("Aplicando atualização do MeuTV...");
            setTimeout(function() { selfUpd.applyPendingAppUpdate(); }, 600);
            return;
        }
        if (this.pendingUpdate) {
            this.applyPendingUpdate();
        }
        if (wasCast) {
            this.trayFeedItems = null;
            if (this.activeTab === 0 && (!this.tabQueries[0] || this.tabQueries[0] === "")) {
                this.loadTab(0, "");
            }
        }
        this.fitTizenViewport();
        this.focusAnchor();
        this.updateFocusUI();
        this.pushRemoteHeartbeat(true);
    },

    ensurePauseBufferCanvas: function() {
        var pv = document.getElementById("playerView");
        if (!pv) return null;
        if (this._pauseBufferCanvas && this._pauseBufferCanvas.parentNode === pv) {
            return this._pauseBufferCanvas;
        }
        var c = document.getElementById("pauseBufferCanvas");
        if (!c) {
            c = document.createElement("canvas");
            c.id = "pauseBufferCanvas";
            c.width = 960;
            c.height = 540;
            c.style.position = "absolute";
            c.style.left = "0px";
            c.style.top = "0px";
            c.style.width = "960px";
            c.style.height = "540px";
            c.style.zIndex = "2";
            c.style.pointerEvents = "none";
            c.style.backgroundColor = "#000000";
            c.style.display = "none";
            pv.appendChild(c);
        }
        this._pauseBufferCanvas = c;
        return c;
    },

    findContiguousBufferEnd: function(v, localPos) {
        if (!v || !v.buffered) return localPos;
        var br = v.buffered;
        var ranges = [];
        try {
            for (var i = 0; i < br.length; i++) {
                var s = br.start(i) || 0;
                var e = br.end(i) || 0;
                if (isFinite(s) && isFinite(e) && e > s + 0.02) {
                    ranges.push([s, e]);
                }
            }
        } catch (eb) {}
        if (!ranges.length) return localPos;
        ranges.sort(function(a, b) { return a[0] - b[0]; });
        var merged = [ranges[0]];
        for (var j = 1; j < ranges.length; j++) {
            var last = merged[merged.length - 1];
            if (ranges[j][0] <= last[1] + 0.6) {
                if (ranges[j][1] > last[1]) last[1] = ranges[j][1];
            } else {
                merged.push(ranges[j]);
            }
        }
        for (var k = 0; k < merged.length; k++) {
            var seg = merged[k];
            if (seg[1] <= localPos + 0.05) continue;
            if (seg[0] <= localPos + 0.8) return seg[1];
            break;
        }
        return localPos;
    },

    startPausedBufferFill: function() {
        if (!IS_WEB_PREVIEW || this.castMode || this.isLiveChannel() || !this.isPaused) return;
        if (this.view !== "player" || !this.videoEl) return;
        if (!this.isResumableItem(this.currentChannelMeta)) return;
        var v = this.videoEl;
        var self = this;
        var isSeekable = false;
        try {
            isSeekable = !!(v.seekable && v.seekable.length > 0 && isFinite(v.duration) && v.duration > 15);
        } catch (es) {}
        if (!isSeekable && !this.isDirectBrowserVodStream(this.currentStreamUrl, this.currentChannelMeta)) return;
        if (!isSeekable) {
            if (this._pauseBufferNudgeTimer) clearTimeout(this._pauseBufferNudgeTimer);
            this._pauseBufferNudgeTimer = setTimeout(function() {
                self._pauseBufferNudgeTimer = null;
                if (self.isPaused && self.view === "player" && !self._pauseBufferBusy) {
                    self.startPausedBufferFill();
                }
            }, 650);
            return;
        }
        if (this._pauseBufferBusy) return;
        var localOrig = (isFinite(v.currentTime) && v.currentTime >= 0) ? v.currentTime : 0;
        var displayOrig = (this.directSeekOffset || 0) + localOrig;
        var durLocal = (isFinite(v.duration) && v.duration > 0) ? v.duration : 0;
        if (!(durLocal > localOrig + 8)) return;

        var painted = false;
        try {
            var vw = v.videoWidth || 0;
            var vh = v.videoHeight || 0;
            if (vw > 0 && vh > 0) {
                var canvas = this.ensurePauseBufferCanvas();
                if (canvas && canvas.getContext) {
                    var ctx = canvas.getContext("2d");
                    if (ctx) {
                        ctx.fillStyle = "#000000";
                        ctx.fillRect(0, 0, canvas.width, canvas.height);
                        var scale = Math.min(canvas.width / vw, canvas.height / vh);
                        var dw = vw * scale;
                        var dh = vh * scale;
                        var dx = (canvas.width - dw) / 2;
                        var dy = (canvas.height - dh) / 2;
                        ctx.drawImage(v, dx, dy, dw, dh);
                        canvas.style.display = "block";
                        painted = true;
                    }
                }
            }
        } catch (ec) {
            if (this._pauseBufferCanvas) this._pauseBufferCanvas.style.display = "none";
        }
        if (!painted) {
            if (this._pauseBufferNudgeTimer) clearTimeout(this._pauseBufferNudgeTimer);
            this._pauseBufferNudgeTimer = setTimeout(function() {
                self._pauseBufferNudgeTimer = null;
                if (self.isPaused && self.view === "player" && self.isPlaying && !self._pauseBufferBusy && self.videoEl && !self.videoEl.error) {
                    self.startPausedBufferFill();
                }
            }, 650);
            return;
        }

        this._pauseBufferBusy = true;
        this._pauseBufferRestoring = false;
        this._pauseBufferPos = localOrig;
        this._pauseBufferDisplayPos = displayOrig;
        this._pauseBufferWasMuted = !!v.muted;
        this._pauseBufferForcedMute = true;
        try { v.muted = true; } catch (em) {}
        this._pauseBufferLastEnd = this.findContiguousBufferEnd(v, localOrig);
        this._pauseBufferLastGrowTs = (new Date()).getTime();
        this.updateVodTimeDisplay(displayOrig);

        function tick() {
            if (!self._pauseBufferBusy || !self.isPaused || self.view !== "player" || !self.videoEl) return;
            if (self._progressDragging) {
                self._pauseBufferTimer = setTimeout(tick, 900);
                return;
            }
            var vid = self.videoEl;
            var durL = (isFinite(vid.duration) && vid.duration > 0) ? vid.duration : durLocal;
            var origL = self._pauseBufferPos;
            var bufEnd = self.findContiguousBufferEnd(vid, origL);
            var now = (new Date()).getTime();
            if (bufEnd > self._pauseBufferLastEnd + 0.5) {
                self._pauseBufferLastEnd = bufEnd;
                self._pauseBufferLastGrowTs = now;
            }
            self.updateVodTimeDisplay(self._pauseBufferDisplayPos);
            var maxTarget = Math.min(durL - 3, origL + (self._pauseBufferMaxAhead || 180));
            if (bufEnd >= maxTarget || (now - self._pauseBufferLastGrowTs) > 15000) {
                self.stopPausedBufferFill(true);
                return;
            }
            var curV = isFinite(vid.currentTime) ? vid.currentTime : origL;
            var probeTarget = Math.min(maxTarget - 1, bufEnd - 4.5);
            if (probeTarget > curV + 1.5 && probeTarget < bufEnd - 1.5 && probeTarget > origL + 1.0) {
                try { vid.currentTime = probeTarget; } catch (es2) {}
            }
            self._pauseBufferTimer = setTimeout(tick, 1100);
        }
        if (this._pauseBufferTimer) clearTimeout(this._pauseBufferTimer);
        this._pauseBufferTimer = setTimeout(tick, 450);
    },

    stopPausedBufferFill: function(restorePos, onReady) {
        if (this._pauseBufferTimer) {
            clearTimeout(this._pauseBufferTimer);
            this._pauseBufferTimer = null;
        }
        if (this._pauseBufferNudgeTimer) {
            clearTimeout(this._pauseBufferNudgeTimer);
            this._pauseBufferNudgeTimer = null;
        }
        if (this._pauseBufferRestoreTimer) {
            clearTimeout(this._pauseBufferRestoreTimer);
            this._pauseBufferRestoreTimer = null;
        }
        var v = this.videoEl;
        var canvas = this._pauseBufferCanvas;
        var origLocal = this._pauseBufferPos;
        var wasBusy = !!this._pauseBufferBusy;
        var wasMuted = !!this._pauseBufferWasMuted;
        var forcedMute = !!this._pauseBufferForcedMute;
        if (!wasBusy) {
            if (canvas) canvas.style.display = "none";
            this._pauseBufferPos = null;
            this._pauseBufferDisplayPos = null;
            this._pauseBufferRestoring = false;
            this._pauseBufferForcedMute = false;
            if (typeof onReady === "function") onReady();
            return;
        }
        var self = this;
        function finishStop() {
            if (self._pauseBufferRestoreTimer) {
                clearTimeout(self._pauseBufferRestoreTimer);
                self._pauseBufferRestoreTimer = null;
            }
            self._pauseBufferBusy = false;
            self._pauseBufferRestoring = false;
            self._pauseBufferPos = null;
            self._pauseBufferDisplayPos = null;
            if (v && self._pauseBufferForcedMute) {
                try { v.muted = wasMuted; } catch (em2) {}
            }
            self._pauseBufferForcedMute = false;
            if (canvas) canvas.style.display = "none";
            if (!self.isLiveChannel() && self.view === "player") {
                self.updateVodTimeDisplay();
            }
            if (typeof onReady === "function") onReady();
        }
        if (restorePos && v && origLocal !== null && isFinite(origLocal)) {
            var curV = isFinite(v.currentTime) ? v.currentTime : origLocal;
            if (Math.abs(curV - origLocal) <= 0.4) {
                finishStop();
                return;
            }
            this._pauseBufferRestoring = true;
            var done = false;
            var onSeekedBack = function() {
                if (done) return;
                done = true;
                try { v.removeEventListener("seeked", onSeekedBack); } catch (er) {}
                finishStop();
            };
            try { v.addEventListener("seeked", onSeekedBack); } catch (ea) {}
            this._pauseBufferRestoreTimer = setTimeout(function() {
                self._pauseBufferRestoreTimer = null;
                onSeekedBack();
            }, 350);
            try {
                v.currentTime = origLocal;
            } catch (es3) {
                if (forcedMute) try { v.muted = wasMuted; } catch (em3) {}
                onSeekedBack();
            }
            return;
        }
        finishStop();
    },

    togglePlayPause: function() {
        if (!this.videoEl) return;
        if (this.vodErrorOpen && !this.castMode) {
            this.retryVodError();
            return;
        }
        if (this.castErrorOpen && this.castMode) {
            this.retryCastError();
            return;
        }
        if (!this.castMode && (this.streamEnded || this.videoEl.ended)) {
            this.reconnectLiveStream(true);
            return;
        }
        if (!this.isPaused && this.videoEl.paused && !this.videoEl.ended && !this.hasStartedPlaying && !this._vodPrebufPending && !this.castMode) {
            this.setOsdPlayState(false);
            this._playVideoSafe(this.videoEl);
            this.showOsd();
            this.pushRemoteHeartbeat(true);
            return;
        }
        if (this.isPaused) {
            this.isPaused = false;
            var livePauseDur = (this.isLiveChannel() && !this.castMode && this._livePauseStartedAt)
                ? ((new Date()).getTime() - this._livePauseStartedAt)
                : 0;
            this._livePauseStartedAt = 0;
            if (livePauseDur >= 20000) {
                this._liveResumedLongPauseTs = (new Date()).getTime();
            }
            this.setOsdPlayState(false);
            var self = this;
            this.stopPausedBufferFill(true, function() {
                if (self.view === "player" && !self.isPaused && self.videoEl) {
                    try { self.videoEl.play(); } catch (e1) {}
                }
            });
        } else {
            try { this.videoEl.pause(); } catch (e2) {}
            this.isPaused = true;
            if (this.isLiveChannel() && !this.castMode) {
                this._livePauseStartedAt = (new Date()).getTime();
                this._liveResumedLongPauseTs = 0;
            }
            this.setOsdPlayState(true);
            this.startPausedBufferFill();
        }
        if (this.castMode) {
            this.xhrPost(PROXY_URL + "/playpause", {});
        }
        this.showOsd();
        this.pushRemoteHeartbeat(true);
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
            btn.title = paused ? "Reproduzir" : "Pausar";
            var use = btn.getElementsByTagName("use")[0];
            if (use) use.setAttribute("xlink:href", paused ? "#i-play" : "#i-pause");
        }
    },

    applyCastSeek: function(targetSec) {
        if (this.view !== "player" || !this.castMode) return;
        if (this.castRetryTimer) {
            clearTimeout(this.castRetryTimer);
            this.castRetryTimer = null;
        }
        this.endNativeSeekDisplay();
        this.castSeekOffset = Math.max(0, Math.round(targetSec || 0));
        this.castRetryCount = 0;
        this.castLastRecoverTs = 0;
        this.castLastPosition = this.castSeekOffset;
        this.pendingSeekTarget = null;
        var seekUrl = appendDeviceParam(PROXY_URL + "/cast_stream.ts?start=" + this.castSeekOffset);
        this.openPlayer(this.currentStreamBadge, this.currentStreamTitle, seekUrl, this.currentChannelMeta, false);
    },

    findBufferedSeekRange: function(v, targetSec) {
        if (!v || !v.buffered || !v.buffered.length || !(v.readyState >= 1)) return null;
        var offset = this.castMode ? (this.castSeekOffset || 0) : (this.directSeekOffset || 0);
        if (targetSec < offset - 0.5) return null;
        var localTarget = Math.max(0, targetSec - offset);
        var ranges = [];
        try {
            var br = v.buffered;
            for (var i = 0; i < br.length; i++) {
                var bs = br.start(i) || 0;
                var be = br.end(i) || 0;
                if (!isFinite(bs) || !isFinite(be) || be <= bs + 0.05) continue;
                ranges.push([bs, be]);
            }
        } catch (e) {}
        if (!ranges.length) return null;
        ranges.sort(function(a, b) { return a[0] - b[0]; });
        var gapTol = 0.6;
        var merged = [];
        for (var ri = 0; ri < ranges.length; ri++) {
            var rg = ranges[ri];
            if (!merged.length) {
                merged.push([rg[0], rg[1]]);
            } else {
                var last = merged[merged.length - 1];
                if (rg[0] <= last[1] + gapTol) {
                    if (rg[1] > last[1]) last[1] = rg[1];
                } else {
                    merged.push([rg[0], rg[1]]);
                }
            }
        }
        for (var mi = 0; mi < merged.length; mi++) {
            var ms = merged[mi][0];
            var me = merged[mi][1];
            if ((me - ms) <= 0.35) continue;
            if (localTarget >= ms - 0.5 && localTarget <= me + 0.25) {
                var maxLocal = Math.max(ms, me - 0.25);
                var localPos = Math.max(ms, Math.min(maxLocal, localTarget));
                var skOk = false;
                try {
                    var sk = v.seekable;
                    if (sk && sk.length) {
                        for (var si = 0; si < sk.length; si++) {
                            if (localPos >= (sk.start(si) || 0) - 0.1 && localPos <= (sk.end(si) || 0) + 0.1) {
                                skOk = true;
                                break;
                            }
                        }
                    }
                } catch (esk) {}
                if (skOk) {
                    return { localPos: localPos, timelinePos: offset + localPos };
                }
            }
        }
        return null;
    },

    seekTo: function(targetSec, immediate, statusLabel) {
        if (!this.videoEl || this.isLiveChannel()) return;
        var totalDur = this.getTotalSeekDuration();
        var target = Math.max(0, Math.round(Number(targetSec) || 0));
        if (totalDur > 5) {
            target = Math.min(Math.floor(totalDur - 3), target);
            if (target < 0) target = 0;
        }
        var label = statusLabel || ("IR PARA " + this.fmtTime(target));
        var stEl = document.getElementById("osdState");
        if (stEl) stEl.innerHTML = label;
        this.stopPausedBufferFill(false);
        var bufSeek = this.findBufferedSeekRange(this.videoEl, target);
        if (bufSeek) {
            if (this.seekDebounceTimer) {
                clearTimeout(this.seekDebounceTimer);
                this.seekDebounceTimer = null;
            }
            if (this.directSeekTimer) {
                clearTimeout(this.directSeekTimer);
                this.directSeekTimer = null;
            }
            this.pendingSeekTarget = null;
            this.pendingDirectSeek = null;
            this.vodEndedOnce = false;
            this.vodResumeAt = null;
            if (this.castMode) {
                this.castLastPosition = bufSeek.timelinePos;
                this._castLastRawTime = bufSeek.localPos;
                this._castLastProgressTs = (new Date()).getTime();
                this.castRetryCount = 0;
            }
            try {
                this.beginNativeSeekDisplay(bufSeek.timelinePos);
                this.videoEl.currentTime = bufSeek.localPos;
                if (!this.isPaused && this.videoEl.paused) {
                    var bp = this.videoEl.play();
                    if (bp && bp.catch) bp.catch(function() {});
                }
                this.updateVodTimeDisplay(bufSeek.timelinePos);
                this.showOsd();
                this._kickMsePump();
                return;
            } catch (ebuf) {
                this._nativeSeekInFlight = null;
            }
        }
        if (this.castMode) {
            this.pendingSeekTarget = target;
            this.updateVodTimeDisplay(target);
            this.showOsd();
            if (this.seekDebounceTimer) clearTimeout(this.seekDebounceTimer);
            var selfC = this;
            this.seekDebounceTimer = setTimeout(function() {
                selfC.seekDebounceTimer = null;
                if (selfC.pendingSeekTarget !== null) {
                    selfC.applyCastSeek(selfC.pendingSeekTarget);
                }
            }, immediate ? 40 : 450);
            return;
        }
        this.pendingDirectSeek = target;
        this.vodEndedOnce = false;
        this.vodResumeAt = null;
        this.vodRetryCount = 0;
        this._vodNaturallyEnded = false;
        // Native Range-proxied MP4s expose full seekable duration in HTML5 <video>;
        // seek in-place without tearing down the upstream HTTP stream.
        var canNativeSeek = IS_WEB_PREVIEW || this.isDirectBrowserVodStream(this.currentStreamUrl, this.currentChannelMeta);
        if (canNativeSeek && !this.castMode && !(this.directSeekOffset > 0) && this.videoEl && this.videoEl.seekable && this.videoEl.seekable.length > 0 && isFinite(this.videoEl.duration) && this.videoEl.duration > 30) {
            var skEnd = this.videoEl.seekable.end(this.videoEl.seekable.length - 1);
            if (skEnd >= Math.min(target + 2, this.videoEl.duration - 4) && target >= this.videoEl.seekable.start(0)) {
                if (this.directSeekTimer) {
                    clearTimeout(this.directSeekTimer);
                    this.directSeekTimer = null;
                }
                this.pendingDirectSeek = null;
                try {
                    this.beginNativeSeekDisplay(target);
                    this.videoEl.currentTime = target;
                    if (!this.isPaused && this.videoEl.paused) {
                        var sp = this.videoEl.play();
                        if (sp && sp.catch) sp.catch(function() {});
                    }
                    this.updateVodTimeDisplay(target);
                    this.showOsd();
                    return;
                } catch (esk) {
                    this._nativeSeekInFlight = null;
                }
            }
        }
        this.updateVodTimeDisplay(target);
        this.showOsd();
        if (this.directSeekTimer) clearTimeout(this.directSeekTimer);
        var self = this;
        this.directSeekTimer = setTimeout(function() {
            self.directSeekTimer = null;
            var resolved = self.pendingDirectSeek;
            self.pendingDirectSeek = null;
            if (resolved === null || !self.currentStreamUrl) return;
            self.openPlayer(
                self.currentStreamBadge,
                self.currentStreamTitle,
                self.currentStreamUrl,
                self.currentChannelMeta,
                !!self._disableOffloadForCurrent,
                resolved
            );
        }, immediate ? 40 : 550);
    },

    seekBy: function(deltaSec) {
        if (!this.videoEl) return;
        if (this.isLiveChannel()) {
            this.showEpgOverlay();
            return;
        }
        var basePos = this.castMode
            ? ((this.pendingSeekTarget !== null) ? this.pendingSeekTarget : ((this.castSeekOffset || 0) + (this.videoEl.currentTime || 0)))
            : ((this.pendingDirectSeek !== null) ? this.pendingDirectSeek : this.getVodDisplayPosition());
        var nextT = Math.max(0, Math.round(basePos + deltaSec));
        var dirLbl = (deltaSec >= 0 ? ("AVANCAR +" + deltaSec + "s") : ("VOLTAR " + deltaSec + "s"));
        this.seekTo(nextT, false, dirLbl + " (" + this.fmtTime(nextT) + ")");
    },

    showOsd: function() {
        var osd = document.getElementById("playerOsd");
        if (osd) osd.style.display = "block";
        this.updateOsdFocusUI();
        if (this.isLiveChannel()) {
            this.updateVodBufferDisplay();
        } else {
            this.updateVodTimeDisplay();
        }
        this.syncVolumeUI();
        if (this.osdTimer) clearTimeout(this.osdTimer);
        this.osdTimer = setTimeout(function() {
            var el = document.getElementById("playerOsd");
            if (!el || Main.view !== "player") return;
            if (Main.sideMenuOpen || Main.epgGuideOpen || Main.kbOpen || Main.offlinePromptOpen) return;
            if (Main._progressDragging || Main._volumeDragging || Main._osdHover) {
                Main.showOsd();
                return;
            }
            el.style.display = "none";
        }, 3500);
    },

    osdSeekTargetFromEvent: function(ev) {
        var bar = document.getElementById("osdProgressBar");
        if (!bar || !ev) return null;
        var rect = bar.getBoundingClientRect();
        if (!rect || !(rect.width > 0)) return null;
        var ratio = (ev.clientX - rect.left) / rect.width;
        if (!isFinite(ratio)) return null;
        if (ratio < 0) ratio = 0;
        if (ratio > 1) ratio = 1;
        var total = this.getTotalSeekDuration();
        return {
            ratio: ratio,
            width: rect.width,
            total: total,
            target: total > 0 ? Math.round(ratio * total) : 0
        };
    },

    bindPlayerMouseEvents: function() {
        var self = this;
        var pv = document.getElementById("playerView");
        if (pv && pv.addEventListener) {
            pv.addEventListener("mousemove", function() {
                if (self.view !== "player") return;
                if (self.sideMenuOpen || self.epgGuideOpen || self.kbOpen || self.offlinePromptOpen) return;
                var now = new Date().getTime();
                if ((now - (self._lastMouseOsdTs || 0)) < 140) return;
                self._lastMouseOsdTs = now;
                var wasHidden = !self.isOsdVisible();
                self.showOsd();
                if (wasHidden && self.isLiveChannel()) {
                    self.showEpgOverlay();
                }
            });
            pv.addEventListener("mouseleave", function() {
                self._osdHover = false;
            });
            var wheelOpts = false;
            try {
                var testOpts = Object.defineProperty({}, "passive", { get: function() { return false; } });
                var noopWheel = function() {};
                window.addEventListener("meutv_wheel_test", noopWheel, testOpts);
                window.removeEventListener("meutv_wheel_test", noopWheel, testOpts);
                wheelOpts = { passive: false };
            } catch (ew) {}
            pv.addEventListener("wheel", function(ev) {
                self.onPlayerWheel(ev);
            }, wheelOpts);
        }
        var osd = document.getElementById("playerOsd");
        if (this.videoEl && this.videoEl.addEventListener) {
            this.videoEl.addEventListener("click", function(ev) {
                if (self.view !== "player") return;
                if (self.sideMenuOpen || self.epgGuideOpen || self.kbOpen || self.offlinePromptOpen) return;
                if (ev && ev.stopPropagation) ev.stopPropagation();
                if (self.isOsdVisible()) {
                    if (self.osdTimer) { clearTimeout(self.osdTimer); self.osdTimer = null; }
                    if (osd) osd.style.display = "none";
                } else {
                    self.showOsd();
                    if (self.isLiveChannel()) self.showEpgOverlay();
                }
            });
        }
        if (osd && osd.querySelectorAll) {
            var bars = osd.querySelectorAll(".mc-po-top, .mc-po-bottom");
            for (var bi = 0; bi < bars.length; bi++) {
                bars[bi].addEventListener("mouseenter", function() {
                    self._osdHover = true;
                });
                bars[bi].addEventListener("mouseleave", function() {
                    self._osdHover = false;
                    if (self.view === "player" && self.isOsdVisible()) self.showOsd();
                });
            }
        }
        var bar = document.getElementById("osdProgressBar");
        var tip = document.getElementById("osdProgressTip");
        if (bar && bar.addEventListener) {
            function updateTip(info) {
                if (!tip) return;
                if (!info || self.isLiveChannel() || !(info.total > 0)) {
                    tip.style.display = "none";
                    return;
                }
                tip.innerHTML = self.fmtTime(info.target);
                tip.style.display = "block";
                var tipW = tip.offsetWidth || 38;
                var px = Math.round(info.ratio * info.width - tipW / 2);
                if (px < 0) px = 0;
                if (px > info.width - tipW) px = Math.max(0, info.width - tipW);
                tip.style.left = px + "px";
            }
            bar.addEventListener("mousemove", function(ev) {
                if (self.isLiveChannel()) {
                    if (tip) tip.style.display = "none";
                    return;
                }
                var info = self.osdSeekTargetFromEvent(ev);
                updateTip(info);
            });
            bar.addEventListener("mouseleave", function() {
                if (tip && !self._progressDragging) tip.style.display = "none";
            });
            bar.addEventListener("mousedown", function(ev) {
                if (ev.button && ev.button !== 0) return;
                if (self.isLiveChannel()) return;
                ev.preventDefault();
                ev.stopPropagation();
                var info = self.osdSeekTargetFromEvent(ev);
                if (!info || !(info.total > 0)) {
                    self.showVolToast("Aguardando duração do vídeo...");
                    if (self.currentChannelMeta && !self.castMode) self.fetchMediaDuration(self.currentChannelMeta);
                    return;
                }
                self._progressDragging = true;
                self._dragSeekTarget = info.target;
                updateTip(info);
                self.updateVodTimeDisplay(info.target);
                self.showOsd();
            });
            bar.addEventListener("click", function(ev) {
                ev.stopPropagation();
            });
        }
        if (typeof document !== "undefined" && document.addEventListener) {
            document.addEventListener("mousemove", function(ev) {
                if (!self._progressDragging) return;
                var info = self.osdSeekTargetFromEvent(ev);
                if (!info || !(info.total > 0)) return;
                self._dragSeekTarget = info.target;
                if (tip) {
                    tip.innerHTML = self.fmtTime(info.target);
                    tip.style.display = "block";
                    var tipW = tip.offsetWidth || 38;
                    var px = Math.round(info.ratio * info.width - tipW / 2);
                    if (px < 0) px = 0;
                    if (px > info.width - tipW) px = Math.max(0, info.width - tipW);
                    tip.style.left = px + "px";
                }
                self.updateVodTimeDisplay(info.target);
            });
            document.addEventListener("mouseup", function(ev) {
                if (self._volumeDragging) {
                    self._volumeDragging = false;
                    self.syncVolumeUI();
                    if (self.view === "player") self.showOsd();
                    self.pushRemoteHeartbeat(true);
                }
                if (!self._progressDragging) return;
                self._progressDragging = false;
                if (tip) tip.style.display = "none";
                var info = self.osdSeekTargetFromEvent(ev);
                var target = (info && info.total > 0) ? info.target : self._dragSeekTarget;
                self._dragSeekTarget = null;
                if (typeof target === "number" && isFinite(target)) {
                    self.seekTo(target, true);
                }
            });
        }
    },

    onPlayerWheel: function(ev) {
        if (!ev || this.view !== "player") return;
        if (this.kbOpen || this.offlinePromptOpen || this.epgGuideOpen) return;
        if (!this.isSeriesEpisode(this.currentChannelMeta)) return;
        var dy = (typeof ev.deltaY === "number") ? ev.deltaY : (-(ev.wheelDelta || 0));
        if (!dy || !isFinite(dy)) return;
        if (this.sideMenuOpen) {
            var openSec = this.getActiveTraySection();
            if (!openSec || openSec.kind !== "series_eps") return;
        }
        if (typeof ev.preventDefault === "function") ev.preventDefault();
        var now = new Date().getTime();
        var dir = dy > 0 ? 1 : -1;
        if ((now - (this._playerWheelTs || 0)) > 450 || dir !== this._playerWheelSign) {
            this._playerWheelAccum = 0;
            this._playerWheelSign = dir;
        }
        this._playerWheelTs = now;
        this._playerWheelAccum = (this._playerWheelAccum || 0) + Math.abs(dy);
        if (this._playerWheelAccum < 45) return;
        this._playerWheelAccum = 0;
        if (now < (this._playerWheelCooldownUntil || 0)) return;
        this._playerWheelCooldownUntil = now + 140;
        if (this.sideMenuOpen) {
            var list = this.getSideItems();
            if (!list || !list.length) return;
            if (this.sideMenuIdx === 0 && dir < 0) {
                if ((now - (this._playerWheelHitTopTs || 0)) >= 260) {
                    this.closeSideMenu();
                } else {
                    this.resetSideMenuTimer();
                }
                return;
            }
            var nextIdx = this.sideMenuIdx + dir;
            if (nextIdx < 0) nextIdx = 0;
            if (nextIdx > list.length - 1) nextIdx = list.length - 1;
            if (nextIdx === 0 && this.sideMenuIdx > 0) {
                this._playerWheelHitTopTs = now;
            }
            if (nextIdx !== this.sideMenuIdx) {
                this.trayFocusArea = "cards";
                this.sideMenuIdx = nextIdx;
                this.renderSideMenu();
            }
            this.resetSideMenuTimer();
            return;
        }
        this.openSeriesEpisodesTray();
    },

    openSeriesEpisodesTray: function() {
        if (this.view !== "player" || !this.isSeriesEpisode(this.currentChannelMeta)) return;
        var self = this;
        var meta = this.currentChannelMeta;
        var attempts = 0;
        var requested = !!this.seriesLoading;
        function openTrayNow() {
            self.openSideMenu();
            if (!self.traySections) return;
            for (var i = 0; i < self.traySections.length; i++) {
                if (self.traySections[i].kind === "series_eps") {
                    if (self.traySectionIdx !== i) self.selectTraySection(i, true);
                    break;
                }
            }
        }
        function tryOpen() {
            if (self.view !== "player" || self.currentChannelMeta !== meta) return;
            if (self.seriesEpisodes && self.seriesEpisodes.length > 0) {
                openTrayNow();
                return;
            }
            if (self.seriesLoading && attempts < 40) {
                attempts++;
                setTimeout(tryOpen, 150);
                return;
            }
            if (!requested) {
                requested = true;
                self.showVolToast("Carregando episódios...");
                self.ensureSeriesEpisodes(meta, function(eps) {
                    if (self.view !== "player" || self.currentChannelMeta !== meta) return;
                    if (!eps || !eps.length) {
                        self.showVolToast("Lista de episódios indisponível");
                        return;
                    }
                    tryOpen();
                });
                return;
            }
            self.showVolToast("Lista de episódios indisponível");
        }
        tryOpen();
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
        this.fitTizenViewport();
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
        this.fitTizenViewport();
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
        var hasCurrentList = !!(this.items && this.items.length > 0);
        var sq = this.traySearchQuery || "";
        var searchLabel = sq ? ("Buscar: " + (sq.length > 14 ? (sq.substring(0, 12) + "..") : sq)) : "Buscar";
        var secs = [];
        if (this.castMode) {
            secs.push({ id: "related", label: "Recomendados", kind: "related", query: "" });
            secs.push({ id: "feed", label: "Para Voce", kind: "feed", query: "" });
            secs.push({ id: "yt_tray_search", label: searchLabel, kind: "yt_tray_search", query: sq });
            if (hasCurrentList && this.activeTab === 0) {
                secs.push({ id: "results", label: "Lista Atual", kind: "results", query: "" });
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
            if (this.isSeriesEpisode(this.currentChannelMeta) && this.seriesEpisodes && this.seriesEpisodes.length > 0) {
                secs.push({ id: "series_eps", label: "Episódios", kind: "series_eps", query: "" });
            }
            if (this.currentChannelMeta && this.currentChannelMeta.source !== "files") {
                var srvCount = (this.episodeMirrors && this.episodeMirrors.length > 1) ? this.episodeMirrors.length : 0;
                secs.push({ id: "providers", label: srvCount ? ("Servidores (" + srvCount + ")") : "Servidores", kind: "providers", query: "" });
            }
            if (hasCurrentList) {
                var rawLbl = (this.activeTab === 2) ? "Arquivos PC" : (this.iptvListTitle || "Lista Atual");
                var lbl = rawLbl.length > 18 ? (rawLbl.substring(0, 16) + "..") : rawLbl;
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
            return (this.activeTab === 0 && this.items) ? this.items : [];
        }
        if (sec.kind === "feed") {
            return this.trayFeedItems || [];
        }
        if (sec.kind === "yt_search" || sec.kind === "yt_tray_search") {
            var yq = sec.query || "";
            return (yq && this.trayQueryCache && this.trayQueryCache[yq]) ? this.trayQueryCache[yq] : [];
        }
        if (sec.kind === "series_eps") {
            return this.seriesEpisodes || [];
        }
        if (sec.kind === "providers") {
            return (this.episodeMirrors && this.episodeMirrors.length > 0)
                ? this.episodeMirrors
                : this.fallbackProviderList();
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

    providerLabel: function(meta, streamUrl) {
        if (meta && meta.provider) return String(meta.provider);
        var u = (meta && meta.url) ? String(meta.url) : "";
        if (!u) {
            var su = String(streamUrl || (meta && meta.streamUrl) || "");
            var m = /[?&]b64=([^&]+)/.exec(su);
            if (m && m[1] && typeof atob === "function") {
                try { u = atob(decodeURIComponent(m[1])); } catch (e) {}
            } else {
                u = su;
            }
        }
        var hm = /^https?:\/\/([^\/:?#]+)/i.exec(u);
        if (!hm || !hm[1]) return "";
        var host = hm[1].toLowerCase().replace(/^\[|\]$/g, "");
        if (/^\d+(?:\.\d+){3}$/.test(host) || host.indexOf(":") !== -1) return host;
        var parts = host.split(".");
        if (parts.length >= 3 && /^(?:www|cdn\d*|cdn-\d+|live|stream\d*|vod\d*|tv|play|app|stmv\d*|video\d*|edge\d*|srv\d*|s\d+)$/.test(parts[0])) {
            return parts[1];
        }
        return parts[0] || host;
    },

    updateOsdMeta: function(meta, qualLabel) {
        var metaEl = document.getElementById("osdMeta");
        if (!metaEl) return;
        var qual = (meta && meta.quality) ? meta.quality : (qualLabel || "");
        var prov = (!this.castMode && meta && meta.source !== "files") ? this.providerLabel(meta, this.currentStreamUrl) : "";
        var mCnt = (prov && this.episodeMirrors && this.episodeMirrors.length > 1) ? (" (" + this.episodeMirrors.length + " serv.)") : "";
        var dur = "";
        if (this.castMode && this.activeCastItem && this.activeCastItem.duration) dur = this.activeCastItem.duration;
        else if (meta && meta.duration) dur = meta.duration;
        var rat = (meta && meta.rating > 0) ? ("\u2605 " + meta.rating) : "";
        var html = this.esc(qual || "AUTO");
        if (prov) {
            html += " \u2022 " + '<span class="mc-po-prov">' + this.esc(prov + mCnt) + "</span>";
        }
        if (dur) html += " \u2022 " + this.esc(dur);
        if (rat) html += " \u2022 " + this.esc(rat);
        metaEl.innerHTML = html;
    },

    mapMirrorsResponse: function(list, curMeta, curStreamUrl) {
        var mapped = this.mapIptvArray(list || []);
        var curId = (curMeta && curMeta.id) ? String(curMeta.id) : "";
        var curUrl = (curMeta && curMeta.url) ? String(curMeta.url) : "";
        for (var i = 0; i < mapped.length; i++) {
            var raw = (list || [])[i] || {};
            mapped[i].url = raw.url || mapped[i].url || "";
            mapped[i].host = raw.host || "";
            mapped[i].provider = raw.provider || this.providerLabel(mapped[i], mapped[i].streamUrl);
            mapped[i].isCurrent = !!(raw.isCurrent || (curId && mapped[i].id === curId) || (curUrl && mapped[i].url === curUrl) || (curStreamUrl && mapped[i].streamUrl === curStreamUrl));
            mapped[i]._isMirror = true;
            if (raw.duration && !mapped[i].duration) mapped[i].duration = raw.duration;
            if (raw.rating && !mapped[i].rating) mapped[i].rating = raw.rating;
        }
        return mapped;
    },

    fallbackProviderList: function() {
        var meta = this.currentChannelMeta;
        if (!meta || meta.source === "files") return [];
        var copy = {};
        for (var k in meta) {
            if (Object.prototype.hasOwnProperty.call(meta, k)) copy[k] = meta[k];
        }
        copy.streamUrl = copy.streamUrl || this.currentStreamUrl || "";
        copy.provider = copy.provider || this.providerLabel(copy, copy.streamUrl);
        copy.isCurrent = true;
        copy._isMirror = true;
        return [copy];
    },

    fetchEpisodeMirrors: function(meta, force) {
        if (!meta || meta.source === "files" || this.castMode) return;
        if (!force && this._mirrorsLoaded) return;
        var qs = [];
        var mTitle = meta.title || meta.name || "";
        if (mTitle) qs.push("title=" + encodeURIComponent(mTitle));
        if (meta.id) qs.push("id=" + encodeURIComponent(meta.id));
        if (meta.url) qs.push("url=" + encodeURIComponent(meta.url));
        var su = String(this.currentStreamUrl || meta.streamUrl || "");
        var bm = /[?&]b64=([^&]+)/.exec(su);
        if (!meta.url && bm && bm[1]) qs.push("b64=" + bm[1]);
        var mk = (meta.kind === "direct_ts") ? (meta.isVod ? "vod" : "live") : (meta.kind || "");
        if (mk) qs.push("kind=" + encodeURIComponent(mk));
        if (!qs.length) return;

        var seq = ++this._mirrorsFetchSeq;
        var self = this;
        this.xhrGet(PROXY_URL + "/api/iptv/mirrors?" + qs.join("&") + "&_t=" + (new Date().getTime()), function(st, txt) {
            if (seq !== self._mirrorsFetchSeq || self.view !== "player" || self.castMode) return;
            self._mirrorsLoaded = true;
            if (st !== 200) return;
            try {
                var data = JSON.parse(txt);
                var mapped = self.mapMirrorsResponse(data.mirrors || [], self.currentChannelMeta, self.currentStreamUrl);
                if (mapped.length > 0) {
                    var hasCur = false;
                    for (var hi = 0; hi < mapped.length; hi++) {
                        if (mapped[hi].isCurrent) { hasCur = true; break; }
                    }
                    if (!hasCur && self.currentChannelMeta) {
                        mapped.unshift(self.fallbackProviderList()[0]);
                    }
                    self.episodeMirrors = mapped;
                } else {
                    self.episodeMirrors = self.fallbackProviderList();
                }
                if (self.sideMenuOpen) {
                    var activeSec = self.getActiveTraySection();
                    var activeId = activeSec ? activeSec.id : "";
                    self.buildTraySections(activeId);
                    if (activeSec && activeSec.kind === "providers") {
                        var updList = self.getSideItems();
                        for (var ui = 0; ui < updList.length; ui++) {
                            if (updList[ui] && updList[ui].isCurrent) { self.sideMenuIdx = ui; break; }
                        }
                    }
                    self.renderSideMenu();
                }
            } catch (e) {}
        });
    },

    openProvidersTray: function() {
        if (this.view !== "player" || this.castMode) return;
        if (!this.currentChannelMeta || this.currentChannelMeta.source === "files") return;
        var self = this;
        function pickTab() {
            if (!self.traySections) return;
            for (var i = 0; i < self.traySections.length; i++) {
                if (self.traySections[i].kind === "providers") {
                    if (self.traySectionIdx !== i) self.selectTraySection(i, true);
                    else self.setTrayMode("cards");
                    break;
                }
            }
        }
        if (!this.sideMenuOpen) {
            this.openSideMenu();
        }
        pickTab();
    },

    setTrayMode: function(mode) {
        var next = (mode === "sections") ? "sections" : "cards";
        this.trayFocusArea = next;
        if (this.sideMenuOpen) this.renderSideMenu();
        this.resetSideMenuTimer();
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

        if (sec.kind === "series_eps" && this.seriesEpisodes && this.seriesEpisodes.length > 0) {
            var epIdx = this.findSeriesEpisodeIndex(this.seriesEpisodes, this.currentChannelMeta);
            if (epIdx >= 0) this.sideMenuIdx = epIdx;
        }
        if (sec.kind === "providers") {
            var mList = this.getSideItems();
            for (var mi = 0; mi < mList.length; mi++) {
                if (mList[mi] && mList[mi].isCurrent) { this.sideMenuIdx = mi; break; }
            }
            this.renderSideMenu();
            if (dropToCards) this.setTrayMode("cards");
            this.resetSideMenuTimer();
            if (!this._mirrorsLoaded && this.currentChannelMeta && !this.castMode) {
                this.fetchEpisodeMirrors(this.currentChannelMeta, true);
            }
            return;
        }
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
        this._playerWheelHitTopTs = (new Date()).getTime();
        this.trayFocusArea = "cards";
        this.trayLoading = false;
        this.trayRowOffset = 0;
        this.traySectionIdx = 0;
        this.traySections = [];
        var hasSeriesEps = this.isSeriesEpisode(this.currentChannelMeta) && !!(this.seriesEpisodes && this.seriesEpisodes.length > 0);
        var hasCurrentList = !!(this.items && this.items.length > 0);
        var defaultSecId = this.castMode ? "related" : (hasSeriesEps ? "series_eps" : (hasCurrentList ? "current" : "iptv_fav"));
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
            : Math.min(maxVisibleRows, totalRows);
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

                var inSeriesSec = !!(activeSec && activeSec.kind === "series_eps");
                var disp = this.formatCardDisplay(it, inSeriesSec);
                var pInfo = (!it.isQueue && !it.castVideoId && (inSeriesSec || it.isVod || it.mediaType === "series" || it.mediaType === "movie"))
                    ? this.cardProgressInfo(it, inSeriesSec ? list : null, disp, inSeriesSec)
                    : null;
                if (pInfo) cls += pInfo.cls;
                var badges = "";
                if (isCur) {
                    badges += '<span class="mc-card-badge playing">&#9654; NO AR</span>';
                } else if (it.kind === "cast_video") {
                    badges += '<span class="mc-card-badge yt">YOUTUBE</span>';
                } else if (it.kind === "cast_music") {
                    badges += '<span class="mc-card-badge">MUSICA</span>';
                } else if (it.source === "files") {
                    badges += '<span class="mc-card-badge">ARQUIVO</span>';
                } else if (disp.epBadge) {
                    badges += '<span class="mc-card-badge vod">' + this.esc(disp.epBadge) + '</span>';
                } else if (this.isSeriesEpisode(it)) {
                    badges += '<span class="mc-card-badge vod">SÉRIE</span>';
                } else if (it.isVod) {
                    badges += '<span class="mc-card-badge vod">SOB DEMANDA</span>';
                } else {
                    badges += '<span class="mc-card-badge live">AO VIVO</span>';
                }

                if (pInfo && pInfo.badgeHtml && !isCur) {
                    badges += pInfo.badgeHtml;
                } else if (it.watchLabel) {
                    badges += '<span class="mc-card-badge fav">&#9733; ' + this.esc(it.watchLabel) + '</span>';
                } else if (it.duration) {
                    badges += '<span class="mc-card-badge dur">' + this.esc(it.duration) + '</span>';
                } else if (it.quality && it.quality !== "Auto") {
                    badges += '<span class="mc-card-badge dur">' + this.esc(it.quality) + '</span>';
                }

                var subTxt = it.nowProgram ? ("Agora: " + it.nowProgram) : (pInfo ? pInfo.subText : disp.sub);
                html += '<div class="' + cls + '" onclick="Main.selectSideItem(' + i + ');">' +
                    media + badges +
                    '<div class="mc-card-text">' +
                    '<div class="mc-card-title">' + this.esc(disp.title || "Sem titulo") + '</div>' +
                    '<div class="mc-card-sub">' + this.esc(subTxt) + '</div>' +
                    '</div>' + (pInfo ? pInfo.barHtml : '') + '</div>';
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
        if (sec.kind === "current" || sec.kind === "results") {
            this.cardIdx = idx;
        }
        if (sec.kind === "providers") {
            var curM = this.currentChannelMeta;
            var sameStream = !!(curM && ((chosen.id && curM.id === chosen.id) || (chosen.url && curM.url && chosen.url === curM.url)) && (!chosen.streamUrl || chosen.streamUrl === this.currentStreamUrl));
            if (chosen.isCurrent && sameStream) {
                this.closeSideMenu();
                this.showVolToast("Já reproduzindo em " + ((chosen.provider || this.providerLabel(chosen) || "servidor").toUpperCase()));
                return;
            }
            if (this.view === "player" && !this.castMode && curM && this.isResumableItem(curM) && this.isResumableItem(chosen) && !this.isLiveChannel()) {
                var swCur = Math.round(this.getVodDisplayPosition() || 0);
                if (swCur > 3 && isFinite(swCur)) chosen._switchStartOffset = swCur;
            }
            this.seriesEpisodes = [];
            this.seriesShowTitle = "";
            this.seriesGroup = "";
            this.seriesProvider = "";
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
            } else if (this.items && this.items.length > 1) {
                var prevIdx = (this.cardIdx - 1 + this.items.length) % this.items.length;
                this.playCard(prevIdx, this.playOrigin !== "app");
            }
            return;
        }
        if (this.isSeriesEpisode(this.currentChannelMeta)) {
            this.playSeriesEpisodeByOffset(delta);
            return;
        }
        if (this.items && this.items.length > 1) {
            var nextIdx = (this.cardIdx + delta + this.items.length) % this.items.length;
            this.closeSideMenu();
            this.playCard(nextIdx, this.playOrigin !== "app");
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
        var nextSingleIdx = (this.cardIdx + delta + this.items.length) % this.items.length;
        this.closeSideMenu();
        this.playCard(nextSingleIdx);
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
        this.videoEl.addEventListener("loadedmetadata", function() {
            var vd = self.videoEl ? self.videoEl.duration : 0;
            if (isFinite(vd) && vd > 30 && self.currentChannelMeta && !self.castMode) {
                if (self._durationTimer) {
                    clearTimeout(self._durationTimer);
                    self._durationTimer = null;
                }
                if (!(self.mediaDuration > 0)) {
                    self.mediaDuration = (self.directSeekOffset || 0) + vd;
                    self.mediaDurationUrl = self.currentChannelMeta.url || "";
                }
            }
            if (self.pendingNativeSeek && self.pendingNativeSeek > 0 && self.videoEl && self.view === "player" && !self.castMode) {
                var pns = self.pendingNativeSeek;
                self.beginNativeSeekDisplay(pns);
                try {
                    self.videoEl.currentTime = pns;
                    logToPC("native_seek=" + Math.round(pns));
                } catch (ens) {
                    self._nativeSeekInFlight = null;
                    if (self._nativeSeekClearTimer) {
                        clearTimeout(self._nativeSeekClearTimer);
                        self._nativeSeekClearTimer = null;
                    }
                    self.pendingNativeSeek = null;
                    self.vodResumeAt = pns;
                }
            }
            if (self.isPaused && self.view === "player" && !self.castMode && !self.isLiveChannel() && !self._pauseBufferBusy) {
                self.startPausedBufferFill();
            }
            self.updateVodTimeDisplay();
        });
        this.videoEl.addEventListener("durationchange", function() {
            self.updateVodTimeDisplay();
        });
        this.videoEl.addEventListener("loadeddata", function() {
            if (self.isPaused && self.view === "player" && !self.castMode && !self.isLiveChannel() && !self._pauseBufferBusy) {
                self.startPausedBufferFill();
            }
            self.updateVodTimeDisplay();
        });
        this.videoEl.addEventListener("progress", function() {
            if (!self.isLiveChannel()) self.updateVodTimeDisplay();
        });
        this.videoEl.addEventListener("seeking", function() {
            if (!self._pauseBufferBusy) self.updateVodTimeDisplay();
        });
        this.videoEl.addEventListener("seeked", function() {
            if (self._nativeSeekInFlight !== null) {
                self.endNativeSeekDisplay();
            } else if (self.pendingNativeSeek !== null) {
                self.pendingNativeSeek = null;
            }
            if (!self._pauseBufferBusy) self.updateVodTimeDisplay();
            var canAutoResumeSeek = IS_WEB_PREVIEW || self.isDirectBrowserVodStream(self.currentStreamUrl, self.currentChannelMeta);
            if (canAutoResumeSeek && !self.castMode && !self.isPaused && self.isPlaying && self.view === "player" &&
                !self._pauseBufferBusy && !self._vodPrebufPending && self.videoEl && self.videoEl.paused && !self.videoEl.ended) {
                self._playVideoSafe(self.videoEl, self._vodPrebufToken);
            }
        });
        this.videoEl.addEventListener("emptied", function() {
            self._vodBufferSig = null;
            self.updateVodBufferDisplay();
        });
        this.videoEl.addEventListener("pause", function() {
            if (self._resettingVideo || self.castMode || self.isLiveChannel()) return;
            if (self.isPaused && !self._pauseBufferBusy && self.view === "player") {
                self.startPausedBufferFill();
            }
        });
        this.videoEl.addEventListener("canplay", function() {
            logToPC("video_canplay");
            self.lastPlaybackProgressTs = (new Date()).getTime();
            self._clearOffloadWatchdog();
            self._clearStallWaitTimer();
            if (!self.isLiveChannel()) self.updateVodTimeDisplay();
            if (!self.isPaused && self.isPlaying && self.view === "player" &&
                !self._pauseBufferBusy && !self._vodPrebufPending && self.videoEl && self.videoEl.paused &&
                !self.videoEl.ended && !self.videoEl.seeking) {
                self._playVideoSafe(self.videoEl, self._vodPrebufToken);
            }
            if (!self._vodPrebufPending && (self.hasStartedPlaying || (self.videoEl && (self.videoEl.currentTime || 0) > 0.2))) {
                self.hideLoadingPanel();
            } else if (!self._vodPrebufPending) {
                var stCan = document.getElementById("loadState");
                if (stCan) stCan.innerHTML = "INICIANDO VIDEO...";
            }
        });
        this.videoEl.addEventListener("playing", function() {
            logToPC("video_playing");
            self.lastPlaybackProgressTs = (new Date()).getTime();
            self._vodPrebufPending = false;
            self._clearOffloadWatchdog();
            self._clearStallWaitTimer();
            if (self._pauseBufferBusy && !self._pauseBufferRestoring) {
                self.stopPausedBufferFill(true);
            }
            self._liveSessionStarted = true;
            var firstStart = !self.hasStartedPlaying;
            self.hasStartedPlaying = true;
            self.streamEnded = false;
            self.isPaused = false;
            self._vodNaturallyEnded = false;
            self._syncWebAudioNightState();
            self.hideLoadingPanel();
            document.getElementById("osdState").innerHTML = "REPRODUZINDO";
            if (firstStart && !self.sideMenuOpen && !self.epgGuideOpen && !self.offlinePromptOpen) {
                self.showOsd();
            }
        });
        function trackOffloadChronicStall(isStalledEvent) {
            if (!self._offloadActive || self._offloadForcingProxy || !self.hasStartedPlaying || self.isPaused) return false;
            var now = (new Date()).getTime();
            if (!self.playStartTs || (now - self.playStartTs) <= 4000) return false;
            if (!self._liveStallTimes) self._liveStallTimes = [];
            if (isStalledEvent && self._liveStallTimes.length && (now - self._liveStallTimes[self._liveStallTimes.length - 1]) < 2500) {
                return false;
            }
            self._liveStallTimes.push(now);
            var isLive = self.isLiveChannel();
            var limit = isLive ? 3 : 2;
            var cutoff = now - 45000;
            var recent = [];
            for (var li = 0; li < self._liveStallTimes.length; li++) {
                if (self._liveStallTimes[li] >= cutoff) recent.push(self._liveStallTimes[li]);
            }
            self._liveStallTimes = recent;
            if (recent.length >= limit && !self._stallReconnectPending) {
                self._stallReconnectPending = true;
                self._handleOffloadDirectError(isLive ? "live_chronic_stall" : "vod_chronic_stall");
                setTimeout(function() { self._stallReconnectPending = false; }, 4000);
                return true;
            }
            return false;
        }
        this.videoEl.addEventListener("stalled", function() {
            logToPC("video_stalled");
            if (self.serverReconnecting) return;
            if (self._mseSession && self._mseSession.streamDropped) self._kickMsePump();
            if (trackOffloadChronicStall(true)) return;
            if (self.isPlaying && !self.isPaused) {
                document.getElementById("osdState").innerHTML = "AGUARDANDO DADOS...";
            }
        });
        this.videoEl.addEventListener("waiting", function() {
            if (self.serverReconnecting || self._resettingVideo) return;
            if (self._mseSession && self._mseSession.streamDropped) self._kickMsePump();
            document.getElementById("osdState").innerHTML = "BUFFERING...";
            if (self.hasStartedPlaying && !self.isPaused) {
                if (!self._liveStallSince) self._liveStallSince = (new Date()).getTime();
                if (self._stallWaitTimer) return;
                self._stallWaitTimer = setTimeout(function() {
                    self._stallWaitTimer = null;
                    if (self.view !== "player" || self.serverReconnecting || self.isPaused || !self.hasStartedPlaying) return;
                    var v = self.videoEl;
                    if (!v || v.paused || v.ended || (v.readyState || 0) >= 3) return;
                    self.stallCount++;
                    if (trackOffloadChronicStall(false)) return;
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
                }, 800);
            }
        });
        this.videoEl.addEventListener("error", function() {
            if (self.serverReconnecting || self._resettingVideo) return;
            var code = self.videoEl.error ? self.videoEl.error.code : "?";
            logToPC("video_err=" + code);
            if (self.castMode) {
                if (!self.isPlaying) return;
                self.streamEnded = false;
                self.recoverCastStream("error_" + code, false, false);
                return;
            }
            if (self._offloadActive && !self._offloadForcingProxy) {
                logToPC("offload_direct_error code=" + code);
                self._handleOffloadDirectError("video_error_" + code);
                return;
            }
            if (self.isPlaying && self.currentStreamUrl && self.isResumableItem(self.currentChannelMeta)) {
                self.handleVodPlaybackFailure("ERRO NO STREAM (" + code + ")", code);
                return;
            }
            if (!self.castMode && self.isPlaying && self.currentStreamUrl && (self.hasStartedPlaying || self.liveRetryCount > 0)) {
                if (self._maybeReconnectAfterLongLivePause()) return;
                if (!self.proxyOnline || self.pollFailCount >= 2) {
                    self.enterServerReconnect();
                    return;
                }
                if (self.handleLiveInterruption("Erro de reproducao (" + code + ").")) return;
                if (!self.playFallback()) self.showOfflinePrompt("Sinal interrompido (" + code + ").");
                return;
            }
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
            if (self._pauseBufferBusy) {
                if (!self.isLiveChannel() && !self._progressDragging) {
                    self.updateVodTimeDisplay();
                }
                return;
            }
            var rawCur = self.videoEl.currentTime || 0;
            if (isFinite(rawCur) && rawCur !== self.lastPlaybackTime) {
                self.lastPlaybackTime = rawCur;
                self.lastPlaybackProgressTs = new Date().getTime();
            }
            var curBase = self.castMode ? (self.castSeekOffset || 0) : (self.directSeekOffset || 0);
            var cur = curBase + rawCur;
            if (self.castMode && isFinite(cur) && cur > 0.5) self.castLastPosition = cur;
            if (self.pendingNativeSeek && rawCur < 1) cur = self.pendingNativeSeek;
            if (rawCur > 0.2 && !self.pendingNativeSeek && !self.offlinePromptOpen) {
                self._liveSessionStarted = true;
                self.hasStartedPlaying = true;
                self.hideLoadingPanel();
            }
            if (rawCur >= 10) {
                self.vodRetryCount = 0;
            }
            if (rawCur >= 18) {
                self.liveRetryCount = 0;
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
                if ((nowMs - (self.lastResumeSaveTs || 0)) >= 4500) {
                    self.lastResumeSaveTs = nowMs;
                    self.saveResumePosition(false);
                }
            }
            if (!self._progressDragging) {
                self.updateVodTimeDisplay(cur);
            }
            self._kickMsePump();
        });
        this.videoEl.addEventListener("ended", function() {
            if (self.streamEnded || self.serverReconnecting || self._resettingVideo) return;
            self.streamEnded = true;
            logToPC("video_ended");
            if (self.castMode) {
                var castDurEnd = self.castDuration || 0;
                var castPosEnd = (self.castSeekOffset || 0) + (isFinite(self.videoEl.currentTime) ? self.videoEl.currentTime : 0);
                var castNatural = false;
                if (castDurEnd > 0) {
                    castNatural = castPosEnd >= castDurEnd - 6;
                } else {
                    var castVD = self.videoEl.duration || 0;
                    castNatural = isFinite(castVD) && castVD > 15 && castPosEnd > 15 && self.videoEl.currentTime >= castVD - 2.5;
                }
                if (castNatural) {
                    self.playNextRecommended();
                } else {
                    self.streamEnded = false;
                    self.hasStartedPlaying = false;
                    self.recoverCastStream("ended_early", false, false);
                }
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
                    var pos = (self.directSeekOffset || 0) + (isFinite(rawEndCur) ? rawEndCur : 0);
                    if (!(pos > 0) || !isFinite(pos)) pos = self.directSeekOffset || 0;
                    var hasKnownDur = (self.mediaDuration > 0);
                    // When ffprobe duration is known, NEVER let a truncated fMP4
                    // chunk (<3s) falsely count as the natural end of the video.
                    var nearNaturalEnd = hasKnownDur
                        ? (pos >= self.mediaDuration - 20)
                        : (isFinite(rawEndDur) && rawEndDur >= 15 && rawEndCur >= 10 && rawEndCur >= rawEndDur - 3);
                    if (nearNaturalEnd) {
                        self._vodNaturallyEnded = true;
                        self.clearResumePosition(self.currentChannelMeta, self.currentStreamUrl, true);
                        self.isPlaying = false;
                        if (self.isSeriesEpisode(self.currentChannelMeta)) {
                            var endedMeta = self.currentChannelMeta;
                            var finishSeries = function() {
                                if (self.currentChannelMeta !== endedMeta || self.view !== "player") return;
                                var adj = self.getAdjacentSeriesEpisode(1);
                                if (adj && adj.episode) {
                                    document.getElementById("osdState").innerHTML = "PRÓXIMO EPISÓDIO...";
                                    self.showLoadingPanel(
                                        self.currentStreamBadge,
                                        adj.episode.title || self.currentStreamTitle,
                                        adj.episode.quality || "AUTO",
                                        "FIM DO EPISÓDIO - INICIANDO PRÓXIMO EM 2s..."
                                    );
                                    self.showOsd();
                                    if (self._autoNextTimer) clearTimeout(self._autoNextTimer);
                                    self._autoNextTimer = setTimeout(function() {
                                        self._autoNextTimer = null;
                                        if (self.view === "player" && self.currentChannelMeta === endedMeta) {
                                            self.playSeriesEpisodeByOffset(1);
                                        }
                                    }, 2000);
                                } else {
                                    document.getElementById("osdState").innerHTML = "FIM DA SÉRIE";
                                    self.showLoadingPanel(
                                        self.currentStreamBadge,
                                        self.currentStreamTitle,
                                        (endedMeta && endedMeta.quality) ? endedMeta.quality : "AUTO",
                                        "ÚLTIMO EPISÓDIO CONCLUÍDO - VOLTAR P/ SAIR"
                                    );
                                    self.showOsd();
                                }
                            };
                            if (self.seriesEpisodes && self.seriesEpisodes.length > 0 && self.findSeriesEpisodeIndex(self.seriesEpisodes, endedMeta) !== -1) {
                                finishSeries();
                            } else {
                                document.getElementById("osdState").innerHTML = "FIM DO EPISÓDIO";
                                self.ensureSeriesEpisodes(endedMeta, finishSeries);
                            }
                            return;
                        }
                        document.getElementById("osdState").innerHTML = "FIM DO FILME";
                        self.showLoadingPanel(
                            self.currentStreamBadge,
                            self.currentStreamTitle,
                            (self.currentChannelMeta && self.currentChannelMeta.quality) ? self.currentChannelMeta.quality : "AUTO",
                            "FIM DO FILME - VOLTAR P/ SAIR | OK: ASSISTIR DE NOVO"
                        );
                        self.showOsd();
                        return;
                    }
                    if ((pos > 3 || self.directSeekOffset > 0) && self.vodRetryCount < 3) {
                        self.vodEndedOnce = true;
                        self.vodRetryCount++;
                        self.vodResumeAt = pos;
                        self.saveResumePosition(true);
                        document.getElementById("osdState").innerHTML = "RETOMANDO...";
                        self.showLoadingPanel(
                            self.currentStreamBadge,
                            self.currentStreamTitle,
                            (self.currentChannelMeta && self.currentChannelMeta.quality) ? self.currentChannelMeta.quality : "AUTO",
                            "RETOMANDO DE " + self.fmtTime(pos) + " (" + self.vodRetryCount + "/3)..."
                        );
                        self.showOsd();
                        if (self.liveRetryTimer) clearTimeout(self.liveRetryTimer);
                        self.liveRetryTimer = setTimeout(function() {
                            self.liveRetryTimer = null;
                            if (self.view === "player" && self.isPlaying && !self.castMode) {
                                self.reconnectLiveStream(false);
                            }
                        }, 1100);
                        return;
                    }
                    if (!self.playFallback()) {
                        self.vodResumeAt = pos;
                        self.saveResumePosition(true);
                        self.showVodError("STREAM INTERROMPIDO EM " + self.fmtTime(pos));
                    }
                    return;
                }
                if (self._maybeReconnectAfterLongLivePause()) return;
                if (!self.proxyOnline || self.pollFailCount >= 2) {
                    self.enterServerReconnect();
                    return;
                }
                if (self.handleLiveInterruption("Transmissao interrompida; tentando reconectar...")) return;
                if (!self.playFallback()) {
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

    getRemoteVolumeState: function() {
        var ap = this.audioPlugin;
        var vol = Math.round((typeof this.swVolume === "number" ? this.swVolume : 1.0) * 100);
        var muted = !!(this.videoEl && this.videoEl.muted);
        if (ap) {
            try {
                if (typeof ap.GetVolume === "function") {
                    var hv = ap.GetVolume();
                    if (typeof hv === "number" && !isNaN(hv) && hv >= 0) vol = Math.round(hv);
                }
                if (typeof ap.GetSystemMute === "function") {
                    muted = !!ap.GetSystemMute();
                }
            } catch (e) {}
        }
        return { volume: vol, muted: muted };
    },

    pushRemoteHeartbeat: function(force) {
        if (!PROXY_URL) return;
        var now = new Date().getTime();
        var activePlay = (this.view === "player" && (this.isPlaying || this.castMode || this.isPaused));
        var meta = this.currentChannelMeta || null;
        var vState = this.getRemoteVolumeState();
        var screenName = (typeof UI !== "undefined" && UI.screen) ? UI.screen : "browse";
        var curTitle = activePlay
            ? (this.currentStreamTitle || (meta && meta.title) || (this.activeCastItem && this.activeCastItem.title) || "")
            : "";
        var posSec = 0;
        var durSec = 0;
        if (activePlay) {
            posSec = Math.max(0, Math.round((this.castMode ? (this.castSeekOffset || 0) : (this.directSeekOffset || 0)) + (this.videoEl ? (this.videoEl.currentTime || 0) : 0)));
            durSec = Math.max(0, Math.round(this.getTotalSeekDuration() || 0));
        }
        var sig = [
            this.view,
            screenName,
            activePlay ? "1" : "0",
            curTitle,
            this.isPaused ? "1" : "0",
            (meta && meta.isFavorite) ? "1" : "0",
            vState.volume,
            vState.muted ? "1" : "0",
            this.castMode ? "1" : "0"
        ].join("|");
        var minGap = activePlay ? 2500 : 8000;
        if (!force && sig === this._lastHeartbeatSig && (now - (this._lastHeartbeatTs || 0)) < minGap) {
            return;
        }
        this._lastHeartbeatTs = now;
        this._lastHeartbeatSig = sig;
        var body = {
            device_id: getDeviceId(),
            client: IS_WEB_PREVIEW ? "web" : "tv",
            view: this.view || "browse",
            screen: screenName,
            is_playing: activePlay
        };
        if (activePlay) {
            var kindStr = "live";
            if (this.castMode) {
                kindStr = (this.activeCastItem && this.activeCastItem.kind === "cast_music") ? "music" : "youtube";
            } else if (meta && meta.source === "files") {
                kindStr = "local";
            } else if (meta && meta.isVod) {
                kindStr = "vod";
            }
            var isLive = (!this.castMode && typeof this.isLiveChannel === "function") ? !!this.isLiveChannel() : false;
            var isSeries = (!this.castMode && meta && typeof this.isSeriesEpisode === "function") ? !!this.isSeriesEpisode(meta) : false;
            body.playing = {
                title: curTitle,
                subtitle: (meta && (meta.nowProgram || meta.group)) || (this.activeCastItem && this.activeCastItem.sub) || "",
                group: (meta && meta.group) || "",
                badge: this.currentStreamBadge || "VIDEO",
                kind: kindStr,
                url: (meta && meta.url) || this.currentStreamUrl || "",
                cid: (meta && meta.id) || "",
                logo: (meta && (meta.fallbackThumb || meta.thumb)) || "",
                quality: (meta && meta.quality) || "",
                paused: !!this.isPaused,
                is_live: isLive,
                is_series: isSeries,
                is_favorite: !!(meta && meta.isFavorite),
                pos_sec: posSec,
                dur_sec: durSec,
                volume: vState.volume,
                muted: vState.muted,
                cast_mode: !!this.castMode,
                offload: !!this._offloadActive
            };
        }
        if (this._offloadLeaseToken) {
            body.lease_token = this._offloadLeaseToken;
        }
        this.xhrPost(PROXY_URL + "/api/device/heartbeat", body);
    },

    canDirectOffloadStream: function(meta, playOffset) {
        if (!IS_WEB_PREVIEW || this.castMode || !meta || meta.source === "files") return false;
        if (this._disableOffloadForCurrent) return false;
        if (playOffset && playOffset > 0) return false;
        var raw = String(meta.url || "");
        if (raw.indexOf("https://") !== 0) return false;
        if (/\.(mp4|m4v|webm)(\?|$)/i.test(raw)) return true;
        if (/\.m3u8(\?|$)/i.test(raw) && this.videoEl && typeof this.videoEl.canPlayType === "function") {
            try {
                if (this.videoEl.canPlayType("application/vnd.apple.mpegurl") ||
                    this.videoEl.canPlayType("application/x-mpegurl")) {
                    return true;
                }
            } catch (e) {}
        }
        return false;
    },

    processRemoteCommands: function(list) {
        if (!list || !list.length) return;
        for (var i = 0; i < list.length; i++) {
            var entry = list[i];
            if (!entry) continue;
            var seq = parseInt(entry.seq || 0, 10) || 0;
            if (seq > 0 && seq <= (this._remoteAckSeq || 0)) continue;
            if (seq > 0) this._remoteAckSeq = seq;
            try {
                this.execRemoteCommand(entry);
            } catch (e) {
                logToPC("remote_cmd_err=" + e);
            }
        }
        this.pushRemoteHeartbeat(true);
    },

    execRemoteCommand: function(entry) {
        var cmd = String(entry.cmd || "").toLowerCase();
        if (!cmd) return;
        if (cmd === "key") {
            var k = String(entry.key || "").toLowerCase();
            if (k === "vol_up") { this.adjustVolume(1); return; }
            if (k === "vol_down") { this.adjustVolume(-1); return; }
            if (k === "mute") { this.toggleMute(); return; }
            if (k === "ch_up" || k === "ch_down") {
                if (this.view === "player") {
                    this.zapRelative(k === "ch_up" ? 1 : -1);
                } else {
                    var chCode = (k === "ch_up")
                        ? ((tvKey && tvKey.KEY_CH_UP) ? tvKey.KEY_CH_UP : 68)
                        : ((tvKey && tvKey.KEY_CH_DOWN) ? tvKey.KEY_CH_DOWN : 65);
                    this.onKeyDown({ keyCode: chCode });
                }
                return;
            }
            if (k === "home") {
                if (this.view === "player") this.stopPlayback(true);
                if (typeof UI !== "undefined" && UI.openHome) UI.openHome();
                return;
            }
            var codeMap = {
                up: (tvKey && tvKey.KEY_UP) ? tvKey.KEY_UP : 38,
                down: (tvKey && tvKey.KEY_DOWN) ? tvKey.KEY_DOWN : 40,
                left: (tvKey && tvKey.KEY_LEFT) ? tvKey.KEY_LEFT : 37,
                right: (tvKey && tvKey.KEY_RIGHT) ? tvKey.KEY_RIGHT : 39,
                ok: (tvKey && tvKey.KEY_ENTER) ? tvKey.KEY_ENTER : 13,
                back: (tvKey && tvKey.KEY_RETURN) ? tvKey.KEY_RETURN : 88,
                red: (tvKey && tvKey.KEY_RED) ? tvKey.KEY_RED : 403,
                green: (tvKey && tvKey.KEY_GREEN) ? tvKey.KEY_GREEN : 404,
                yellow: (tvKey && tvKey.KEY_YELLOW) ? tvKey.KEY_YELLOW : 405,
                blue: (tvKey && tvKey.KEY_BLUE) ? tvKey.KEY_BLUE : 406
            };
            if (codeMap[k]) this.onKeyDown({ keyCode: codeMap[k] });
            return;
        }
        if (cmd === "playpause") {
            if (this.view === "player") this.togglePlayPause();
            return;
        }
        if (cmd === "play") {
            if (this.view === "player" && this.isPaused) this.togglePlayPause();
            return;
        }
        if (cmd === "pause") {
            if (this.view === "player" && !this.isPaused) this.togglePlayPause();
            return;
        }
        if (cmd === "stop") {
            if (this.view === "player") this.stopPlayback(false);
            return;
        }
        if (cmd === "next") {
            if (this.view === "player") this.zapRelative(1);
            return;
        }
        if (cmd === "previous") {
            if (this.view === "player") this.zapRelative(-1);
            return;
        }
        if (cmd === "seek") {
            if (this.view === "player" && this.videoEl) {
                if (typeof entry.pos_sec === "number" && !isNaN(entry.pos_sec)) {
                    this.seekTo(Math.max(0, entry.pos_sec), true, "Avanço remoto");
                } else if (typeof entry.delta_sec === "number" && !isNaN(entry.delta_sec) && entry.delta_sec !== 0) {
                    this.seekBy(entry.delta_sec);
                }
            }
            return;
        }
        if (cmd === "volume") {
            var d = parseInt(entry.delta || 0, 10) || 0;
            if (d !== 0) this.adjustVolume(d > 0 ? 1 : -1);
            return;
        }
        if (cmd === "mute") {
            this.toggleMute();
            return;
        }
        if (cmd === "favorite") {
            if (this.view === "player" && this.isLiveChannel && this.isLiveChannel()) {
                this.toggleChannelFavorite();
            } else {
                this.showVolToast("Favorito disponível no canal ao vivo");
            }
            return;
        }
        if (cmd === "reload") {
            if (typeof window !== "undefined" && window.location && window.location.reload) {
                window.location.reload();
            }
            return;
        }
        if (cmd === "play_iptv" && entry.channel) {
            var mapped = this.mapIptvArray([entry.channel]);
            if (mapped && mapped.length > 0) {
                var chosen = mapped[0];
                if (typeof UI !== "undefined" && UI.rememberIptv && chosen.kind === "direct_ts" && chosen.source !== "files") {
                    UI.rememberIptv(chosen);
                }
                this.playItemObj(chosen);
            }
            return;
        }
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
        var ackQ = (this._remoteAckSeq > 0) ? ("&cmd_ack=" + this._remoteAckSeq) : "";
        this.xhrGet(PROXY_URL + "/status?device=" + encodeURIComponent(getDeviceId()) + ackQ + "&_t=" + (new Date().getTime()), function(st, txt) {
            if (mySeq !== self.pollSeq) return;
            if (st === 200) {
                self.pollFailCount = 0;
                var wasReconnecting = self.serverReconnecting;
                if (!self.proxyOnline) {
                    self.applyProxyUrl(PROXY_URL, false);
                }
                try {
                    var data = JSON.parse(txt);
                    if (data.remote_commands && data.remote_commands.length) {
                        self.processRemoteCommands(data.remote_commands);
                    }
                    if (data.stream_stats) {
                        self.lastProxyStats = data.stream_stats;
                        if (self.view === "player") {
                            self.updateLoadingMetrics(data.stream_stats);
                        }
                    }
                    if (data.iptv_version) {
                        self.onIptvVersionSignal(data.iptv_version, data.iptv_event || "Lista IPTV atualizada!");
                    }
                    if (data.app_version) {
                        self.onAppVersionSignal(data.app_version, data.app_event || "");
                    }
                    if (data.proc_mode) {
                        self.syncServerProcMode(data.proc_mode, data.proc_mode_source || "");
                    }
                    var statusDev = String(data.device_id || "");
                    var castStateMatches = !statusDev || (statusDev === getDeviceId());
                    if (!castStateMatches) {
                        // Status belongs to a different cast device; ignore it.
                    } else {
                        self.lastCastServerStatus = String(data.status || "");
                    }
                    if (castStateMatches && data.status === "extracting" && self.view === "player" && self.castMode) {
                        document.getElementById("osdState").innerHTML = "EXTRAINDO...";
                        document.getElementById("loadState").innerHTML = "EXTRAINDO STREAM DO YOUTUBE...";
                    } else if (castStateMatches && data.status === "error" && self.castMode) {
                        var errNow = (new Date()).getTime();
                        var errRecastRecent = self._castRecastTs && ((errNow - self._castRecastTs) < 10000);
                        var errPlayPending = self.castPlayPending && ((errNow - (self.castPlayPendingTs || 0)) < 10000);
                        if (errPlayPending || errRecastRecent) {
                            // Residue of the previous attempt while a fresh /cast POST is
                            // starting extraction: don't fire a duplicate recast.
                            document.getElementById("osdState").innerHTML = "EXTRAINDO...";
                        } else {
                            document.getElementById("osdState").innerHTML = "ERRO: " + self.esc(data.error || "falha");
                            var loadStErr = document.getElementById("loadState");
                            if (loadStErr) loadStErr.innerHTML = "ERRO: " + self.esc(data.error || "falha");
                            self.showOsd();
                            self.castPlayPending = false;
                            if (self.view === "player" && self.isPlaying && !self.isPaused && !self.castErrorOpen && !self.castRetryTimer) {
                                if (self.castRetryCount >= 12) {
                                    self.showCastError("Falha no YouTube: " + (data.error || "extracao falhou"));
                                } else {
                                    var nowErr = (new Date()).getTime();
                                    if (!self.castLastRecoverTs || (nowErr - self.castLastRecoverTs) > 1200) {
                                        self.castRetryCount++;
                                        self.castLastRecoverTs = nowErr;
                                        if (self.activeCastItem) self.castLastPosition = self.getCastResumePosition();
                                        document.getElementById("osdState").innerHTML = "RECONECTANDO YOUTUBE...";
                                        self.showLoadingPanel("YOUTUBE", self.currentStreamTitle || "YouTube", "AUTO", "RECONECTANDO YOUTUBE (" + self.castRetryCount + "/12)...");
                                        self.showOsd();
                                        var delayErr = Math.min(5000, 500 + self.castRetryCount * 500);
                                        self.castRetryTimer = setTimeout(function() {
                                            self.castRetryTimer = null;
                                            if (self.view === "player" && self.castMode && self.isPlaying && !self.isPaused && !self.castErrorOpen) {
                                                self.restartCastPlayback("server_error", self.castLastPosition);
                                            }
                                        }, delayErr);
                                    }
                                }
                            }
                        }
                    } else if (castStateMatches && (data.status === "ready" || data.status === "playing")) {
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
                                if (self.castRetryTimer) {
                                    clearTimeout(self.castRetryTimer);
                                    self.castRetryTimer = null;
                                }
                                self.activeCastKey = key;
                                self.castMode = true;
                                self.castPlayPending = false;
                                self.playOrigin = "cast";
                                var castResume = (self.castResumeOnOpen && self.castResumeOnOpen > 0.5) ? Math.max(0, Math.floor(self.castResumeOnOpen)) : 0;
                                self.castResumeOnOpen = 0;
                                self._castRecastTs = 0;
                                self.castSeekOffset = castResume;
                                self.castDuration = data.duration || 0;
                                self.castLastPosition = castResume;
                                self.castErrorOpen = false;
                                self.castRetryCount = 0;
                                self.castLastRecoverTs = 0;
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
                                var openCastUrl = PROXY_URL + "/cast_stream.ts" + (castResume > 0 ? ("?start=" + castResume) : "");
                                self.openPlayer((data.media_type || "video").toUpperCase(), data.title || "Cast", openCastUrl, null);
                            }
                        }
                    } else if (castStateMatches && data.status === "idle" && self.castMode && self.view === "player") {
                        var pendingMs = (new Date().getTime()) - (self.castPlayPendingTs || 0);
                        if (self.castPlayPending && pendingMs < 10000) {
                            // Transient idle during an autoplay/extract transition; keep waiting.
                        } else if (wasReconnecting && self.activeCastItem && self.isPlaying) {
                            self.castRetryCount = 0;
                            self.castLastRecoverTs = 0;
                            self.restartCastPlayback("server_idle_after_reconnect");
                        } else {
                            self.stopPlayback(false);
                        }
                    }
                } catch (e) {}
                if (wasReconnecting) self.onServerRecovered();
                self.checkPlaybackStall();
                self.pushRemoteHeartbeat(false);
            } else {
                self.pollFailCount++;
                if (self.pollFailCount >= 3) {
                    self.proxyOnline = false;
                    self.enterServerReconnect();
                    var elapsed = new Date().getTime() - self.lastDiscoveryTs;
                    var canAutoScan = (self.view === "browse" && self.pollFailCount >= 3)
                        || (self.view === "player" && !self.isPlaying && self.pollFailCount >= 6);
                    if (canAutoScan && !self.isDiscovering && elapsed > 30000) {
                        self.resolveProxy(false, function(ok) {
                            if (ok) {
                                self.initEventStream();
                                var uiHasIptv = (typeof UI !== "undefined" && UI.hasActiveIptvView && UI.hasActiveIptvView());
                                if (self.items.length === 0 && !uiHasIptv) {
                                    self.reloadCurrentTab();
                                } else if (uiHasIptv && UI.refreshVisibleAppRows) {
                                    UI.refreshVisibleAppRows();
                                }
                            }
                        });
                    }
                }
            }
            var nextDelay = (self.view === "player") ? 1000 : 2500;
            self.pollTimer = setTimeout(function() { self.pollStatus(); }, nextDelay);
        }, 4000);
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
        var kbTarget = e ? (e.target || e.srcElement) : null;
        var kbEditable = !!(kbTarget && (kbTarget.tagName === "INPUT" || kbTarget.tagName === "TEXTAREA" || kbTarget.tagName === "SELECT"));
        var isEnter = (code === KEY_ENTER || code === 13 || code === 29443);
        var isReturn = (code === KEY_RETURN || code === 88 || code === 10009 || (!tvKey && (code === 27 || (code === 8 && !this.kbOpen && !kbEditable))));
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
                if (isExit) {
                    this.stopPlayback(true);
                    this.exitTvApp();
                    return false;
                }
                return false;
            }
            if (isReturn || code === KEY_STOP || code === 413) {
                this.stopPlayback(true);
                return false;
            }
            if (this.vodErrorOpen || this.castErrorOpen) {
                if (isEnter || code === KEY_PLAY || code === KEY_PAUSE || code === KEY_PLAY_PAUSE || code === 32 || code === 415) {
                    this.retryLoadPanelError();
                }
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
            if (code === 78 && !e.ctrlKey && !e.altKey && !e.metaKey) {
                if (this.isNightModeAvailable()) this.toggleNightMode();
                return false;
            }
            if (code === 70 && !e.ctrlKey && !e.altKey && !e.metaKey) {
                this.togglePlayerFullscreen();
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
            if (isExit) {
                this.stopPlayback(true);
                this.exitTvApp();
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

        if (isExit) {
            this.exitTvApp();
            return false;
        }

        if (this.focusZone === "search" && this.searchFocusIdx === 0) {
            if (isDown) {
                this.fitTizenViewport();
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
                this.fitTizenViewport();
        this.focusAnchor();
                this.usbTypedInSearch = false;
                this.focusZone = "tabs";
                this.updateFocusUI();
                return false;
            }
            if (isRight) {
                this.fitTizenViewport();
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
                this.fitTizenViewport();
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
    try {
        if (typeof Main !== "undefined" && Main && Main.view === "player" && Main.isPlaying && !Main.isPaused) {
            if (Main.videoEl && Main.videoEl.paused) {
                Main._playVideoSafe(Main.videoEl, Main._vodPrebufToken);
            }
            var staleMs = (new Date().getTime()) - (Main.lastPlaybackProgressTs || Main.playStartTs || 0);
            if (!Main.hasStartedPlaying || staleMs > 6000) {
                Main.checkPlaybackStall();
            }
        }
    } catch (es) {}
};
