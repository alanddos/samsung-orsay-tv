/* MeuTV UI layer — Stitch redesign (ES5) */
var UI = {
    screen: "home",
    focusArea: "homeHero",
    focusIndex: 0,
    topIndex: 0,
    proxyReady: false,
    booted: false,
    clockTimer: null,
    weatherTimer: null,
    detailsOpen: false,
    detailsSeq: 0,
    detailsData: null,
    detailsBtnIdx: 0,
    detailsActions: [],
    detailsSourceItem: null,
    detailsTrailerId: "",
    detailsTrailerMuted: true,
    detailsTrailerState: "",
    pickerOpen: false,
    pickerKind: "",
    pickerSource: "",
    pickerItems: [],
    pickerIdx: 0,
    pickerScrollRow: 0,
    home: {
        hero: null,
        heroBtnIdx: 0,
        cards: [],
        apps: [],
        railIdx: 0,
        railOffset: 0,
        loaded: 0,
        favorites: [],
        continueItems: [],
        yt: [],
        files: [],
        categories: [],
        baseCategories: [],
        rows: [],
        rowIdx: 0,
        cardIdx: 0,
        scrollY: 0,
        status: null,
        livePlaying: false,
        liveUrl: "",
        realViewers: 0,
        realViewersKnown: false,
        liveTimer: null,
        trailerTimer: null,
        trailerReqSeq: 0
    },
    app: {
        tab: 0,
        items: [],
        hero: null,
        heroIdx: 0,
        cardOffset: 0,
        cardIdx: 0,
        pills: [],
        pillIdx: 0,
        pillOffset: 0,
        filter: "",
        empty: "",
        loadedAt: 0,
        rows: [],
        rowIdx: 0,
        rowCardIdx: 0,
        barIdx: 0,
        rowScrollY: 0,
        gridScrollY: 0,
        iptvView: "rows",
        catName: "",
        catItems: [],
        catOffset: 0,
        catHasMore: false,
        catLoading: false,
        catShowLimit: 80,
        catEpisodes: [],
        catEpsTotal: 0,
        catEpsOffset: 0,
        catEpLimit: 100,
        catEpsHasMore: false,
        catEpsLoading: false,
        catToken: 0,
        catHeadIdx: 0,
        catShowInfo: null,
        iptvCatFilterKey: "",
        catFilterCache: {},
        catFilterLoading: false,
        catReqSeq: 0
    },
    settings: {
        tab: "iptv",
        tabIdx: 0,
        tabFocus: 0,
        panelIdx: 0,
        actions: [],
        status: null,
        iptv: null,
        sync: null,
        sources: [],
        ytProfile: null,
        logs: [],
        logsTimer: null,
        active: false
    },
    search: {
        query: "",
        filter: "all",
        metaQual: "",
        metaAudio: "",
        metaGenre: "",
        metaYear: "",
        metaNoHevc: false,
        metaIdx: 0,
        results: [],
        all: [],
        bySource: { IPTV: [], YouTube: [], Arquivos: [] },
        sourceLoaded: { IPTV: false, YouTube: false, Arquivos: false },
        iptvTotal: 0,
        iptvHasMore: false,
        scrollY: 0,
        debounceTimer: null,
        searchBound: false,
        recents: [],
        focusIdx: 0,
        kbIdx: 0,
        kbCols: 7,
        kbCount: 28,
        kbKeys: [],
        empty: "Digite no teclado e pressione Buscar.",
        seq: 0,
        loaded: false,
        searchReturn: "home"
    },
    kbPurpose: "search",
    access: {
        code: "",
        error: "",
        busy: false,
        kbIdx: 0,
        btnIdx: 0,
        cols: 7,
        keys: [],
        bound: false
    },
    _origOnKeyDown: null,

    /* ---------- boot ---------- */
    onLoad: function() {
        var sp = document.getElementById("bootSplash");
        if (sp) sp.style.display = "none";
        this.overrideMain();
        this.bindSearchInput();
        this.bindAccessInput();
        this.bindStandaloneWheel();
        this.startClock();
        this.setRemoteUrl();
        var hasSavedTok = false;
        try {
            hasSavedTok = (typeof readPrefKey === "function" && !!readPrefKey("meutv_session_token"));
        } catch (etk) {}
        if (!IS_WEB_PREVIEW && !hasSavedTok) {
            this.openAccessGate({ reason: "boot" });
        } else {
            this.showView("home");
        }
        if (window.Main && Main.onLoad) Main.onLoad();
        this.waitProxy(0);
        this.parsePreview();
    },

    overrideMain: function() {
        if (!window.Main) return;
        var self = this;
        this._origOnKeyDown = Main.onKeyDown;
        Main.onKeyDown = function(e) { return self.onKeyDown(e); };
        Main.updateFocusUI = function() { self.refreshFocus(); };
        Main.setItems = function(list, emptyMsg) { self.onItemsLoaded(Main.activeTab, list, emptyMsg); };
        Main.selectTab = function(idx) { self.openApp(idx); };
        Main.reloadCurrentTab = function() { self.reloadApp(); };
        Main.setStatusText = function(title, status) { self.setPillMeta(status || ""); };
        Main.submitSearch = function() { self.submitSearch(); };
        Main.updateRemoteHint = function() { self.setRemoteUrl(); };
        Main.renderGridPage = function() { };
        Main.renderIptvCategoryBar = function() { };
    },

    waitProxy: function(n) {
        var self = this;
        if (window.Main && Main.authGateActive) return;
        if (window.Main && Main.proxyOnline && Main.authChecked) {
            self.onProxyReady(true);
            return;
        }
        if (n > 24 && !(window.Main && Main.proxyOnline)) {
            self.onProxyReady(false);
            return;
        }
        setTimeout(function() { self.waitProxy(n + 1); }, 500);
    },

    onProxyReady: function(ok) {
        if (ok && window.Main && Main.authGateActive) return;
        if (this.proxyReady && ok && this.screen !== "access") return;
        this.proxyReady = !!ok;
        this.setServerStatus(!!ok);
        if (ok) this.startWeather();
        if (!ok) {
            this.stopHomeLive();
            this.home.hero = null;
            this.home.cards = [];
            if (this.screen === "access") {
                this.setAccessError("Servidor MeuTV (:7833) offline ou inacessível.");
                this.setText("accessServerLabel", "Servidor Offline • " + (PROXY_URL || ""));
                return;
            }
            this.renderHome();
            return;
        }
        if (this.screen === "access") {
            this.openHome();
            return;
        }
        this.loadHome(true);
    },

    /* ---------- helpers ---------- */
    esc: function(s) {
        return (window.Main && Main.esc) ? Main.esc(s) : String(s || "");
    },

    ic: function(name, cls) {
        return '<svg class="ic ' + (cls || '') + '"><use xlink:href="#i-' + name + '"></use></svg>';
    },

    setText: function(id, txt) {
        var el = document.getElementById(id);
        if (el) el.innerHTML = this.esc(txt == null ? "" : txt);
    },

    setHtml: function(id, html) {
        var el = document.getElementById(id);
        if (el) el.innerHTML = html;
    },

    setPillMeta: function(txt) {
        var el = document.getElementById("appPillsMeta");
        if (el) el.innerHTML = this.esc(txt || "");
    },

    showView: function(which) {
        var ids = { home: "homeView", app: "browseView", settings: "settingsView", search: "searchView", access: "accessView" };
        for (var k in ids) {
            if (!ids.hasOwnProperty(k)) continue;
            var el = document.getElementById(ids[k]);
            if (el) el.style.display = (k === which) ? "block" : "none";
        }
        this.screen = which;
        if (which !== "home") this.stopHomeLive();
    },

    host: function() {
        var m = String(PROXY_URL || "").match(/^https?:\/\/([^:\/]+)/i);
        if (!m) return "";
        var parts = m[1].split(".");
        return parts.length === 4 ? ("." + parts[3]) : m[1];
    },

    setServerStatus: function(online) {
        var host = this.host() || ".217";
        var line = document.getElementById("cfgServerLine");
        if (line) line.innerHTML = "Servidor MeuTV " + this.esc(host) + " • " + (online ? "Online" : "Offline");
        var dot = document.getElementById("cfgDot");
        if (dot) dot.className = (online ? "" : "off");
        var serverLine = document.getElementById("cfgServerLine");
        if (serverLine) {
            if (serverLine.parentNode) serverLine.parentNode.className = "mc-server-line" + (online ? "" : " off");
        }
    },

    weatherIcons: function() {
        return ["sun", "moon", "partly", "cloud", "rain", "storm", "fog", "snow"];
    },

    loadWeather: function() {
        var self = this;
        Main.xhrGet(PROXY_URL + "/api/weather?_t=" + new Date().getTime(), function(st, txt) {
            if (st !== 200) return;
            try {
                var d = JSON.parse(txt) || {};
                if (d.ok && d.temp_c != null) {
                    self.renderWeather(d);
                }
            } catch (e) {}
        });
    },

    renderWeather: function(d) {
        var icon = (d.icon && this.weatherIcons().indexOf(d.icon) !== -1) ? d.icon : "partly";
        var html = '<svg class="ic"><use xlink:href="#i-weather-' + icon + '"></use></svg><span>' + this.esc(d.temp_c) + '°</span>';
        ["homeWeather", "appWeather", "settingsWeather", "searchWeather", "osdWeather"].forEach(function(id) {
            var el = document.getElementById(id);
            if (el) el.innerHTML = html;
        });
    },

    startWeather: function() {
        this.loadWeather();
        var self = this;
        if (this.weatherTimer) clearInterval(this.weatherTimer);
        this.weatherTimer = setInterval(function() { self.loadWeather(); }, 15 * 60 * 1000);
    },

    isAdminUser: function() {
        return !!(window.Main && Main.accessInfo && Main.accessInfo.role === "admin");
    },

    isFamilySession: function() {
        return !!(window.Main && Main.accessInfo && Main.accessInfo.role === "family");
    },

    onAccessInfoUpdated: function(info) {
        this.setRemoteUrl();
        if (info && info.auth_required && !info.authenticated && window.Main && !Main.authGateActive) {
            this.openAccessGate(info);
            return;
        }
        if (this.isFamilySession() && this.home && (this.home.files || []).length > 0) {
            this.home.files = [];
            if (this.screen === "home") this.applyHomeData();
        }
        if (this.screen === "settings") {
            this.renderSettingsTabs();
            this.renderSettingsPanel();
        }
    },

    setRemoteUrl: function() {
        var el = document.getElementById("remoteUrlHint");
        var el2 = document.getElementById("settingsRemoteUrl");
        var card = document.getElementById("settingsRemoteCard");
        var txt = "";
        if (this.isAdminUser()) {
            txt = (typeof PROXY_URL !== "undefined" ? PROXY_URL : "") + "/remote";
            if (card) card.style.display = "";
        } else {
            var who = (window.Main && Main.accessInfo && Main.accessInfo.name) ? (" • " + Main.accessInfo.name) : "";
            txt = this.isFamilySession() ? ("Perfil" + who) : ((typeof PROXY_URL !== "undefined" ? PROXY_URL : "") + "/remote");
            if (card) card.style.display = "none";
        }
        if (el) el.innerHTML = this.esc(txt);
        if (el2) el2.innerHTML = this.esc(txt);
    },

    startClock: function() {
        var self = this;
        function tick() {
            var d = new Date();
            var hh = d.getHours(); var mm = d.getMinutes();
            var txt = (hh < 10 ? "0" : "") + hh + ":" + (mm < 10 ? "0" : "") + mm;
            ["homeClock", "appClock", "settingsClock", "searchClock", "osdClock", "accessClock"].forEach(function(id) {
                var el = document.getElementById(id);
                if (el) el.innerHTML = txt;
            });
        }
        tick();
        if (this.clockTimer) clearInterval(this.clockTimer);
        this.clockTimer = setInterval(tick, 30000);
    },

    parsePreview: function() {
        var self = this;
        var q = String(window.location.search || "");
        if (!q) return;
        var screen = (q.match(/[?&]screen=([^&]+)/) || [])[1] || "";
        var term = (q.match(/[?&]q=([^&]+)/) || [])[1] || "";
        var cfg = (q.match(/[?&]cfg=([^&]+)/) || [])[1] || "";
        if (term) term = decodeURIComponent(term.replace(/\+/g, " "));
        if (screen) {
            setTimeout(function() {
                if (screen === "home") self.openHome();
                else if (screen === "iptv") self.openApp(1);
                else if (screen === "youtube") self.openApp(0);
                else if (screen === "music") self.openApp(0);
                else if (screen === "files") self.openApp(2);
                else if (screen === "settings") {
                    self.openSettings();
                    if (cfg) self.selectSettingsTab(cfg);
                }
                else if (screen === "search") {
                    self.openSearch();
                    if (term) {
                        var inp = document.getElementById("searchInput");
                        if (inp) inp.value = term;
                        self.submitSearch();
                    }
                }
            }, 900);
        }
    },

    /* ---------- HOME ---------- */
    loadHome: function(force) {
        if (!this.proxyReady) return;
        var now = new Date().getTime();
        if (!force && this.home.loaded && (now - this.home.loaded) < 20000) {
            this.renderHome();
            return;
        }
        var self = this;
        var ts = "_t=" + now;
        var pending = 6;
        var applied = false;
        var homeTimer = null;
        var favs = [], conts = [], yts = [], files = [], status = null, cats = [];
        function done() {
            pending--;
            if (pending > 0) return;
            if (homeTimer) { clearTimeout(homeTimer); homeTimer = null; }
            if (applied) return;
            applied = true;
            self.home.favorites = favs;
            self.home.continueItems = self.mapContinue(conts);
            self.home.yt = yts;
            self.home.files = files;
            self.home.status = status;
            self.home.categories = cats;
            self.applyHomeData();
        }
        // One slow endpoint (YouTube feed, local files) must not keep the whole
        // home on "loading" for the 25s XHR timeout.
        homeTimer = setTimeout(function() {
            if (pending > 0) { pending = 0; done(); }
        }, 8000);
        Main.xhrGet(PROXY_URL + "/api/iptv/categories?" + ts, function(st, txt) {
            if (st === 200) {
                try {
                    cats = (JSON.parse(txt) || {}).categories || [];
                    if (cats.length) {
                        self.home.baseCategories = cats;
                        if (self.app) self.app.catFilterCache = {};
                        if (!self.hasMetadataOnlyFilter || !self.hasMetadataOnlyFilter()) {
                            self.applyCategoryList(cats);
                        } else if (self.screen === "app" && self.app.tab === 1 && self.syncIptvCategories) {
                            self.syncIptvCategories(true);
                        }
                    }
                } catch (e5) {}
            }
            done();
        });
        Main.xhrGet(PROXY_URL + "/api/iptv/continue?limit=16&" + ts, function(st, txt) {
            if (st === 200) { try { conts = (JSON.parse(txt) || {}).items || []; } catch (e0) {} }
            done();
        });
        Main.xhrGet(PROXY_URL + "/api/iptv/favorites?limit=16&" + ts, function(st, txt) {
            if (st === 200) { try { favs = (JSON.parse(txt) || {}).favorites || []; } catch (e) {} }
            done();
        });
        Main.xhrGet(PROXY_URL + "/api/youtube/feed?limit=8&" + ts, function(st, txt) {
            if (st === 200) {
                try {
                    var d = JSON.parse(txt) || {};
                    yts = self.mapYt(d.items || []);
                } catch (e2) {}
            }
            done();
        });
        if (self.isFamilySession()) {
            files = [];
            done();
        } else {
            Main.xhrGet(PROXY_URL + "/api/local/list?" + ts, function(st, txt) {
                if (st === 200) {
                    try { files = self.mapFiles((JSON.parse(txt) || {}).files || []); } catch (e3) {}
                }
                done();
            });
        }
        if (!self.isAdminUser()) {
            status = null;
            done();
        } else {
            Main.xhrGet(PROXY_URL + "/api/system/status?" + ts, function(st, txt) {
                if (st === 200) { try { status = JSON.parse(txt); } catch (e4) {} }
                done();
            });
        }
    },

    mapYt: function(arr) {
        var mapped = [];
        if (window.Main && Main.mapYtArray) {
            mapped = Main.mapYtArray(arr || [], false);
        }
        for (var i = 0; i < mapped.length; i++) mapped[i].source = "youtube";
        return mapped;
    },

    mapFiles: function(list) {
        var out = [];
        for (var i = 0; i < list.length; i++) {
            out.push({
                kind: "direct_ts",
                source: "files",
                title: list[i].name,
                sub: list[i].folder + " • " + list[i].sizeMb + " MB",
                folder: list[i].folder,
                sizeMb: list[i].sizeMb,
                thumb: "",
                streamUrl: PROXY_URL + list[i].streamPath
            });
        }
        return out;
    },

    mapContinue: function(items) {
        var out = [];
        for (var i = 0; i < (items || []).length; i++) {
            var c = items[i] || {};
            var isSer = (c.mediaType === "series");
            var fin = !!c.finished;
            var nx = (fin && isSer && c.nextEpisode && c.nextEpisode.streamPath) ? c.nextEpisode : null;
            var srcId = nx ? (nx.id || "") : (c.cid || "");
            var srcUrl = nx ? (nx.url || "") : (c.url || "");
            var srcStreamPath = nx ? (nx.streamPath || "") : (c.streamPath || "");
            var playTitle = nx ? (nx.title || c.showTitle || "") : (c.epTitle || c.showTitle || "Sem título");
            var showName = c.showTitle || ((window.Main && Main.cleanDisplayTitle) ? Main.cleanDisplayTitle(playTitle) : playTitle);
            var epMeta = (isSer && window.Main && Main.parseEpisodeTitle) ? Main.parseEpisodeTitle(nx ? nx.title : (c.epTitle || "")) : null;
            var epCode = epMeta && epMeta.code ? epMeta.code : ((c.epNum > 0) ? ("S" + (c.epSeason < 10 ? "0" : "") + (c.epSeason || 1) + "E" + (c.epNum < 10 ? "0" : "") + c.epNum) : "");
            var badge = "";
            var subLine = "";
            if (isSer) {
                if (nx) {
                    badge = epCode ? ("PRÓX. " + epCode) : "PRÓX. EP";
                    subLine = "Concluído anterior • Próximo: " + (epCode || playTitle);
                } else if (fin) {
                    badge = epCode ? ("EP " + epCode.replace(/^S\d+E/i, "")) : "CONCLUÍDO";
                    subLine = (epCode ? (epCode + " concluído • ") : "") + "Ver episódios";
                } else {
                    badge = epCode || "SÉRIE";
                    if (c.posLabel && c.durLabel) subLine = epCode + " • " + c.posLabel + " / " + c.durLabel;
                    else if (c.posLabel) subLine = epCode + " • em " + c.posLabel;
                    else subLine = (epCode ? (epCode + " • ") : "") + (c.group || "Continuar");
                }
            } else {
                badge = "FILME";
                if (c.posLabel && c.durLabel) subLine = c.posLabel + " / " + c.durLabel;
                else if (c.posLabel) subLine = "Retomar de " + c.posLabel;
                else subLine = c.group || "Continuar";
            }
            var q = this.qualityFromName((nx && nx.name) || playTitle || "");
            var rawThumb = c.richThumb || "";
            if (rawThumb && rawThumb.indexOf("http") !== 0 && window.PROXY_URL) {
                rawThumb = (window.Main && Main.withSessionUrl) ? Main.withSessionUrl(PROXY_URL + rawThumb) : (PROXY_URL + rawThumb);
            }
            var cidThumb = srcId ? ((window.Main && Main.withSessionUrl) ? Main.withSessionUrl(PROXY_URL + "/api/iptv/thumb/" + srcId) : (PROXY_URL + "/api/iptv/thumb/" + srcId)) : "";
            var logoThumb = c.logo ? ((window.Main && Main.withSessionUrl) ? Main.withSessionUrl(PROXY_URL + c.logo) : (PROXY_URL + c.logo)) : "";
            out.push({
                kind: (nx && nx.kind) || c.kind || "vod",
                source: "iptv",
                mediaType: c.mediaType || "series",
                isVod: true,
                isShow: isSer,
                isContinueCard: true,
                continueKey: c.key || "",
                continueFinished: fin,
                openShowOnActivate: (isSer && !nx && (fin || !srcStreamPath)),
                showTitle: showName,
                epTitle: c.epTitle || "",
                continueBadge: badge,
                continueSub: subLine,
                progressPct: fin ? 0 : (parseInt(c.pct || 0, 10) || 0),
                resumePosHint: fin ? 0 : (parseInt(c.posSec || 0, 10) || 0),
                id: srcId,
                groupKey: (nx && nx.groupKey) || c.groupKey || "",
                fallbacks: (nx && nx.fallbacks) || c.fallbacks || [],
                url: srcUrl,
                title: playTitle,
                sub: subLine,
                group: (nx && nx.group) || c.group || "IPTV",
                quality: q || ((nx && nx.quality) || ""),
                rating: parseFloat(c.rating || 0) || 0,
                year: parseInt(c.year || 0, 10) || 0,
                tmdbGenre: c.tmdbGenre || "",
                plot: c.plot || "",
                episodesCount: parseInt(c.episodesCount || 0, 10) || 0,
                thumb: rawThumb || cidThumb || logoThumb,
                fallbackThumb: logoThumb || cidThumb || rawThumb,
                streamUrl: srcStreamPath ? (PROXY_URL + srcStreamPath) : "",
                lastWatched: parseInt(c.updatedAt || 0, 10) || 0
            });
        }
        return out;
    },

    mapFavs: function(favs) {
        var out = [];
        for (var i = 0; i < favs.length; i++) {
            var f = favs[i] || {};
            if (!f.streamPath) continue;
            var q = this.qualityFromName(f.name || "");
            out.push({
                kind: "direct_ts",
                source: "iptv",
                isVod: (window.Main && Main.isVodItem) ? Main.isVodItem(f.url || "", f.kind || "", f.group || "") : /\.(mp4|mkv|avi|mov|m4v)(\?|$)/i.test(f.url || ""),
                id: f.cid || "",
                groupKey: f.groupKey || "",
                fallbacks: f.fallbacks || [],
                url: f.url || "",
                tvgId: f.tvgId || "",
                title: f.name || "Canal",
                sub: (f.group || "IPTV") + (f.watch_label ? (" • " + f.watch_label) : ""),
                group: f.group || "IPTV",
                quality: q,
                watchLabel: f.watch_label || "",
                thumb: f.cid ? ((window.Main && Main.withSessionUrl) ? Main.withSessionUrl(PROXY_URL + "/api/iptv/thumb/" + f.cid) : (PROXY_URL + "/api/iptv/thumb/" + f.cid)) : "",
                fallbackThumb: f.logo ? ((window.Main && Main.withSessionUrl) ? Main.withSessionUrl(PROXY_URL + f.logo) : (PROXY_URL + f.logo)) : "",
                nowProgram: f.nowProgram || "",
                nowTimeRange: f.nowTimeRange || "",
                nextProgram: f.nextProgram || "",
                epgProgress: f.epgProgress || 0,
                streamUrl: PROXY_URL + f.streamPath,
                lastWatched: f.last_watched || 0
            });
        }
        out.sort(function(a, b) { return (b.lastWatched || 0) - (a.lastWatched || 0); });
        return out;
    },

    qualityFromName: function(name) {
        var s = String(name || "").toUpperCase();
        if (s.indexOf("4K") !== -1 || s.indexOf("UHD") !== -1) return "4K";
        if (s.indexOf("FHD") !== -1 || s.indexOf("1080") !== -1) return "1080p";
        if (s.indexOf("720") !== -1) return "720p";
        if (s.indexOf("480") !== -1) return "480p";
        if (s.indexOf("SD") !== -1) return "SD";
        return "";
    },

    seriesKeyOfItem: function(it) {
        if (!it || !it.title) return "";
        if (!(window.Main && Main.isSeriesEpisode && Main.isSeriesEpisode(it))) return "";
        var sk = this.seriesShowKey(it.title);
        return sk ? sk.toLowerCase() : "";
    },

    applyHomeData: function() {
        var self = this;
        var rawFavs = this.mapFavs(this.home.favorites || []);
        var last = this.readLastIptv();
        var hero = null;
        if (last) {
            for (var i = 0; i < rawFavs.length; i++) {
                if ((last.id && rawFavs[i].id === last.id) || (last.url && rawFavs[i].url === last.url) || (!last.id && rawFavs[i].title === last.title)) {
                    hero = rawFavs[i];
                    break;
                }
            }
            // Keep the latest played channel/episode even if not yet in top-16 watch duration favorites.
            if (!hero && (last.streamUrl || last.url)) {
                last.isShow = !!(window.Main && Main.isSeriesEpisode && Main.isSeriesEpisode(last));
                hero = last;
            }
        }
        if (!hero && this.home.continueItems && this.home.continueItems.length && !this.home.continueItems[0].openShowOnActivate && this.home.continueItems[0].streamUrl) {
            hero = this.home.continueItems[0];
        }
        if (!hero && rawFavs.length) hero = rawFavs[0];
        this.home.hero = hero;

        // Deduplicate series episodes across Home Hero & Canais row so reloading on Ep 04
        // never shows an older episode (e.g. Ep 01) on the Home screen.
        var favItems = [];
        var seenSeries = {};
        var heroSk = this.seriesKeyOfItem(hero);
        if (heroSk && hero) {
            seenSeries[heroSk] = true;
            favItems.push(hero);
        }
        for (var fi = 0; fi < rawFavs.length; fi++) {
            var fit = rawFavs[fi];
            var fsk = this.seriesKeyOfItem(fit);
            if (fsk) {
                if (seenSeries[fsk]) continue;
                seenSeries[fsk] = true;
            } else if (hero && ((hero.id && fit.id === hero.id) || (!hero.id && fit.title === hero.title))) {
                continue;
            }
            favItems.push(fit);
        }
        if (!heroSk && hero && favItems.indexOf(hero) === -1) favItems.unshift(hero);
        this.home.favDeduplicated = favItems;

        var pool = [];
        var seen = {};
        function add(it) {
            if (!it) return;
            var key = (it.source || "") + "::" + (it.title || "");
            if (seen[key]) return;
            seen[key] = 1;
            pool.push(it);
        }
        for (var f = 0; f < favItems.length; f++) {
            if (hero && favItems[f].title === hero.title) continue;
            add(favItems[f]);
        }
        for (var y = 0; y < (this.home.yt || []).length; y++) add(this.home.yt[y]);
        for (var l = 0; l < (this.home.files || []).length; l++) add(this.home.files[l]);
        if (pool.length < 4 && favItems.length && hero) add(favItems[0]);
        this.home.cards = pool;
        this.home.railOffset = 0;
        this.buildHomeRows();
        this.home.loaded = new Date().getTime();
        this.renderHome();
        if (this.screen === "app" && this.app.tab === 1 && this.app.iptvView === "rows") {
            // Opened straight on ?screen=iptv or refreshed by server notice:
            // update rows cleanly in place without clearing the user's scroll position.
            if (!this.app.rows || !this.app.rows.length) {
                this.renderApp(true);
            } else if (this.home.categories && this.home.categories.length && (!this.hasMetadataOnlyFilter || !this.hasMetadataOnlyFilter())) {
                this.buildAppRows();
                this.renderAppRows();
                this.updateAppScroll();
                this.refreshFocus();
                for (var ak = 0; ak < 5; ak++) this.ensureAppRow(this.app.rowIdx + ak);
            }
        }
        this.startViewerPoll();
        if (!hero && this.proxyReady) this.fetchFallbackHero();
    },

    buildHomeRows: function() {
        var prev = {};
        var old = this.home.rows || [];
        for (var oi = 0; oi < old.length; oi++) prev[old[oi].id] = old[oi];
        function carry(row) {
            var p = prev[row.id];
            if (p && p.loaded && p.kind === "local") {
                row.offset = p.offset || 0;
            }
            return row;
        }
        function seeAll(tab, title) {
            return { isSeeAll: true, seeAllTab: tab, title: title };
        }
        var rows = [];
        var cw = this.home.continueItems || [];
        if (cw.length) {
            rows.push(carry({ id: "continuar", title: "Continuar assistindo", kind: "local", unit: "títulos", items: cw, loaded: true, loading: false, total: cw.length, offset: 0 }));
        }
        if (this.proxyReady) {
            rows.push({ id: "rec_similar", title: "Recomendados para você", kind: "iptv_similar", unit: "títulos", items: [], loaded: false, loading: false, total: 0, offset: 0 });
        }
        var favs = (this.home.favDeduplicated && this.home.favDeduplicated.length)
            ? this.home.favDeduplicated
            : this.mapFavs(this.home.favorites || []);
        rows.push(carry({ id: "canais", title: "Canais", kind: "local", unit: "canais", items: [seeAll(1, "Canais")].concat(favs), loaded: true, loading: false, total: favs.length, offset: 0 }));
        rows.push(carry({ id: "yt", title: "YouTube", kind: "local", unit: "vídeos", items: [seeAll(0, "YouTube")].concat(this.home.yt || []), loaded: true, loading: false, total: (this.home.yt || []).length, offset: 0 }));
        if (!this.isFamilySession()) {
            rows.push(carry({ id: "files", title: "Arquivos PC", kind: "local", unit: "arquivos", items: [seeAll(2, "Arquivos PC")].concat(this.home.files || []), loaded: true, loading: false, total: (this.home.files || []).length, offset: 0 }));
        }
        this.home.rows = rows;
        if (this.home.rowIdx >= rows.length) this.home.rowIdx = Math.max(0, rows.length - 1);
        if (this.home.rowIdx < 0) this.home.rowIdx = 0;
        if (this.home.cardIdx < 0) this.home.cardIdx = 0;
    },

    _imgRatioCache: {},
    _imgRatioKeys: [],
    _catPortraitRedrawTimer: null,
    _appRowsRedrawTimer: null,

    onCardImgLoad: function(img) {
        if (!img) return;
        var w = img.naturalWidth || 0;
        var h = img.naturalHeight || 0;
        var src = img.getAttribute("data-src") || img.src || "";
        var mode = img.getAttribute("data-mode") || "horiz";
        var card = img.parentNode;
        if (w > 0 && h > 0 && src) {
            var ratio = w / h;
            if (typeof this._imgRatioCache[src] !== "number") {
                this._imgRatioKeys.push(src);
                if (this._imgRatioKeys.length > 800) {
                    var oldK = this._imgRatioKeys.shift();
                    if (oldK) delete this._imgRatioCache[oldK];
                }
            }
            this._imgRatioCache[src] = ratio;
            if (card && card.className !== undefined) {
                var c = " " + String(card.className || "").replace(/\bmc-fit-(?:ambient-contain|logo)\b/g, "").replace(/\s+/g, " ").replace(/^\s+|\s+$/g, "") + " ";
                if (mode === "portrait") {
                    if (ratio >= 1.18) c += "mc-fit-ambient-contain ";
                } else {
                    if (ratio <= 0.88) c += "mc-fit-ambient-contain ";
                    else if (ratio >= 1.95 && String(card.getAttribute("data-canlogo") || "") === "1") c += "mc-fit-logo ";
                }
                card.className = c.replace(/^\s+|\s+$/g, "");
            }
            // Only switch a category grid or IPTV rail row to 5-col portrait if real loaded images are majority vertical.
            if (this.screen === "app" && this.app && this.app.tab === 1) {
                var selfR = this;
                if (this.app.iptvView === "cat") {
                    var vis = this.visibleCatItems();
                    var wantP = this.isPortraitByProbedImages(vis);
                    if (typeof wantP === "boolean" && wantP !== !!this._isGridCurrentlyPortrait && !this._catPortraitRedrawTimer) {
                        this._catPortraitRedrawTimer = setTimeout(function() {
                            selfR._catPortraitRedrawTimer = null;
                            if (selfR.screen === "app" && selfR.app && selfR.app.tab === 1 && selfR.app.iptvView === "cat") {
                                selfR.renderCategoryGrid();
                                selfR.updateCategoryScroll();
                                selfR.refreshFocus();
                            }
                        }, 100);
                    }
                } else if (card && card.id && card.id.indexOf("appRowCard-") === 0) {
                    var parts = card.id.split("-");
                    var rIdx = parseInt(parts[1], 10);
                    var row = (this.app.rows || [])[rIdx];
                    if (row && row.items && row.items.length) {
                        var sec = document.getElementById("appRowSec-" + rIdx);
                        var isCurP = !!(sec && String(sec.className || "").indexOf("mc-hrow-portrait") !== -1);
                        var wantRowP = this.isRowPortraitMode(row);
                        if (wantRowP !== isCurP) {
                            clearTimeout(this._appRowsRedrawTimer);
                            this._appRowsRedrawTimer = setTimeout(function() {
                                selfR._appRowsRedrawTimer = null;
                                if (selfR.screen === "app" && selfR.app && selfR.app.tab === 1 && selfR.app.iptvView !== "cat") {
                                    selfR.renderAppRows();
                                    selfR.updateAppScroll();
                                    selfR.refreshFocus();
                                }
                            }, 110);
                        }
                    }
                }
            }
        }
        try { if (img.parentNode) img.parentNode.removeChild(img); } catch (eRm) {}
    },

    cardImgProbeHtml: function(url, mode) {
        if (!url || typeof this._imgRatioCache[url] === "number") return "";
        return '<img class="mc-card-probe" src="' + this.esc(url) + '" data-src="' + this.esc(url) + '" data-mode="' + (mode || "horiz") + '" alt="" onload="UI.onCardImgLoad(this);" onerror="if(this.parentNode)this.parentNode.removeChild(this);" />';
    },

    isPortraitByProbedImages: function(items) {
        if (!items || !items.length) return null;
        var probed = 0, vert = 0;
        var maxScan = Math.min(items.length, 15);
        for (var i = 0; i < maxScan; i++) {
            var it = items[i];
            if (!it || it.isSeeAll || it.isMoreCats) continue;
            var u = it.thumb || it.fallbackThumb || "";
            if (u && typeof this._imgRatioCache[u] === "number") {
                probed++;
                if (this._imgRatioCache[u] <= 0.88) vert++;
            }
        }
        if (probed < 2) return null;
        return (vert / probed) >= 0.6;
    },

    isPortraitCategory: function(catName, items) {
        // Decide grid/row orientation from actual measured image dimensions, never assuming
        // anime/series lists always carry vertical posters (many anime/episode feeds are 16:9).
        var probedRes = this.isPortraitByProbedImages(items);
        if (typeof probedRes === "boolean") return probedRes;
        return false;
    },

    isCategoryPortraitMode: function() {
        if (!this.app) return false;
        var items = this.visibleCatItems ? this.visibleCatItems() : [];
        return this.isPortraitCategory(this.app.catName || "", items);
    },

    categoryGridCols: function() {
        return this.isCategoryPortraitMode() ? 6 : 4;
    },

    categoryRowGap: function() {
        return this.isCategoryPortraitMode() ? 8 : 10;
    },

    categoryRowHeight: function() {
        return this.isCategoryPortraitMode() ? 176 : 118;
    },

    categoryCardHeight: function() {
        return this.isCategoryPortraitMode() ? 168 : 108;
    },

    isRowPortraitMode: function(row) {
        if (!row) return false;
        // Home rows (Continuar assistindo / Recomendados / Canais / YT / Arquivos) remain uniform horizontal shelves.
        if (row.kind === "local" || row.kind === "morecats" || row.kind === "iptv_similar") return false;
        return this.isPortraitCategory(row.query || row.title || "", row.items || []);
    },

    homeRowCols: function(row) {
        return this.isRowPortraitMode(row) ? 5 : 4;
    },

    appRowCols: function(row) {
        return this.isRowPortraitMode(row) ? 5 : 4;
    },

    cardAdaptiveInfo: function(it, containerPortrait) {
        if (!it || it.isSeeAll || it.isMoreCats) return { extraCls: "", probeHtml: "", canLogo: false, ambUrl: "" };
        var u = it.thumb || it.fallbackThumb || "";
        var isLiveLogo = !!(it.source !== "youtube" && it.source !== "files" && !it.isShow && it.mediaType !== "series" && it.mediaType !== "movie");
        var mode = containerPortrait ? "portrait" : "horiz";
        var extra = "";
        if (u && typeof this._imgRatioCache[u] === "number") {
            var r = this._imgRatioCache[u];
            if (containerPortrait) {
                if (r >= 1.18) extra = " mc-fit-ambient-contain";
            } else {
                if (r <= 0.88) extra = " mc-fit-ambient-contain";
                else if (r >= 1.95 && isLiveLogo) extra = " mc-fit-logo";
            }
            return { extraCls: extra, probeHtml: "", canLogo: isLiveLogo, ambUrl: u };
        }
        return {
            extraCls: "",
            probeHtml: u ? this.cardImgProbeHtml(u, mode) : "",
            canLogo: isLiveLogo,
            ambUrl: u
        };
    },

    cardMediaHtml: function(it, adapt) {
        var mediaHtml = '<div class="mc-card-iconbg"></div>';
        if (adapt && adapt.ambUrl) {
            mediaHtml += '<div class="mc-card-amb" style="background-image:url(&quot;' + this.esc(adapt.ambUrl) + '&quot;);"></div>';
        }
        if (it.fallbackThumb && it.fallbackThumb !== it.thumb) {
            mediaHtml += '<div class="mc-card-img" style="background-image:url(&quot;' + this.esc(it.fallbackThumb) + '&quot;);"></div>';
        }
        if (it.thumb) {
            mediaHtml += '<div class="mc-card-img" style="background-image:url(&quot;' + this.esc(it.thumb) + '&quot;);"></div>';
        }
        mediaHtml += '<div class="mc-card-shade"></div>' + (adapt ? adapt.probeHtml : "");
        return mediaHtml;
    },

    homeRowCardHtml: function(it, id, last, rowIdx, itemIdx, containerPortrait) {
        var adapt = this.cardAdaptiveInfo(it, !!containerPortrait);
        var cls = "mc-card" + (last ? " last" : "") + adapt.extraCls;
        var dataLogo = adapt.canLogo ? ' data-canlogo="1"' : "";
        if (it.isSeeAll) {
            var saClick = ' onclick="UI.activateHomeRowCard(' + rowIdx + ',' + itemIdx + ');"';
            return '<div id="' + id + '" class="' + cls + ' mc-card-seeall"' + saClick + '>' +
                '<div class="mc-card-iconbg"></div><div class="mc-card-icon">' + this.ic("grid") + '</div>' +
                '<div class="mc-card-text"><div class="mc-card-title">Ver todos</div>' +
                '<div class="mc-card-sub">' + this.esc(it.title || "Abrir") + '</div></div></div>';
        }
        var badge = "";
        var iconName = "movie";
        var disp = this.cardDisplay(it, false);
        if (it.source === "iptv" || (it.kind === "direct_ts" && it.source !== "files")) {
            badge = this.iptvBadgeHtml(it, disp) + this.rightCornerBadgeHtml(it);
            iconName = "tv";
        } else if (it.source === "youtube") {
            badge = '<span class="mc-card-badge yt">YOUTUBE</span>';
            iconName = "youtube";
            if (it.duration) badge += '<span class="mc-card-badge dur">' + this.esc(it.duration) + '</span>';
        } else if (it.source === "files") {
            badge = '<span class="mc-card-badge">ARQUIVO</span>';
            iconName = "folder";
        }
        var title = it.isContinueCard ? (it.showTitle || disp.title || "Sem título") : (disp.title || "Sem título");
        var sub = it.isContinueCard
            ? (it.continueSub || disp.sub || "")
            : ((it.sharedTags && it.sharedTags.length)
                ? (it.sharedTags.slice(0, 2).join(" • ") + (it.episodesCount ? (" • " + it.episodesCount + " eps") : (it.year ? (" • " + it.year) : "")))
                : (disp.sub || ""));
        var progHtml = (it.progressPct > 0)
            ? ('<div class="mc-card-prog"><div class="mc-card-prog-fill" style="width:' + Math.min(100, it.progressPct) + '%;"></div></div>')
            : "";
        var click = ' onclick="UI.activateHomeRowCard(' + rowIdx + ',' + itemIdx + ');"';
        var ctx = (it.source === "iptv" || (it.kind === "direct_ts" && it.source !== "files"))
            ? (' oncontextmenu="return UI.openHomeCardDetails(' + rowIdx + ',' + itemIdx + ',event);"')
            : "";
        if (it.thumb || it.fallbackThumb) {
            var mediaHtml = this.cardMediaHtml(it, adapt);
            return '<div id="' + id + '" class="' + cls + '"' + dataLogo + click + ctx + '>' + mediaHtml +
                badge + '<div class="mc-card-text"><div class="mc-card-title">' + this.esc(title) + '</div>' +
                '<div class="mc-card-sub">' + this.esc(sub) + '</div></div>' + progHtml + '</div>';
        }
        return '<div id="' + id + '" class="' + cls + ' mc-card-textonly"' + click + ctx + '>' +
            '<div class="mc-card-iconbg"></div><div class="mc-card-icon">' + this.ic(iconName) + '</div>' +
            (it.duration ? ('<span class="mc-card-dur">' + this.esc(it.duration) + '</span>') : badge) +
            '<div class="mc-card-text"><div class="mc-card-title">' + this.esc(title) + '</div>' +
            '<div class="mc-card-sub">' + this.esc(sub) + '</div></div>' + progHtml + '</div>';
    },

    homeRowCardsHtml: function(row, rowIdx) {
        var items = row.items || [];
        if (row.loading && !items.length) return '<div class="mc-row-loading">Carregando...</div>';
        if (!items.length) return "";
        var cols = this.homeRowCols(row);
        var isP = (cols === 5);
        var total = items.length;
        var maxOffset = Math.max(0, total - cols);
        if (row.offset > maxOffset) row.offset = maxOffset;
        if (row.offset < 0) row.offset = 0;
        var start = row.offset || 0;
        var max = Math.min(total, start + cols);
        var html = "";
        for (var i = start; i < max; i++) {
            html += this.homeRowCardHtml(items[i], "homeRowCard-" + rowIdx + "-" + (i - start), (i === max - 1), rowIdx, i, isP);
        }
        return html;
    },

    renderHomeRows: function() {
        var wrap = document.getElementById("homeRows");
        if (!wrap) return;
        var rows = this.home.rows || [];
        if (!rows.length) {
            wrap.innerHTML = '<div class="mc-row-loading" style="height:120px;line-height:120px;">Nada por aqui ainda. Abra IPTV, YouTube ou Arquivos PC.</div>';
            return;
        }
        var html = "";
        for (var i = 0; i < rows.length; i++) {
            var row = rows[i];
            var cols = this.homeRowCols(row);
            var rowCls = "mc-hrow" + (cols === 5 ? " mc-hrow-portrait" : "");
            var meta = row.loaded ? (row.total ? (row.total + " " + (row.unit || (row.kind === "iptv" ? "canais" : "itens"))) : "") : "";
            html += '<section class="' + rowCls + '" id="homeRowSec-' + i + '">' +
                '<div class="mc-sec-head"><span>' + this.esc(row.title) + '</span>' +
                '<span class="mc-sec-meta" id="homeRowMeta-' + i + '">' + this.esc(meta) + '</span></div>' +
                '<div class="mc-rail-wrap">' +
                '<span class="mc-arrow' + ((row.offset || 0) <= 0 ? ' off' : '') + '" id="homeRowLeft-' + i + '" onclick="UI.pageHomeRow(' + i + ',-1);">' + this.ic("chev-left") + '</span>' +
                '<div class="mc-rail" id="homeRowRail-' + i + '">' + this.homeRowCardsHtml(row, i) + '</div>' +
                '<span class="mc-arrow mc-arrow-r' + ((row.offset || 0) + cols >= (row.items ? row.items.length : 0) ? ' off' : '') + '" id="homeRowRight-' + i + '" onclick="UI.pageHomeRow(' + i + ',1);">' + this.ic("chev-right") + '</span>' +
                '</div></section>';
        }
        wrap.innerHTML = html;
    },

    renderHomeRow: function(idx) {
        var row = this.home.rows[idx];
        if (!row) return;
        var cols = this.homeRowCols(row);
        var sec = document.getElementById("homeRowSec-" + idx);
        if (sec) sec.className = "mc-hrow" + (cols === 5 ? " mc-hrow-portrait" : "");
        var rail = document.getElementById("homeRowRail-" + idx);
        if (rail) rail.innerHTML = this.homeRowCardsHtml(row, idx);
        var meta = document.getElementById("homeRowMeta-" + idx);
        if (meta) meta.innerHTML = this.esc(row.loaded ? (row.total ? (row.total + " " + (row.unit || (row.kind === "iptv" ? "canais" : "itens"))) : "") : "");
        var left = document.getElementById("homeRowLeft-" + idx);
        if (left) left.className = "mc-arrow" + ((row.offset || 0) <= 0 ? " off" : "");
        var right = document.getElementById("homeRowRight-" + idx);
        if (right) right.className = "mc-arrow mc-arrow-r" + ((row.offset || 0) + cols >= (row.items ? row.items.length : 0) ? " off" : "");
    },

    mapSimilarItems: function(list) {
        var out = [];
        if (!list || !list.length) return out;
        for (var i = 0; i < list.length; i++) {
            var raw = list[i];
            if (!raw) continue;
            var card = null;
            if (raw.isShow) {
                card = this.formatSeriesShowCard(raw, raw.group || "");
                card.mediaType = raw.mediaType || "series";
            } else if (window.Main && Main.mapIptvArray) {
                var arr = Main.mapIptvArray([raw]);
                card = arr && arr[0] ? arr[0] : null;
                if (card) {
                    if (!card.title && raw.title) card.title = raw.title;
                    if (raw.mediaType === "movie") card.isVod = true;
                }
            }
            if (!card) continue;
            card.sharedTags = (raw.sharedTags && raw.sharedTags.length) ? raw.sharedTags : [];
            out.push(card);
        }
        return out;
    },

    openHomeCardDetails: function(rowIdx, itemIdx, ev) {
        if (ev) {
            if (ev.preventDefault) ev.preventDefault();
            if (ev.stopPropagation) ev.stopPropagation();
            ev.cancelBubble = true;
        }
        var row = (this.home.rows || [])[rowIdx];
        var it = (row && row.items) ? row.items[itemIdx] : null;
        if (!it || it.isSeeAll || ((it.source !== "iptv") && (it.kind !== "direct_ts")) || it.source === "files") return false;
        this.home.rowIdx = rowIdx;
        this.home.cardIdx = itemIdx;
        this.focusArea = "homeRail";
        this.openItemDetails(it);
        return false;
    },

    ensureHomeRow: function(idx) {
        var rows = this.home.rows || [];
        var row = rows[idx];
        if (!row || (row.kind !== "iptv" && row.kind !== "iptv_similar") || row.loaded || row.loading) return;
        var self = this;
        row.loading = true;
        this.renderHomeRow(idx);
        var isSim = (row.kind === "iptv_similar");
        var url = isSim
            ? (PROXY_URL + "/api/iptv/similar?mode=home&limit=16&_t=" + new Date().getTime())
            : (PROXY_URL + "/api/iptv/channels?compact=1&limit=40&_t=" + new Date().getTime());
        if (!isSim && row.query) url += "&cat=" + encodeURIComponent(row.query);
        Main.xhrGet(url, function(st, txt) {
            var curIdx = -1;
            for (var ci = 0; ci < (self.home.rows || []).length; ci++) {
                if (self.home.rows[ci] === row) { curIdx = ci; break; }
            }
            row.loading = false;
            row.loaded = true;
            if (st === 200) {
                try {
                    var d = JSON.parse(txt) || {};
                    if (isSim) {
                        row.items = self.mapSimilarItems(d.items || []);
                        row.total = row.items.length;
                    } else {
                        row.items = Main.mapIptvArray(d.channels || []);
                        row.total = (typeof d.total === "number") ? d.total : row.items.length;
                    }
                } catch (e) { row.items = []; }
            }
            if (!row.items || !row.items.length) {
                if (curIdx !== -1) {
                    self.home.rows.splice(curIdx, 1);
                    if (curIdx < self.home.rowIdx) self.home.rowIdx--;
                    else if (curIdx === self.home.rowIdx) {
                        if (self.home.rowIdx >= self.home.rows.length) self.home.rowIdx = Math.max(0, self.home.rows.length - 1);
                        self.home.cardIdx = 0;
                    }
                    self.renderHomeRows();
                    self.updateHomeScroll();
                    self.refreshFocus();
                    self.ensureHomeRow(self.home.rowIdx);
                }
                return;
            }
            if (curIdx === -1) return;
            var focused = (self.focusArea === "homeRail" && self.home.rowIdx === curIdx);
            if (focused) {
                var fCols = self.homeRowCols(row);
                if (self.home.cardIdx >= row.items.length) self.home.cardIdx = row.items.length - 1;
                if (self.home.cardIdx < 0) self.home.cardIdx = 0;
                var off = row.offset || 0;
                if (self.home.cardIdx < off) row.offset = self.home.cardIdx;
                if (self.home.cardIdx > off + fCols - 1) row.offset = self.home.cardIdx - (fCols - 1);
                self.setHomeHeroItem(row.items[self.home.cardIdx]);
            }
            self.renderHomeRow(curIdx);
            if (focused) self.refreshFocus();
        });
    },

    pageHomeRow: function(idx, dir) {
        var row = this.home.rows[idx];
        if (!row || !row.items || !row.items.length) return;
        var cols = this.homeRowCols(row);
        var total = row.items.length;
        var maxOffset = Math.max(0, total - cols);
        var next = (row.offset || 0) + dir * cols;
        if (next < 0) next = 0;
        if (next > maxOffset) next = maxOffset;
        row.offset = next;
        this.home.rowIdx = idx;
        this.home.cardIdx = Math.min(next, total - 1);
        if (this.home.cardIdx < 0) this.home.cardIdx = 0;
        this.focusArea = "homeRail";
        if (row.items[this.home.cardIdx] && !row.items[this.home.cardIdx].isSeeAll) this.setHomeHeroItem(row.items[this.home.cardIdx]);
        this.renderHomeRow(idx);
        this.updateHomeScroll();
        this.refreshFocus();
    },

    activateHomeRowCard: function(rowIdx, itemIdx) {
        var row = this.home.rows[rowIdx];
        if (!row || !row.items || !row.items[itemIdx]) return;
        this.home.rowIdx = rowIdx;
        this.home.cardIdx = itemIdx;
        var it = row.items[itemIdx];
        if (it.isSeeAll) {
            this.openApp(it.seeAllTab);
            return;
        }
        if (it.isShow) {
            this.openShowByTitle(it.showKey || it.title, it.group || "");
            return;
        }
        if (it.isContinueCard && (it.openShowOnActivate || !it.streamUrl)) {
            this.openShowByTitle(it.showTitle || it.title, it.group || "");
            return;
        }
        if (it.isContinueCard && it.resumePosHint > 3 && !it.continueFinished && window.Main && Main.resumeKeysFor && Main.loadResumeMap) {
            var curResume = Main.getResumePosition ? Main.getResumePosition(it, it.streamUrl) : 0;
            if (!(curResume > 3)) {
                var rmap = Main.loadResumeMap();
                var rkeys = Main.resumeKeysFor(it, it.streamUrl);
                var rent = { p: it.resumePosHint, u: new Date().getTime() };
                for (var ri = 0; ri < rkeys.length; ri++) {
                    if (ri === 0 || rkeys[ri].indexOf("vod:") === 0 || rkeys[ri].indexOf("id:") === 0 || rkeys[ri].indexOf("ep:") === 0) {
                        rmap[rkeys[ri]] = rent;
                    }
                }
                try { writePrefKey("meutv_resume_v1", JSON.stringify(rmap)); } catch (er) {}
            }
        }
        var srcList = (row && row.items) ? row.items : [];
        this.playItem(it, "home");
        if (window.Main && Main.seedPlaybackQueue) {
            Main.seedPlaybackQueue(it, srcList, { group: it.group || "" });
        }
    },

    setHomeHeroItem: function(it) {
        if (!it) return;
        this.home.hero = it;
        this.renderHomeFeatured();
    },

    goHomeRow: function(idx) {
        var rows = this.home.rows || [];
        if (!rows.length) return;
        if (this.focusArea !== "homeRail") this.home.cardIdx = 0;
        if (idx < 0) idx = 0;
        if (idx >= rows.length) idx = rows.length - 1;
        this.home.rowIdx = idx;
        this.focusArea = "homeRail";
        var row = rows[idx];
        if (row) {
            if (row.items && row.items.length) {
                if (this.home.cardIdx >= row.items.length) this.home.cardIdx = row.items.length - 1;
                if (this.home.cardIdx < 0) this.home.cardIdx = 0;
                var cols = this.homeRowCols(row);
                var off = row.offset || 0;
                if (this.home.cardIdx < off) row.offset = this.home.cardIdx;
                if (this.home.cardIdx > off + cols - 1) row.offset = this.home.cardIdx - (cols - 1);
                if (row.offset > Math.max(0, row.items.length - cols)) row.offset = Math.max(0, row.items.length - cols);
                if (row.items[this.home.cardIdx] && !row.items[this.home.cardIdx].isSeeAll) this.setHomeHeroItem(row.items[this.home.cardIdx]);
                this.renderHomeRow(idx);
            } else {
                this.renderHomeRow(idx);
            }
        }
        this.ensureHomeRow(idx);
        this.ensureHomeRow(idx + 1);
        this.updateHomeScroll();
        this.refreshFocus();
    },

    updateHomeScroll: function() {
        var el = document.getElementById("homeScroll");
        if (!el) return;
        var rows = this.home.rows || [];
        var fallbackH = 168 + rows.length * 148 + 26;
        var domH = el.offsetHeight || el.scrollHeight || 0;
        var contentH = Math.max(domH, fallbackH);
        var max = Math.max(0, contentH - 476);
        var scroll = 0;
        if (this.focusArea === "homeRail") {
            var sec = document.getElementById("homeRowSec-" + this.home.rowIdx);
            scroll = sec ? Math.max(0, sec.offsetTop - 168) : (this.home.rowIdx * 148);
        }
        if (scroll < 0) scroll = 0;
        if (scroll > max) scroll = max;
        this.home.scrollY = scroll;
        el.style.top = (-scroll) + "px";
    },

    fetchFallbackHero: function() {
        var self = this;
        if (this.home.hero || this._heroFetching) return;
        this._heroFetching = true;
        Main.xhrGet(PROXY_URL + "/api/iptv/channels?compact=1&limit=2&_t=" + new Date().getTime(), function(st, txt) {
            self._heroFetching = false;
            if (st !== 200) return;
            try {
                var d = JSON.parse(txt) || {};
                var mapped = self.mapFavs((d.channels || []).map(function(c) {
                    return {
                        cid: c.id, name: c.name, group: c.group, logo: c.logo ? c.logo.replace(PROXY_URL, "") : "",
                        streamPath: c.streamPath, nowProgram: c.nowProgram, nowTimeRange: c.nowTimeRange,
                        watch_label: "", last_watched: 0
                    };
                }));
                if (mapped.length) {
                    self.home.hero = mapped[0];
                    self.renderHome();
                }
            } catch (e) {}
        });
    },

    readLastIptv: function() {
        var raw = "";
        try { raw = readPrefKey("meutv_last_iptv"); } catch (e) {}
        if (!raw) return null;
        try {
            var o = JSON.parse(raw);
            if (o && (o.streamUrl || o.title)) {
                if (!o.kind) o.kind = "direct_ts";
                if (!o.source) o.source = "iptv";
                if (o.streamUrl && o.streamUrl.indexOf("http") !== 0) o.streamUrl = PROXY_URL + o.streamUrl;
                return o;
            }
        } catch (e2) {}
        return null;
    },

    rememberIptv: function(it) {
        if (!it || it.kind !== "direct_ts" || it.source === "files") return;
        var data = {
            kind: "direct_ts",
            source: "iptv",
            id: it.id || "",
            url: it.url || "",
            isVod: !!it.isVod,
            groupKey: it.groupKey || "",
            fallbacks: it.fallbacks || [],
            tvgId: it.tvgId || "",
            title: it.title || "",
            sub: it.sub || "",
            group: it.group || "",
            quality: it.quality || "",
            watchLabel: it.watchLabel || "",
            thumb: it.thumb || "",
            fallbackThumb: it.fallbackThumb || "",
            nowProgram: it.nowProgram || "",
            nowTimeRange: it.nowTimeRange || "",
            nextProgram: it.nextProgram || "",
            epgProgress: it.epgProgress || 0,
            streamUrl: it.streamUrl || ""
        };
        try { writePrefKey("meutv_last_iptv", JSON.stringify(data)); } catch (e) {}
        this.home.hero = data;
    },

    renderHome: function() {
        this.renderHomeFeatured();
        this.renderHomeRows();
        this.ensureHomeRow(0);
        this.ensureHomeRow(1);
        this.ensureHomeRow(2);
        this.updateHomeScroll();
        this.refreshFocus();
    },

    renderHomeFeatured: function() {
        var hero = this.home.hero;
        var bg = document.getElementById("homeBg");
        var badge = document.getElementById("homeLiveBadge");
        var isIptv = hero && (hero.kind === "direct_ts") && (hero.source !== "files");
        var isYt = hero && (hero.source === "youtube");
        var isFiles = hero && (hero.source === "files");

        if (badge) {
            if (isIptv) {
                var isSeriesHero = (window.Main && Main.isSeriesEpisode && Main.isSeriesEpisode(hero));
                badge.className = "mc-badge-live" + (hero.isVod ? " mc-badge-blue" : "");
                badge.innerHTML = isSeriesHero ? "SÉRIE" : (hero.isVod ? "SOB DEMANDA" : "AO VIVO");
            }
            else if (isYt) { badge.className = "mc-badge-live mc-badge-yt"; badge.innerHTML = "YOUTUBE"; }
            else if (isFiles) { badge.className = "mc-badge-live mc-badge-blue"; badge.innerHTML = "ARQUIVO"; }
            else { badge.className = "mc-badge-live"; badge.innerHTML = "VÍDEO"; }
        }

        // Static background (mockup's full-screen image). The live background only
        // kicks in when nobody is actively watching (gated by /status real_viewers).
        if (bg) {
            if (hero && hero.thumb) bg.style.backgroundImage = 'url("' + hero.thumb + '")';
            else if (hero) bg.style.backgroundImage = 'radial-gradient(60% 80% at 70% 40%, #1E3A8A 0%, #0B0E14 70%)';
            else bg.style.backgroundImage = 'radial-gradient(70% 90% at 30% 10%, #16243D 0%, #07090D 72%)';
        }
        this.startHomeLive();

        var infoBtn = document.getElementById("homeHeroInfoBtn");
        var showHeroInfo = false;
        if (hero) {
            var meta = "", title = "", sub = "", btn = "Assistir";
            if (isIptv) {
                var epHero = (window.Main && Main.isSeriesEpisode && Main.isSeriesEpisode(hero) && Main.parseEpisodeTitle) ? Main.parseEpisodeTitle(hero.title) : null;
                var heroShow = epHero ? epHero.showName : ((window.Main && Main.cleanDisplayTitle) ? Main.cleanDisplayTitle(hero.title || "Canal") : (hero.title || "Canal"));
                var mParts = [heroShow || "Canal"];
                if (hero.rating > 0) mParts.push("★ " + hero.rating);
                if (hero.year > 0) mParts.push(String(hero.year));
                if (hero.quality && hero.quality !== "Auto") mParts.push(hero.quality);
                if (hero.duration) mParts.push(hero.duration);
                meta = mParts.join(" • ");
                if (epHero) {
                    title = epHero.epName ? (epHero.code + " · " + epHero.epName) : (epHero.showName + " · " + epHero.code);
                    sub = hero.plot || hero.tmdbGenre || hero.group || hero.sub || "Série";
                } else {
                    title = hero.nowProgram || heroShow || "Ao vivo";
                    if (hero.plot) sub = hero.plot;
                    else {
                        if (hero.nowTimeRange) sub = hero.nowTimeRange;
                        if (hero.tmdbGenre) sub += (sub ? " • " : "") + hero.tmdbGenre;
                        if (hero.group) sub += (sub ? " • " : "") + hero.group;
                        if (!sub) sub = "Canal ao vivo em reprodução";
                    }
                }
                btn = "Assistir";
                showHeroInfo = !!(hero.isVod || epHero || hero.mediaType === "movie" || hero.mediaType === "series" || hero.id);
            } else if (isYt) {
                meta = hero.sub || "YouTube";
                title = hero.title || "Vídeo";
                sub = hero.published || "YouTube";
                btn = "Assistir";
            } else if (isFiles) {
                meta = hero.sub || "Arquivo";
                title = this.stripExt(hero.title || "Arquivo");
                sub = "Arquivo local do PC";
                btn = "Reproduzir";
            } else {
                meta = hero.sub || "YouTube";
                title = hero.title || "Vídeo";
                sub = hero.published || "YouTube";
                btn = "Assistir";
            }
            this.setText("homeLiveChannel", meta);
            this.setText("homeHeroTitle", title);
            this.setText("homeHeroSub", sub);
            this.setText("homeHeroBtnLabel", btn);
        } else {
            this.setText("homeLiveChannel", this.proxyReady ? "Nenhum canal recente" : "Servidor offline");
            this.setText("homeHeroTitle", this.proxyReady ? "Abra o IPTV para começar" : "Conectando ao MeuTV");
            this.setText("homeHeroSub", this.proxyReady ? "Assista a um canal para ele aparecer aqui." : "Procurando o servidor na rede local...");
            this.setText("homeHeroBtnLabel", this.proxyReady ? "Abrir IPTV" : "Tentar novamente");
        }
        if (infoBtn) infoBtn.style.display = showHeroInfo ? "inline-block" : "none";
        if (!showHeroInfo) this.home.heroBtnIdx = 0;
    },

    trailerPreviewUrl: function(videoId) {
        var vid = String(videoId || "").replace(/^\s+|\s+$/g, "");
        if (!/^[A-Za-z0-9_-]{11}$/.test(vid)) return "";
        var useMp4 = (typeof IS_WEB_PREVIEW === "undefined") ? true : !!IS_WEB_PREVIEW;
        var u = PROXY_URL + "/api/youtube/preview." + (useMp4 ? "mp4" : "ts") +
            "?v=" + encodeURIComponent(vid) + "&_t=" + (new Date().getTime());
        if (typeof appendDeviceParam === "function") u = appendDeviceParam(u);
        if (window.Main && Main.withSessionUrl) u = Main.withSessionUrl(u);
        return u;
    },

    _playHomeVideoUrl: function(url, key, isLoop) {
        var vid = document.getElementById("homeLiveVideo");
        if (!vid || !url) return;
        var self = this;
        try {
            vid.muted = true;
            vid.volume = 0;
            vid.loop = !!isLoop;
            vid.onplaying = function() {
                if (self.home.liveUrl === key) vid.style.display = "block";
            };
            vid.onerror = function() {
                if (self.home.liveUrl === key) self.stopHomeLive();
            };
            vid.style.display = "block";
            vid.src = url;
            vid.load();
            var p = vid.play();
            if (p && p.catch) p.catch(function() {});
        } catch (e) {}
        this.home.livePlaying = true;
        this.home.liveUrl = key;
    },

    startHomeLive: function() {
        var hero = this.home.hero;
        if (!hero || this.detailsOpen || this.screen !== "home") { this.stopHomeLive(); return; }
        // Test-only flag to skip autoplay (headless/preview debugging).
        try {
            if (String((window.location && window.location.search) || "").indexOf("nolive=1") !== -1) {
                this.stopHomeLive();
                return;
            }
        } catch (elv) {}
        // Don't auto-play until we know nobody is watching; also skip if busy.
        if (!this.home.realViewersKnown || this.home.realViewers > 0) { this.stopHomeLive(); return; }

        var isIptv = (hero.kind === "direct_ts") && (hero.source !== "files");
        if (!isIptv) { this.stopHomeLive(); return; }

        var isVodOrSeries = !!(hero.isVod || hero.isShow || hero.mediaType === "movie" || hero.mediaType === "series" ||
            (window.Main && Main.isSeriesEpisode && Main.isSeriesEpisode(hero)));
        if (!isVodOrSeries) {
            if (this.home.trailerTimer) { clearTimeout(this.home.trailerTimer); this.home.trailerTimer = null; }
            if (!hero.streamUrl) { this.stopHomeLive(); return; }
            if (this.home.livePlaying && this.home.liveUrl === hero.streamUrl) return;
            var playUrl = hero.streamUrl;
            if (typeof IS_WEB_PREVIEW !== "undefined" && IS_WEB_PREVIEW && playUrl.indexOf("fmt=mp4") === -1 && (playUrl.indexOf("/stream.ts") !== -1 || playUrl.indexOf("/cast_stream.ts") !== -1)) {
                playUrl += (playUrl.indexOf("?") === -1 ? "?" : "&") + "fmt=mp4";
            }
            if (typeof appendDeviceParam === "function") playUrl = appendDeviceParam(playUrl);
            var fullUrl = playUrl + (playUrl.indexOf("?") === -1 ? "?" : "&") + "preview=1&_t=" + (new Date().getTime());
            if (window.Main && Main.withSessionUrl) fullUrl = Main.withSessionUrl(fullUrl);
            this._playHomeVideoUrl(fullUrl, hero.streamUrl, false);
            return;
        }

        // VOD / Series Hero: auto-play YouTube trailer in muted background after a brief hover debounce.
        var wantKey = hero.trailerId ? ("trailer:" + hero.trailerId) : "";
        if (wantKey && this.home.livePlaying && this.home.liveUrl === wantKey) return;
        if (this.home.livePlaying && this.home.liveUrl !== wantKey) {
            this.stopHomeLive();
        }
        if (this.home.trailerTimer) { clearTimeout(this.home.trailerTimer); this.home.trailerTimer = null; }
        if (hero._noTrailer) return;
        var self = this;
        var reqSeq = ++this.home.trailerReqSeq;
        this.home.trailerTimer = setTimeout(function() {
            self.home.trailerTimer = null;
            if (self.screen !== "home" || self.detailsOpen || self.home.hero !== hero) return;
            if (hero.trailerId) {
                var turl = self.trailerPreviewUrl(hero.trailerId);
                if (turl) self._playHomeVideoUrl(turl, "trailer:" + hero.trailerId, true);
                return;
            }
            if (hero._trailerChecked) return;
            hero._trailerChecked = true;
            var isSer = !!(hero.isShow || hero.mediaType === "series" || (window.Main && Main.isSeriesEpisode && Main.isSeriesEpisode(hero)));
            var showK = isSer ? ((window.Main && Main.seriesShowKey) ? Main.seriesShowKey(hero.title || "") : (hero.title || "")) : "";
            showK = (window.Main && Main.cleanDisplayTitle) ? Main.cleanDisplayTitle(showK) : showK;
            var qs = [];
            if (!hero.isShow && hero.id) qs.push("id=" + encodeURIComponent(hero.id));
            if (isSer && showK) qs.push("show=" + encodeURIComponent(showK));
            if (!qs.length) { hero._noTrailer = true; return; }
            qs.push("kind=" + encodeURIComponent(isSer ? "series" : "movie"));
            Main.xhrGet(PROXY_URL + "/api/iptv/details?" + qs.join("&") + "&_t=" + (new Date().getTime()), function(st, txt) {
                if (reqSeq !== self.home.trailerReqSeq || self.screen !== "home" || self.detailsOpen || self.home.hero !== hero) return;
                if (st !== 200) return;
                try {
                    var d = JSON.parse(txt) || {};
                    if (d.trailerId) {
                        hero.trailerId = d.trailerId;
                        if (d.plot && !hero.plot) hero.plot = d.plot;
                        if (d.rating && !hero.rating) hero.rating = d.rating;
                        if (d.year && !hero.year) hero.year = d.year;
                        if (d.tmdbGenre && !hero.tmdbGenre) hero.tmdbGenre = d.tmdbGenre;
                        var turl2 = self.trailerPreviewUrl(d.trailerId);
                        if (turl2) self._playHomeVideoUrl(turl2, "trailer:" + d.trailerId, true);
                    } else {
                        hero._noTrailer = true;
                    }
                } catch (e) {}
            });
        }, 900);
    },

    stopHomeLive: function() {
        if (this.home.trailerTimer) {
            clearTimeout(this.home.trailerTimer);
            this.home.trailerTimer = null;
        }
        this.home.trailerReqSeq++;
        this.home.livePlaying = false;
        this.home.liveUrl = "";
        var vid = document.getElementById("homeLiveVideo");
        if (!vid) return;
        try {
            vid.onplaying = null;
            vid.onerror = null;
            vid.loop = false;
            vid.pause();
            vid.removeAttribute("src");
            vid.load();
        } catch (e) {}
        vid.style.display = "none";
    },

    checkViewers: function() {
        var self = this;
        Main.xhrGet(PROXY_URL + "/status?_t=" + (new Date().getTime()), function(st, txt) {
            if (st !== 200) return;
            var v = 0;
            try { v = (JSON.parse(txt) || {}).real_viewers || 0; } catch (e) {}
            self.home.realViewers = v;
            self.home.realViewersKnown = true;
            if (self.screen === "home") {
                if (v > 0) self.stopHomeLive();
                else self.startHomeLive();
            }
        });
    },

    startViewerPoll: function() {
        var self = this;
        this.checkViewers();
        if (this.home.liveTimer) clearInterval(this.home.liveTimer);
        this.home.liveTimer = setInterval(function() { self.checkViewers(); }, 30000);
    },

    stopViewerPoll: function() {
        if (this.home.liveTimer) {
            clearInterval(this.home.liveTimer);
            this.home.liveTimer = null;
        }
    },

    renderHomeRail: function() {
        this.renderHomeRows();
        this.ensureHomeRow(0);
        this.ensureHomeRow(1);
        this.ensureHomeRow(2);
    },

    pageHomeRail: function(dir) {
        if (!this.home.rows || !this.home.rows.length) return;
        this.pageHomeRow(this.home.rowIdx, dir);
    },

    cardHtml: function(it, idx, where, last) {
        var cls = "mc-card" + (last ? " last" : "");
        var img = it.thumb ? (' style="background-image:url(&quot;' + this.esc(it.thumb) + '&quot;);"') : "";
        var badge = "";
        var iconName = "movie";
        var dispC = this.cardDisplay(it, false);
        if (it.source === "iptv" || it.kind === "direct_ts" && it.source !== "files") {
            badge = this.iptvBadgeHtml(it, dispC) + this.rightCornerBadgeHtml(it);
            iconName = "tv";
        } else if (it.source === "youtube") {
            badge = '<span class="mc-card-badge yt">YOUTUBE</span>';
            iconName = "youtube";
            if (it.duration) badge += '<span class="mc-card-badge dur">' + this.esc(it.duration) + '</span>';
        } else if (it.source === "files") {
            badge = '<span class="mc-card-badge">ARQUIVO</span>';
            iconName = "folder";
        }
        var title = dispC.title || "Sem título";
        var sub = dispC.sub || "";
        var id = where === "home" ? "homeCard-" + (idx - this.home.railOffset) : "appCard-" + (idx - this.app.cardOffset);
        if (it.thumb) {
            return '<div id="' + id + '" class="' + cls + '" onclick="UI.activateCard(\'' + where + '\',' + idx + ');">' +
                '<div class="mc-card-img"' + img + '></div><div class="mc-card-shade"></div>' +
                badge + '<div class="mc-card-text"><div class="mc-card-title">' + this.esc(title) + '</div>' +
                '<div class="mc-card-sub">' + this.esc(sub) + '</div></div></div>';
        }
        return '<div id="' + id + '" class="' + cls + ' mc-card-textonly" onclick="UI.activateCard(\'' + where + '\',' + idx + ');">' +
            '<div class="mc-card-iconbg"></div><div class="mc-card-icon">' + this.ic(iconName) + '</div>' +
            (it.duration ? ('<span class="mc-card-dur">' + this.esc(it.duration) + '</span>') : badge) +
            '<div class="mc-card-text"><div class="mc-card-title">' + this.esc(title) + '</div>' +
            '<div class="mc-card-sub">' + this.esc(sub) + '</div></div></div>';
    },

    activateHomeHero: function() {
        if (this.home.hero) {
            var itH = this.home.hero;
            var favList = (this.home.favDeduplicated && this.home.favDeduplicated.length)
                ? this.home.favDeduplicated
                : (this.home.cards || []);
            this.playItem(itH, "home");
            if (window.Main && Main.seedPlaybackQueue) {
                Main.seedPlaybackQueue(itH, favList, { group: itH.group || "" });
            }
        }
        else if (this.proxyReady) this.openApp(1);
        else { this.proxyReady = false; Main.resolveProxy(true, function(ok) { UI.onProxyReady(ok); }); }
    },

    activateCard: function(where, idx) {
        if (where === "home") {
            if (this.focusArea === "homeRail" && this.home.rows && this.home.rows.length) {
                this.activateHomeRowCard(this.home.rowIdx, this.home.cardIdx);
                return;
            }
            var it = this.home.cards[idx];
            if (it) {
                this.playItem(it, "home");
                if (window.Main && Main.seedPlaybackQueue) {
                    Main.seedPlaybackQueue(it, this.home.cards || [], { group: it.group || "" });
                }
            }
        } else {
            var list = this.app.viewItems || this.app.items || [];
            var it2 = list[idx];
            if (it2) {
                Main.items = list;
                Main.cardIdx = idx;
                this.playItem(it2, "app");
            }
        }
    },

    /* ---------- APP ---------- */
    openApp: function(tab) {
        if (window.Main && Main.authGateActive) { this.openAccessGate(); return; }
        this._searchReturnAfterShow = false;
        this.showView("app");
        this.stopLogs();
        this.stopViewerPoll();
        this.stopHomeLive();
        this.settings.active = false;
        this.app.tab = tab;
        Main.activeTab = tab;
        this.app.tab = tab;
        this.setAppHeader(tab);
        if (tab === 1) {
            this.focusArea = "appRows";
            this.app.rowIdx = 0;
            this.app.rowCardIdx = 0;
            this.app.iptvView = "rows";
            this.app.catName = "";
            this.app.catItems = [];
            this.app.catShows = [];
            this.app.catSubView = "";
            this.app.catEpsTotal = 0;
            this.app.catEpsOffset = 0;
            this.app.catEpsHasMore = false;
            this.app.catEpsLoading = false;
            this.app.catLoading = false;
        } else if (tab === 0) {
            this.focusArea = "grid";
            this.app.cardIdx = 0;
        } else {
            this.focusArea = this.app.items.length ? "cards" : "hero";
        }
        this.topIndex = 0;
        var q = "";
        if (tab === 0) q = (Main.tabQueries && Main.tabQueries[0]) ? Main.tabQueries[0] : "";
        if (tab === 2) q = "";
        // The IPTV tab is rendered from /categories + /series by this UI; the
        // legacy loadTab would fetch 300 channels and throw them away.
        if (tab !== 1) Main.loadTab(tab, q);
        this.renderApp(true);
    },

    setAppHeader: function(tab) {
        var bad = { 0: ["YOUTUBE", "mc-badge-yt"], 1: ["AO VIVO", ""], 2: ["ARQUIVOS PC", "mc-badge-blue"] };
        var b = bad[tab] || bad[0];
        var el = document.getElementById("appHeroBadge");
        if (el) {
            el.className = "mc-badge-live " + b[1];
            el.innerHTML = b[0];
        }
        var hints = document.getElementById("appHints");
        if (!hints) return;
        if (tab === 1) {
            hints.innerHTML = '<span><b>SETAS</b> Navegar</span><span><b>OK</b> Assistir</span><span><b>VERMELHO</b> Favoritos</span><span><b>VERDE</b> Qualidade</span><span><b>AMARELO</b> Ocultar lentos</span><span class="mc-hint-right">IPTV</span>';
        } else if (tab === 0) {
            hints.innerHTML = '<span><b>SETAS</b> Navegar</span><span><b>OK</b> Assistir</span><span><b>CH+/-</b> Página</span><span class="mc-hint-right">YouTube</span>';
        } else {
            hints.innerHTML = '<span><b>SETAS</b> Navegar</span><span><b>OK</b> Reproduzir</span><span><b>CH+/-</b> Página</span><span class="mc-hint-right">Arquivos PC</span>';
        }
    },

    onItemsLoaded: function(tab, list, emptyMsg) {
        this.app.items = list || [];
        Main.items = list || [];
        Main.cardIdx = 0;
        this.app.empty = emptyMsg || "Nenhum item encontrado.";
        if (tab === 0) this.home.yt = list || [];
        if (this.screen === "app" && this.app.tab === tab) {
            this.app.cardOffset = 0;
            this.app.cardIdx = 0;
            this.app.heroIdx = 0;
            this.app.hero = this.app.items.length ? this.app.items[0] : null;
            this.renderApp(true);
        } else if (tab === 0 && this.screen === "home") {
            this.buildHomeRows();
            this.renderHomeRows();
            this.updateHomeScroll();
            this.refreshFocus();
        }
    },

    renderApp: function(reset) {
        var tab = this.app.tab;
        var isRows = (tab === 1);
        var isCat = (tab === 1 && this.app.iptvView === "cat");
        var isGrid = (tab === 0);
        var showIptvBar = (isRows && (!isCat || this.app.catSubView !== "episodes"));
        var heroEl = document.getElementById("appHero");
        var pillSec = document.getElementById("appPillSec");
        var railSec = document.getElementById("appRailSec");
        var rowsSec = document.getElementById("appRowsSec");
        var gridSec = document.getElementById("appGridSec");
        var metaBar = document.getElementById("iptvMetaBar");
        var fixedHead = document.getElementById("catFixedHead");
        var focusDock = document.getElementById("catFocusDock");
        var showBanner = document.getElementById("catShowBanner");
        if (heroEl) heroEl.style.display = (isRows || isGrid) ? "none" : "block";
        if (pillSec) pillSec.style.display = (isRows || isGrid) ? "none" : "block";
        if (railSec) railSec.style.display = (isRows || isGrid) ? "none" : "block";
        if (metaBar) metaBar.style.display = showIptvBar ? "block" : "none";
        if (rowsSec) {
            rowsSec.style.display = (isRows && !isCat) ? "block" : "none";
            rowsSec.className = (isRows && !isCat) ? "mc-app-rows with-iptv-bar" : "mc-app-rows";
        }
        if (gridSec) {
            gridSec.style.display = (isGrid || isCat) ? "block" : "none";
            if (!isCat) gridSec.className = "mc-app-grid-sec";
        }
        if (!isCat) {
            if (fixedHead) fixedHead.style.display = "none";
            if (focusDock) focusDock.style.display = "none";
            if (showBanner) showBanner.style.display = "none";
        }

        var items = this.app.items || [];
        var bg = document.getElementById("appBg");
        var hero = this.app.hero;
        if (!hero && items.length) hero = items[0];
        if (bg) {
            if (hero && hero.thumb && tab !== 2) bg.style.backgroundImage = 'url("' + hero.thumb + '")';
            else if (tab === 0) bg.style.backgroundImage = "radial-gradient(70% 90% at 75% 30%, #3F0D0D 0%, #0B0E14 68%)";
            else if (tab === 1) bg.style.backgroundImage = "radial-gradient(70% 90% at 75% 30%, #122A5C 0%, #0B0E14 68%)";
            else bg.style.backgroundImage = "radial-gradient(70% 90% at 75% 30%, #0C3547 0%, #0B0E14 68%)";
        }

        if (isRows) {
            if (isCat) {
                if (showIptvBar) this.renderIptvMetaBar();
                this.renderCategoryGrid();
                this.updateCategoryScroll();
                this.setAppHeader(tab);
                this.refreshFocus();
                return;
            }
            if (!this.home.loaded && (!Main.iptvCategories || Main.iptvCategories.length <= 1) && this.proxyReady) {
                this.loadHome(true);
            }
            this.renderIptvMetaBar();
            var wantFilterKey = (window.Main && Main.buildIptvFilterQuery) ? Main.buildIptvFilterQuery({}) : "";
            if (this.app.iptvCatFilterKey !== wantFilterKey &&
                ((this.home.baseCategories && this.home.baseCategories.length) || (this.hasMetadataOnlyFilter && this.hasMetadataOnlyFilter()))) {
                this.syncIptvCategories(false);
                this.updateAppScroll();
                this.setAppHeader(tab);
                this.refreshFocus();
                return;
            }
            this.buildAppRows();
            this.renderAppRows();
            this.ensureAppRow(0);
            this.ensureAppRow(1);
            this.ensureAppRow(2);
            this.ensureAppRow(3);
            this.ensureAppRow(4);
            this.updateAppScroll();
            this.setAppHeader(tab);
            this.refreshFocus();
            return;
        }

        if (isGrid) {
            this.renderAppGrid();
            this.updateAppGridScroll();
            this.setAppHeader(tab);
            this.refreshFocus();
            return;
        }

        this.renderAppHero();
        this.renderPills();
        this.renderAppRail();
        this.setAppHeader(tab);
        this.refreshFocus();
    },

    renderAppHero: function() {
        var tab = this.app.tab;
        var items = this.app.items || [];
        var hero = this.app.hero;
        if (!hero && items.length) hero = items[0];
        this.app.hero = hero;
        if (!hero) {
            this.setText("appHeroMeta", "Nenhum item");
            this.setText("appHeroTitle", this.app.empty || "Nada por aqui ainda");
            this.setText("appHeroSub", this.proxyReady ? "Use Buscar ou atualize esta área." : "Servidor offline.");
            this.setText("appHeroBtnLabel", tab === 1 ? "IPTV" : "Atualizar");
            return;
        }
        var meta = "", sub = "", title = hero.title || "", btn = "Assistir";
        if (tab === 1) {
            meta = (hero.title || "Canal") + (hero.quality ? (" • " + hero.quality) : "");
            title = hero.nowProgram || hero.title || "Ao vivo";
            sub = hero.nowTimeRange || "";
            if (hero.group) sub += (sub ? " • " : "") + hero.group;
            if (hero.nextProgram) sub += " • A seguir: " + hero.nextProgram;
            btn = "Assistir";
        } else if (tab === 0) {
            meta = (hero.sub || "YouTube") + (hero.duration ? (" • " + hero.duration) : "");
            title = hero.title || "Vídeo";
            sub = hero.published || "YouTube";
            btn = "Assistir";
        } else {
            meta = hero.sub || "Arquivo";
            title = this.stripExt(hero.title || "Arquivo");
            sub = hero.title || "";
            btn = "Reproduzir";
        }
        this.setText("appHeroMeta", meta);
        this.setText("appHeroTitle", title);
        this.setText("appHeroSub", sub);
        this.setText("appHeroBtnLabel", btn);
        var b = document.getElementById("appHeroBtn");
        if (b) b.className = "mc-btn-primary";
    },

    stripExt: function(name) {
        return String(name || "").replace(/\.[a-z0-9]{2,5}$/i, "");
    },

    renderPills: function() {
        var tab = this.app.tab;
        var pills = [], active = 0;
        if (tab === 1) {
            var cats = Main.iptvCategories || ["Todas"];
            for (var i = 0; i < cats.length; i++) {
                var c = cats[i];
                var label = c;
                if (Main.iptvCategoryCounts) {
                    for (var cc = 0; cc < Main.iptvCategoryCounts.length; cc++) {
                        if (Main.iptvCategoryCounts[cc].name === c) { label = c + " (" + Main.iptvCategoryCounts[cc].count + ")"; break; }
                    }
                }
                if (c === "Todas") label = "Todos" + (Main.iptvCategoryCounts && Main.iptvCategoryCounts.length ? "" : "");
                pills.push({ id: c, label: label, cls: (c === "Favoritos" || c.toLowerCase().indexOf("premiere") !== -1) ? "fav" : "" });
                if (i === Main.iptvCatIdx) active = i;
            }
        } else if (tab === 0) {
            pills.push({ id: "", label: "Feed Completo", cls: "" });
            var hist = Main.getVisibleYtHistory ? Main.getVisibleYtHistory() : (Main.ytHistory || []).slice(0, 5);
            for (var h = 0; h < hist.length; h++) pills.push({ id: hist[h], label: hist[h], cls: "" });
            var q = (Main.tabQueries && Main.tabQueries[0]) ? Main.tabQueries[0] : "";
            active = 0;
            for (var p = 1; p < pills.length; p++) if (pills[p].id === q) active = p;
        } else {
            pills.push({ id: "", label: "Todos", cls: "" });
            var seen = {}, folders = [];
            for (var f = 0; f < (this.app.items || []).length; f++) {
                var folder = this.app.items[f].folder || "";
                if (folder && !seen[folder]) { seen[folder] = 1; folders.push(folder); }
            }
            for (var ff = 0; ff < folders.length && ff < 5; ff++) pills.push({ id: folders[ff], label: folders[ff], cls: "" });
            if (this.app.filter) {
                for (var pf = 1; pf < pills.length; pf++) if (pills[pf].id === this.app.filter) active = pf;
            }
        }
        this.app.pills = pills;
        this.app.pillIdx = active;
        this.renderPillStrip();
        var meta = document.getElementById("appPillsMeta");
        if (meta) {
            if (tab === 1) {
                var st = Main.iptvStats || {};
                meta.innerHTML = this.esc((Main.iptvCategories ? Main.iptvCategories.length : 0) + " categorias" + (st.ok ? (" • " + st.ok + " OK") : ""));
            } else if (tab === 0) {
                meta.innerHTML = this.esc((this.app.items || []).length ? ((this.app.items.length) + " vídeos") : "");
            } else {
                meta.innerHTML = this.esc((this.app.items || []).length + " arquivos");
            }
        }
    },

    renderPillStrip: function() {
        var pills = this.app.pills || [];
        var max = Math.min(pills.length, this.app.pillOffset + 9);
        var html = "";
        for (var i = this.app.pillOffset; i < max; i++) {
            var p = pills[i];
            var cls = "mc-pill" + (p.cls ? " " + p.cls : "") + (i === this.app.pillIdx ? " active" : "");
            html += '<span id="appPill-' + i + '" class="' + cls + '" onclick="UI.selectAppPill(' + i + ');">' + this.esc(p.label) + '</span>';
        }
        this.setHtml("appPills", html);
    },

    selectAppPill: function(idx) {
        if (idx < 0 || idx >= (this.app.pills || []).length) return;
        var p = this.app.pills[idx];
        this.app.pillIdx = idx;
        this.app.pillOffset = Math.max(0, Math.min(this.app.pillOffset, idx - 8));
        this.focusArea = "pills";
        if (this.app.tab === 1) {
            Main.iptvCatIdx = idx;
            Main.filterFocusIdx = idx;
            this.reloadApp();
        } else if (this.app.tab === 0) {
            var q = p.id || "";
            if (Main.tabQueries) Main.tabQueries[0] = q;
            if (q) Main.saveYtSearchTerm(q);
            Main.loadTab(0, q);
        } else {
            this.app.filter = p.id;
            this.renderAppRail();
        }
        this.renderPillStrip();
        this.refreshFocus();
    },

    renderAppRail: function() {
        var rail = document.getElementById("appRail");
        if (!rail) return;
        var tab = this.app.tab;
        var items = this.app.items || [];
        if (tab === 2 && this.app.filter) {
            items = [];
            for (var f = 0; f < (this.app.items || []).length; f++) {
                if (this.app.items[f].folder === this.app.filter) items.push(this.app.items[f]);
            }
        }
        this.app.viewItems = items;
        if (!items.length) {
            rail.innerHTML = '<div class="mc-empty">' + this.esc(this.app.empty || "Nada por aqui.") + '</div>';
            return;
        }
        var max = Math.min(items.length, this.app.cardOffset + 4);
        var html = "";
        for (var i = this.app.cardOffset; i < max; i++) {
            html += this.appCardHtml(items[i], i, tab, (i === max - 1));
        }
        rail.innerHTML = html;
        var left = document.getElementById("appRailLeft");
        var right = document.getElementById("appRailRight");
        if (left) left.className = "mc-arrow" + (this.app.cardOffset <= 0 ? " off" : "");
        if (right) right.className = "mc-arrow" + (this.app.cardOffset + 4 >= items.length ? " off" : "");
    },

    appCardHtml: function(it, idx, tab, last) {
        var id = "appCard-" + (idx - this.app.cardOffset);
        var cls = "mc-card" + (last ? " last" : "");
        if (tab === 2) {
            return '<div id="' + id + '" class="' + cls + ' mc-card-textonly" onclick="UI.activateCard(\'app\',' + idx + ');">' +
                '<div class="mc-card-iconbg"></div><div class="mc-card-icon">' + this.ic("movie") + '</div>' +
                '<span class="mc-card-dur">' + this.esc((it.sub || "").split(" • ")[1] || "") + '</span>' +
                '<div class="mc-card-text"><div class="mc-card-title">' + this.esc(this.stripExt(it.title || "Arquivo")) + '</div>' +
                '<div class="mc-card-sub">' + this.esc(it.folder || "") + '</div></div></div>';
        }
        return this.cardHtml(it, idx, "app", last);
    },

    pageAppRail: function(dir) {
        var items = this.app.viewItems || this.app.items || [];
        if (!items.length) return;
        var next = this.app.cardOffset + dir * 4;
        if (next < 0) next = 0;
        if (next >= items.length) next = Math.max(0, Math.floor((items.length - 1) / 4) * 4);
        if (next === this.app.cardOffset) return;
        this.app.cardOffset = next;
        this.app.cardIdx = 0;
        this.focusArea = "cards";
        this.app.hero = items[next] || items[0];
        this.renderAppRail();
        this.renderAppHero();
        this.refreshFocus();
    },

    reloadApp: function() {
        var tab = this.app.tab;
        var q = "";
        if (tab === 0) q = (Main.tabQueries && Main.tabQueries[0]) ? Main.tabQueries[0] : "";
        if (tab === 1) {
            this.app.rows = [];
            this.app.rowIdx = 0;
            this.app.rowCardIdx = 0;
            this.app.catPage = 1;
            this.app.catToken = (parseInt(this.app.catToken, 10) || 0) + 1;
            this.app.iptvView = "rows";
            this.app.catName = "";
            this.app.catItems = [];
            this.app.catShows = [];
            this.app.catSubView = "";
            this.app.catEpsTotal = 0;
            this.app.catEpsOffset = 0;
            this.app.catEpsHasMore = false;
            this.app.catEpsLoading = false;
            this.app.catLoading = false;
            this.renderApp(true);
            return;
        }
        if (tab !== 1) Main.loadTab(tab, q);
        this.renderApp(true);
    },

    activateAppHero: function() {
        if (this.app.hero) {
            var list = this.app.viewItems || this.app.items || [];
            Main.items = list;
            for (var i = 0; i < list.length; i++) {
                if (list[i] === this.app.hero) { Main.cardIdx = i; break; }
            }
            this.playItem(this.app.hero, "app");
        }
        else this.reloadApp();
    },

    /* ---------- IPTV CATEGORY ROWS ---------- */
    categoryMediaType: function(name) {
        var lists = [Main.iptvCategoryCounts || [], (this.home && this.home.baseCategories) ? this.home.baseCategories : []];
        for (var li = 0; li < lists.length; li++) {
            var cc = lists[li];
            for (var i = 0; i < cc.length; i++) {
                if (cc[i] && cc[i].name === name && cc[i].mediaType) return String(cc[i].mediaType);
            }
        }
        return "";
    },

    formatSeriesShowCard: function(s, catName) {
        s = s || {};
        var title = s.title || s.name || "";
        var showKey = s.showKey || title;
        var count = parseInt(s.count, 10) || 0;
        var epEst = parseInt(s.episodesCount, 10) || 0;
        var logo = s.logo || "";
        var bdrop = s.backdrop || "";
        var grp = s.group || catName || ((this.app && this.app.catName) ? this.app.catName : "");
        var subLbl = s.stub
            ? (epEst > 0 ? ("~" + epEst + (epEst === 1 ? " ep" : " eps")) : "Ver episódios")
            : (count + (count === 1 ? " episódio" : " episódios"));
        return {
            id: "show:" + title,
            title: title,
            group: grp,
            count: count,
            episodesCount: epEst,
            stub: !!s.stub,
            sub: subLbl,
            isShow: true,
            showKey: showKey,
            rating: s.rating || 0,
            year: s.year || 0,
            tmdbGenre: s.tmdbGenre || "",
            plot: s.plot || "",
            trailerId: s.trailerId || "",
            backdrop: bdrop ? (/^https?:\/\//i.test(bdrop) ? bdrop : ((window.Main && Main.withSessionUrl) ? Main.withSessionUrl(PROXY_URL + bdrop) : (PROXY_URL + bdrop))) : "",
            sharedTags: (s.sharedTags && s.sharedTags.length) ? s.sharedTags : [],
            mediaType: s.mediaType || "series",
            source: "iptv",
            kind: "direct_ts",
            thumb: logo ? (/^https?:\/\//i.test(logo) ? logo : ((window.Main && Main.withSessionUrl) ? Main.withSessionUrl(PROXY_URL + logo) : (PROXY_URL + logo))) : "",
            fallbackThumb: ""
        };
    },

    isSeriesCategory: function(name) {
        var mt = this.categoryMediaType(name);
        if (mt === "series") return true;
        if (mt === "live" || mt === "movie" || mt === "radio") return false;
        return /s[eé]rie|series|novela|dorama|turca|crunch|anime/i.test(name || "");
    },

    iptvAudioLabel: function(val) {
        if (val === "dub") return "Dublado";
        if (val === "leg") return "Legendado";
        return "Todos";
    },

    iptvSortLabel: function(val) {
        if (val === "rating") return "★ Nota";
        if (val === "year") return "Ano";
        if (val === "episodes") return "Episódios";
        if (val === "az") return "A-Z";
        return "Padrão";
    },

    iptvBarItems: function() {
        var curType = (window.Main && Main.iptvMediaType) ? Main.iptvMediaType : "";
        var curQual = (window.Main && Main.iptvQualities) ? (Main.iptvQualities[Main.iptvQualIdx] || "Todas") : "Todas";
        var curAudio = (window.Main && Main.iptvAudio) ? Main.iptvAudio : "";
        var curGenre = (window.Main && Main.iptvGenre) ? Main.iptvGenre : "";
        var curYear = (window.Main && Main.iptvYear) ? Main.iptvYear : "";
        var curMinRating = (window.Main && Main.iptvMinRating) ? String(Main.iptvMinRating) : "";
        var curSort = (window.Main && Main.iptvSort) ? String(Main.iptvSort) : "";
        var noHevc = !!(window.Main && Main.iptvNoHevc);
        var onlyEpg = !!(window.Main && Main.iptvOnlyEpg);
        var inCat = !!(this.app && this.app.tab === 1 && this.app.iptvView === "cat" && this.app.catSubView !== "episodes");
        if (inCat) {
            var catName = this.app.catName || "";
            var catTitle = this.app.catTitle || catName || "Todas";
            var shortCat = (catTitle.length > 22) ? (catTitle.substring(0, 21) + "...") : catTitle;
            var catMt = this.categoryMediaType(catName);
            var isVodOrSeries = !!(this.app.catIsSeries || catMt === "series" || catMt === "movie");
            var catItems = [
                { id: "catpick", label: "Cat: " + shortCat, active: false }
            ];
            if (curGenre !== "" || this.app.catHasMultiGenre || isVodOrSeries) {
                catItems.push({ id: "genre", label: "Gênero: " + (curGenre || "Todos"), active: curGenre !== "" });
            }
            if (catMt !== "live") {
                catItems.push({ id: "rating", label: curMinRating ? ("★ " + curMinRating + "+") : "Nota: Todas", active: curMinRating !== "" });
                catItems.push({ id: "sort", label: "Ordem: " + this.iptvSortLabel(curSort), active: curSort !== "" });
                catItems.push({ id: "year", label: "Ano: " + (curYear || "Todos"), active: curYear !== "" });
            }
            catItems.push({ id: "qual", label: "Qual: " + curQual, active: curQual !== "Todas" });
            catItems.push({ id: "audio", label: "Áudio: " + this.iptvAudioLabel(curAudio), active: curAudio !== "" });
            catItems.push({ id: "nohevc", label: noHevc ? "Sem HEVC ✓" : "Sem HEVC", active: noHevc });
            if (!isVodOrSeries) {
                catItems.push({ id: "epg", label: onlyEpg ? "Com EPG ✓" : "Com EPG", active: onlyEpg });
            }
            if (curQual !== "Todas" || curAudio || curGenre || curYear || curMinRating || curSort || noHevc || onlyEpg) {
                catItems.push({ id: "clear", label: "Limpar", active: false });
            }
            return catItems;
        }
        var items = [
            { id: "type:", label: "Todos", active: curType === "" },
            { id: "type:live", label: "Ao Vivo", active: curType === "live" },
            { id: "type:movie", label: "Filmes", active: curType === "movie" },
            { id: "type:series", label: "Séries", active: curType === "series" },
            { id: "genre", label: "Gênero: " + (curGenre || "Todos"), active: curGenre !== "" },
            { id: "year", label: "Ano: " + (curYear || "Todos"), active: curYear !== "" },
            { id: "rating", label: curMinRating ? ("★ " + curMinRating + "+") : "Nota: Todas", active: curMinRating !== "" },
            { id: "qual", label: "Qual: " + curQual, active: curQual !== "Todas" },
            { id: "audio", label: "Áudio: " + this.iptvAudioLabel(curAudio), active: curAudio !== "" },
            { id: "nohevc", label: noHevc ? "Sem HEVC ✓" : "Sem HEVC", active: noHevc },
            { id: "epg", label: onlyEpg ? "Com EPG ✓" : "Com EPG", active: onlyEpg }
        ];
        if (curType || curQual !== "Todas" || curAudio || curGenre || curYear || curMinRating || curSort || noHevc || onlyEpg) {
            items.push({ id: "clear", label: "Limpar", active: false });
        }
        return items;
    },

    renderIptvMetaBar: function() {
        var defs = this.iptvBarItems();
        if (this.app && (this.app.barIdx || 0) >= defs.length) {
            this.app.barIdx = Math.max(0, defs.length - 1);
        }
        var html = "";
        for (var i = 0; i < defs.length; i++) {
            var d = defs[i];
            html += '<span id="iptvBarPill-' + i + '" class="mc-pill' + (d.active ? " active" : "") + '" onclick="UI.activateIptvBarPill(' + i + ');">' + this.esc(d.label) + '</span>';
        }
        this.setHtml("iptvMetaBar", html);
    },

    hasCategoryDock: function() {
        if (!this.app || this.app.tab !== 1 || this.app.iptvView !== "cat") return false;
        if (this.app.catSubView === "episodes") return false;
        var items = this.visibleCatItems();
        return !!(items.length > 0);
    },

    hasCategoryFooterBanner: function() {
        if (!this.app || this.app.tab !== 1 || this.app.iptvView !== "cat") return false;
        var showMode = this.app.catIsSeries && this.app.catSubView !== "episodes";
        var items = this.visibleCatItems();
        if (showMode && (this.app.catShows || []).length > items.length) return true;
        if (this.app.catSubView === "episodes") {
            return !!(this.app.catEpsLoading || this.app.catLoading || (this.app.catEpisodes || []).length > items.length || this.app.catEpsHasMore);
        }
        return !!(this.app.catLoading || this.app.catHasMore);
    },

    categoryGridViewHeight: function() {
        if (!this.app || this.app.tab !== 1 || this.app.iptvView !== "cat") return 476;
        var inEps = (this.app.catSubView === "episodes");
        var hasDock = this.hasCategoryDock();
        if (!inEps) return hasDock ? 350 : 409;
        return 348;
    },

    categoryGridContentHeight: function() {
        var items = this.visibleCatItems();
        var cols = this.categoryGridCols ? this.categoryGridCols() : 4;
        var rowH = this.categoryRowHeight ? this.categoryRowHeight() : 118;
        var rowGap = this.categoryRowGap ? this.categoryRowGap() : 10;
        var totalRows = Math.ceil(items.length / cols);
        if (totalRows <= 0) return 140;
        var hasFooter = !!(this.hasCategoryFooterBanner && this.hasCategoryFooterBanner());
        return 3 + (totalRows * rowH - (hasFooter ? 0 : rowGap)) + (hasFooter ? 40 : 0) + 20;
    },

    syncCategoryBarLayout: function() {
        var inCat = !!(this.app && this.app.tab === 1 && this.app.iptvView === "cat");
        var inEps = !!(inCat && this.app.catSubView === "episodes");
        var showBar = !!(this.app && this.app.tab === 1 && (!inCat || !inEps));
        var showDock = inCat ? this.hasCategoryDock() : false;
        var metaBar = document.getElementById("iptvMetaBar");
        var fixedHead = document.getElementById("catFixedHead");
        var focusDock = document.getElementById("catFocusDock");
        var showBanner = document.getElementById("catShowBanner");
        var gridSec = document.getElementById("appGridSec");
        if (metaBar) metaBar.style.display = showBar ? "block" : "none";
        if (fixedHead) {
            fixedHead.style.display = inCat ? "block" : "none";
            if (inCat) fixedHead.className = showBar ? "mc-cat-head-fixed with-iptv-bar" : "mc-cat-head-fixed";
        }
        if (focusDock) {
            focusDock.style.display = (inCat && showDock) ? "block" : "none";
        }
        if (showBanner) {
            showBanner.style.display = inEps ? "block" : "none";
        }
        if (gridSec && inCat) {
            var cls = "mc-app-grid-sec " + (showBar ? "with-cat-bar" : "with-cat-eps");
            if (inEps) cls += " with-show-banner";
            else if (showDock) cls += " with-dock";
            gridSec.className = cls;
        }
        if (showBar) this.renderIptvMetaBar();
    },

    hasIptvFilterQuery: function() {
        return !!(window.Main && Main.buildIptvFilterQuery && Main.buildIptvFilterQuery({}));
    },

    hasMetadataOnlyFilter: function() {
        return !!(window.Main && Main.buildIptvFilterQuery && Main.buildIptvFilterQuery({ skipType: true }));
    },

    hasActiveIptvView: function() {
        if (this.screen !== "app" || !this.app || this.app.tab !== 1) return false;
        if (this.app.iptvView === "cat") {
            return !!((this.app.catItems && this.app.catItems.length) || (this.app.catShows && this.app.catShows.length));
        }
        return !!(this.app.rows && this.app.rows.length && Main.iptvCategories && Main.iptvCategories.length > 1);
    },

    refreshVisibleAppRows: function() {
        if (this.screen !== "app" || !this.app || this.app.tab !== 1) return;
        if (this.app.iptvView === "rows") {
            for (var k = 0; k < 5; k++) this.ensureAppRow(this.app.rowIdx + k);
        }
    },

    applyCategoryList: function(rawCats) {
        var cats = rawCats || [];
        var names = ["Todas"];
        for (var ci = 0; ci < cats.length; ci++) {
            if (cats[ci] && cats[ci].name) names.push(cats[ci].name);
        }
        Main.iptvCategories = names;
        Main.iptvCategoryCounts = cats;
    },

    syncIptvCategories: function(force) {
        var fullQs = (window.Main && Main.buildIptvFilterQuery) ? Main.buildIptvFilterQuery({}) : "";
        var metaQs = (window.Main && Main.buildIptvFilterQuery) ? Main.buildIptvFilterQuery({ skipType: true }) : "";
        this.app.iptvCatFilterKey = fullQs;
        if (!metaQs && this.home && this.home.baseCategories && this.home.baseCategories.length && !force) {
            this.app.catReqSeq = (parseInt(this.app.catReqSeq, 10) || 0) + 1;
            this.app.catFilterLoading = false;
            this.applyCategoryList(this.home.baseCategories);
            this.buildAppRows();
            this.renderAppRows();
            for (var ak = 0; ak < 5; ak++) this.ensureAppRow(this.app.rowIdx + ak);
            this.updateAppScroll();
            this.refreshFocus();
            return;
        }
        if (!force && this.app.catFilterCache && this.app.catFilterCache[fullQs]) {
            this.app.catReqSeq = (parseInt(this.app.catReqSeq, 10) || 0) + 1;
            this.app.catFilterLoading = false;
            this.applyCategoryList(this.app.catFilterCache[fullQs]);
            this.buildAppRows();
            this.renderAppRows();
            for (var ck = 0; ck < 5; ck++) this.ensureAppRow(this.app.rowIdx + ck);
            this.updateAppScroll();
            this.refreshFocus();
            return;
        }
        var self = this;
        var seq = (parseInt(this.app.catReqSeq, 10) || 0) + 1;
        this.app.catReqSeq = seq;
        this.app.catFilterLoading = true;
        this.app.rows = [];
        this.renderAppRows();
        var reqUrl = PROXY_URL + "/api/iptv/categories?hide_empty=1&_t=" + (new Date().getTime()) + fullQs;
        Main.xhrGet(reqUrl, function(st, txt) {
            if (seq !== self.app.catReqSeq) return;
            self.app.catFilterLoading = false;
            if (st === 200) {
                try {
                    var raw = (JSON.parse(txt) || {}).categories || [];
                    if (!self.app.catFilterCache) self.app.catFilterCache = {};
                    self.app.catFilterCache[fullQs] = raw;
                    if (!metaQs && !fullQs && raw.length) self.home.baseCategories = raw;
                    self.applyCategoryList(raw);
                } catch (e) {}
            }
            self.buildAppRows();
            self.renderAppRows();
            for (var rk = 0; rk < 5; rk++) self.ensureAppRow(self.app.rowIdx + rk);
            self.updateAppScroll();
            self.refreshFocus();
        });
    },

    reloadCategoryWithFilters: function() {
        if (!this.app || this.app.iptvView !== "cat") return;
        this.app.catToken = (parseInt(this.app.catToken, 10) || 0) + 1;
        this.app.catLoading = false;
        this.app.catSubView = "";
        this.app.catShowTitle = "";
        this.app.catOffset = 0;
        this.app.cardIdx = 0;
        this.app.gridScrollY = 0;
        this.syncCategoryBarLayout();
        if (this.app.catIsSeries) this.loadSeriesShows();
        else this.loadMoreCategory(true);
    },

    activateIptvBarPill: function(idx) {
        var defs = this.iptvBarItems();
        if (idx < 0 || idx >= defs.length) return;
        this.app.barIdx = idx;
        var id = defs[idx].id;
        if (id === "catpick") {
            this.openMetaPicker("category", "iptv");
            return;
        }
        if (id === "genre" || id === "year") {
            this.openMetaPicker(id, "iptv");
            return;
        }
        if (id.indexOf("type:") === 0) {
            Main.iptvMediaType = id.substring(5);
        } else if (id === "rating") {
            var rOrder = ["", "8", "7", "6", "9"];
            var rIdx = rOrder.indexOf(String(Main.iptvMinRating || ""));
            Main.iptvMinRating = rOrder[(rIdx + 1) % rOrder.length];
        } else if (id === "sort") {
            var sOrder = ["", "rating", "year", "episodes", "az"];
            var sIdx = sOrder.indexOf(String(Main.iptvSort || ""));
            Main.iptvSort = sOrder[(sIdx + 1) % sOrder.length];
        } else if (id === "qual" && Main.iptvQualities) {
            Main.iptvQualIdx = (Main.iptvQualIdx + 1) % Main.iptvQualities.length;
        } else if (id === "audio" && Main.cycleIptvAudio) {
            var order = ["", "dub", "leg"];
            var ai = order.indexOf(Main.iptvAudio || "");
            Main.iptvAudio = order[(ai + 1) % order.length];
        } else if (id === "nohevc") {
            Main.iptvNoHevc = !Main.iptvNoHevc;
        } else if (id === "epg") {
            Main.iptvOnlyEpg = !Main.iptvOnlyEpg;
        } else if (id === "clear") {
            this.clearAllIptvFilters();
            return;
        }
        if (this.app && this.app.tab === 1 && this.app.iptvView === "cat") {
            this.reloadCategoryWithFilters();
            this.refreshFocus();
            return;
        }
        this.app.catPage = 1;
        this.app.rowIdx = 0;
        this.app.rowCardIdx = 0;
        this.app.rows = [];
        this.renderIptvMetaBar();
        this.syncIptvCategories(false);
    },

    clearAllIptvFilters: function() {
        var inCat = !!(this.app && this.app.tab === 1 && this.app.iptvView === "cat" && this.app.catSubView !== "episodes");
        if (!inCat) Main.iptvMediaType = "";
        Main.iptvQualIdx = 0;
        Main.iptvAudio = "";
        Main.iptvNoHevc = false;
        Main.iptvGenre = "";
        Main.iptvYear = "";
        Main.iptvMinRating = "";
        Main.iptvSort = "";
        Main.iptvOnlyEpg = false;
        this.app.barIdx = 0;
        this.focusArea = "iptvBar";
        if (inCat) {
            this.reloadCategoryWithFilters();
            this.refreshFocus();
            return;
        }
        this.app.catPage = 1;
        this.app.rowIdx = 0;
        this.app.rowCardIdx = 0;
        this.app.rows = [];
        this.renderIptvMetaBar();
        this.syncIptvCategories(false);
    },

    buildAppRows: function() {
        var self = this;
        var prev = {};
        var old = this.app.rows || [];
        var fullSig = (window.Main && Main.buildIptvFilterQuery) ? Main.buildIptvFilterQuery({}) : "";
        var catSig = (window.Main && Main.buildIptvFilterQuery) ? Main.buildIptvFilterQuery({ skipType: true }) : "";
        for (var oi = 0; oi < old.length; oi++) {
            if (old[oi] && old[oi].id) prev[old[oi].id] = old[oi];
        }
        function carry(row) {
            var wantSig = (row.kind === "iptv_fav") ? fullSig : catSig;
            var p = prev[row.id];
            if (p && p.filterSig === wantSig && (p.loaded || p.loading)) {
                var cntNow = (row.kind === "iptv_cat") ? self.categoryCount(row.query) : -1;
                if (p.empty && cntNow > 0) {
                    row.loaded = false;
                    row.loading = false;
                    row.empty = false;
                    row.items = [];
                    row.total = 0;
                    row.filterSig = wantSig;
                    return row;
                }
                return p;
            }
            row.filterSig = wantSig;
            return row;
        }
        if (this.app.catFilterLoading) {
            this.app.rows = [];
            return;
        }
        var cats = Main.iptvCategories || ["Todas"];
        var wantType = (window.Main && Main.iptvMediaType) ? Main.iptvMediaType : "";
        var normal = [];
        var favName = "";
        for (var i = 0; i < cats.length; i++) {
            var cname = String(cats[i] || "");
            if (!cname || cname === "Todas") continue;
            if (cname === "Favoritos") {
                if (this.categoryCount(cname) !== 0) favName = cname;
                continue;
            }
            if (this.categoryCount(cname) === 0) continue;
            if (wantType) {
                var cmt = this.categoryMediaType(cname);
                if (cmt && cmt !== "all" && cmt !== wantType) continue;
            }
            normal.push(cname);
        }
        var CAT_PAGE = 24;
        var page = Math.max(1, parseInt(this.app.catPage, 10) || 1);
        var totalCats = normal.length;
        var shown = Math.min(totalCats, CAT_PAGE * page);
        normal = normal.slice(0, shown);
        if (favName) normal.splice(Math.min(2, normal.length), 0, favName);

        var rows = [];
        function pushRow(cname) {
            var isFav = (cname === "Favoritos");
            rows.push(carry({
                id: isFav ? "iptv_fav" : ("iptv_cat:" + cname),
                title: isFav ? "Favoritos" : cname,
                kind: isFav ? "iptv_fav" : "iptv_cat",
                query: isFav ? "Favoritos" : cname,
                unit: "canais",
                items: [],
                loaded: false,
                loading: false,
                total: 0,
                offset: 0
            }));
        }
        for (var k = 0; k < normal.length; k++) pushRow(normal[k]);
        if (shown < totalCats) {
            rows.push({
                id: "iptv_morecats",
                title: "Categorias",
                kind: "morecats",
                query: "",
                unit: "categorias",
                items: [{ isMoreCats: true, remaining: totalCats - shown }],
                loaded: true,
                loading: false,
                total: totalCats - shown,
                offset: 0
            });
        }
        this.app.rows = rows;
        if (this.app.rowIdx >= rows.length) this.app.rowIdx = Math.max(0, rows.length - 1);
        if (this.app.rowIdx < 0) this.app.rowIdx = 0;
        if (this.app.rowCardIdx < 0) this.app.rowCardIdx = 0;
    },

    categoryCount: function(name) {
        var cc = Main.iptvCategoryCounts || [];
        for (var i = 0; i < cc.length; i++) {
            if (cc[i] && cc[i].name === name) return parseInt(cc[i].count, 10) || 0;
        }
        return -1;
    },

    showMoreCategories: function() {
        var oldLen = (this.app.rows || []).length;
        this.app.catPage = (parseInt(this.app.catPage, 10) || 1) + 1;
        this.buildAppRows();
        var firstNew = Math.max(0, oldLen - 1);
        if (firstNew >= this.app.rows.length) firstNew = Math.max(0, this.app.rows.length - 1);
        this.app.rowIdx = firstNew;
        this.app.rowCardIdx = 0;
        this.focusArea = "appRows";
        this.renderAppRows();
        this.updateAppScroll();
        this.refreshFocus();
        for (var k = 0; k < 4; k++) this.ensureAppRow(firstNew + k);
    },

    appRowCardHtml: function(it, id, last, rowIdx, itemIdx, containerPortrait) {
        var adapt = this.cardAdaptiveInfo(it, !!containerPortrait);
        var cls = "mc-card" + (last ? " last" : "") + adapt.extraCls;
        var dataLogo = adapt.canLogo ? ' data-canlogo="1"' : "";
        if (it.isSeeAll || it.isMoreCats) {
            var saClick = ' onclick="UI.activateAppRowCard(' + rowIdx + ',' + itemIdx + ');"';
            var saTitle = it.isMoreCats ? "Ver mais categorias" : "Ver mais";
            var saSub = it.isMoreCats ? (it.remaining + " restantes") : (it.title || "Abrir");
            return '<div id="' + id + '" class="' + cls + ' mc-card-seeall"' + saClick + '>' +
                '<div class="mc-card-iconbg"></div><div class="mc-card-icon">' + this.ic("grid") + '</div>' +
                '<div class="mc-card-text"><div class="mc-card-title">' + saTitle + '</div>' +
                '<div class="mc-card-sub">' + this.esc(saSub) + '</div></div></div>';
        }
        var dispA = this.cardDisplay(it, false);
        var badge = this.iptvBadgeHtml(it, dispA) + this.rightCornerBadgeHtml(it);
        var title = dispA.title || "Sem título";
        var sub = dispA.sub || "";
        var click = ' onclick="UI.activateAppRowCard(' + rowIdx + ',' + itemIdx + ');"';
        if (it.thumb || it.fallbackThumb) {
            var mediaHtml = this.cardMediaHtml(it, adapt);
            return '<div id="' + id + '" class="' + cls + '"' + dataLogo + click + '>' + mediaHtml +
                badge + '<div class="mc-card-text"><div class="mc-card-title">' + this.esc(title) + '</div>' +
                '<div class="mc-card-sub">' + this.esc(sub) + '</div></div></div>';
        }
        return '<div id="' + id + '" class="' + cls + ' mc-card-textonly"' + click + '>' +
            '<div class="mc-card-iconbg"></div><div class="mc-card-icon">' + this.ic("tv") + '</div>' +
            badge + '<div class="mc-card-text"><div class="mc-card-title">' + this.esc(title) + '</div>' +
            '<div class="mc-card-sub">' + this.esc(sub) + '</div></div></div>';
    },

    appRowCardsHtml: function(row, rowIdx) {
        var items = row.items || [];
        if (!items.length) {
            return '<div class="mc-row-loading">' + (row.empty ? "Sem canais agora" : "Carregando...") + '</div>';
        }
        var cols = this.appRowCols(row);
        var isP = (cols === 5);
        var total = items.length;
        var maxOffset = Math.max(0, total - cols);
        if ((row.offset || 0) > maxOffset) row.offset = maxOffset;
        if ((row.offset || 0) < 0) row.offset = 0;
        var start = row.offset || 0;
        var max = Math.min(total, start + cols);
        var html = "";
        for (var i = start; i < max; i++) {
            html += this.appRowCardHtml(items[i], "appRowCard-" + rowIdx + "-" + (i - start), (i === max - 1), rowIdx, i, isP);
        }
        return html;
    },

    renderAppRows: function() {
        var wrap = document.getElementById("appRows");
        if (!wrap) return;
        var rows = this.app.rows || [];
        if (!rows.length) {
            var emptyHtml = "";
            if (this.app.catFilterLoading) {
                emptyHtml = '<div class="mc-row-loading" style="height:120px;line-height:120px;">Carregando categorias filtradas...</div>';
            } else if (this.hasIptvFilterQuery()) {
                emptyHtml = '<div class="mc-row-loading" style="height:auto;padding:42px 20px;line-height:22px;">' +
                    'Nenhum conteúdo encontrado para os filtros selecionados.<br/>' +
                    '<span class="mc-btn-primary" style="margin-top:14px;cursor:pointer;" onclick="UI.clearAllIptvFilters();">Limpar filtros</span></div>';
            } else if (!Main.iptvCategories || Main.iptvCategories.length <= 1) {
                emptyHtml = '<div class="mc-row-loading" style="height:120px;line-height:120px;">Carregando categorias...</div>';
            } else {
                emptyHtml = '<div class="mc-row-loading" style="height:120px;line-height:120px;">Nenhuma categoria. Adicione listas M3U.</div>';
            }
            wrap.innerHTML = emptyHtml;
            return;
        }
        var html = "";
        for (var i = 0; i < rows.length; i++) {
            var row = rows[i];
            var cols = this.appRowCols(row);
            var rowCls = "mc-hrow" + (cols === 5 ? " mc-hrow-portrait" : "");
            var meta = row.loaded ? (row.total ? (row.total + " " + (row.unit || "canais")) : "") : "";
            html += '<section class="' + rowCls + '" id="appRowSec-' + i + '">' +
                '<div class="mc-sec-head"><span>' + this.esc(row.title) + '</span>' +
                '<span class="mc-sec-meta" id="appRowMeta-' + i + '">' + this.esc(meta) + '</span></div>' +
                '<div class="mc-rail-wrap mc-rail-wrap-noarrow">' +
                '<div class="mc-rail" id="appRowRail-' + i + '">' + this.appRowCardsHtml(row, i) + '</div>' +
                '</div></section>';
        }
        wrap.innerHTML = html;
    },

    renderAppRow: function(idx) {
        var row = this.app.rows[idx];
        if (!row) return;
        var cols = this.appRowCols(row);
        var sec = document.getElementById("appRowSec-" + idx);
        if (sec) sec.className = "mc-hrow" + (cols === 5 ? " mc-hrow-portrait" : "");
        var rail = document.getElementById("appRowRail-" + idx);
        if (rail) rail.innerHTML = this.appRowCardsHtml(row, idx);
        var meta = document.getElementById("appRowMeta-" + idx);
        if (meta) meta.innerHTML = this.esc(row.loaded ? (row.total ? (row.total + " " + (row.unit || "canais")) : "") : "");
    },

    ensureAppRow: function(idx) {
        var rows = this.app.rows || [];
        var row = rows[idx];
        if (!row || row.loaded || row.loading) return;
        if (row.kind === "morecats") return;
        if (row.kind === "iptv_cat" && this.categoryCount(row.query) === 0) {
            // The facets endpoint already says every channel in this category
            // is hidden/bad. Don't ask /series: it groups the raw catalog and
            // would show shows whose episodes are all inaccessible.
            row.loading = false;
            row.loaded = true;
            row.empty = true;
            row.items = [];
            row.total = 0;
            this.renderAppRow(idx);
            return;
        }
        var self = this;
        row.loading = true;
        this.renderAppRow(idx);
        var filterQs = (window.Main && Main.buildIptvFilterQuery) ? Main.buildIptvFilterQuery({ skipType: row.kind !== "iptv_fav" }) : "";
        var isSeries = this.isSeriesCategory(row.query || "");
        if (isSeries) {
            var surl = PROXY_URL + "/api/iptv/series?limit=12&_t=" + new Date().getTime() + filterQs;
            if (row.query) surl += "&cat=" + encodeURIComponent(row.query);
            Main.xhrGet(surl, function(st, txt) {
                var curIdx = self.app.rows ? self.app.rows.indexOf(row) : -1;
                if (curIdx === -1) return;
                row.loading = false;
                row.loaded = true;
                var shows = [];
                if (st === 200) {
                    try {
                        var d = JSON.parse(txt) || {};
                        var raw = d.shows || [];
                        for (var i = 0; i < raw.length; i++) {
                            if (!raw[i] || !raw[i].title) continue;
                            shows.push(self.formatSeriesShowCard(raw[i], row.query || ""));
                        }
                        row.total = (typeof d.total === "number") ? d.total : shows.length;
                    } catch (e) { shows = []; }
                }
                if (!shows.length) {
                    row.empty = true;
                    row.items = [];
                    self.renderAppRow(curIdx);
                    return;
                }
                row.empty = false;
                row.items = [{ isSeeAll: true, seeAllCat: row.query, title: row.title }]
                    .concat(shows.slice(0, 8));
                self.dedupeAppRows();
                curIdx = self.app.rows ? self.app.rows.indexOf(row) : curIdx;
                if (curIdx === -1) return;
                self.renderAppRow(curIdx);
                if (self.focusArea === "appRows" && self.app.rowIdx === curIdx) self.refreshFocus();
            });
            return;
        }
        var url = PROXY_URL + "/api/iptv/channels?compact=1&limit=8&_t=" + new Date().getTime() + filterQs;
        if (row.query) url += "&cat=" + encodeURIComponent(row.query);
        Main.xhrGet(url, function(st, txt) {
            var curIdx = self.app.rows ? self.app.rows.indexOf(row) : -1;
            if (curIdx === -1) return;
            row.loading = false;
            row.loaded = true;
            var chans = [];
            if (st === 200) {
                try {
                    var d = JSON.parse(txt) || {};
                    chans = Main.mapIptvArray(d.channels || []);
                    row.total = (typeof d.total === "number") ? d.total : chans.length;
                } catch (e) { chans = []; }
            }
            if (!chans.length) {
                // Keep the row in place and show an empty state. Splicing it
                // out made categories "disappear" and shifted the whole home.
                row.empty = true;
                row.loaded = true;
                row.items = [];
                self.renderAppRow(curIdx);
                return;
            }
            row.empty = false;
            row.items = [{ isSeeAll: true, seeAllCat: row.query, title: row.title }]
                .concat(chans.slice(0, 8));
            self.dedupeAppRows();
            curIdx = self.app.rows ? self.app.rows.indexOf(row) : curIdx;
            if (curIdx === -1) return;
            self.renderAppRow(curIdx);
            if (self.focusArea === "appRows" && self.app.rowIdx === curIdx) self.refreshFocus();
        });
    },

    dedupeAppRows: function() {
        var seen = {};
        var rows = this.app.rows || [];
        for (var i = 0; i < rows.length; i++) {
            var row = rows[i];
            if (!row.loaded || !row.items) continue;
            var isCatRow = (row.kind === "iptv_cat");
            var localSeen = isCatRow ? {} : seen;
            var kept = [];
            for (var j = 0; j < row.items.length; j++) {
                var it = row.items[j];
                if (it.isSeeAll || it.isMoreCats || it.isShow) { kept.push(it); continue; }
                var key = it.id || it.url || it.title;
                if (!key || localSeen[key]) continue;
                localSeen[key] = 1;
                kept.push(it);
            }
            if (kept.length !== row.items.length) {
                row.items = kept;
                this.renderAppRow(i);
            }
        }
    },

    pageAppRow: function(idx, dir) {
        var row = this.app.rows[idx];
        if (!row || !row.items || !row.items.length) return;
        var cols = this.appRowCols(row);
        var total = row.items.length;
        var maxOffset = Math.max(0, total - cols);
        var next = (row.offset || 0) + dir * cols;
        if (next < 0) next = 0;
        if (next > maxOffset) next = maxOffset;
        row.offset = next;
        this.app.rowIdx = idx;
        this.app.rowCardIdx = Math.min(next, total - 1);
        if (this.app.rowCardIdx < 0) this.app.rowCardIdx = 0;
        this.focusArea = "appRows";
        this.renderAppRow(idx);
        this.updateAppScroll();
        this.refreshFocus();
    },

    activateAppRowCard: function(rowIdx, itemIdx) {
        var row = this.app.rows[rowIdx];
        if (!row || !row.items || !row.items[itemIdx]) return;
        this.app.rowIdx = rowIdx;
        this.app.rowCardIdx = itemIdx;
        var it = row.items[itemIdx];
        if (it.isMoreCats) {
            this.showMoreCategories();
            return;
        }
        if (it.isSeeAll) {
            this.openCategory(it.seeAllCat || row.query, row.title);
            return;
        }
        if (it.isShow) {
            this.openCategory(row.query, row.title, it.showKey);
            return;
        }
        this.playItem(it, "app");
        if (window.Main && Main.seedPlaybackQueue) {
            var grp = (row.kind === "iptv_cat" && row.query) ? row.query : (it.group || "");
            Main.seedPlaybackQueue(it, row.items || [], { group: grp, useAppFilters: (row.kind === "iptv_cat") });
        }
    },

    goAppRow: function(idx) {
        var rows = this.app.rows || [];
        if (!rows.length) return;
        if (this.focusArea !== "appRows") this.app.rowCardIdx = 0;
        if (idx < 0) idx = 0;
        if (idx >= rows.length) idx = rows.length - 1;
        this.app.rowIdx = idx;
        this.focusArea = "appRows";
        var row = rows[idx];
        if (row) {
            if (row.items && row.items.length) {
                if (this.app.rowCardIdx >= row.items.length) this.app.rowCardIdx = row.items.length - 1;
                if (this.app.rowCardIdx < 0) this.app.rowCardIdx = 0;
                var cols = this.appRowCols(row);
                var off = row.offset || 0;
                if (this.app.rowCardIdx < off) row.offset = this.app.rowCardIdx;
                if (this.app.rowCardIdx > off + cols - 1) row.offset = this.app.rowCardIdx - (cols - 1);
                if (row.offset > Math.max(0, row.items.length - cols)) row.offset = Math.max(0, row.items.length - cols);
                this.renderAppRow(idx);
            } else {
                this.renderAppRow(idx);
            }
        }
        this.ensureAppRow(idx);
        this.ensureAppRow(idx + 1);
        this.ensureAppRow(idx + 2);
        this.ensureAppRow(idx + 3);
        this.ensureAppRow(idx + 4);
        this.updateAppScroll();
        this.refreshFocus();
    },

    updateAppScroll: function() {
        var el = document.getElementById("appScroll");
        if (!el) return;
        var rowsSec = document.getElementById("appRowsSec");
        var rows = this.app.rows || [];
        var fallbackViewH = (this.app.tab === 1 && this.app.iptvView !== "cat") ? 438 : 476;
        var viewH = (rowsSec && rowsSec.clientHeight > 0) ? rowsSec.clientHeight : fallbackViewH;
        var domH = el.offsetHeight || el.scrollHeight || 0;
        var contentH = Math.max(domH, rows.length * 148 + 26);
        var max = Math.max(0, contentH - viewH);
        var scroll = 0;
        if (this.focusArea === "appRows") {
            var sec = document.getElementById("appRowSec-" + this.app.rowIdx);
            scroll = sec ? Math.max(0, sec.offsetTop - 6) : (this.app.rowIdx * 148);
        }
        if (scroll < 0) scroll = 0;
        if (scroll > max) scroll = max;
        this.app.rowScrollY = scroll;
        el.style.top = (-scroll) + "px";
    },

    /* ---------- YOUTUBE VERTICAL GRID ---------- */
    appGridCardHtml: function(it, idx, last) {
        var cls = "mc-card" + (last ? " last" : "");
        var img = it.thumb ? (' style="background-image:url(&quot;' + this.esc(it.thumb) + '&quot;);"') : "";
        var badge = '<span class="mc-card-badge yt">YOUTUBE</span>';
        if (it.duration) badge += '<span class="mc-card-badge dur">' + this.esc(it.duration) + '</span>';
        var title = it.title || "Vídeo";
        var sub = it.sub || "";
        var click = ' onclick="UI.activateAppGridCard(' + idx + ');"';
        if (it.thumb) {
            return '<div id="appGridCard-' + idx + '" class="' + cls + '"' + click + '>' +
                '<div class="mc-card-img"' + img + '></div><div class="mc-card-shade"></div>' +
                badge + '<div class="mc-card-text"><div class="mc-card-title">' + this.esc(title) + '</div>' +
                '<div class="mc-card-sub">' + this.esc(sub) + '</div></div></div>';
        }
        return '<div id="appGridCard-' + idx + '" class="' + cls + ' mc-card-textonly"' + click + '>' +
            '<div class="mc-card-iconbg"></div><div class="mc-card-icon">' + this.ic("youtube") + '</div>' +
            badge + '<div class="mc-card-text"><div class="mc-card-title">' + this.esc(title) + '</div>' +
            '<div class="mc-card-sub">' + this.esc(sub) + '</div></div></div>';
    },

    renderAppGrid: function() {
        var grid = document.getElementById("appGrid");
        if (!grid) return;
        var items = this.app.items || [];
        if (!items.length) {
            grid.innerHTML = '<div class="mc-row-loading" style="height:120px;line-height:120px;">Carregando vídeos...</div>';
            return;
        }
        var cols = 4;
        var html = "";
        for (var i = 0; i < items.length; i += cols) {
            html += '<div class="mc-grid-row">';
            var rowEnd = Math.min(i + cols, items.length);
            for (var j = i; j < rowEnd; j++) {
                html += this.appGridCardHtml(items[j], j, (j === rowEnd - 1));
            }
            html += '</div>';
        }
        if (Main.ytMoreLoading) {
            html += '<div class="mc-grid-load">Carregando mais vídeos...</div>';
        } else if (!Main.ytMoreExhausted) {
            html += '<div class="mc-grid-load">Continue descendo para carregar mais</div>';
        }
        grid.innerHTML = html;
    },

    activateAppGridCard: function(idx) {
        var it = (this.app.items || [])[idx];
        if (!it) return;
        Main.cardIdx = idx;
        this.app.cardIdx = idx;
        this.playItem(it, "app");
        if (window.Main && Main.seedPlaybackQueue) {
            Main.seedPlaybackQueue(it, this.app.items || [], { group: it.group || "", useAppFilters: false });
        }
    },

    updateAppGridScroll: function() {
        var el = document.getElementById("appGridScroll");
        if (!el) return;
        var gridSec = document.getElementById("appGridSec");
        var items = this.app.items || [];
        var rowH = 118;
        var cols = 4;
        var totalRows = Math.ceil(items.length / cols);
        var viewH = (gridSec && gridSec.clientHeight > 0) ? gridSec.clientHeight : 476;
        var domH = el.offsetHeight || el.scrollHeight || 0;
        var contentH = Math.max(domH, totalRows * rowH + 40);
        var max = Math.max(0, contentH - viewH);
        var focusedRow = Math.floor(this.app.cardIdx / cols);
        var scroll = (this.focusArea === "grid") ? (focusedRow * rowH - 60) : 0;
        if (scroll < 0) scroll = 0;
        if (scroll > max) scroll = max;
        this.app.gridScrollY = scroll;
        el.style.top = (-scroll) + "px";
    },

    maybeLoadMoreYt: function() {
        if (this.app.tab !== 0) return;
        if (Main.ytMoreLoading || Main.ytMoreExhausted) return;
        Main.loadNextYtMore();
    },

    /* ---------- IPTV FULL CATEGORY (Ver mais) ---------- */
    openCategory: function(catName, catTitle, showKey) {
        var token = (parseInt(this.app.catToken, 10) || 0) + 1;
        this.app.catToken = token;
        if (this.app.iptvView !== "cat") {
            this.app.prevItems = Main.items || [];
            this.app.prevCardIdx = Main.cardIdx || 0;
        }
        this.app.iptvView = "cat";
        this.app.catName = catName || "";
        this.app.catTitle = catTitle || catName || "";
        this.app.catItems = [];
        this.app.catOffset = 0;
        this.app.catHasMore = false;
        this.app.catLoading = false;
        this.app.catIsSeries = this.isSeriesCategory(catName || "");
        this.app.catShows = [];
        this.app.catShowLimit = 80;
        this.app.catEpisodes = [];
        this.app.catEpsTotal = 0;
        this.app.catEpsOffset = 0;
        this.app.catEpLimit = 100;
        this.app.catEpsHasMore = false;
        this.app.catEpsLoading = false;
        this.app.catHasMultiGenre = false;
        this.app.barIdx = 0;
        this.app.cardIdx = 0;
        this.app.gridScrollY = 0;
        this.focusArea = "catGrid";
        if (showKey) {
            // Straight from a home show card: go to the episode list and skip
            // loading a category page we would not display.
            this.app.catSubView = "episodes";
            this.app.catShowTitle = showKey;
            this.app.catLoading = true;
            this.renderApp(true);
            this.loadShowEpisodes(showKey);
            return;
        }
        this.app.catSubView = "";
        this.app.catShowTitle = "";
        var catCnt = this.categoryCount(catName);
        if (catCnt === 0) this.focusArea = "iptvBar";
        this.renderApp(true);
        var self = this;
        if (window.Main && Main.loadIptvFilterFacets && catName) {
            Main.loadIptvFilterFacets({ cat: catName, facet: "genre", skipType: true, skipEpg: true, skipGenre: true, skipYear: true, skipRating: true, skipSort: true }, function(facets) {
                if (token !== (parseInt(self.app.catToken, 10) || 0)) return;
                if (!self.app || self.app.iptvView !== "cat" || self.app.catName !== catName || self.app.catSubView === "episodes") return;
                var gmap = (facets && facets.genres) ? facets.genres : {};
                var gCnt = 0;
                for (var gk in gmap) {
                    if (gmap.hasOwnProperty(gk) && gk && Number(gmap[gk] || 0) > 0) gCnt++;
                }
                if ((gCnt > 1) !== !!self.app.catHasMultiGenre) {
                    var focusedId = "";
                    var oldDefs = self.iptvBarItems();
                    if (self.focusArea === "iptvBar" && oldDefs[self.app.barIdx || 0]) {
                        focusedId = oldDefs[self.app.barIdx || 0].id;
                    }
                    self.app.catHasMultiGenre = (gCnt > 1);
                    if (focusedId) {
                        var newDefs = self.iptvBarItems();
                        for (var ni = 0; ni < newDefs.length; ni++) {
                            if (newDefs[ni].id === focusedId) { self.app.barIdx = ni; break; }
                        }
                    }
                    self.renderIptvMetaBar();
                    if (self.focusArea === "iptvBar") self.refreshFocus();
                }
            });
        }
        if (catCnt === 0) return;
        if (this.app.catIsSeries) this.loadSeriesShows();
        else this.loadMoreCategory(true);
    },

    closeCategory: function() {
        this._searchReturnAfterShow = false;
        this.app.catToken = (parseInt(this.app.catToken, 10) || 0) + 1;
        this.app.catLoading = false;
        this.app.catSubView = "";
        this.app.iptvView = "rows";
        this.app.catName = "";
        this.app.catItems = [];
        if (this.app.prevItems) {
            Main.items = this.app.prevItems;
            Main.cardIdx = this.app.prevCardIdx || 0;
            this.app.prevItems = null;
        }
        this.focusArea = "appRows";
        this.renderApp(true);
        if (window.Main && Main.pendingUpdate) {
            Main.pendingUpdate = false;
            this.loadHome(true);
        }
    },

    appBack: function() {
        if (this.app.tab === 1 && this.app.iptvView === "cat") { this.catBackAction(); return; }
        this.openHome();
    },

    loadMoreCategory: function(reset, done) {
        if (this.app.catLoading) return;
        var self = this;
        var token = parseInt(this.app.catToken, 10) || 0;
        var offset = reset ? 0 : this.app.catOffset;
        this.app.catLoading = true;
        if (reset) { this.app.catItems = []; this.app.catOffset = 0; this.renderCategoryGrid(); }
        var isEps = (this.app.catSubView === "episodes");
        var filterQs = (window.Main && Main.buildIptvFilterQuery)
            ? Main.buildIptvFilterQuery(
                isEps
                    ? { skipType: true, skipEpg: true, skipGenre: true, skipYear: true, skipRating: true, skipSort: true }
                    : { skipType: true }
            )
            : "";
        var url = PROXY_URL + "/api/iptv/channels?compact=1&limit=20&offset=" + offset + "&_t=" + new Date().getTime() + filterQs;
        if (this.app.catName) url += "&cat=" + encodeURIComponent(this.app.catName);
        if (this.app.catSubView === "episodes" && this.app.catShowTitle) {
            url += "&q=" + encodeURIComponent(this.app.catShowTitle);
        }
        Main.xhrGet(url, function(st, txt) {
            if (token !== (parseInt(self.app.catToken, 10) || 0)) return;
            self.app.catLoading = false;
            if (st === 200) {
                try {
                    var d = JSON.parse(txt) || {};
                    var batch = Main.mapIptvArray(d.channels || []);
                    if (reset) self.app.catItems = batch;
                    else self.app.catItems = self.app.catItems.concat(batch);
                    self.app.catOffset += batch.length;
                    self.app.catHasMore = !!d.has_more;
                    if (self.app.catIsSeries && self.app.catSubView !== "episodes") self.buildSeriesShows();
                } catch (e) {}
            }
            self.renderCategoryGrid();
            if (self.app.iptvView === "cat") {
                // Keep the player tray / CH+/- scoped to this category too.
                Main.items = self.app.catItems;
            }
            if (typeof done === "function") done();
            if (self.focusArea === "catGrid") self.refreshFocus();
        });
    },

    loadSeriesShows: function() {
        var self = this;
        var token = parseInt(this.app.catToken, 10) || 0;
        this.app.catLoading = true;
        this.app.catShows = [];
        this.app.catShowLimit = 80;
        this.renderCategoryGrid();
        var filterQs = (window.Main && Main.buildIptvFilterQuery)
            ? Main.buildIptvFilterQuery({ skipType: true, skipEpg: true })
            : "";
        var url = PROXY_URL + "/api/iptv/series?cat=" + encodeURIComponent(this.app.catName || "") +
            filterQs + "&_t=" + new Date().getTime();
        Main.xhrGet(url, function(st, txt) {
            if (token !== (parseInt(self.app.catToken, 10) || 0)) return;
            if (self.app.iptvView !== "cat") return;
            self.app.catLoading = false;
            if (st === 200) {
                try {
                    var d = JSON.parse(txt) || {};
                    var raw = d.shows || [];
                    var shows = [];
                    for (var i = 0; i < raw.length; i++) {
                        if (!raw[i] || !raw[i].title) continue;
                        shows.push(self.formatSeriesShowCard(raw[i], self.app.catName || ""));
                    }
                    self.app.catShows = shows;
                } catch (e) { self.app.catShows = []; }
            }
            self.renderCategoryGrid();
            self.updateCategoryScroll();
            if (self.focusArea === "catGrid") self.refreshFocus();
        });
    },

    cardDisplay: function(it, insideShow) {
        if (!it) return { title: "Sem título", sub: "", epBadge: "", ep: null };
        if (window.Main && typeof Main.formatCardDisplay === "function") {
            return Main.formatCardDisplay(it, insideShow);
        }
        return {
            title: it.title || "Sem título",
            sub: it.nowProgram || it.sub || "",
            epBadge: "",
            ep: null
        };
    },

    iptvBadgeHtml: function(it, disp) {
        var lbl = (it && it.continueBadge) ? it.continueBadge : ((it && it.isShow) ? 'SÉRIE' : ((disp && disp.epBadge) || (it && it.isVod ? 'SOB DEMANDA' : 'AO VIVO')));
        var cls = ((it && (it.continueBadge || it.isShow || it.isVod)) || (disp && disp.epBadge)) ? 'vod' : 'live';
        return '<span class="mc-card-badge ' + cls + '">' + this.esc(lbl) + '</span>';
    },

    rightCornerBadgeHtml: function(it) {
        if (!it) return "";
        if (it.isShow && it.rating > 0) {
            return '<span class="mc-card-badge dur rating">&#9733; ' + this.esc(String(it.rating)) + '</span>';
        }
        if (it.watchLabel) {
            return '<span class="mc-card-badge dur">&#9733; ' + this.esc(it.watchLabel) + '</span>';
        }
        if (!it.isShow && it.duration) {
            return '<span class="mc-card-badge dur">' + this.esc(it.duration) + '</span>';
        }
        if (it.rating > 0) {
            return '<span class="mc-card-badge dur rating">&#9733; ' + this.esc(String(it.rating)) + '</span>';
        }
        return "";
    },

    seriesShowKey: function(title) {
        return (window.Main && Main.seriesShowKey) ? Main.seriesShowKey(title) : String(title || "");
    },

    buildSeriesShows: function() {
        var map = {};
        var order = [];
        var items = this.app.catItems || [];
        for (var i = 0; i < items.length; i++) {
            var it = items[i];
            var key = this.seriesShowKey(it.title || "");
            if (!key) continue;
            if (!map[key]) {
                map[key] = {
                    id: "show:" + key,
                    title: key,
                    sub: "",
                    isShow: true,
                    items: [],
                    thumb: it.thumb || "",
                    fallbackThumb: it.fallbackThumb || ""
                };
                order.push(key);
            }
            map[key].items.push(it);
        }
        this.app.catShows = [];
        for (var j = 0; j < order.length; j++) {
            var show = map[order[j]];
            show.sub = show.items.length + " episódios";
            this.app.catShows.push(show);
        }
    },

    catGridActivate: function(idx) {
        if (this.app.catIsSeries && this.app.catSubView !== "episodes") this.openSeriesShow(idx);
        else this.activateCategoryCard(idx);
    },

    episodeSortKey: function(title) {
        return (window.Main && Main.episodeSortKey) ? Main.episodeSortKey(title) : [99, 9999];
    },

    sortEpisodes: function(list) {
        return (window.Main && Main.sortEpisodes) ? Main.sortEpisodes(list) : list;
    },

    openSeriesShow: function(idx) {
        var show = (this.app.catShows || [])[idx];
        if (!show) return;
        this.app.catSavedShowIdx = idx;
        this.app.catShowTitle = show.title;
        this.app.catShowInfo = {
            title: show.title,
            rating: show.rating || 0,
            year: show.year || 0,
            tmdbGenre: show.tmdbGenre || "",
            plot: show.plot || "",
            trailerId: show.trailerId || "",
            backdrop: show.backdrop || "",
            cover: show.thumb || ""
        };
        this.app.catEpisodes = [];
        this.app.catEpsTotal = 0;
        this.app.catEpsOffset = 0;
        this.app.catEpLimit = 100;
        this.app.catEpsHasMore = false;
        this.app.catEpsLoading = false;
        this.app.catSubView = "episodes";
        this.app.catLoading = true;
        this.app.cardIdx = 0;
        this.focusArea = "catGrid";
        Main.items = this.app.catEpisodes;
        this.syncCategoryBarLayout();
        this.renderCategoryGrid();
        this.updateCategoryScroll();
        this.refreshFocus();
        if (window.Main && Main.syncResumesFromServer) Main.syncResumesFromServer(false);
        this.loadShowEpisodes(show.title);
        this.fetchShowStripMeta(show.title);
    },

    cleanShowCompareKey: function(s) {
        var t = String(s || "");
        if (window.Main && Main.cleanDisplayTitle) t = Main.cleanDisplayTitle(t);
        return t.replace(/^[-+]\s+/, "").replace(/\s+/g, " ").replace(/^\s+|\s+$/g, "").toLowerCase();
    },

    loadShowEpisodes: function(title, offset, skipCat) {
        // The server returns the whole show up to limit=500 per page. Novels
        // routinely have 1000+ episodes, so the list is fetched incrementally
        // and only the first 100 cards are rendered at a time (WebKit TVs get
        // sluggish with 500+ DOM cards).
        var self = this;
        var token = parseInt(this.app.catToken, 10) || 0;
        var start = parseInt(offset, 10) || 0;
        var first = start === 0;
        if (first) {
            this.app.catEpisodes = [];
            this.app.catEpsTotal = 0;
            this.app.catEpsOffset = 0;
            this.app.catEpLimit = 100;
            this.app.catEpsHasMore = false;
            this.app.catEpsLoading = false;
            this.app.catLoading = true;
        } else {
            this.app.catEpsLoading = true;
        }
        var filterQs = (window.Main && Main.buildIptvFilterQuery)
            ? Main.buildIptvFilterQuery({ skipType: true, skipGenre: true, skipYear: true, skipRating: true, skipSort: true })
            : "";
        var url = PROXY_URL + "/api/iptv/channels?compact=1&limit=500&offset=" + start + "&_t=" + new Date().getTime() + filterQs;
        if (!skipCat && this.app.catName) url += "&cat=" + encodeURIComponent(this.app.catName);
        url += "&q=" + encodeURIComponent(title || "");
        var wantNorm = this.cleanShowCompareKey(title);
        Main.xhrGet(url, function(st, txt) {
            if (token !== (parseInt(self.app.catToken, 10) || 0)) return;
            if (self.app.catSubView !== "episodes" || self.cleanShowCompareKey(self.app.catShowTitle) !== wantNorm) return;
            if (st !== 200) {
                self.app.catLoading = false;
                self.app.catEpsLoading = false;
                self.renderCategoryGrid();
                return;
            }
            var gotEps = 0;
            try {
                var d = JSON.parse(txt) || {};
                var batch = Main.mapIptvArray(d.channels || []);
                var raw = batch.length;
                var episodes = first ? [] : (self.app.catEpisodes || []);
                for (var i = 0; i < batch.length; i++) {
                    if (self.cleanShowCompareKey(self.seriesShowKey(batch[i].title || "")) !== wantNorm) continue;
                    episodes.push(batch[i]);
                }
                gotEps = episodes.length;
                if (first && gotEps === 0 && !skipCat && self.app.catName) {
                    self.loadShowEpisodes(title, 0, true);
                    return;
                }
                self.app.catLoading = false;
                self.app.catEpsLoading = false;
                self.app.catEpisodes = (window.Main && Main.dedupeAndSortEpisodes)
                    ? Main.dedupeAndSortEpisodes(episodes)
                    : self.sortEpisodes(episodes);
                self.app.catEpsTotal = parseInt(d.total || 0, 10) || (start + raw);
                self.app.catEpsOffset = start + raw;
                self.app.catEpsHasMore = raw > 0 && self.app.catEpsOffset < self.app.catEpsTotal;
                if (!first && raw > 0) {
                    self.app.catEpLimit = Math.min(self.app.catEpisodes.length, (parseInt(self.app.catEpLimit, 10) || 100) + 100);
                }
                Main.items = self.app.catEpisodes;
                var visible = self.visibleCatItems().length;
                if (self.app.cardIdx >= visible) {
                    self.app.cardIdx = Math.max(0, visible - 1);
                }
            } catch (e) {
                self.app.catLoading = false;
                self.app.catEpsLoading = false;
                if (first) self.app.catEpisodes = [];
            }
            self.renderCategoryGrid();
            self.updateCategoryScroll();
            self.refreshFocus();
        });
    },

    closeSeriesShow: function() {
        if (this._searchReturnAfterShow) {
            this._searchReturnAfterShow = false;
            this.app.catSubView = "";
            this.app.catEpisodes = [];
            this.app.catLoading = false;
            this.showView("search");
            this.stopViewerPoll();
            this.stopHomeLive();
            this.bindSearchInput();
            this.focusArea = "searchResults";
            this.renderSearchResults();
            this.updateSearchScroll();
            this.refreshFocus();
            return;
        }
        if (!this.app.catName) {
            this.closeCategory();
            return;
        }
        this.app.catSubView = "";
        this.app.catEpisodes = [];
        this.app.catEpsTotal = 0;
        this.app.catEpsOffset = 0;
        this.app.catEpLimit = 100;
        this.app.catEpsHasMore = false;
        this.app.catEpsLoading = false;
        this.app.catLoading = false;
        var visShows = this.visibleCatItems();
        var savedIdx = (typeof this.app.catSavedShowIdx === "number" && this.app.catSavedShowIdx >= 0) ? this.app.catSavedShowIdx : 0;
        if (savedIdx >= visShows.length) savedIdx = Math.max(0, visShows.length - 1);
        this.app.cardIdx = savedIdx;
        this.focusArea = "catGrid";
        this.syncCategoryBarLayout();
        this.renderCategoryGrid();
        this.updateCategoryScroll();
        this.refreshFocus();
        if (this.app.catIsSeries && !(this.app.catShows || []).length) {
            // Opened straight from a home show card: the shows grid was never
            // loaded, so fill it before the user lands on an empty screen.
            this.loadSeriesShows();
        }
    },

    catBackAction: function() {
        if (this.app.catSubView === "episodes") this.closeSeriesShow();
        else this.closeCategory();
    },

    visibleCatItems: function() {
        if (this.app.catSubView === "episodes") {
            var eps = this.app.catEpisodes || [];
            var elim = parseInt(this.app.catEpLimit, 10) || 100;
            return eps.slice(0, elim);
        }
        if (this.app.catIsSeries) {
            var all = this.app.catShows || [];
            var lim = parseInt(this.app.catShowLimit, 10) || 80;
            return all.slice(0, lim);
        }
        return this.app.catItems || [];
    },

    showMoreShows: function() {
        this.app.catShowLimit = (parseInt(this.app.catShowLimit, 10) || 80) + 80;
        this.renderCategoryGrid();
        this.updateCategoryScroll();
        this.refreshFocus();
    },

    showMoreEpisodes: function() {
        if (this.app.catSubView !== "episodes") return;
        var eps = this.app.catEpisodes || [];
        var lim = parseInt(this.app.catEpLimit, 10) || 100;
        if (lim < eps.length) {
            this.app.catEpLimit = lim + 100;
            this.renderCategoryGrid();
            this.updateCategoryScroll();
            this.refreshFocus();
            return;
        }
        if (this.app.catEpsHasMore && !this.app.catEpsLoading && !this.app.catLoading) {
            this.app.catEpsLoading = true;
            this.renderCategoryGrid();
            this.loadShowEpisodes(this.app.catShowTitle, this.app.catEpsOffset);
        }
    },

    renderCategoryGrid: function() {
        var grid = document.getElementById("appGrid");
        if (!grid) return;
        var fixedHead = document.getElementById("catFixedHead");
        var focusDock = document.getElementById("catFocusDock");
        var showMode = this.app.catIsSeries && this.app.catSubView !== "episodes";
        var items = this.visibleCatItems();
        var totalShows = showMode
            ? (this.app.catShows || []).length
            : (this.app.catSubView === "episodes"
                ? (parseInt(this.app.catEpsTotal, 10) || items.length)
                : items.length);
        var showClean = (window.Main && Main.cleanDisplayTitle) ? Main.cleanDisplayTitle(this.app.catShowTitle || "") : (this.app.catShowTitle || "");
        var headTitle = showMode
            ? this.app.catTitle
            : (this.app.catSubView === "episodes"
                ? ("Séries • " + showClean)
                : this.app.catTitle);
        var backLabel = (this.app.catSubView === "episodes")
            ? (this._searchReturnAfterShow ? "Voltar à busca" : "Todas as séries")
            : "Voltar";
        var inEps = (this.app.catSubView === "episodes");
        var canDetails = (inEps || items.length > 0);
        var headHtml = '<div class="mc-sec-head" style="margin:0;">' +
            '<span id="catBackBtn" onclick="UI.catBackAction();">' + backLabel + '</span>' +
            '<span id="catSearchBtn" onclick="UI.openCategorySearch();">Buscar</span>' +
            (canDetails ? ('<span id="catDetailsBtn" onclick="UI.openFocusedCategoryDetails();">' + (inEps ? 'Detalhes' : 'Detalhes &amp; Similares') + '</span>') : '') +
            (inEps ? '<span id="catSimBtn" onclick="UI.openShowDetails(true);">Similares</span>' : '') +
            '<span class="mc-sec-meta">' + this.esc(headTitle || "") + (totalShows ? " (" + totalShows + ")" : "") + '</span></div>';

        var html = "";
        if (fixedHead) {
            fixedHead.innerHTML = headHtml;
        } else {
            html += headHtml;
        }

        if (!items.length) {
            var emptyMsg = "Nenhum canal nesta categoria.";
            if (this.app.catLoading) {
                emptyMsg = showMode ? "Carregando séries..." : "Carregando episódios...";
            } else if (this.app.catSubView === "episodes") {
                emptyMsg = "Nenhum episódio encontrado.";
            } else if (this.hasMetadataOnlyFilter && this.hasMetadataOnlyFilter()) {
                emptyMsg = "Nenhum título encontrado com os filtros atuais. Ajuste ou clique em Limpar acima.";
            } else if (this.categoryCount(this.app.catName) === 0) {
                emptyMsg = this.isAdminUser()
                    ? "Servidores desta categoria estão fora do ar no momento. Aguarde a rechecagem ou gerencie as listas em /admin."
                    : "Canais desta categoria estão temporariamente indisponíveis no momento.";
            }
            grid.innerHTML = html + '<div class="mc-row-loading">' + this.esc(emptyMsg) + '</div>';
            this.syncCategoryBarLayout();
            if (inEps) this.renderShowBanner();
            if (focusDock) this.updateCatFocusStrip();
            return;
        }
        var portrait = this.isCategoryPortraitMode();
        this._isGridCurrentlyPortrait = portrait;
        grid.className = portrait ? "mc-app-grid mc-grid-portrait" : "mc-app-grid";
        var cols = portrait ? 6 : 4;
        for (var i = 0; i < items.length; i += cols) {
            html += '<div class="mc-grid-row">';
            var rowEnd = Math.min(i + cols, items.length);
            for (var j = i; j < rowEnd; j++) {
                html += this.catGridCardHtml(items[j], j, (j === rowEnd - 1), portrait);
            }
            html += '</div>';
        }
        if (showMode && (this.app.catShows || []).length > items.length) {
            var remaining = (this.app.catShows || []).length - items.length;
            html += '<div class="mc-grid-load" style="cursor:pointer;" onclick="UI.showMoreShows();">' +
                'Ver mais séries (' + remaining + ' restantes)</div>';
        } else if (this.app.catSubView === "episodes") {
            var epsTotal = parseInt(this.app.catEpsTotal, 10) || (this.app.catEpisodes || []).length;
            var epsLeft = Math.max(0, epsTotal - items.length);
            if (this.app.catEpsLoading || this.app.catLoading) {
                html += '<div class="mc-grid-load">Carregando episódios...</div>';
            } else if ((this.app.catEpisodes || []).length > items.length || this.app.catEpsHasMore) {
                html += '<div class="mc-grid-load" style="cursor:pointer;" onclick="UI.showMoreEpisodes();">' +
                    'Ver mais episódios (' + epsLeft + ' restantes)</div>';
            }
        } else if (this.app.catLoading) {
            html += '<div class="mc-grid-load">Carregando mais canais...</div>';
        } else if (this.app.catHasMore) {
            html += '<div class="mc-grid-load">Continue descendo para carregar mais</div>';
        }
        grid.innerHTML = html;
        this.syncCategoryBarLayout();
        if (inEps) this.renderShowBanner();
        if (focusDock) this.updateCatFocusStrip();
    },

    catGridCardHtml: function(it, idx, last, containerPortrait) {
        var adapt = this.cardAdaptiveInfo(it, !!containerPortrait);
        var cls = "mc-card" + (last ? " last" : "") + adapt.extraCls;
        var dataLogo = adapt.canLogo ? ' data-canlogo="1"' : "";
        var inEpisodes = (this.app && this.app.catSubView === "episodes");
        var disp = this.cardDisplay(it, inEpisodes);
        var pInfo = (!it.isShow && typeof Main !== "undefined" && Main && Main.cardProgressInfo && (inEpisodes || it.isVod || it.mediaType === "series" || it.mediaType === "movie"))
            ? Main.cardProgressInfo(it, inEpisodes ? (this.app.catEpisodes || []) : null, disp, inEpisodes)
            : null;
        if (pInfo) cls += pInfo.cls;
        var cornerBadge = (pInfo && pInfo.badgeHtml)
            ? pInfo.badgeHtml
            : this.rightCornerBadgeHtml(it);
        var infoBtn = '<span class="mc-card-info-btn" title="Sinopse &amp; Trailer (ou clique direito)" onclick="UI.openCategoryCardDetails(' + idx + ', event);">Sinopse</span>';
        var badge = this.iptvBadgeHtml(it, disp) + cornerBadge + infoBtn;
        var title = disp.title || "Sem título";
        var sub = (pInfo && pInfo.subText) ? pInfo.subText : (disp.sub || "");
        var progHtml = (pInfo && pInfo.barHtml) ? pInfo.barHtml : "";
        var click = ' onclick="UI.catGridActivate(' + idx + ');" oncontextmenu="return UI.openCategoryCardDetails(' + idx + ', event);" onmouseenter="UI.hoverCategoryCard(' + idx + ');"';
        if (it.thumb || it.fallbackThumb) {
            var mediaHtml = this.cardMediaHtml(it, adapt);
            return '<div id="catGridCard-' + idx + '" class="' + cls + '"' + dataLogo + click + '>' + mediaHtml +
                badge + '<div class="mc-card-text"><div class="mc-card-title">' + this.esc(title) + '</div>' +
                '<div class="mc-card-sub">' + this.esc(sub) + '</div></div>' + progHtml + '</div>';
        }
        return '<div id="catGridCard-' + idx + '" class="' + cls + ' mc-card-textonly"' + click + '>' +
            '<div class="mc-card-iconbg"></div><div class="mc-card-icon">' + this.ic("tv") + '</div>' +
            badge + '<div class="mc-card-text"><div class="mc-card-title">' + this.esc(title) + '</div>' +
            '<div class="mc-card-sub">' + this.esc(sub) + '</div></div>' + progHtml + '</div>';
    },

    activateCategoryCard: function(idx) {
        var items = (this.app.catSubView === "episodes")
            ? (this.app.catEpisodes || [])
            : (this.app.catItems || []);
        var it = items[idx];
        if (!it) return;
        Main.items = items;
        Main.cardIdx = idx;
        this.playItem(it, "app");
        if (window.Main && Main.seedPlaybackQueue) {
            var inEps = (this.app.catSubView === "episodes");
            var grp = (!inEps && this.app.catName) ? this.app.catName : (it.group || "");
            Main.seedPlaybackQueue(it, items, { group: grp, useAppFilters: !inEps });
        }
    },

    catFocusStripInnerHtml: function(it) {
        var inEps = !!(this.app && this.app.catSubView === "episodes");
        var si = inEps ? (this.app.catShowInfo || null) : null;
        if (!it && !si) return "";
        var disp = it ? this.cardDisplay(it, inEps) : null;
        var headParts = [];
        var headTitle = (disp && disp.title) ? disp.title : (it ? it.title : (si ? si.title : ""));
        if (inEps && disp && disp.epBadge && si && si.title) {
            headTitle = si.title + " • " + disp.epBadge + ((disp.title && disp.title !== disp.epBadge) ? (" — " + disp.title) : "");
        }
        headParts.push('<span class="mc-strip-title">' + this.esc(headTitle || "") + '</span>');
        var rating = (it && it.rating > 0) ? it.rating : ((si && si.rating > 0) ? si.rating : 0);
        var year = (it && it.year > 0) ? it.year : ((si && si.year > 0) ? si.year : 0);
        var genre = (it && it.tmdbGenre) ? it.tmdbGenre : ((si && si.tmdbGenre) ? si.tmdbGenre : "");
        var trailerId = (it && it.trailerId) ? it.trailerId : ((si && si.trailerId) ? si.trailerId : "");
        if (rating > 0) headParts.push('<b>&#9733; ' + this.esc(String(rating)) + '</b>');
        if (it && it.isShow) {
            if (it.count > 0 && !it.stub) headParts.push('<span class="mc-show-strip-genre">' + it.count + ' eps</span>');
            else if (it.episodesCount > 0) headParts.push('<span class="mc-show-strip-genre">~' + it.episodesCount + ' eps</span>');
        } else if (it && it.duration) {
            headParts.push('<span class="mc-show-strip-genre">' + this.esc(it.duration) + '</span>');
        }
        if (year > 0) headParts.push('<span class="mc-show-strip-genre">' + this.esc(String(year)) + '</span>');
        if (genre) headParts.push('<span class="mc-show-strip-genre">' + this.esc(genre) + '</span>');
        if (trailerId) headParts.push('<span class="mc-show-strip-genre">Trailer disponível</span>');

        var plotTxt = "";
        if (it && it.plot) plotTxt = it.plot;
        else if (si && si.plot) plotTxt = si.plot;
        else if (it && it.nowProgram) {
            plotTxt = "Agora: " + it.nowProgram + (it.nextProgram ? (" • A seguir: " + it.nextProgram) : "");
        } else if (it && (it.isShow || it.mediaType === "series" || it.mediaType === "movie")) {
            plotTxt = "Clique em Sinopse no card (ou botão Azul) para carregar sinopse e trailer";
        } else {
            plotTxt = "Clique em Sinopse no card (ou botão Azul) para mais detalhes e espelhos";
        }

        return '<div class="mc-dock-head">' + headParts.join(" ") + '</div>' +
            '<div class="mc-dock-plot">' + this.esc(plotTxt) + '</div>' +
            '<span class="mc-dock-btn" onclick="UI.openFocusedCategoryDetails();event.stopPropagation();">Detalhes &amp; Similares</span>';
    },

    updateCatFocusStrip: function() {
        if (!this.app || this.app.tab !== 1 || this.app.iptvView !== "cat") return;
        var el = document.getElementById("catFocusDock") || document.getElementById("catFocusStrip");
        if (!el) return;
        var items = this.visibleCatItems();
        var it = items[this.app.cardIdx] || items[0] || null;
        if (!it && !(this.app.catSubView === "episodes" && this.app.catShowInfo)) {
            el.innerHTML = "";
            return;
        }
        el.innerHTML = this.catFocusStripInnerHtml(it);
        if (this.app.catSubView === "episodes") return;
        if (!it || it.plot || it._previewDetLoaded || !(it.isShow || it.mediaType === "series" || it.mediaType === "movie")) return;
        var self = this;
        var targetItem = it;
        if (this._catStripTimer) clearTimeout(this._catStripTimer);
        this._catStripTimer = setTimeout(function() {
            self._catStripTimer = null;
            if (self.screen !== "app" || !self.app || self.app.iptvView !== "cat" || self.app.catSubView === "episodes") return;
            var cur = (self.visibleCatItems() || [])[self.app.cardIdx];
            if (cur !== targetItem || targetItem._previewDetLoaded) return;
            targetItem._previewDetLoaded = true;
            var isSer = !!(targetItem.isShow || targetItem.mediaType === "series" || (window.Main && Main.isSeriesEpisode && Main.isSeriesEpisode(targetItem)));
            var showKey = isSer ? self.seriesShowKey(targetItem.title || "") : "";
            var qs = ["preview=1", "kind=" + encodeURIComponent(isSer ? "series" : "movie")];
            if (!targetItem.isShow && targetItem.id) qs.push("id=" + encodeURIComponent(targetItem.id));
            if (isSer && showKey) qs.push("show=" + encodeURIComponent(showKey));
            if (targetItem.group || self.app.catName) qs.push("cat=" + encodeURIComponent(targetItem.group || self.app.catName));
            Main.xhrGet(PROXY_URL + "/api/iptv/details?" + qs.join("&") + "&_t=" + (new Date().getTime()), function(st, txt) {
                if (st !== 200) return;
                try {
                    var d = JSON.parse(txt) || {};
                    if (!d.found) return;
                    if (d.plot && !targetItem.plot) targetItem.plot = d.plot;
                    if (d.rating > 0 && !(targetItem.rating > 0)) targetItem.rating = d.rating;
                    if (d.year > 0 && !(targetItem.year > 0)) targetItem.year = d.year;
                    if (d.tmdbGenre && !targetItem.tmdbGenre) targetItem.tmdbGenre = d.tmdbGenre;
                    if (d.episodesCount > 0 && !(targetItem.episodesCount > 0)) targetItem.episodesCount = d.episodesCount;
                    if (d.trailerId && !targetItem.trailerId) targetItem.trailerId = d.trailerId;
                    var curAfter = (self.visibleCatItems() || [])[self.app.cardIdx];
                    if (curAfter === targetItem) {
                        var stripEl = document.getElementById("catFocusDock") || document.getElementById("catFocusStrip");
                        if (stripEl) stripEl.innerHTML = self.catFocusStripInnerHtml(targetItem);
                    }
                } catch (e) {}
            });
        }, 320);
    },

    hoverCategoryCard: function(idx) {
        if (this.screen !== "app" || !this.app || this.app.tab !== 1 || this.app.iptvView !== "cat") return;
        var vis = this.visibleCatItems();
        if (idx < 0 || idx >= vis.length) return;
        if (this.app.cardIdx === idx && this.focusArea === "catGrid") return;
        this.app.cardIdx = idx;
        this.focusArea = "catGrid";
        this.clearFocus();
        this.addFocus("catGridCard-" + idx);
        this.updateCatFocusStrip();
    },

    openCategoryCardDetails: function(idx, ev) {
        if (ev) {
            if (ev.preventDefault) ev.preventDefault();
            if (ev.stopPropagation) ev.stopPropagation();
            ev.cancelBubble = true;
        }
        var items = this.visibleCatItems();
        var it = items[idx];
        if (!it) return false;
        if (this.app) this.app.cardIdx = idx;
        this.focusArea = "catGrid";
        this.openItemDetails(it);
        return false;
    },

    openFocusedCategoryDetails: function() {
        if (this.app && this.app.catSubView === "episodes") {
            this.openShowDetails();
            return;
        }
        var items = this.visibleCatItems();
        var it = items[this.app ? this.app.cardIdx : 0] || items[0];
        if (it) this.openItemDetails(it);
    },

    openCategorySearch: function() {
        this.openSearch();
    },

    updateCategoryScroll: function() {
        var el = document.getElementById("appGridScroll");
        if (!el) return;
        var gridSec = document.getElementById("appGridSec");
        var items = this.visibleCatItems();
        var rowH = this.categoryRowHeight();
        var rowGap = this.categoryRowGap ? this.categoryRowGap() : 10;
        var cols = this.categoryGridCols();
        var fallbackViewH = this.categoryGridViewHeight ? this.categoryGridViewHeight() : 350;
        var viewH = (gridSec && gridSec.clientHeight > 0) ? gridSec.clientHeight : fallbackViewH;
        var fallbackContentH = this.categoryGridContentHeight ? this.categoryGridContentHeight() : (Math.ceil(items.length / cols) * rowH + 20);
        var domH = el.offsetHeight || el.scrollHeight || 0;
        var contentH = Math.max(domH, fallbackContentH);
        var max = Math.max(0, contentH - viewH);
        var totalRows = Math.ceil(items.length / cols);
        var visRows = Math.max(1, Math.floor((viewH - 3 + rowGap) / rowH));
        var focusedRow = Math.floor((this.app.cardIdx || 0) / cols);
        var scroll = 0;
        if (this.focusArea === "catGrid" && totalRows > 0) {
            var curTopRow = Math.max(0, Math.round((this.app.gridScrollY || 0) / rowH));
            var topRow = curTopRow;
            if (focusedRow < topRow) topRow = focusedRow;
            else if (focusedRow >= topRow + visRows) topRow = focusedRow - visRows + 1;
            var maxTopRow = Math.max(0, totalRows - visRows);
            if (topRow > maxTopRow) topRow = maxTopRow;
            scroll = topRow * rowH;
            if (focusedRow >= totalRows - 1) scroll = max;
        }
        if (scroll < 0) scroll = 0;
        if (scroll > max) scroll = max;
        this.app.gridScrollY = scroll;
        el.style.top = (-scroll) + "px";
    },

    playItem: function(it, origin) {
        if (!it) return;
        this.stopHomeLive();
        Main.playOrigin = origin || (this.screen === "app" ? "app" : (this.screen || "home"));
        if (it.kind === "direct_ts" && it.source !== "files") this.rememberIptv(it);
        Main.playItemObj(it);
    },

    /* ---------- SETTINGS ---------- */
    openSettings: function() {
        if (window.Main && Main.authGateActive) { this.openAccessGate(); return; }
        this.showView("settings");
        this.stopViewerPoll();
        this.stopHomeLive();
        this.settings.active = true;
        this.settings.confirmClearFavs = false;
        this.focusArea = "settingsTabs";
        this.settings.tabFocus = this.settings.tabIdx;
        this.setRemoteUrl();
        if (!this.isAdminUser() && (this.settings.tab === "listas" || this.settings.tab === "servidor" || this.settings.tab === "logs")) {
            this.settings.tab = "iptv";
            this.settings.tabIdx = 0;
        }
        if (this.isAdminUser()) {
            this.loadSettingsStatus();
        } else {
            var line = document.getElementById("cfgServerLine");
            if (line) line.innerHTML = "Serviço MeuTV • " + (this.proxyReady ? "Online" : "Reconectando");
            this.setServerStatus(!!this.proxyReady);
        }
        this.loadSettingsIptv(false);
        this.loadSettingsYoutube();
        this.renderSettingsTabs();
        this.selectSettingsTab(this.settings.tab, true);
        var hints = document.getElementById("settingsHints");
        if (hints) hints.innerHTML = '<span><b>SETAS</b> Navegar</span><span><b>OK</b> Abrir</span><span><b>DIREITA</b> Painel</span><span class="mc-hint-right">Configurações</span>';
        this.refreshFocus();
    },

    loadSettingsStatus: function() {
        var self = this;
        Main.xhrGet(PROXY_URL + "/api/system/status?_t=" + new Date().getTime(), function(st, txt) {
            if (st !== 200) {
                self.setServerStatus(false);
                return;
            }
            try {
                self.settings.status = JSON.parse(txt);
                var host = self.settings.status.local_ip || self.host();
                var line = document.getElementById("cfgServerLine");
                if (line) line.innerHTML = "Servidor " + self.esc(host) + " • Online";
                self.setServerStatus(true);
                if (self.settings.tab === "servidor") self.renderSettingsPanel();
            } catch (e) {}
        });
    },

    renderSettingsTabs: function() {
        var tabs = this.settingsTabs();
        var html = "";
        for (var i = 0; i < tabs.length; i++) {
            var t = tabs[i];
            var cls = "mc-cfg-tab" + (t.id === this.settings.tab ? " active" : "");
            html += '<span id="cfgTab-' + i + '" class="' + cls + '" onclick="UI.selectSettingsTab(\'' + t.id + '\');">' +
                this.ic(t.icon) + this.esc(t.label) +
                '<span class="mc-cfg-right">' + this.esc(this.tabBadge(t.id)) + '</span></span>';
        }
        this.setHtml("settingsTabs", html);
        this.settings.tabIdx = 0;
        for (var j = 0; j < tabs.length; j++) if (tabs[j].id === this.settings.tab) this.settings.tabIdx = j;
    },

    settingsTabs: function() {
        var tabs = [
            { id: "iptv", label: "Reprodução", icon: "tv" },
            { id: "youtube", label: "YouTube", icon: "youtube" },
            { id: "conta", label: "Minha Conta", icon: "phone" }
        ];
        if (this.isAdminUser()) {
            return [
                { id: "iptv", label: "IPTV & Qualidade", icon: "tv" },
                { id: "listas", label: "Listas & GitHub", icon: "list" },
                { id: "servidor", label: "Servidor", icon: "server" },
                { id: "youtube", label: "YouTube", icon: "youtube" },
                { id: "logs", label: "Logs ao Vivo", icon: "terminal" },
                { id: "conta", label: "Conta & Acesso", icon: "phone" }
            ];
        }
        return tabs;
    },

    tabBadge: function(id) {
        if (id === "iptv") {
            if (!this.isAdminUser() && window.Main && Main.iptvQualities) {
                return Main.iptvQualities[Main.iptvQualIdx] || "Todas";
            }
            if (this.settings.iptv && this.settings.iptv.total != null) {
                var n = this.settings.iptv.total;
                return n >= 10000 ? ((n / 1000).toFixed(1) + "k") : String(n);
            }
            return "OK";
        }
        if (id === "listas") return "OK";
        if (id === "servidor") return this.host() || "OFF";
        if (id === "youtube") return "1080p";
        if (id === "logs") return (this.settings.logsError ? (this.settings.logsError + " ERR") : "0 ERROS");
        if (id === "conta") return (window.Main && Main.accessInfo && Main.accessInfo.name) ? Main.accessInfo.name : "Acesso";
        return "";
    },

    selectSettingsTab: function(id, silent) {
        this.settings.tab = id;
        this.settings.tabIdx = 0;
        var tabs = this.settingsTabs();
        for (var i = 0; i < tabs.length; i++) if (tabs[i].id === id) this.settings.tabIdx = i;
        this.settings.tabFocus = this.settings.tabIdx;
        this.settings.panelIdx = 0;
        this.focusArea = silent ? this.focusArea : "settingsTabs";
        this.renderSettingsTabs();
        this.renderSettingsPanel();
        if (id === "listas") this.loadSettingsSync();
        if (id === "logs") this.startLogs();
        else this.stopLogs();
        this.refreshFocus();
    },

    renderSettingsPanel: function() {
        var id = this.settings.tab;
        var html = "";
        if (id === "iptv") html = this.panelIptv();
        else if (id === "listas") html = this.panelListas();
        else if (id === "servidor") html = this.panelServidor();
        else if (id === "youtube") html = this.panelYoutube();
        else if (id === "logs") html = this.panelLogs();
        else if (id === "conta") html = this.panelConta();
        this.setHtml("settingsPanel", html);
        this.applyPanelFocus();
    },

    panelHead: function(title, sub, action, actionId) {
        var a = action ? ('<span id="' + actionId + '" class="mc-panel-action" onclick="UI.settingsActionById(\'' + actionId + '\');">' + action + '</span>') : "";
        return '<div class="mc-panel-head"><div class="mc-panel-title">' + this.esc(title) + '</div><div class="mc-panel-sub">' + this.esc(sub) + '</div>' + a + '</div>';
    },

    panelIptv: function() {
        var s = this.settings.iptv || {};
        var total = s.total != null ? s.total : "—";
        var fav = s.favorites_count != null ? s.favorites_count : ((this.home && this.home.favorites) ? this.home.favorites.length : "—");
        var qualLabel = (window.Main && Main.iptvQualities) ? (Main.iptvQualities[Main.iptvQualIdx] || "Todas") : "Todas";
        var audioLabel = this.iptvAudioLabel((window.Main && Main.iptvAudio) ? Main.iptvAudio : "");
        var noHevc = !!(window.Main && Main.iptvNoHevc);
        var hideUnst = !!(window.Main && Main.hideUnstable);
        var nightOn = !!(window.Main && Main.nightMode);
        var procMode = (window.Main && Main.procMode) ? Main.procMode : "auto";
        var procLabel = (window.Main && Main.getProcModeLabel) ? Main.getProcModeLabel(procMode) : "Automático";
        var procColor = (procMode === "client") ? "green" : (procMode === "server" ? "blue" : "");
        var procSub = (procMode === "client")
            ? "Cliente decodifica/bufferiza (incl. LAN)"
            : (procMode === "server" ? "Sempre converte no servidor (TV lenta)" : "Web externa: cliente • LAN/TV: servidor");
        var showNight = (window.Main && Main.isNightModeAvailable) ? Main.isNightModeAvailable() : (String(procMode).toLowerCase() !== "client");
        var self = this;
        function renderTileList(defs) {
            var out = "";
            for (var ti = 0; ti < defs.length; ti++) {
                var td = defs[ti];
                out += self.tile(td[0], td[1], td[2], td[3], (ti % 2 === 1), td[4]);
            }
            return out;
        }
        if (!this.isAdminUser()) {
            var famSubHead = showNight
                ? "Qualidade padrão, áudio, modo noturno e estabilidade"
                : "Qualidade padrão, idioma, processamento e estabilidade";
            var htmlFam = this.panelHead("Preferências de Reprodução", famSubHead, this.ic("refresh") + "Atualizar", "cfgAct-refreshIptv");
            var famTiles = [
                ["Qualidade preferida", "Toque para alternar filtro", qualLabel, "blue", "cfgAct-cycleQuality"],
                ["Áudio / Legenda", "Toque para alternar idioma", audioLabel, "blue", "cfgAct-cycleAudio"]
            ];
            if (showNight) {
                famTiles.push(["Modo Noturno", "Nivela falas e explosões", nightOn ? "Ativado" : "Desativado", nightOn ? "blue" : "", "cfgAct-toggleNight"]);
            }
            famTiles.push(
                ["Processamento / Buffer", procSub, procLabel, procColor, "cfgAct-cycleProcMode"],
                ["Codec HEVC (H.265)", "Compatibilidade TV", noHevc ? "Ocultar H.265" : "Permitir todos", noHevc ? "green" : "", "cfgAct-toggleHevc"],
                ["Canais lentos", "Evitar links instáveis", hideUnst ? "Ocultados" : "Mostrar todos", hideUnst ? "green" : "", "cfgAct-toggleUnstable"],
                ["Catálogo ativo", "Toque para atualizar status", total !== "—" ? this.fmtNum(total) : "—", "blue", "cfgAct-refreshIptv"]
            );
            htmlFam += '<div class="mc-cfg-grid">' + renderTileList(famTiles) + '</div>';
            htmlFam += '<div class="mc-cfg-btnrow">' +
                '<span id="cfgAct-cycleQuality" class="mc-cfg-btn" onclick="UI.settingsActionById(\'cfgAct-cycleQuality\');">Qualidade: ' + this.esc(qualLabel) + '</span>' +
                '<span id="cfgAct-cycleAudio" class="mc-cfg-btn" onclick="UI.settingsActionById(\'cfgAct-cycleAudio\');">Áudio: ' + this.esc(audioLabel) + '</span>' +
                (showNight ? '<span id="cfgAct-toggleNight" class="mc-cfg-btn" onclick="UI.settingsActionById(\'cfgAct-toggleNight\');">Noturno: ' + (nightOn ? "ON" : "OFF") + '</span>' : '') +
                '</div>' +
                '<div class="mc-cfg-btnrow">' +
                '<span id="cfgAct-cycleProcMode" class="mc-cfg-btn" onclick="UI.settingsActionById(\'cfgAct-cycleProcMode\');">Buffer: ' + this.esc(procLabel) + '</span>' +
                '<span id="cfgAct-toggleHevc" class="mc-cfg-btn" onclick="UI.settingsActionById(\'cfgAct-toggleHevc\');">' + (noHevc ? "Permitir H.265" : "Ocultar H.265") + '</span>' +
                '<span id="cfgAct-toggleUnstable" class="mc-cfg-btn" onclick="UI.settingsActionById(\'cfgAct-toggleUnstable\');">' + (hideUnst ? "Mostrar instáveis" : "Ocultar instáveis") + '</span>' +
                '</div>';
            return htmlFam;
        }
        var admSubHead = showNight
            ? "Reprodução ao vivo, metadados, modo noturno, proxy e guia EPG"
            : "Reprodução ao vivo, metadados, processamento, proxy e guia EPG";
        var html = this.panelHead("IPTV & Qualidade", admSubHead, this.ic("refresh") + "Atualizar", "cfgAct-refreshIptv");
        var stats = s.stats || {};
        var raw = stats.source_raw_total || 0;
        var chanSub = raw ? ("de " + this.fmtNum(raw) + " entradas brutas") : "Listas M3U ativas";
        var st = this.settings.status || {};
        var hostLabel = st.local_ip ? (st.local_ip + ":" + (st.port || 7833)) : "Proxy conectado";
        var admTiles = [
            ["Canais disponíveis", chanSub, total, "blue", "cfgAct-refreshIptv"]
        ];
        if (showNight) {
            admTiles.push(["Modo Noturno", "Nivela falas e explosões", nightOn ? "Ativado" : "Desativado", nightOn ? "blue" : "", "cfgAct-toggleNight"]);
        }
        admTiles.push(
            ["Processamento / Buffer", procSub, procLabel, procColor, "cfgAct-cycleProcMode"],
            ["Qualidade / Áudio", audioLabel + " • " + (noHevc ? "Sem H.265" : "H.265 OK"), qualLabel, "blue", "cfgAct-cycleQuality"],
            ["Canais instáveis", "Filtro automático", hideUnst ? "Ocultados" : "Visíveis", hideUnst ? "green" : "", "cfgAct-toggleUnstable"],
            ["Proxy de mídia", hostLabel, this.proxyReady ? "ATIVADO" : "OFFLINE", this.proxyReady ? "green" : "red", "cfgAct-refreshIptv"],
            ["Favoritos / EPG", (s.epg && s.epg.channels_cached) ? (s.epg.channels_cached + " canais EPG") : "EPG automático", fav, "green", "cfgAct-epg"]
        );
        html += '<div class="mc-cfg-grid">' + renderTileList(admTiles) + '</div>';
        html += '<div class="mc-cfg-btnrow">' +
            '<span id="cfgAct-cycleQuality" class="mc-cfg-btn" onclick="UI.settingsActionById(\'cfgAct-cycleQuality\');">Qualidade: ' + this.esc(qualLabel) + '</span>' +
            '<span id="cfgAct-cycleAudio" class="mc-cfg-btn" onclick="UI.settingsActionById(\'cfgAct-cycleAudio\');">Áudio: ' + this.esc(audioLabel) + '</span>' +
            (showNight ? '<span id="cfgAct-toggleNight" class="mc-cfg-btn" onclick="UI.settingsActionById(\'cfgAct-toggleNight\');">Modo Noturno: ' + (nightOn ? "ON" : "OFF") + '</span>' : '') +
            '</div>' +
            '<div class="mc-cfg-btnrow">' +
            '<span id="cfgAct-cycleProcMode" class="mc-cfg-btn" onclick="UI.settingsActionById(\'cfgAct-cycleProcMode\');">Buffer: ' + this.esc(procLabel) + '</span>' +
            '<span id="cfgAct-toggleHevc" class="mc-cfg-btn" onclick="UI.settingsActionById(\'cfgAct-toggleHevc\');">' + (noHevc ? "Permitir H.265" : "Ocultar H.265") + '</span>' +
            '<span id="cfgAct-toggleUnstable" class="mc-cfg-btn" onclick="UI.settingsActionById(\'cfgAct-toggleUnstable\');">' + (hideUnst ? "Mostrar instáveis" : "Ocultar instáveis") + '</span>' +
            '<span id="cfgAct-sync" class="mc-cfg-btn" onclick="UI.settingsActionById(\'cfgAct-sync\');">Sincronizar listas</span>' +
            '<span id="cfgAct-epg" class="mc-cfg-btn" onclick="UI.settingsActionById(\'cfgAct-epg\');">Atualizar EPG</span>' +
            '</div>';
        return html;
    },

    tile: function(label, sub, val, color, alt, actionId) {
        var clickAttr = actionId ? (' onclick="UI.settingsActionById(\'' + actionId + '\');"') : "";
        return '<div class="mc-cfg-tile' + (alt ? " alt" : "") + (actionId ? " clickable" : "") + '"' + clickAttr + '>' +
            '<div class="mc-cfg-tile-label">' + this.esc(label) + '<span class="mc-cfg-tile-val ' + (color || "") + '">' + this.esc(val) + '</span></div>' +
            '<div class="mc-cfg-tile-sub">' + this.esc(sub) + '</div></div>';
    },

    panelListas: function() {
        var html = this.panelHead("Listas & GitHub", "Origens M3U e sincronização do repositório", this.ic("cloud") + "Atualizar via Git", "cfgAct-gitSync");
        if (!this.settings.sources || !this.settings.sources.length) {
            html += '<div class="mc-cfg-row"><span class="mc-cfg-row-title">Nenhuma lista remota salva</span><span class="mc-cfg-row-sub">Adicione uma URL M3U</span></div>';
        } else {
            for (var i = 0; i < this.settings.sources.length; i++) {
                var s = this.settings.sources[i];
                var count = (s.imported_count != null && s.raw_count != null)
                    ? (this.fmtNum(s.imported_count) + " de " + this.fmtNum(s.raw_count)) : "ONLINE";
                html += '<div class="mc-cfg-row"><span class="mc-cfg-row-title">' + this.esc(s.name || "Lista") + '</span>' +
                    '<span class="mc-cfg-row-sub">' + this.esc(this.shortUrl(s.url || "")) + '</span>' +
                    '<span class="mc-cfg-row-right green">' + this.esc(count) + '</span></div>';
            }
        }
        var sync = this.settings.sync;
        if (sync) {
            html += '<div class="mc-panel-note">GitHub: ' + (sync.auto_sync_enabled ? "sync automático ativo" : "sync manual") +
                (sync.last_commit ? (" • commit " + this.esc(String(sync.last_commit).substring(0, 7))) : "") + '</div>';
        }
        html += '<div class="mc-cfg-btnrow" style="margin-top:10px;">' +
            '<span id="cfgAct-addList" class="mc-cfg-btn" onclick="UI.settingsActionById(\'cfgAct-addList\');">Adicionar lista M3U</span>' +
            '<span id="cfgAct-gitCheck" class="mc-cfg-btn" onclick="UI.settingsActionById(\'cfgAct-gitCheck\');">Checar GitHub</span>' +
            '</div>';
        return html;
    },

    shortUrl: function(url) {
        url = String(url || "");
        if (url.length <= 58) return url;
        return url.substring(0, 40) + "..." + url.substring(url.length - 14);
    },

    fmtNum: function(n) {
        return String(n).replace(/\B(?=(\d{3})+(?!\d))/g, ".");
    },

    panelServidor: function() {
        var s = this.settings.status || {};
        var envMap = { termux: "Zenfone (Termux)", docker: "PC (Docker)", host: "Host local" };
        var envLabel = envMap[s.env_mode] || s.env_mode || "Servidor";
        var serverIp = s.local_ip || "—";
        var serverAddr = serverIp + ":" + (s.port || 7833);
        var isZenfone = (s.env_mode === "termux");
        var html = this.panelHead("Servidor conectado", envLabel + " • " + serverAddr, this.ic("refresh") + "Atualizar", "cfgAct-refreshServer");
        if (!s.processes) {
            html += '<div class="mc-panel-note">Carregando status do servidor...</div>';
            return html;
        }
        var mem = s.memory || {};
        var usedMem = mem.used_mb ? (mem.used_mb + " MB") : "—";
        var ramLabel = usedMem;
        if (mem.used_mb && mem.total_mb) {
            ramLabel = (mem.used_mb / 1024).toFixed(1) + " / " + (mem.total_mb / 1024).toFixed(1) + " GB";
        }
        var up = s.uptime_s ? Math.floor(s.uptime_s / 3600) + "h" : "—";
        var git = s.git || {};
        var appSrc = (typeof window !== "undefined" && window.MEUTV_BOOT_SOURCE) ? String(window.MEUTV_BOOT_SOURCE) : "http";
        var appVer = (typeof window !== "undefined" && window.MEUTV_APP_VERSION) ? String(window.MEUTV_APP_VERSION) : ((s.app_ota && s.app_ota.version) || "—");
        var shortApp = String(appVer).substring(0, 11);
        html += '<div class="mc-cfg-grid">' +
            this.tile("RAM usada", envLabel + " • " + serverIp, ramLabel, "blue") +
            this.tile("Uptime", "Proxy ativo", up, "green", true) +
            this.tile("Disco livre", "Cache e mídia", (s.disk && s.disk.free_gb ? (s.disk.free_gb + " GB") : "—"), "blue") +
            this.tile("GitHub / App", "App " + appSrc.toUpperCase() + " " + shortApp, (git.commit ? String(git.commit).substring(0, 7) : shortApp), "green", true) +
            '</div>';
        html += '<div class="mc-cfg-row"><span class="mc-status-circle' + (isZenfone ? "" : " off") + '"></span><span class="mc-cfg-row-title">Servidor</span><span class="mc-cfg-row-sub">' + this.esc(envLabel) + '</span><span class="mc-cfg-row-right ' + (isZenfone ? "green" : "red") + '">' + this.esc(serverAddr) + '</span></div>';
        html += '<div class="mc-cfg-row"><span class="mc-status-circle' + (s.processes.proxy && s.processes.proxy.running ? "" : " off") + '"></span><span class="mc-cfg-row-title">Proxy HLS</span><span class="mc-cfg-row-sub">porta ' + this.esc(String(s.port || 7833)) + '</span><span class="mc-cfg-row-right ' + (s.processes.proxy && s.processes.proxy.running ? "green" : "red") + '">' + (s.processes.proxy && s.processes.proxy.running ? "ATIVO" : "PARADO") + '</span></div>';
        html += '<div class="mc-cfg-row"><span class="mc-status-circle' + (s.processes.reviewer && s.processes.reviewer.running ? "" : " off") + '"></span><span class="mc-cfg-row-title">Slow Reviewer</span><span class="mc-cfg-row-sub">revisão de canais lentos</span><span class="mc-cfg-row-right ' + (s.processes.reviewer && s.processes.reviewer.running ? "green" : "") + '">' + (s.processes.reviewer && s.processes.reviewer.running ? "RODANDO" : "PARADO") + '</span></div>';
        html += '<div class="mc-cfg-row"><span class="mc-status-circle' + (s.processes.sshd && s.processes.sshd.running ? "" : " off") + '"></span><span class="mc-cfg-row-title">SSH Termux</span><span class="mc-cfg-row-sub">acesso remoto</span><span class="mc-cfg-row-right ' + (s.processes.sshd && s.processes.sshd.running ? "green" : "") + '">' + (s.processes.sshd && s.processes.sshd.running ? "ATIVO" : "PARADO") + '</span></div>';
        html += '<div class="mc-cfg-btnrow">' +
            '<span id="cfgAct-gitPull" class="mc-cfg-btn" onclick="UI.settingsActionById(\'cfgAct-gitPull\');">Baixar atualização</span>' +
            '<span id="cfgAct-restart" class="mc-cfg-btn" onclick="UI.settingsActionById(\'cfgAct-restart\');">Reiniciar proxy</span>' +
            '<span id="cfgAct-reviewer" class="mc-cfg-btn" onclick="UI.settingsActionById(\'cfgAct-reviewer\');">' + (s.processes.reviewer && s.processes.reviewer.running ? "Parar reviewer" : "Iniciar reviewer") + '</span>' +
            ((window.Main && Main.pendingAppUpdate) ? '<span id="cfgAct-reloadApp" class="mc-cfg-btn" onclick="UI.settingsActionById(\'cfgAct-reloadApp\');">Aplicar app novo</span>' : '') +
            '</div>';
        return html;
    },

    panelYoutube: function() {
        var p = this.settings.ytProfile || {};
        var html = this.panelHead("YouTube", "Feed personalizado por canais favoritos", this.ic("refresh") + "Atualizar feed", "cfgAct-ytRefresh");
        var chans = p.favorite_channels || p.channels || [];
        if (chans && chans.length) {
            for (var i = 0; i < chans.length && i < 7; i++) {
                var c = chans[i];
                var name = (typeof c === "string") ? c : (c.name || c.channel || "Canal");
                html += '<div class="mc-cfg-row"><span class="mc-cfg-row-title">' + this.esc(name) + '</span><span class="mc-cfg-row-sub">canal favorito</span><span class="mc-cfg-row-right green">OK</span></div>';
            }
        } else {
            html += '<div class="mc-cfg-row"><span class="mc-cfg-row-title">Feed padrão</span><span class="mc-cfg-row-sub">Assista vídeos para personalizar</span><span class="mc-cfg-row-right">AUTO</span></div>';
        }
        html += '<div class="mc-cfg-btnrow" style="margin-top:10px;">' +
            '<span id="cfgAct-ytHistory" class="mc-cfg-btn" onclick="UI.settingsActionById(\'cfgAct-ytHistory\');">Limpar histórico</span>' +
            '<span id="cfgAct-ytProfile" class="mc-cfg-btn" onclick="UI.settingsActionById(\'cfgAct-ytProfile\');">Limpar perfil</span>' +
            '</div>';
        return html;
    },

    panelLogs: function() {
        var html = this.panelHead("Logs ao Vivo", "Tail do proxy em execução", this.ic("refresh") + "Atualizar", "cfgAct-refreshLogs");
        var lines = this.settings.logs || [];
        var txt = "";
        for (var i = 0; i < lines.length && i < 20; i++) {
            var ln = String(lines[i] || "");
            if (ln.length > 120) ln = ln.substring(0, 120) + "...";
            txt += this.esc(ln) + "\n";
        }
        if (!txt) txt = "Sem linhas de log. Pressione Atualizar.";
        html += '<div class="mc-log">' + txt + '</div>';
        return html;
    },

    formatExpiryShort: function(expSec) {
        var ts = Number(expSec || 0);
        if (!ts) return "Sem validade";
        var nowSec = Math.floor(new Date().getTime() / 1000);
        var diff = ts - nowSec;
        if (diff <= 0) return "Expirado";
        var days = Math.ceil(diff / 86400);
        return days <= 1 ? "Expira hoje" : (days + " dias");
    },

    panelConta: function() {
        var info = (window.Main && Main.accessInfo) ? Main.accessInfo : {};
        var who = info.name || (info.authenticated ? "Conectado" : "Sem conta");
        var isAdm = this.isAdminUser();
        var roleLabel = isAdm ? "Administrador" : (info.role === "family" ? "Família" : "Rede local");
        var devId = (typeof getDeviceId === "function") ? getDeviceId() : "—";
        var clientType = (typeof IS_WEB_PREVIEW !== "undefined" && IS_WEB_PREVIEW) ? "Navegador Web" : "Smart TV";
        var favCount = (this.home && this.home.favorites) ? this.home.favorites.length : (this.settings.iptv && this.settings.iptv.favorites_count != null ? this.settings.iptv.favorites_count : 0);
        var devCount = info.devices_count ? (info.devices_count + " aparelho" + (info.devices_count > 1 ? "s" : "")) : clientType;
        var html = this.panelHead(isAdm ? "Conta & Acesso" : "Minha Conta", "Favoritos e progresso salvos isoladamente no seu código", this.ic("refresh") + "Atualizar", "cfgAct-refreshConta");
        html += '<div class="mc-cfg-grid">' +
            this.tile("Perfil ativo", info.authenticated ? "Sessão autenticada" : "Sem login", who, info.authenticated ? "green" : "red") +
            this.tile("Plano / Validade", roleLabel, this.formatExpiryShort(info.expires_at), "blue", true) +
            this.tile("Este aparelho", isAdm ? devId : devCount, clientType, "") +
            this.tile("Meu perfil", "Isolado por código", favCount + " favoritos", "green", true) +
            '</div>';
        html += '<div class="mc-cfg-btnrow">' +
            '<span id="cfgAct-clearResume" class="mc-cfg-btn" onclick="UI.settingsActionById(\'cfgAct-clearResume\');">Limpar Continuar</span>' +
            '<span id="cfgAct-clearFavs" class="mc-cfg-btn" onclick="UI.settingsActionById(\'cfgAct-clearFavs\');">' + (this.settings.confirmClearFavs ? "Confirmar limpar favs?" : "Limpar favoritos") + '</span>' +
            '<span id="cfgAct-logout" class="mc-cfg-btn" onclick="UI.settingsActionById(\'cfgAct-logout\');">Trocar Código / Sair</span>' +
            '</div>';
        if (isAdm) {
            html += '<div class="mc-cfg-btnrow" style="margin-top:8px;">' +
                '<span id="cfgAct-openRemote" class="mc-cfg-btn" onclick="UI.settingsActionById(\'cfgAct-openRemote\');">Abrir Remote (/remote)</span>' +
                '<span id="cfgAct-openAdmin" class="mc-cfg-btn" onclick="UI.settingsActionById(\'cfgAct-openAdmin\');">Gerenciador (/admin)</span>' +
                '</div>';
        }
        return html;
    },

    startLogs: function() {
        var self = this;
        this.stopLogs();
        this.loadLogs();
        this.settings.logsTimer = setInterval(function() { self.loadLogs(); }, 5000);
    },

    stopLogs: function() {
        if (this.settings.logsTimer) {
            clearInterval(this.settings.logsTimer);
            this.settings.logsTimer = null;
        }
    },

    loadLogs: function() {
        var self = this;
        Main.xhrGet(PROXY_URL + "/api/system/logs?kind=proxy&lines=40&_t=" + new Date().getTime(), function(st, txt) {
            if (st !== 200) return;
            try {
                var d = JSON.parse(txt) || {};
                self.settings.logs = d.lines || [];
                var errs = 0;
                for (var i = 0; i < self.settings.logs.length; i++) {
                    if (String(self.settings.logs[i]).toLowerCase().indexOf("error") !== -1) errs++;
                }
                self.settings.logsError = errs;
                if (self.screen === "settings" && self.settings.tab === "logs") self.renderSettingsPanel();
                self.renderSettingsTabs();
            } catch (e) {}
        });
    },

    applyPanelFocus: function() {
        var ids = this.panelActionIds();
        this.settings.actions = ids;
        if (this.settings.panelIdx >= ids.length) this.settings.panelIdx = Math.max(0, ids.length - 1);
        this.refreshFocus();
    },

    panelActionIds: function() {
        var out = [];
        var panel = document.getElementById("settingsPanel");
        if (!panel) return out;
        var els = panel.getElementsByTagName("span");
        for (var i = 0; i < els.length; i++) {
            var id = els[i].id || "";
            if (id.indexOf("cfgAct-") === 0) out.push(id);
        }
        return out;
    },

    settingsActionById: function(id) {
        if (id === "cfgAct-refreshIptv") { this.loadSettingsIptv(true); return; }
        if (id === "cfgAct-cycleQuality") {
            if (window.Main && Main.cycleQuality) Main.cycleQuality();
            this.renderSettingsTabs();
            this.renderSettingsPanel();
            return;
        }
        if (id === "cfgAct-cycleAudio") {
            if (window.Main && Main.cycleIptvAudio) Main.cycleIptvAudio();
            this.renderSettingsPanel();
            return;
        }
        if (id === "cfgAct-toggleHevc") {
            if (window.Main && Main.toggleNoHevc) Main.toggleNoHevc();
            this.renderSettingsPanel();
            return;
        }
        if (id === "cfgAct-toggleUnstable") {
            if (window.Main && Main.toggleHideUnstable) Main.toggleHideUnstable();
            this.renderSettingsPanel();
            return;
        }
        if (id === "cfgAct-toggleNight") {
            if (window.Main && Main.toggleNightMode) Main.toggleNightMode();
            this.renderSettingsPanel();
            return;
        }
        if (id === "cfgAct-cycleProcMode") {
            if (window.Main && Main.cycleProcMode) Main.cycleProcMode();
            this.renderSettingsPanel();
            return;
        }
        if (id === "cfgAct-refreshServer") { this.loadSettingsStatus(); this.renderSettingsPanel(); return; }
        if (id === "cfgAct-reloadApp") { if (window.Main && Main.applyPendingAppUpdate) Main.applyPendingAppUpdate(); return; }
        if (id === "cfgAct-refreshLogs") { this.loadLogs(); return; }
        if (id === "cfgAct-sync") { this.toast("Sincronizando listas..."); this.postAction("/api/iptv/sync", { force: true }); return; }
        if (id === "cfgAct-epg") { this.toast("Atualizando EPG..."); this.postAction("/api/iptv/epg/refresh", {}); return; }
        if (id === "cfgAct-gitSync") { this.toast("Atualizando via Git..."); this.postAction("/api/iptv/sync", { force: true }); return; }
        if (id === "cfgAct-gitCheck") { this.postAction("/api/system/action", { action: "git_check" }); return; }
        if (id === "cfgAct-gitPull") { this.postAction("/api/system/action", { action: "git_pull" }); return; }
        if (id === "cfgAct-restart") { this.postAction("/api/system/action", { action: "restart_proxy" }); return; }
        if (id === "cfgAct-reviewer") {
            var running = this.settings.status && this.settings.status.processes && this.settings.status.processes.reviewer && this.settings.status.processes.reviewer.running;
            this.postAction("/api/system/action", { action: running ? "reviewer_stop" : "reviewer_start" });
            return;
        }
        if (id === "cfgAct-addList") {
            this.kbPurpose = "m3u";
            this.toast("Digite a URL da lista M3U");
            var inp = document.getElementById("searchInput");
            if (inp) inp.value = "";
            Main.openKeyboard();
            return;
        }
        if (id === "cfgAct-ytRefresh") { this.postAction("/api/youtube/feed/refresh", {}); return; }
        if (id === "cfgAct-ytHistory") { this.deleteAction("/api/youtube/history"); return; }
        if (id === "cfgAct-ytProfile") { this.deleteAction("/api/youtube/profile"); return; }
        if (id === "cfgAct-refreshConta") {
            var selfC = this;
            this.settings.confirmClearFavs = false;
            if (window.Main && Main.fetchAccessInfo) {
                Main.fetchAccessInfo(function() { selfC.renderSettingsPanel(); });
            }
            return;
        }
        if (id === "cfgAct-clearResume") {
            var selfR = this;
            this.settings.confirmClearFavs = false;
            this.deleteAction("/api/iptv/resume?clear=1", function() {
                if (window.Main && Main.loadResumeMap) Main.loadResumeMap();
                selfR.loadHome();
                selfR.renderSettingsPanel();
            });
            return;
        }
        if (id === "cfgAct-clearFavs") {
            var selfF = this;
            if (!this.settings.confirmClearFavs) {
                this.settings.confirmClearFavs = true;
                this.toast("Pressione novamente para confirmar");
                this.renderSettingsPanel();
                return;
            }
            this.settings.confirmClearFavs = false;
            this.deleteAction("/api/iptv/favorites?clear=1", function() {
                if (selfF.home) selfF.home.favorites = [];
                if (selfF.settings.iptv) selfF.settings.iptv.favorites_count = 0;
                selfF.loadHome();
                selfF.renderSettingsPanel();
            });
            return;
        }
        if (id === "cfgAct-openRemote" || id === "cfgAct-openAdmin") {
            var path = (id === "cfgAct-openRemote") ? "/remote" : "/admin";
            var full = (typeof PROXY_URL !== "undefined" ? PROXY_URL : "") + path;
            if (typeof IS_WEB_PREVIEW !== "undefined" && IS_WEB_PREVIEW && window.open) {
                try { window.open(full, "_blank"); } catch (eo) { window.location.href = full; }
            } else {
                this.toast("Acesse: " + full);
            }
            return;
        }
        if (id === "cfgAct-logout") {
            this.toast("Encerrando sessão...");
            if (window.Main && Main.logoutAccess) Main.logoutAccess();
            return;
        }
    },

    postAction: function(url, payload) {
        var self = this;
        Main.xhrPost(PROXY_URL + url, payload || {}, function(st, txt) {
            var msg = "OK";
            try {
                var d = JSON.parse(txt || "{}");
                msg = d.output || d.error || (d.ok ? "Concluído" : "Falha");
            } catch (e) {}
            self.toast(msg);
            self.loadSettingsStatus();
            if (self.settings.tab === "iptv" || self.settings.tab === "listas") self.loadSettingsIptv(true);
            if (self.settings.tab === "listas") self.loadSettingsSync();
        });
    },

    deleteAction: function(url, cb) {
        var self = this;
        var xhr = new XMLHttpRequest();
        xhr.open("DELETE", PROXY_URL + url, true);
        if (window.Main && Main.setAuthHeaders) {
            Main.setAuthHeaders(xhr);
        } else {
            try {
                if (typeof getDeviceId === "function") xhr.setRequestHeader("X-Device-Id", getDeviceId());
            } catch (eh) {}
        }
        xhr.timeout = 15000;
        xhr.onreadystatechange = function() {
            if (xhr.readyState === 4) {
                if (window.Main && Main.handleUnauthorized) Main.handleUnauthorized(url, xhr.status, xhr.responseText);
                self.toast(xhr.status === 200 ? "Concluído" : "Falha");
                if (xhr.status === 200 && cb) { try { cb(); } catch (ec) {} }
            }
        };
        try { xhr.send(null); } catch (e) {}
    },

    toast: function(msg) {
        if (window.Main && Main.showVolToast) Main.showVolToast(msg);
    },

    loadSettingsIptv: function(force) {
        var self = this;
        if (this.settings.iptv && !force) return;
        function applyResp(st, txt) {
            if (st !== 200) return false;
            try {
                var d = JSON.parse(txt) || {};
                self.settings.iptv = d;
                self.settings.sources = d.sources || [];
                if (self.screen === "settings") self.renderSettingsTabs();
                if (self.screen === "settings" && self.settings.tab === "iptv") self.renderSettingsPanel();
                if (self.screen === "settings" && self.settings.tab === "listas") self.renderSettingsPanel();
                return true;
            } catch (e) {
                return false;
            }
        }
        Main.xhrGet(PROXY_URL + "/api/iptv/summary?_t=" + new Date().getTime(), function(st, txt) {
            if (applyResp(st, txt)) return;
            if (st === 404) {
                Main.xhrGet(PROXY_URL + "/api/iptv/channels?limit=1&_t=" + new Date().getTime(), function(st2, txt2) {
                    applyResp(st2, txt2);
                });
            }
        });
    },

    loadSettingsSync: function() {
        var self = this;
        Main.xhrGet(PROXY_URL + "/api/iptv/sync?_t=" + new Date().getTime(), function(st, txt) {
            if (st !== 200) return;
            try {
                self.settings.sync = JSON.parse(txt);
                if (self.screen === "settings" && self.settings.tab === "listas") self.renderSettingsPanel();
            } catch (e) {}
        });
    },

    loadSettingsYoutube: function() {
        var self = this;
        Main.xhrGet(PROXY_URL + "/api/youtube/profile?_t=" + new Date().getTime(), function(st, txt) {
            if (st !== 200) return;
            try {
                self.settings.ytProfile = JSON.parse(txt);
                if (self.screen === "settings" && self.settings.tab === "youtube") self.renderSettingsPanel();
            } catch (e) {}
        });
    },

    /* ---------- SEARCH ---------- */
    bindSearchInput: function() {
        var self = this;
        var inp = document.getElementById("searchInput");
        if (!inp || self.search.searchBound) return;
        self.search.searchBound = true;
        var onInputChange = function() {
            if (self.screen !== "search" || self.kbPurpose !== "search") return;
            var v = String(inp.value || "");
            if (v !== self.search.query) self.setSearchQuery(v, { debounced: true, fromInput: true });
        };
        if (inp.addEventListener) inp.addEventListener("input", onInputChange, false);
        else inp.oninput = onInputChange;
    },

    focusSearchInput: function() {
        if (tvKey || (window.Main && Main.isTizenTv && Main.isTizenTv())) return;
        var inp = document.getElementById("searchInput");
        if (!inp || !inp.focus) return;
        try { inp.focus({ preventScroll: true }); }
        catch (e) { try { inp.focus(); } catch (e2) {} }
        try {
            var len = (inp.value || "").length;
            if (inp.setSelectionRange) inp.setSelectionRange(len, len);
        } catch (e3) {}
    },

    focusSearchBar: function() {
        this.focusArea = "searchInput";
        this.refreshFocus();
        if (!tvKey && !(window.Main && Main.isTizenTv && Main.isTizenTv())) this.focusSearchInput();
        else this.openKeyboardForSearch();
    },

    openSearch: function() {
        if (window.Main && Main.authGateActive) { this.openAccessGate(); return; }
        if (this.screen !== "search") {
            this.searchReturn = this.screen;
            this.search.filter = "all";
        }
        this.showView("search");
        this.stopViewerPoll();
        this.stopHomeLive();
        this.bindSearchInput();
        this.focusArea = "searchInput";
        this.search.focusIdx = 0;
        this.search.scrollY = 0;
        this.kbPurpose = "search";
        this.renderSearchKeyboard();
        this.renderSearchRecent();
        this.updateSearchMeta();
        this.renderSearchFilters();
        this.renderSearchMetaFilters();
        this.renderSearchResults();
        this.refreshFocus();
        var inp = document.getElementById("searchInput");
        if (inp) inp.value = this.search.query || "";
        var self = this;
        if (!tvKey && !(window.Main && Main.isTizenTv && Main.isTizenTv())) setTimeout(function() { if (self.screen === "search") self.focusSearchInput(); }, 30);
    },

    closeSearch: function() {
        this.kbPurpose = "search";
        if (this.search.debounceTimer) {
            clearTimeout(this.search.debounceTimer);
            this.search.debounceTimer = null;
        }
        var inp = document.getElementById("searchInput");
        if (inp && inp.blur) { try { inp.blur(); } catch (e) {} }
        if (this.search.query) Main.saveYtSearchTerm(this.search.query);
        var which = this.searchReturn || "home";
        if (which === "settings") {
            this.showView("settings");
            this.focusArea = "settingsTabs";
            this.settings.tabFocus = this.settings.tabIdx;
        } else if (which === "app") {
            this.showView("app");
            if (this.app && this.app.tab === 1) {
                this.focusArea = (this.app.iptvView === "cat") ? "catGrid" : "appRows";
            } else if (this.app && this.app.tab === 0) {
                this.focusArea = "grid";
            } else {
                this.focusArea = "cards";
            }
        } else {
            this.openHome();
            return;
        }
        this.refreshFocus();
    },

    renderSearchKeyboard: function() {
        var chars = "ABCDEFGHIJKLMNOPQRSTUVWXYZÇÁÉÍÓÚÃÕÊÔÀ".split("");
        chars.push(" ");
        chars.push("⌫");
        this.search.kbKeys = chars;
        var html = "";
        for (var i = 0; i < chars.length; i++) {
            var id = "sk-" + i;
            if (i === chars.length - 1) {
                html += '<span id="' + id + '" class="mc-kb-key del" onclick="UI.typeSearchBackspace();"><svg class="ic"><use xlink:href="#i-backspace"></use></svg></span>';
            } else if (i === chars.length - 2) {
                html += '<span id="' + id + '" class="mc-kb-key space" onclick="UI.typeSearchChar(\' \');">ESP</span>';
            } else {
                html += '<span id="' + id + '" class="mc-kb-key" onclick="UI.typeSearchChar(\'' + chars[i] + '\');">' + chars[i] + '</span>';
            }
        }
        this.setHtml("searchKeyboard", html);
        var keys = document.querySelectorAll("#searchKeyboard .mc-kb-key");
        var cols = 7;
        if (keys.length > 1) {
            var top = keys[0].offsetTop;
            cols = 1;
            while (cols < keys.length && keys[cols].offsetTop === top) cols++;
        }
        this.search.kbCols = cols || 7;
        this.search.kbCount = keys.length || chars.length;
        if (this.search.kbIdx >= this.search.kbCount) this.search.kbIdx = 0;
    },

    renderSearchRecent: function() {
        var hist = [];
        try { hist = (Main.ytHistory || []).slice(0, 4); } catch (e) {}
        this.search.recents = hist;
        var box = document.getElementById("searchRecent");
        if (!box) return;
        var html = "";
        for (var i = 0; i < hist.length; i++) {
            if (!hist[i]) continue;
            html += '<span class="mc-recent-pill" onclick="UI.typeSearchRecentByIndex(' + i + ');">' + this.esc(hist[i]) + '</span>';
        }
        if (!html) html = '<span class="mc-recent-label" style="margin-bottom:0;">Nenhuma busca recente</span>';
        box.innerHTML = html;
    },

    typeSearchRecentByIndex: function(idx) {
        var term = (this.search.recents || [])[idx] || "";
        if (!term) return;
        var inp = document.getElementById("searchInput");
        if (inp) inp.value = term;
        this.setSearchQuery(term, { debounced: false });
    },

    typeSearchChar: function(ch, debounced) {
        this.setSearchQuery((this.search.query || "") + ch, { debounced: !!debounced });
    },

    typeSearchBackspace: function(debounced) {
        var q = this.search.query || "";
        this.setSearchQuery(q.slice(0, -1), { debounced: !!debounced });
    },

    clearSearch: function() {
        this.setSearchQuery("");
        this.focusArea = "searchInput";
        this.refreshFocus();
        this.focusSearchInput();
    },

    runSearchNow: function(q) {
        if (this.search.debounceTimer) {
            clearTimeout(this.search.debounceTimer);
            this.search.debounceTimer = null;
        }
        var clean = String(q == null ? "" : q).replace(/^\s+|\s+$/g, "");
        if (!clean) return;
        this.runSearch(clean);
    },

    setSearchQuery: function(q, opts) {
        var self = this;
        opts = opts || {};
        q = String(q == null ? "" : q);
        this.search.query = q;
        if (!opts.fromInput) {
            var inp = document.getElementById("searchInput");
            if (inp) inp.value = q;
        }
        if (this.search.debounceTimer) {
            clearTimeout(this.search.debounceTimer);
            this.search.debounceTimer = null;
        }
        this.search.focusIdx = 0;
        this.search.scrollY = 0;
        var clean = q.replace(/^\s+|\s+$/g, "");
        this.updateSearchMeta();
        if (!clean) {
            this.search.seq++;
            this.search.loaded = false;
            this.search.results = [];
            this.search.all = [];
            this.search.bySource = { IPTV: [], YouTube: [], Arquivos: [] };
            this.search.sourceLoaded = { IPTV: false, YouTube: false, Arquivos: false };
            this.search.iptvTotal = 0;
            this.search.iptvHasMore = false;
            this.renderSearchFilters();
            this.renderSearchResults();
            return;
        }
        if (opts.debounced) {
            if (!this.search.results.length) this.renderSearchResults("Buscando...");
            this.search.debounceTimer = setTimeout(function() {
                self.search.debounceTimer = null;
                self.runSearch(clean);
            }, 220);
            return;
        }
        this.runSearch(clean);
    },

    updateSearchMeta: function() {
        var q = this.search.query || "";
        var qEl = document.getElementById("searchQuery");
        if (qEl) {
            if (q) { qEl.className = "mc-search-query"; qEl.innerHTML = this.esc(q); }
            else { qEl.className = "mc-search-query placeholder"; qEl.innerHTML = "Buscar em IPTV, YouTube e Arquivos"; }
        }
        var c = document.getElementById("searchCount");
        if (c) {
            var f = this.search.filter || "all";
            var n = (this.search.results || []).length;
            if (!q.replace(/^\s+|\s+$/g, "")) {
                c.innerHTML = "0 resultados";
            } else if (f === "IPTV" || f.indexOf("iptv:") === 0) {
                var lbl = f === "iptv:live" ? "Ao Vivo" : (f === "iptv:movie" ? "Filmes" : (f === "iptv:series" ? "Séries" : "IPTV"));
                c.innerHTML = n ? (n + (this.search.iptvHasMore ? "+ em " + lbl : " em " + lbl)) : ("0 resultados em " + lbl);
            } else if (f === "YouTube") {
                c.innerHTML = n ? (n + (n === 1 ? " resultado no YouTube" : " resultados no YouTube")) : "0 resultados no YouTube";
            } else if (f === "Arquivos") {
                c.innerHTML = n ? (n + (n === 1 ? " resultado em Arquivos PC" : " resultados em Arquivos PC")) : "0 resultados em Arquivos PC";
            } else {
                c.innerHTML = n ? (n + (this.search.iptvHasMore ? "+ resultados" : (n === 1 ? " resultado" : " resultados"))) : "0 resultados";
            }
        }
    },

    openKeyboardForSearch: function() {
        // The search screen already has an inline on-screen keyboard; focus it
        // instead of opening a second floating keyboard on top of it.
        this.kbPurpose = "search";
        this.focusArea = "searchKeyboard";
        this.refreshFocus();
    },

    submitSearch: function() {
        if (Main.kbTarget === "tray") {
            Main.submitTraySearch(Main.kbText);
            return;
        }
        var inp = document.getElementById("searchInput");
        var q = inp ? String(inp.value || "").replace(/^\s+|\s+$/g, "") : "";
        if (this.kbPurpose === "m3u") {
            this.kbPurpose = "search";
            if (q) this.addPlaylistUrl(q);
            return;
        }
        this.setSearchQuery(q);
    },

    addPlaylistUrl: function(url) {
        var self = this;
        this.toast("Adicionando lista...");
        Main.xhrPost(PROXY_URL + "/api/iptv/playlist", { name: "Lista " + new Date().getMinutes(), url: url }, function(st, txt) {
            var ok = false, msg = "Falha ao adicionar";
            try { var d = JSON.parse(txt || "{}"); ok = !!d.ok; msg = d.error || (d.channels_found ? (d.channels_found + " canais adicionados") : "Lista adicionada"); } catch (e) {}
            self.toast(msg);
            if (ok) self.loadSettingsIptv(true);
        });
    },

    searchIptvQueryUrl: function(q, offset) {
        var f = this.search.filter || "all";
        var typeParam = (f.indexOf("iptv:") === 0) ? f.substring(5) : "";
        var metaQs = (window.Main && Main.buildIptvFilterQuery)
            ? Main.buildIptvFilterQuery({
                type: typeParam,
                qual: this.search.metaQual || "Todas",
                audio: this.search.metaAudio || "",
                genre: this.search.metaGenre || "",
                year: this.search.metaYear || "",
                noHevc: !!this.search.metaNoHevc,
                skipEpg: true
            })
            : "";
        var off = parseInt(offset, 10) || 0;
        return PROXY_URL + "/api/iptv/channels?compact=1&limit=60&group_series=1" + (off > 0 ? ("&offset=" + off) : "") + "&q=" + encodeURIComponent(q) + metaQs + "&_t=" + new Date().getTime();
    },

    parseSearchIptvPayload: function(txt) {
        var list = [], total = 0, hasMore = false;
        try {
            var d = JSON.parse(txt) || {};
            var items = Main.mapIptvArray(d.channels || []);
            for (var i = 0; i < items.length; i++) {
                var it = items[i];
                if (it.isShow) {
                    var showCard = this.formatSeriesShowCard({
                        title: it.showKey || it.title,
                        group: it.group || "",
                        count: it.count || 0,
                        episodesCount: it.episodesCount || 0,
                        stub: !!it.stub,
                        logo: it.thumb || "",
                        backdrop: it.backdrop || "",
                        rating: it.rating || 0,
                        year: it.year || 0,
                        tmdbGenre: it.tmdbGenre || "",
                        plot: it.plot || "",
                        trailerId: it.trailerId || ""
                    }, it.group || "");
                    if (it.group) {
                        showCard.sub = showCard.sub ? (showCard.sub + " • " + it.group) : it.group;
                    }
                    list.push({ type: "IPTV", cls: "vod", icon: "tv", title: showCard.title, sub: showCard.sub, thumb: showCard.thumb, fallbackThumb: showCard.backdrop || it.fallbackThumb || "", item: showCard });
                    continue;
                }
                var ipThumb = it.thumb || (it.id ? ((window.Main && Main.withSessionUrl) ? Main.withSessionUrl(PROXY_URL + "/api/iptv/thumb/" + it.id) : (PROXY_URL + "/api/iptv/thumb/" + it.id)) : "");
                var ipFb = it.fallbackThumb || it.backdrop || "";
                list.push({ type: "IPTV", cls: "live", icon: "tv", title: it.title, sub: it.sub || it.group || "", thumb: ipThumb, fallbackThumb: ipFb, item: it });
            }
            total = Number(d.total || list.length) || list.length;
            hasMore = !!d.has_more;
        } catch (e) {}
        return { list: list, total: total, hasMore: hasMore };
    },

    refreshSearchIptvOnly: function() {
        var q = String(this.search.query || "").replace(/^\s+|\s+$/g, "");
        if (!q) return;
        var self = this;
        var seq = ++this.search.seq;
        this.search.bySource.IPTV = [];
        this.search.sourceLoaded.IPTV = false;
        this.renderSearchResults("Filtrando IPTV...");
        Main.xhrGet(this.searchIptvQueryUrl(q), function(st, txt) {
            if (seq !== self.search.seq) return;
            if (st === 200) {
                var parsed = self.parseSearchIptvPayload(txt);
                self.search.bySource.IPTV = parsed.list;
                self.search.iptvTotal = parsed.total;
                self.search.iptvHasMore = parsed.hasMore;
            }
            self.search.sourceLoaded.IPTV = true;
            self.search.loaded = true;
            self.applySearchResults();
        });
    },

    runSearch: function(q) {
        var self = this;
        var seq = ++this.search.seq;
        this.search.all = [];
        this.search.results = [];
        this.search.bySource = { IPTV: [], YouTube: [], Arquivos: [] };
        this.search.sourceLoaded = { IPTV: false, YouTube: false, Arquivos: false };
        this.search.iptvTotal = 0;
        this.search.iptvHasMore = false;
        this.search.iptvLoadingMore = false;
        this.search.scrollY = 0;
        this.search.loaded = false;
        this.renderSearchResults("Buscando...");

        var ytVidItems = [];
        var ytMusicItems = [];
        var ytSeen = {};
        var ytFinished = 0;
        var includeFiles = !this.isFamilySession();
        var pending = includeFiles ? 4 : 3;

        function rebuildYt() {
            var merged = [];
            var seen = {};
            var k, it, vid;
            for (k = 0; k < ytVidItems.length; k++) {
                it = ytVidItems[k];
                vid = it.item && it.item.videoId;
                if (vid) {
                    if (seen[vid]) continue;
                    seen[vid] = true;
                }
                merged.push(it);
            }
            for (k = 0; k < ytMusicItems.length; k++) {
                it = ytMusicItems[k];
                vid = it.item && it.item.videoId;
                if (vid) {
                    if (seen[vid]) continue;
                    seen[vid] = true;
                }
                merged.push(it);
            }
            self.search.bySource.YouTube = merged;
        }

        function onSourceUpdate() {
            pending--;
            if (pending <= 0) self.search.loaded = true;
            if (seq === self.search.seq) self.applySearchResults();
        }

        Main.xhrGet(this.searchIptvQueryUrl(q), function(st, txt) {
            if (seq !== self.search.seq) return;
            if (st === 200) {
                var parsed = self.parseSearchIptvPayload(txt);
                self.search.bySource.IPTV = parsed.list;
                self.search.iptvTotal = parsed.total;
                self.search.iptvHasMore = parsed.hasMore;
            }
            self.search.sourceLoaded.IPTV = true;
            onSourceUpdate();
        });

        Main.xhrGet(PROXY_URL + "/api/youtube/search?limit=15&q=" + encodeURIComponent(q) + "&_t=" + new Date().getTime(), function(st, txt) {
            if (seq !== self.search.seq) return;
            if (st === 200) {
                try {
                    var arr = JSON.parse(txt) || [];
                    var items = Main.mapYtArray(arr, false);
                    for (var i = 0; i < items.length; i++) {
                        ytVidItems.push({ type: "YouTube", cls: "yt", icon: "youtube", title: items[i].title, sub: items[i].sub || "", thumb: items[i].thumb || "", item: items[i] });
                    }
                } catch (e) {}
            }
            ytFinished++;
            self.search.sourceLoaded.YouTube = (ytFinished >= 2 || ytVidItems.length > 0);
            rebuildYt();
            onSourceUpdate();
        });

        Main.xhrGet(PROXY_URL + "/api/music/search?q=" + encodeURIComponent(q) + "&_t=" + new Date().getTime(), function(st, txt) {
            if (seq !== self.search.seq) return;
            if (st === 200) {
                try {
                    var arr = JSON.parse(txt) || [];
                    for (var i = 0; i < arr.length; i++) {
                        var vid = arr[i].videoId;
                        if (!vid || ytSeen[vid]) continue;
                        ytSeen[vid] = true;
                        var tb = arr[i].thumbnail ? Main.safeB64(arr[i].thumbnail) : "";
                        var art = arr[i].artist || "YouTube";
                        var musThumb = tb ? ((window.Main && Main.withSessionUrl) ? Main.withSessionUrl(PROXY_URL + "/logo?b64=" + tb) : (PROXY_URL + "/logo?b64=" + tb)) : "";
                        ytMusicItems.push({
                            type: "YouTube", cls: "yt", icon: "music",
                            title: arr[i].title,
                            sub: art,
                            thumb: musThumb,
                            item: { kind: "cast_video", videoId: vid, title: arr[i].title, sub: art, channel: art, thumb: musThumb, url: "https://www.youtube.com/watch?v=" + vid }
                        });
                    }
                } catch (e) {}
            }
            ytFinished++;
            self.search.sourceLoaded.YouTube = (ytFinished >= 2 || ytMusicItems.length > 0 || self.search.sourceLoaded.YouTube);
            rebuildYt();
            onSourceUpdate();
        });

        if (includeFiles) {
            Main.xhrGet(PROXY_URL + "/api/local/list?q=" + encodeURIComponent(q) + "&_t=" + new Date().getTime(), function(st, txt) {
                if (seq !== self.search.seq) return;
                var listFiles = [];
                if (st === 200) {
                    try {
                        var list = (JSON.parse(txt) || {}).files || [];
                        var items = self.mapFiles(list);
                        for (var i = 0; i < items.length; i++) {
                            listFiles.push({ type: "Arquivo", cls: "", icon: "folder", title: items[i].title, sub: items[i].sub || "", thumb: "", item: items[i] });
                        }
                    } catch (e) {}
                }
                self.search.bySource.Arquivos = listFiles;
                self.search.sourceLoaded.Arquivos = true;
                onSourceUpdate();
            });
        } else {
            this.search.sourceLoaded.Arquivos = true;
        }
    },

    getSearchFilterDefs: function() {
        var defs = [
            { id: "all", label: "Todos" },
            { id: "iptv:live", label: "Ao Vivo" },
            { id: "iptv:movie", label: "Filmes" },
            { id: "iptv:series", label: "Séries" },
            { id: "YouTube", label: "YouTube" }
        ];
        if (!this.isFamilySession()) defs.push({ id: "Arquivos", label: "Arquivos" });
        return defs;
    },

    getSearchMetaDefs: function() {
        var q = this.search.metaQual || "";
        var a = this.search.metaAudio || "";
        var g = this.search.metaGenre || "";
        var y = this.search.metaYear || "";
        var h = !!this.search.metaNoHevc;
        var defs = [
            { id: "genre", label: "Gênero: " + (g || "Todos"), active: g !== "" },
            { id: "year", label: "Ano: " + (y || "Todos"), active: y !== "" },
            { id: "qual", label: "Qualidade: " + (q || "Todas"), active: q !== "" },
            { id: "audio", label: "Áudio: " + this.iptvAudioLabel(a), active: a !== "" },
            { id: "nohevc", label: h ? "Sem H.265 ✓" : "Sem H.265", active: h }
        ];
        if (q || a || g || y || h) defs.push({ id: "clear", label: "Limpar filtros", active: false });
        return defs;
    },

    renderSearchMetaFilters: function() {
        var defs = this.getSearchMetaDefs();
        if (this.search.metaIdx >= defs.length) this.search.metaIdx = Math.max(0, defs.length - 1);
        var html = "";
        for (var i = 0; i < defs.length; i++) {
            var d = defs[i];
            html += '<span id="searchMetaPill-' + i + '" class="mc-pill' + (d.active ? " active" : "") + '" onclick="UI.activateSearchMeta(' + i + ');">' + this.esc(d.label) + '</span>';
        }
        this.setHtml("searchMetaFilters", html);
    },

    activateSearchMeta: function(idx) {
        var defs = this.getSearchMetaDefs();
        if (idx < 0 || idx >= defs.length) return;
        this.search.metaIdx = idx;
        var id = defs[idx].id;
        if (id === "genre" || id === "year") {
            this.openMetaPicker(id, "search");
            return;
        }
        if (id === "qual") {
            var qs = ["", "4K", "1080p", "720p", "hd"];
            var qi = qs.indexOf(this.search.metaQual || "");
            this.search.metaQual = qs[(qi + 1) % qs.length];
        } else if (id === "audio") {
            var au = ["", "dub", "leg"];
            var ai = au.indexOf(this.search.metaAudio || "");
            this.search.metaAudio = au[(ai + 1) % au.length];
        } else if (id === "nohevc") {
            this.search.metaNoHevc = !this.search.metaNoHevc;
        } else if (id === "clear") {
            this.search.metaQual = "";
            this.search.metaAudio = "";
            this.search.metaGenre = "";
            this.search.metaYear = "";
            this.search.metaNoHevc = false;
            this.search.metaIdx = 0;
        }
        this.renderSearchMetaFilters();
        this.refreshFocus();
        if (String(this.search.query || "").replace(/^\s+|\s+$/g, "")) {
            this.refreshSearchIptvOnly();
        }
    },

    applySearchResults: function() {
        var bs = this.search.bySource || { IPTV: [], YouTube: [], Arquivos: [] };
        var iptv = bs.IPTV || [];
        var yt = bs.YouTube || [];
        var arq = bs.Arquivos || [];
        var all = [];
        var i;
        for (i = 0; i < iptv.length && i < 6; i++) all.push(iptv[i]);
        for (i = 0; i < yt.length && i < 3; i++) all.push(yt[i]);
        for (i = 6; i < iptv.length; i++) all.push(iptv[i]);
        for (i = 3; i < yt.length; i++) all.push(yt[i]);
        for (i = 0; i < arq.length; i++) all.push(arq[i]);
        this.search.all = all;

        var f = this.search.filter || "all";
        if (f === "Arquivos" && this.isFamilySession()) {
            f = "all";
            this.search.filter = "all";
        }
        var filtered;
        if (f === "IPTV" || f.indexOf("iptv:") === 0) filtered = iptv.slice(0);
        else if (f === "YouTube") filtered = yt.slice(0);
        else if (f === "Arquivos") filtered = arq.slice(0);
        else filtered = all;

        this.search.results = filtered;
        if (!this.search.results.length) {
            this.search.focusIdx = 0;
            this.search.scrollY = 0;
        } else if (this.search.focusIdx >= this.search.results.length) {
            this.search.focusIdx = Math.max(0, this.search.results.length - 1);
        }
        this.updateSearchMeta();
        this.renderSearchFilters();
        this.renderSearchMetaFilters();

        var waitingThisSource = false;
        if (!this.search.loaded && !filtered.length && this.search.query) {
            var sl = this.search.sourceLoaded || {};
            var srcKey = (f.indexOf("iptv:") === 0) ? "IPTV" : f;
            if (srcKey === "all") waitingThisSource = !(sl.IPTV && sl.YouTube && sl.Arquivos);
            else waitingThisSource = !sl[srcKey];
        }
        this.renderSearchResults(waitingThisSource ? "Buscando..." : null);
    },

    renderSearchFilters: function() {
        var bs = this.search.bySource || { IPTV: [], YouTube: [], Arquivos: [] };
        var cur = this.search.filter || "all";
        var counts = {
            all: (this.search.all || []).length,
            YouTube: (bs.YouTube || []).length,
            Arquivos: (bs.Arquivos || []).length
        };
        if (cur.indexOf("iptv:") === 0) counts[cur] = (bs.IPTV || []).length;
        var baseDefs = this.getSearchFilterDefs();
        var html = "";
        for (var j = 0; j < baseDefs.length; j++) {
            var d = baseDefs[j];
            var cnt = counts[d.id] || 0;
            var isIptvCnt = (d.id.indexOf("iptv:") === 0 && cur === d.id);
            var suffix = cnt ? (" (" + cnt + ((isIptvCnt && this.search.iptvHasMore) ? "+" : "") + ")") : "";
            html += '<span id="searchPill-' + j + '" class="mc-pill' + (cur === d.id ? " active" : "") + '" onclick="UI.selectSearchFilter(\'' + d.id + '\');">' + this.esc(d.label + suffix) + '</span>';
        }
        this.setHtml("searchFilters", html);
    },

    selectSearchFilter: function(id) {
        var defs = this.getSearchFilterDefs();
        var ok = false;
        for (var i = 0; i < defs.length; i++) if (defs[i].id === id) { ok = true; break; }
        var next = ok ? id : "all";
        var prev = this.search.filter || "all";
        this.search.filter = next;
        this.search.focusIdx = 0;
        this.search.scrollY = 0;
        this.focusArea = "searchFilters";
        var hasQ = !!String(this.search.query || "").replace(/^\s+|\s+$/g, "");
        var prevIptvSub = prev.indexOf("iptv:") === 0;
        var nextIptvSub = next.indexOf("iptv:") === 0;
        if (hasQ && (nextIptvSub || (prevIptvSub && next === "all"))) {
            this.refreshSearchIptvOnly();
            this.refreshFocus();
            return;
        }
        this.applySearchResults();
        this.refreshFocus();
    },

    canShowSearchLoadMore: function() {
        var f = this.search.filter || "all";
        return !!(this.search.iptvHasMore && (f === "all" || f === "IPTV" || f.indexOf("iptv:") === 0));
    },

    loadMoreSearchIptv: function() {
        var q = String(this.search.query || "").replace(/^\s+|\s+$/g, "");
        if (!q || !this.search.iptvHasMore || this.search.iptvLoadingMore) return;
        var self = this;
        var seq = this.search.seq;
        var curIptv = (this.search.bySource && this.search.bySource.IPTV) ? this.search.bySource.IPTV : [];
        var prevLen = curIptv.length;
        var savedScroll = Number(this.search.scrollY) || 0;
        var savedFocus = this.search.focusIdx || 0;
        this.search.iptvLoadingMore = true;
        var moreBtn = document.getElementById("searchLoadMore");
        if (moreBtn) moreBtn.innerHTML = "Carregando mais...";
        Main.xhrGet(this.searchIptvQueryUrl(q, prevLen), function(st, txt) {
            if (seq !== self.search.seq) return;
            self.search.iptvLoadingMore = false;
            if (st === 200) {
                var parsed = self.parseSearchIptvPayload(txt);
                var seenIds = {};
                var merged = [];
                var i, it;
                for (i = 0; i < curIptv.length; i++) {
                    it = curIptv[i];
                    merged.push(it);
                    if (it && it.item && it.item.id) seenIds[it.item.id] = true;
                }
                for (i = 0; i < (parsed.list || []).length; i++) {
                    it = parsed.list[i];
                    var mid = (it && it.item && it.item.id) ? it.item.id : "";
                    if (mid && seenIds[mid]) continue;
                    if (mid) seenIds[mid] = true;
                    merged.push(it);
                }
                self.search.bySource.IPTV = merged;
                self.search.iptvTotal = parsed.total || merged.length;
                self.search.iptvHasMore = !!parsed.hasMore && (parsed.list || []).length > 0;
            }
            self.applySearchResults();
            self.search.focusIdx = Math.min(Math.max(0, savedFocus), Math.max(0, (self.search.results || []).length - 1));
            self.search.scrollY = savedScroll;
            self.updateSearchScroll();
            self.refreshFocus();
        });
    },

    openSearchCardDetails: function(idx, ev) {
        if (ev) {
            if (ev.preventDefault) ev.preventDefault();
            if (ev.stopPropagation) ev.stopPropagation();
            ev.cancelBubble = true;
        }
        var r = (this.search.results || [])[idx];
        if (!r || r.type !== "IPTV" || !r.item) return false;
        this.search.focusIdx = idx;
        this.focusArea = "searchResults";
        this.openItemDetails(r.item);
        return false;
    },

    bindStandaloneWheel: function() {
        if (this._standaloneWheelBound) return;
        if (typeof window === "undefined" || typeof document === "undefined" || !document.addEventListener) return;
        if (typeof IS_WEB_PREVIEW === "undefined" || !IS_WEB_PREVIEW) return;
        try {
            if (!window.top || window.self !== window.top) return;
        } catch (ew) {
            return;
        }
        this._standaloneWheelBound = true;
        var self = this;
        var onWheel = function(ev) {
            if (!ev || ev.ctrlKey || self.detailsOpen || self.pickerOpen) return;
            if (window.Main && (Main.view === "player" || Main.kbOpen)) return;
            var dy = (typeof ev.deltaY === "number") ? ev.deltaY : (-(ev.wheelDelta || 0));
            var mode = ev.deltaMode || 0;
            if (mode === 1) dy *= 36;
            else if (mode === 2) dy *= 400;
            if (!dy) return;
            if (self.screen === "search") {
                if (self.scrollSearchBy && self.scrollSearchBy(dy)) ev.preventDefault();
                return;
            }
            if (self.screen === "home") {
                var hEl = document.getElementById("homeScroll");
                if (!hEl) return;
                var hRows = self.home.rows || [];
                var hView = (hEl.parentNode && hEl.parentNode.clientHeight > 0) ? hEl.parentNode.clientHeight : 476;
                var hDom = hEl.offsetHeight || hEl.scrollHeight || 0;
                var hMax = Math.max(0, Math.max(hDom, 168 + hRows.length * 148 + 26) - hView);
                var hNext = Math.max(0, Math.min(hMax, (Number(self.home.scrollY) || 0) + dy));
                self.home.scrollY = hNext;
                hEl.style.top = (-hNext) + "px";
                if (hRows.length) {
                    var hIdx = 0;
                    for (var hi = 0; hi < hRows.length; hi++) {
                        var hSec = document.getElementById("homeRowSec-" + hi);
                        if (hSec && hSec.offsetTop - 168 <= hNext + 40) hIdx = hi;
                    }
                    if (self.ensureHomeRow) { self.ensureHomeRow(hIdx); self.ensureHomeRow(hIdx + 1); }
                }
                if (ev.preventDefault) ev.preventDefault();
                return;
            }
            if (self.screen !== "app") return;
            var rowsSec = document.getElementById("appRowsSec");
            var rowScrollEl = document.getElementById("appScroll");
            if (self.app.tab === 1 && self.app.iptvView !== "cat" && rowsSec && rowScrollEl && rowsSec.style.display !== "none") {
                var aRows = self.app.rows || [];
                if (!aRows.length) return;
                var rView = (rowsSec.clientHeight > 0) ? rowsSec.clientHeight : 438;
                var rMax = Math.max(0, Math.max(rowScrollEl.offsetHeight || rowScrollEl.scrollHeight || 0, aRows.length * 148 + 26) - rView);
                var rNext = Math.max(0, Math.min(rMax, (Number(self.app.rowScrollY) || 0) + dy));
                self.app.rowScrollY = rNext;
                rowScrollEl.style.top = (-rNext) + "px";
                var arIdx = 0;
                for (var ai = 0; ai < aRows.length; ai++) {
                    var aSec = document.getElementById("appRowSec-" + ai);
                    if (aSec && aSec.offsetTop <= rNext + 40) arIdx = ai;
                }
                if (self.ensureAppRow) { for (var rk = 0; rk < 5; rk++) self.ensureAppRow(arIdx + rk); }
                if (ev.preventDefault) ev.preventDefault();
                return;
            }
            var gridSec = document.getElementById("appGridSec");
            var scrollEl = document.getElementById("appGridScroll");
            if (!gridSec || !scrollEl || gridSec.style.display === "none") return;
            var inCat = (self.app.tab === 1 && self.app.iptvView === "cat");
            var items = inCat ? self.visibleCatItems() : (self.app.items || []);
            if (!items.length) return;
            var viewH = (gridSec.clientHeight > 0) ? gridSec.clientHeight : (inCat ? self.categoryGridViewHeight() : 476);
            var domH = scrollEl.offsetHeight || scrollEl.scrollHeight || 0;
            var fallbackH = inCat ? self.categoryGridContentHeight() : (Math.ceil(items.length / 4) * 118 + 40);
            var contentH = Math.max(domH, fallbackH);
            var maxScroll = Math.max(0, contentH - viewH);
            var cur = Number(self.app.gridScrollY) || 0;
            var next = Math.max(0, Math.min(maxScroll, cur + dy));
            self.app.gridScrollY = next;
            scrollEl.style.top = (-next) + "px";
            if (inCat && typeof ev.clientX === "number" && typeof ev.clientY === "number" && document.elementFromPoint) {
                try {
                    var hit = document.elementFromPoint(ev.clientX, ev.clientY);
                    var cardEl = hit && hit.closest ? hit.closest(".mc-card") : null;
                    if (cardEl && cardEl.id && cardEl.id.indexOf("catGridCard-") === 0) {
                        var hCard = parseInt(cardEl.id.substring(12), 10);
                        if (!isNaN(hCard) && hCard >= 0 && hCard < items.length) self.hoverCategoryCard(hCard);
                    }
                } catch (eHit) {}
            }
            if (inCat && dy > 0 && next + viewH >= contentH - 200) {
                if (self.app.catSubView === "episodes") {
                    var eps = self.app.catEpisodes || [];
                    if ((items.length < eps.length || self.app.catEpsHasMore) && !self.app.catEpsLoading && !self.app.catLoading) self.showMoreEpisodes();
                } else if (self.app.catIsSeries && (self.app.catShows || []).length > items.length) {
                    self.showMoreShows();
                } else if (self.app.catHasMore && !self.app.catLoading) {
                    self.loadMoreCategory(false);
                }
            } else if (self.app.tab === 0 && dy > 0 && next + viewH >= contentH - 280) {
                self.maybeLoadMoreYt();
            }
            if (ev.preventDefault) ev.preventDefault();
        };
        try { document.addEventListener("wheel", onWheel, { passive: false }); }
        catch (ew2) { document.addEventListener("wheel", onWheel, false); }
    },

    hoverSearchCard: function(idx) {
        if (this.screen !== "search") return;
        var results = this.search.results || [];
        if (idx < 0 || idx >= results.length) return;
        if (this.search.focusIdx === idx && this.focusArea === "searchResults") return;
        this.search.focusIdx = idx;
        this.focusArea = "searchResults";
        this.clearFocus();
        this.addFocus("searchRes-" + idx);
    },

    searchResultsContentH: function() {
        var n = (this.search.results || []).length;
        var totalRows = n > 0 ? Math.ceil(n / 3) : 0;
        var base = totalRows > 0 ? (totalRows * 124 - 16) : 0;
        if (base > 0 && this.canShowSearchLoadMore()) base += 48;
        return base;
    },

    updateSearchScroll: function() {
        var scrollEl = document.getElementById("searchResultsScroll");
        if (!scrollEl) return;
        var contentH = this.searchResultsContentH();
        var maxScroll = Math.max(0, contentH - 310);
        var y = Math.max(0, Math.min(maxScroll, Number(this.search.scrollY) || 0));
        this.search.scrollY = y;
        scrollEl.style.top = (-Math.round(y)) + "px";
    },

    ensureSearchCardVisible: function(idx) {
        var n = (this.search.results || []).length;
        if (!n) return;
        var row = Math.floor(Math.max(0, Math.min(n - 1, idx)) / 3);
        var cardTop = row * 124;
        var cardBot = cardTop + 108;
        var y = Number(this.search.scrollY) || 0;
        if (cardTop < y) y = cardTop;
        else if (cardBot > y + 310) y = cardBot - 310 + 8;
        this.search.scrollY = y;
        this.updateSearchScroll();
    },

    scrollSearchBy: function(dy) {
        var maxScroll = Math.max(0, this.searchResultsContentH() - 310);
        if (maxScroll <= 0) return false;
        var nextY = Math.max(0, Math.min(maxScroll, (Number(this.search.scrollY) || 0) + dy * 0.85));
        this.search.scrollY = nextY;
        this.updateSearchScroll();
        if (dy > 0 && nextY >= maxScroll - 40 && this.canShowSearchLoadMore()) {
            this.loadMoreSearchIptv();
        }
        return true;
    },

    renderSearchResults: function(emptyText) {
        var box = document.getElementById("searchResults");
        if (!box) return;
        if (emptyText) { box.innerHTML = '<div class="mc-search-empty">' + this.esc(emptyText) + '</div>'; return; }
        if (!this.search.results.length) {
            var emptyLabel = "Digite uma busca no teclado.";
            if (this.search.query) {
                var f = this.search.filter || "all";
                if (f === "IPTV") emptyLabel = "Nenhum resultado em IPTV para \"" + this.search.query + "\".";
                else if (f === "YouTube") emptyLabel = "Nenhum resultado no YouTube para \"" + this.search.query + "\".";
                else if (f === "Arquivos") emptyLabel = "Nenhum resultado em Arquivos PC para \"" + this.search.query + "\".";
                else emptyLabel = "Nenhum resultado para \"" + this.search.query + "\".";
            }
            box.innerHTML = '<div class="mc-search-empty">' + this.esc(emptyLabel) + '</div>';
            return;
        }
        var html = '<div class="mc-search-results-scroll" id="searchResultsScroll">';
        for (var i = 0; i < this.search.results.length; i++) {
            var r = this.search.results[i];
            var last = ((i % 3) === 2 || i === this.search.results.length - 1) ? " last" : "";
            var rDisp = (r.type === "IPTV" && r.item && !r.item.isShow) ? this.cardDisplay(r.item, false) : null;
            var rTitle = rDisp ? rDisp.title : r.title;
            var rSub = rDisp ? (rDisp.sub || r.sub) : r.sub;
            var rAdapt = (r.type === "IPTV" && r.item)
                ? this.cardAdaptiveInfo(r.item, false)
                : { extraCls: "", probeHtml: "", canLogo: false };
            var srDataLogo = rAdapt.canLogo ? ' data-canlogo="1"' : "";
            var img = "";
            if (r.thumb || r.fallbackThumb) {
                img = this.cardMediaHtml({ thumb: r.thumb || "", fallbackThumb: r.fallbackThumb || "" }, rAdapt);
            } else {
                img = '<div class="mc-card-iconbg"></div><div class="mc-card-icon">' + this.ic(r.icon) + '</div>';
            }
            var srProg = (r.type === "IPTV" && r.item && typeof Main !== "undefined" && Main && Main.cardProgressInfo && (r.item.isVod || r.item.mediaType === "series" || r.item.mediaType === "movie"))
                ? Main.cardProgressInfo(r.item, null, rDisp, false)
                : null;
            var rCorner = (srProg && srProg.badgeHtml)
                ? srProg.badgeHtml
                : ((r.type === "IPTV" && r.item) ? this.rightCornerBadgeHtml(r.item) : "");
            var srInfoBtn = (r.type === "IPTV" && r.item)
                ? '<span class="mc-card-info-btn" title="Sinopse &amp; Trailer (ou clique direito)" onclick="UI.openSearchCardDetails(' + i + ', event);">Sinopse</span>'
                : "";
            var srCtx = (r.type === "IPTV" && r.item)
                ? (' oncontextmenu="return UI.openSearchCardDetails(' + i + ', event);"')
                : "";
            if (srProg && srProg.subText) rSub = srProg.subText;
            html += '<div id="searchRes-' + i + '" class="mc-sr-card' + last + rAdapt.extraCls + (srProg ? srProg.cls : '') + '"' + srDataLogo + ' onclick="UI.playSearchResult(' + i + ');"' + srCtx + ' onmouseenter="UI.hoverSearchCard(' + i + ');">' +
                img + this.searchBadge(r, rDisp) + rCorner + srInfoBtn +
                '<div class="mc-card-text"><div class="mc-card-title">' + this.esc(rTitle) + '</div>' +
                '<div class="mc-card-sub">' + this.esc(rSub) + '</div></div>' + (srProg ? srProg.barHtml : '') + '</div>';
        }
        if (this.canShowSearchLoadMore()) {
            html += '<div id="searchLoadMore" class="mc-search-load" onclick="UI.loadMoreSearchIptv();">' +
                (this.search.iptvLoadingMore ? "Carregando mais..." : "Carregar mais resultados") + '</div>';
        }
        html += '</div>';
        box.innerHTML = html;
        this.updateSearchScroll();
        this.refreshFocus();
    },

    searchBadge: function(r, rDisp) {
        var label = "ARQUIVOS", cls = "files";
        if (r.type === "IPTV") {
            var it = r.item || {};
            var mt = it.mediaType || (it.isVod ? "movie" : "live");
            if (mt === "movie") { label = "FILME"; cls = "vod"; }
            else if (mt === "series" || it.isShow || (rDisp && rDisp.ep)) {
                label = (rDisp && rDisp.ep && rDisp.ep.code) ? ("SÉRIE • " + rDisp.ep.code) : "SÉRIE";
                cls = "vod";
            }
            else if (mt === "radio") { label = "RÁDIO"; cls = "live"; }
            else { label = "AO VIVO"; cls = "live"; }
            if (it.quality && it.quality !== "Auto") label += " • " + it.quality;
        } else if (r.type === "YouTube") {
            label = (r.icon === "music") ? "YT MUSIC" : "YOUTUBE";
            cls = (r.icon === "music") ? "music" : "yt";
        }
        return '<span class="mc-sr-badge ' + cls + '">' + this.esc(label) + '</span>';
    },

    playSearchResult: function(idx) {
        var r = this.search.results[idx];
        if (!r) return;
        if (this.search.query) Main.saveYtSearchTerm(this.search.query);
        if (r.type === "IPTV" && r.item && r.item.isShow) {
            this.openShowByTitle(r.item.showKey || r.item.title, r.item.group || "", { fromSearch: true });
            return;
        }
        var srList = [];
        for (var si = 0; si < this.search.results.length; si++) {
            if (this.search.results[si] && this.search.results[si].item) srList.push(this.search.results[si].item);
        }
        this.playItem(r.item, "search");
        if (window.Main && Main.seedPlaybackQueue) {
            var singleOnly = (srList.length <= 1);
            Main.seedPlaybackQueue(r.item, srList, { group: r.item.group || "", skipCategoryFetch: !singleOnly });
        }
    },

    /* ---------- FOCUS ---------- */
    clearFocus: function() {
        var els = document.querySelectorAll(".focused");
        for (var i = 0; i < els.length; i++) {
            if (els[i].className && String(els[i].className).indexOf("focused") !== -1) {
                els[i].className = String(els[i].className).replace(/\s*focused/g, "");
            }
        }
    },

    addFocus: function(id, cls) {
        var el = document.getElementById(id);
        if (!el) return;
        el.className = (el.className ? el.className + " " : "") + (cls || "focused");
    },

    topIds: function() {
        if (this.screen === "home") return ["homeSearchBtn", "homeSettingsBtn"];
        if (this.screen === "app") return ["appBackBtn", "appSearchBtn", "appSettingsBtn"];
        if (this.screen === "settings") return ["settingsBackBtn", "settingsSearchBtn", "settingsGearBtn"];
        if (this.screen === "search") return ["searchBackBtn", "searchInputBtn", "searchGearBtn"];
        return [];
    },

    refreshFocus: function() {
        if (this.disableFocusRefresh) return;
        this.clearFocus();
        if (this.screen === "player" || (window.Main && Main.view === "player")) return;
        var ids = this.topIds();
        var a = this.focusArea;
        if (a === "topbar") {
            if (ids[this.topIndex]) this.addFocus(ids[this.topIndex]);
            return;
        }
        if (this.screen === "home") {
            if (a === "homeHero") {
                var hInfo = document.getElementById("homeHeroInfoBtn");
                if (this.home.heroBtnIdx === 1 && hInfo && hInfo.style.display !== "none") this.addFocus("homeHeroInfoBtn");
                else this.addFocus("homeHeroBtn");
            }
            else if (a === "homeRail") {
                var row = this.home.rows[this.home.rowIdx];
                if (row) {
                    var ci = this.home.cardIdx - (row.offset || 0);
                    if (ci >= 0 && ci < 4) this.addFocus("homeRowCard-" + this.home.rowIdx + "-" + ci);
                }
            }
            return;
        }
        if (this.screen === "app") {
            if (a === "hero") this.addFocus("appHeroBtn");
            else if (a === "iptvBar") {
                var bIdx = this.app.barIdx || 0;
                this.addFocus("iptvBarPill-" + bIdx);
                var barEl = document.getElementById("iptvMetaBar");
                var pEl = document.getElementById("iptvBarPill-" + bIdx);
                if (barEl && pEl) {
                    if (pEl.offsetLeft < barEl.scrollLeft) barEl.scrollLeft = Math.max(0, pEl.offsetLeft - 12);
                    else if (pEl.offsetLeft + pEl.offsetWidth > barEl.scrollLeft + barEl.clientWidth) {
                        barEl.scrollLeft = pEl.offsetLeft + pEl.offsetWidth - barEl.clientWidth + 16;
                    }
                }
            }
            else if (a === "pills") this.addFocus("appPill-" + this.app.pillIdx);
            else if (a === "cards") this.addFocus("appCard-" + (this.app.cardIdx - this.app.cardOffset));
            else if (a === "grid") this.addFocus("appGridCard-" + this.app.cardIdx);
            else if (a === "catGrid") {
                this.addFocus("catGridCard-" + this.app.cardIdx);
                this.updateCatFocusStrip();
            }
            else if (a === "catHead") {
                var inEpsH = (this.app.catSubView === "episodes");
                var headIds = inEpsH
                    ? ["catBackBtn", "catSearchBtn", "catDetailsBtn", "catSimBtn"]
                    : ((this.visibleCatItems().length > 0)
                        ? ["catBackBtn", "catSearchBtn", "catDetailsBtn"]
                        : ["catBackBtn", "catSearchBtn"]);
                this.addFocus(headIds[this.app.catHeadIdx || 0] || "catBackBtn");
                this.updateCatFocusStrip();
            }
            else if (a === "appRows") {
                var arow = this.app.rows[this.app.rowIdx];
                if (arow) {
                    var aci = this.app.rowCardIdx - (arow.offset || 0);
                    if (aci >= 0 && aci < 4) this.addFocus("appRowCard-" + this.app.rowIdx + "-" + aci);
                }
            }
            return;
        }
        if (this.screen === "settings") {
            if (a === "settingsTabs") this.addFocus("cfgTab-" + this.settings.tabFocus);
            else if (a === "settingsPanel") {
                var aid = this.settings.actions[this.settings.panelIdx];
                if (aid) this.addFocus(aid);
                else if (this.settings.actions.length) { this.settings.panelIdx = 0; this.addFocus(this.settings.actions[0]); }
            }
            return;
        }
        if (this.screen === "access") {
            if (a === "accessCode") this.addFocus("accessCodeBox");
            else if (a === "accessBtns") {
                var ab = ["accessSubmitBtn", "accessClearBtn", "accessRetryBtn"][this.access.btnIdx || 0];
                if (ab) this.addFocus(ab);
            } else if (a === "accessKb") {
                this.addFocus("ak-" + (this.access.kbIdx || 0));
            }
            return;
        }
        if (this.screen === "search") {
            if (a === "searchInput") this.addFocus("searchBar");
            else if (a === "searchFilters") this.addFocus("searchPill-" + this.searchFilterIndex());
            else if (a === "searchMetaFilters") this.addFocus("searchMetaPill-" + (this.search.metaIdx || 0));
            else if (a === "searchResults") this.addFocus("searchRes-" + this.search.focusIdx);
            else if (a === "searchKeyboard") this.addFocus("sk-" + this.search.kbIdx);
        }
    },

    searchFilterIndex: function() {
        var defs = this.getSearchFilterDefs();
        for (var i = 0; i < defs.length; i++) if (defs[i].id === this.search.filter) return i;
        return 0;
    },

    /* ---------- KEYS ---------- */
    onKeyDown: function(e) {
        var code = e ? e.keyCode : 0;
        var target = e ? (e.target || e.srcElement) : null;
        var inSearchInput = !!(target && target.id === "searchInput");
        var hasMod = !!(e && (e.ctrlKey || e.metaKey || e.altKey));
        var keyStr = (e && typeof e.key === "string") ? e.key : "";
        var isPrintableKey = !!(keyStr && keyStr.length === 1 && !hasMod);
        var KEY_LEFT = (tvKey && tvKey.KEY_LEFT) ? tvKey.KEY_LEFT : 4;
        var KEY_RIGHT = (tvKey && tvKey.KEY_RIGHT) ? tvKey.KEY_RIGHT : 5;
        var KEY_UP = (tvKey && tvKey.KEY_UP) ? tvKey.KEY_UP : 29460;
        var KEY_DOWN = (tvKey && tvKey.KEY_DOWN) ? tvKey.KEY_DOWN : 29461;
        var KEY_ENTER = (tvKey && tvKey.KEY_ENTER) ? tvKey.KEY_ENTER : 29443;
        var KEY_RETURN = (tvKey && tvKey.KEY_RETURN) ? tvKey.KEY_RETURN : 88;
        var KEY_EXIT = (tvKey && tvKey.KEY_EXIT) ? tvKey.KEY_EXIT : 45;
        var KEY_RED = (tvKey && tvKey.KEY_RED) ? tvKey.KEY_RED : 403;
        var KEY_GREEN = (tvKey && tvKey.KEY_GREEN) ? tvKey.KEY_GREEN : 404;
        var KEY_YELLOW = (tvKey && tvKey.KEY_YELLOW) ? tvKey.KEY_YELLOW : 405;
        var KEY_BLUE = (tvKey && tvKey.KEY_BLUE) ? tvKey.KEY_BLUE : 406;
        var isLeft = (code === KEY_LEFT || code === 37 || code === 4);
        var isRight = (code === KEY_RIGHT || code === 39 || code === 5);
        var isUp = (code === KEY_UP || code === 38 || code === 29460);
        var isDown = (code === KEY_DOWN || code === 40 || code === 29461);
        var isEnter = (code === KEY_ENTER || code === 13 || code === 29443);
        // Never treat typing 'x'/'a'/'d' on a physical keyboard as TV remote keys.
        var isReturn = ((tvKey && code === KEY_RETURN) || (!isPrintableKey && code === 88) || code === 10009 || (!tvKey && (code === 27 || (code === 8 && !inSearchInput && this.screen !== "search" && this.screen !== "access" && !(window.Main && Main.kbOpen) && !hasMod))));
        var isExit = ((tvKey && code === KEY_EXIT) || (!isPrintableKey && code === 45) || code === 10182);
        var isRed = (code === KEY_RED || code === 403 || code === 108 || (!tvKey && code === 112));
        var isGreen = (code === KEY_GREEN || code === 404 || code === 20 || (!tvKey && code === 113));
        var isYellow = (code === KEY_YELLOW || code === 405 || code === 21 || (!tvKey && code === 114));
        var isBlue = (code === KEY_BLUE || code === 406 || code === 22 || (!tvKey && code === 115));
        var KEY_CH_UP = (tvKey && tvKey.KEY_CH_UP) ? tvKey.KEY_CH_UP : 68;
        var KEY_CH_DOWN = (tvKey && tvKey.KEY_CH_DOWN) ? tvKey.KEY_CH_DOWN : 65;
        var isChUp = (code === KEY_CH_UP || (!isPrintableKey && code === 68) || code === 427);
        var isChDown = (code === KEY_CH_DOWN || (!isPrintableKey && code === 65) || code === 428);

        var isVolUp = (code === 7 || code === 175 || code === 447 || (tvKey && code === tvKey.KEY_VOL_UP));
        var isVolDown = (code === 11 || code === 174 || code === 448 || (tvKey && code === tvKey.KEY_VOL_DOWN));
        var isMute = (code === 449 || code === 173 || (tvKey ? code === 27 : false) || (tvKey && code === tvKey.KEY_MUTE));
        if (isVolUp) { Main.adjustVolume(1); return false; }
        if (isVolDown) { Main.adjustVolume(-1); return false; }
        if (isMute) { Main.toggleMute(); return false; }

        if (this.detailsOpen) return this.handleDetailsKey(isLeft, isRight, isUp, isDown, isEnter, isReturn, isExit);
        if (this.pickerOpen) return this.handlePickerKey(isLeft, isRight, isUp, isDown, isEnter, isReturn, isExit);
        if (window.Main && Main.view === "player") return this._origOnKeyDown.call(Main, e);
        if (window.Main && Main.kbOpen) return this._origOnKeyDown.call(Main, e);

        if (this.screen === "access" || (window.Main && Main.authGateActive)) {
            return this.handleAccessKey(e, isLeft, isRight, isUp, isDown, isEnter, isReturn, isExit, isPrintableKey);
        }
        if (this.screen === "home") return this.handleHomeKey(isLeft, isRight, isUp, isDown, isEnter, isReturn, isChUp, isChDown, isExit, isRed, isBlue);
        if (this.screen === "app") return this.handleAppKey(isLeft, isRight, isUp, isDown, isEnter, isReturn, isChUp, isChDown, isExit, isRed, isGreen, isYellow, isBlue);
        if (this.screen === "settings") return this.handleSettingsKey(isLeft, isRight, isUp, isDown, isEnter, isReturn, isExit);
        if (this.screen === "search") return this.handleSearchKey(e, isLeft, isRight, isUp, isDown, isEnter, isReturn, isExit, inSearchInput, isPrintableKey, isBlue);
        return false;
    },

    handleHomeKey: function(l, r, u, d, enter, ret, chUp, chDown, exit, red, blue) {
        var a = this.focusArea;
        if (ret || exit) {
            if ((typeof tvKey !== "undefined" && tvKey) || (window.Main && Main.isTizenTv && Main.isTizenTv())) {
                if (exit && widgetAPI && widgetAPI.sendExitEvent) widgetAPI.sendExitEvent();
                else if (widgetAPI && widgetAPI.sendReturnEvent) widgetAPI.sendReturnEvent();
                else if (window.Main && Main.exitTvApp && Main.isTizenTv && Main.isTizenTv()) Main.exitTvApp();
            }
            return false;
        }
        if (red && this.proxyReady) { this.loadHome(true); return false; }
        if (blue) {
            if (Main.pendingUpdate) { Main.applyPendingUpdate(); return false; }
            if (a === "homeHero" && this.home.hero) { this.openHeroDetails(); return false; }
            if (a === "homeRail") {
                var brow = (this.home.rows || [])[this.home.rowIdx];
                var bitem = (brow && brow.items) ? brow.items[this.home.cardIdx] : null;
                if (bitem && !bitem.isSeeAll && bitem.source === "iptv") { this.openItemDetails(bitem); return false; }
            }
        }
        if (chUp) { if (a === "homeRail") this.pageHomeRail(-1); return false; }
        if (chDown) { if (a === "homeRail") this.pageHomeRail(1); return false; }
        if (a === "topbar") {
            var ids = this.topIds();
            if (l) this.topIndex = (this.topIndex + ids.length - 1) % ids.length;
            else if (r) this.topIndex = (this.topIndex + 1) % ids.length;
            else if (d) { this.focusArea = this.home.hero ? "homeHero" : "homeRail"; this.topIndex = 0; }
            else if (enter) {
                if (this.topIndex === 0) this.openSearch(); else this.openSettings();
                return false;
            }
            this.refreshFocus(); return false;
        }
        if (a === "homeHero") {
            var infoVis = false;
            var infoEl = document.getElementById("homeHeroInfoBtn");
            if (infoEl && infoEl.style.display !== "none") infoVis = true;
            if (l && infoVis) this.home.heroBtnIdx = 0;
            else if (r && infoVis) this.home.heroBtnIdx = 1;
            else if (u) { this.focusArea = "topbar"; this.topIndex = 0; }
            else if (d) { this.focusArea = "homeRail"; }
            else if (enter) {
                if (this.home.heroBtnIdx === 1 && infoVis) this.openHeroDetails();
                else this.activateHomeHero();
            }
            this.updateHomeScroll();
            this.refreshFocus(); return false;
        }
        if (a === "homeRail") {
            var rows = this.home.rows || [];
            var row = rows[this.home.rowIdx];
            if (!row) { this.focusArea = "homeHero"; this.refreshFocus(); return false; }
            var total = (row.items || []).length;
            var hCols = this.homeRowCols(row);
            if (l) {
                if (this.home.cardIdx > 0) this.home.cardIdx--;
            } else if (r) {
                if (this.home.cardIdx < total - 1) {
                    this.home.cardIdx++;
                    if (this.home.cardIdx > (row.offset || 0) + hCols - 1) row.offset = this.home.cardIdx - (hCols - 1);
                }
            } else if (u) {
                if (this.home.rowIdx > 0) { this.goHomeRow(this.home.rowIdx - 1); return false; }
                this.focusArea = "homeHero";
                this.updateHomeScroll();
                this.refreshFocus();
                return false;
            } else if (d) {
                if (this.home.rowIdx < rows.length - 1) { this.goHomeRow(this.home.rowIdx + 1); return false; }
            } else if (enter) {
                this.activateHomeRowCard(this.home.rowIdx, this.home.cardIdx);
                return false;
            }
            if (this.home.cardIdx < (row.offset || 0)) row.offset = this.home.cardIdx;
            if (row.offset > Math.max(0, total - hCols)) row.offset = Math.max(0, total - hCols);
            if (row.items && row.items[this.home.cardIdx] && !row.items[this.home.cardIdx].isSeeAll) this.setHomeHeroItem(row.items[this.home.cardIdx]);
            this.renderHomeRow(this.home.rowIdx);
            this.updateHomeScroll();
            this.refreshFocus(); return false;
        }
        return false;
    },

    handleAppKey: function(l, r, u, d, enter, ret, chUp, chDown, exit, red, green, yellow, blue) {
        var a = this.focusArea;
        if (ret) {
            if (this.app.tab === 1 && this.app.iptvView === "cat") { this.catBackAction(); return false; }
            this.openHome(); return false;
        }
        if (exit) { this.openHome(); return false; }
        if (this.app.tab === 1) {
            if (red) { Main.toggleIptvFavorites(); return false; }
            if (green) {
                if (this.app.iptvView === "cat" && this.app.catSubView !== "episodes") {
                    Main.iptvQualIdx = (Main.iptvQualIdx + 1) % Main.iptvQualities.length;
                    Main.updateFocusUI();
                    this.reloadCategoryWithFilters();
                    this.refreshFocus();
                } else {
                    Main.cycleQuality();
                }
                return false;
            }
            if (yellow) {
                if (this.app.iptvView === "cat" && this.app.catSubView !== "episodes") {
                    Main.hideUnstable = !Main.hideUnstable;
                    Main.updateFocusUI();
                    this.reloadCategoryWithFilters();
                    this.refreshFocus();
                } else {
                    Main.toggleHideUnstable();
                }
                return false;
            }
            if (chUp) { if (a === "appRows") this.pageAppRow(this.app.rowIdx, -1); return false; }
            if (chDown) { if (a === "appRows") this.pageAppRow(this.app.rowIdx, 1); return false; }
        } else if (this.app.tab === 0) {
            if (chUp) {
                if (a === "grid") {
                    this.app.cardIdx = Math.max(0, this.app.cardIdx - 16);
                    this.updateAppGridScroll();
                    this.refreshFocus();
                }
                return false;
            }
            if (chDown) {
                if (a === "grid") {
                    var gtotal = (this.app.items || []).length;
                    this.app.cardIdx = Math.min(gtotal - 1, this.app.cardIdx + 16);
                    this.updateAppGridScroll();
                    this.refreshFocus();
                    this.maybeLoadMoreYt();
                }
                return false;
            }
        } else {
            if (chUp) { this.pageAppRail(-1); return false; }
            if (chDown) { this.pageAppRail(1); return false; }
        }
        if (blue) {
            if (Main.pendingUpdate) { Main.applyPendingUpdate(); return false; }
            if (this.app.tab === 1) {
                if (a === "catGrid") {
                    var cvis = this.visibleCatItems();
                    var cit = cvis[this.app.cardIdx];
                    if (cit) { this.openItemDetails(cit); return false; }
                } else if (a === "appRows") {
                    var arowB = (this.app.rows || [])[this.app.rowIdx];
                    var aitB = (arowB && arowB.items) ? arowB.items[this.app.rowCardIdx] : null;
                    if (aitB && !aitB.isSeeAll && !aitB.isMoreCats) { this.openItemDetails(aitB); return false; }
                }
            }
        }
        if (a === "topbar") {
            var ids = this.topIds();
            if (l) this.topIndex = (this.topIndex + ids.length - 1) % ids.length;
            else if (r) this.topIndex = (this.topIndex + 1) % ids.length;
            else if (d) this.focusArea = (this.app.tab === 1) ? ((this.app.iptvView === "cat" && this.app.catSubView === "episodes") ? "catHead" : "iptvBar") : (this.app.tab === 0 ? "grid" : "hero");
            else if (enter) {
                if (this.topIndex === 0) this.openHome();
                else if (this.topIndex === 1) this.openSearch();
                else this.openSettings();
                return false;
            }
            this.refreshFocus(); return false;
        }
        if (this.app.tab === 1) {
            if (a === "catHead") {
                var inEpsK = (this.app.catSubView === "episodes");
                var headCnt = inEpsK ? 4 : ((this.visibleCatItems().length > 0) ? 3 : 2);
                if (l) this.app.catHeadIdx = Math.max(0, (this.app.catHeadIdx || 0) - 1);
                else if (r) this.app.catHeadIdx = Math.min(headCnt - 1, (this.app.catHeadIdx || 0) + 1);
                else if (u) this.focusArea = inEpsK ? "topbar" : "iptvBar";
                else if (d) {
                    if (this.visibleCatItems().length > 0) {
                        this.focusArea = "catGrid";
                        this.app.cardIdx = 0;
                        this.updateCategoryScroll();
                    }
                } else if (enter) {
                    var hi = this.app.catHeadIdx || 0;
                    if (hi === 0) this.catBackAction();
                    else if (hi === 1) this.openCategorySearch();
                    else if (hi === 2) this.openFocusedCategoryDetails();
                    else if (hi === 3 && inEpsK) this.openShowDetails(true);
                    return false;
                } else if (ret) { this.catBackAction(); return false; }
                this.refreshFocus(); return false;
            }
            if (a === "catGrid") {
                var vis = this.visibleCatItems();
                var cn = vis.length;
                if (!cn) {
                    this.focusArea = (u && this.app.catSubView !== "episodes") ? "iptvBar" : "catHead";
                    this.refreshFocus();
                    return false;
                }
                var hasMoreShows = (this.app.catIsSeries && this.app.catSubView !== "episodes" &&
                    (this.app.catShows || []).length > cn);
                var hasMoreEpisodes = (this.app.catSubView === "episodes" &&
                    ((this.app.catEpisodes || []).length > cn || this.app.catEpsHasMore));
                var expanded = false;
                var gCols = this.categoryGridCols();
                if (l) {
                    if (this.app.cardIdx > 0) this.app.cardIdx--;
                } else if (r) {
                    if (this.app.cardIdx < cn - 1) this.app.cardIdx++;
                } else if (u) {
                    if (this.app.catSubView === "episodes" && this.app.cardIdx < gCols) this.closeSeriesShow();
                    else if (this.app.cardIdx >= gCols) this.app.cardIdx -= gCols;
                    else { this.focusArea = "catHead"; this.app.catHeadIdx = 0; }
                } else if (d) {
                    if (this.app.cardIdx + gCols < cn) this.app.cardIdx += gCols;
                    else if (hasMoreShows) {
                        var beforeShow = cn;
                        this.showMoreShows();
                        this.app.cardIdx = Math.min(beforeShow, this.visibleCatItems().length - 1);
                        expanded = true;
                    } else if (hasMoreEpisodes) {
                        var beforeEp = cn;
                        this.showMoreEpisodes();
                        if (this.visibleCatItems().length > cn) {
                            this.app.cardIdx = Math.min(beforeEp, this.visibleCatItems().length - 1);
                        }
                        expanded = true;
                    } else if (this.app.catSubView !== "episodes" && this.app.catHasMore && !this.app.catLoading) {
                        var self = this;
                        var before = cn;
                        this.loadMoreCategory(false, function() {
                            self.app.cardIdx = Math.min(before, (self.app.catItems || []).length - 1);
                        });
                    }
                } else if (enter) {
                    this.catGridActivate(this.app.cardIdx);
                    return false;
                }
                this.updateCategoryScroll();
                this.refreshFocus();
                if (!expanded && hasMoreShows && this.app.cardIdx >= cn - gCols) this.showMoreShows();
                else if (!expanded && hasMoreEpisodes && this.app.cardIdx >= cn - gCols) this.showMoreEpisodes();
                else if (this.app.cardIdx >= cn - gCols && this.app.catSubView !== "episodes" && this.app.catHasMore && !this.app.catLoading) this.loadMoreCategory(false);
                return false;
            }
            if (a === "iptvBar") {
                var barDefs = this.iptvBarItems();
                var bn = barDefs.length;
                if (l) this.app.barIdx = (this.app.barIdx + bn - 1) % bn;
                else if (r) this.app.barIdx = (this.app.barIdx + 1) % bn;
                else if (u) this.focusArea = "topbar";
                else if (d) {
                    if (this.app.iptvView === "cat") {
                        this.focusArea = "catHead";
                        this.app.catHeadIdx = 0;
                        this.updateCategoryScroll();
                    } else if ((this.app.rows || []).length) {
                        this.focusArea = "appRows";
                        this.updateAppScroll();
                    }
                }
                else if (enter) { this.activateIptvBarPill(this.app.barIdx || 0); return false; }
                this.refreshFocus(); return false;
            }
            if (a === "appRows") {
                var rows = this.app.rows || [];
                var row = rows[this.app.rowIdx];
                if (!row) { this.focusArea = "iptvBar"; this.refreshFocus(); return false; }
                var total = (row.items || []).length;
                var aCols = this.appRowCols(row);
                if (l) {
                    if (this.app.rowCardIdx > 0) this.app.rowCardIdx--;
                } else if (r) {
                    if (this.app.rowCardIdx < total - 1) {
                        this.app.rowCardIdx++;
                        if (this.app.rowCardIdx > (row.offset || 0) + aCols - 1) row.offset = this.app.rowCardIdx - (aCols - 1);
                    }
                } else if (u) {
                    if (this.app.rowIdx > 0) { this.goAppRow(this.app.rowIdx - 1); return false; }
                    this.focusArea = "iptvBar";
                    this.updateAppScroll();
                    this.refreshFocus();
                    return false;
                } else if (d) {
                    if (this.app.rowIdx < rows.length - 1) { this.goAppRow(this.app.rowIdx + 1); return false; }
                } else if (enter) {
                    this.activateAppRowCard(this.app.rowIdx, this.app.rowCardIdx);
                    return false;
                }
                if (this.app.rowCardIdx < (row.offset || 0)) row.offset = this.app.rowCardIdx;
                if (row.offset > Math.max(0, total - aCols)) row.offset = Math.max(0, total - aCols);
                this.renderAppRow(this.app.rowIdx);
                this.updateAppScroll();
                this.refreshFocus(); return false;
            }
            return false;
        }
        if (this.app.tab === 0) {
            if (a === "grid") {
                var gitems = this.app.items || [];
                var gn = gitems.length;
                if (!gn) { this.focusArea = "topbar"; this.refreshFocus(); return false; }
                if (l) {
                    if (this.app.cardIdx > 0) this.app.cardIdx--;
                } else if (r) {
                    if (this.app.cardIdx < gn - 1) this.app.cardIdx++;
                } else if (u) {
                    if (this.app.cardIdx >= 4) this.app.cardIdx -= 4;
                    else this.focusArea = "topbar";
                } else if (d) {
                    if (this.app.cardIdx + 4 < gn) this.app.cardIdx += 4;
                    else this.maybeLoadMoreYt();
                } else if (enter) {
                    this.activateAppGridCard(this.app.cardIdx);
                    return false;
                }
                this.updateAppGridScroll();
                this.refreshFocus();
                if (this.app.cardIdx >= gn - 8) this.maybeLoadMoreYt();
                return false;
            }
            return false;
        }
        if (a === "hero") {
            if (u) { this.focusArea = "topbar"; this.topIndex = 1; }
            else if (d) this.focusArea = "pills";
            else if (enter) this.activateAppHero();
            this.refreshFocus(); return false;
        }
        if (a === "pills") {
            var pills = this.app.pills || [];
            if (l) { if (this.app.pillIdx > 0) this.app.pillIdx--; }
            else if (r) { if (this.app.pillIdx < pills.length - 1) this.app.pillIdx++; }
            else if (u) this.focusArea = "hero";
            else if (d) { this.focusArea = "cards"; this.app.cardIdx = this.app.cardOffset; this.syncHeroToFocused(); }
            else if (enter) this.selectAppPill(this.app.pillIdx);
            if (this.app.pillIdx < this.app.pillOffset) this.app.pillOffset = this.app.pillIdx;
            if (this.app.pillIdx > this.app.pillOffset + 8) this.app.pillOffset = this.app.pillIdx - 8;
            this.renderPillStrip();
            this.refreshFocus(); return false;
        }
        if (a === "cards") {
            var items = this.app.viewItems || this.app.items || [];
            if (l) {
                if (this.app.cardIdx > this.app.cardOffset) this.app.cardIdx--;
                else if (this.app.cardOffset > 0) { this.app.cardOffset = Math.max(0, this.app.cardOffset - 4); this.app.cardIdx = this.app.cardOffset + 3; this.renderAppRail(); }
            } else if (r) {
                if (this.app.cardIdx < Math.min(items.length - 1, this.app.cardOffset + 3)) this.app.cardIdx++;
                else if (this.app.cardOffset + 4 < items.length) { this.app.cardOffset += 4; this.app.cardIdx = this.app.cardOffset; this.renderAppRail(); }
            } else if (u) this.focusArea = "pills";
            else if (enter) this.activateCard("app", this.app.cardIdx);
            this.syncHeroToFocused();
            this.renderAppRail();
            this.refreshFocus(); return false;
        }
        return false;
    },

    syncHeroToFocused: function() {
        var items = this.app.viewItems || this.app.items || [];
        if (items[this.app.cardIdx]) {
            this.app.hero = items[this.app.cardIdx];
            this.renderAppHero();
        }
    },

    handleSettingsKey: function(l, r, u, d, enter, ret, exit) {
        if (ret || exit) { this.openHome(); return false; }
        var a = this.focusArea;
        var tabs = this.settingsTabs();
        if (a === "topbar") {
            var ids = this.topIds();
            if (l) this.topIndex = (this.topIndex + ids.length - 1) % ids.length;
            else if (r) this.topIndex = (this.topIndex + 1) % ids.length;
            else if (d) this.focusArea = "settingsTabs";
            else if (enter) {
                if (this.topIndex === 0) this.openHome();
                else if (this.topIndex === 1) this.openSearch();
                return false;
            }
            this.refreshFocus(); return false;
        }
        if (a === "settingsTabs") {
            if (u && this.settings.tabFocus > 0) this.settings.tabFocus--;
            else if (d && this.settings.tabFocus < tabs.length - 1) this.settings.tabFocus++;
            else if (r) {
                this.settings.tabFocus = this.settings.tabIdx;
                this.focusArea = "settingsPanel";
                this.settings.panelIdx = 0;
            } else if (enter) {
                this.selectSettingsTab(tabs[this.settings.tabFocus].id);
            }
            this.refreshFocus(); return false;
        }
        if (a === "settingsPanel") {
            var acts = this.settings.actions || [];
            if (u && this.settings.panelIdx > 0) this.settings.panelIdx--;
            else if (d && this.settings.panelIdx < acts.length - 1) this.settings.panelIdx++;
            else if (l) this.focusArea = "settingsTabs";
            else if (enter && acts[this.settings.panelIdx]) this.settingsActionById(acts[this.settings.panelIdx]);
            this.refreshFocus(); return false;
        }
        return false;
    },

    handleSearchKey: function(e, l, r, u, d, enter, ret, exit, inSearchInput, isPrintableKey) {
        var inp = document.getElementById("searchInput");
        if (ret || exit) {
            if (inp && inp.blur) { try { inp.blur(); } catch (e0) {} }
            this.closeSearch();
            return false;
        }
        var code = e ? (e.keyCode || e.which || 0) : 0;
        var hasMod = !!(e && (e.ctrlKey || e.metaKey || e.altKey));
        var keyStr = (e && typeof e.key === "string") ? e.key : "";

        if (inSearchInput) {
            if (u) {
                if (inp && inp.blur) { try { inp.blur(); } catch (e1) {} }
                this.focusArea = "topbar";
                this.topIndex = 1;
                this.refreshFocus();
                return false;
            }
            if (d) {
                if (inp && inp.blur) { try { inp.blur(); } catch (e2) {} }
                this.focusArea = "searchFilters";
                this.refreshFocus();
                return false;
            }
            if (r && (this.search.results || []).length && (!inp || typeof inp.selectionStart !== "number" || inp.selectionStart >= (inp.value || "").length)) {
                if (inp && inp.blur) { try { inp.blur(); } catch (eR) {} }
                this.focusArea = "searchResults";
                this.search.focusIdx = 0;
                this.ensureSearchCardVisible(0);
                this.refreshFocus();
                return false;
            }
            if (enter) {
                if (inp && inp.blur) { try { inp.blur(); } catch (e3) {} }
                if (String(this.search.query || "").replace(/^\s+|\s+$/g, "")) {
                    this.runSearchNow(this.search.query);
                    if (this.search.results.length) {
                        this.focusArea = "searchResults";
                        this.search.focusIdx = 0;
                        this.ensureSearchCardVisible(0);
                    }
                }
                this.refreshFocus();
                return false;
            }
            return true;
        }

        if (!hasMod) {
            var ch = isPrintableKey ? keyStr : "";
            if (!ch && !tvKey) {
                if (code === 32) ch = " ";
                else if (code >= 48 && code <= 57) ch = String.fromCharCode(code);
                else if (code >= 96 && code <= 105) ch = String.fromCharCode(code - 48);
                else if (code >= 65 && code <= 90) ch = String.fromCharCode(code + 32);
            }
            if (ch) {
                if (ch === " " && !(this.search.query || "").length) return false;
                this.focusArea = "searchInput";
                this.typeSearchChar(ch, true);
                this.refreshFocus();
                this.focusSearchInput();
                return false;
            }
            if (code === 8) {
                this.focusArea = "searchInput";
                this.typeSearchBackspace(true);
                this.refreshFocus();
                this.focusSearchInput();
                return false;
            }
            if (code === 46) {
                this.clearSearch();
                return false;
            }
        }

        var a = this.focusArea;
        if (a === "topbar") {
            var ids = this.topIds();
            if (l) this.topIndex = (this.topIndex + ids.length - 1) % ids.length;
            else if (r) this.topIndex = (this.topIndex + 1) % ids.length;
            else if (d) { this.focusArea = "searchInput"; this.focusSearchInput(); }
            else if (enter) {
                if (this.topIndex === 0) this.closeSearch();
                else if (this.topIndex === 1) this.openKeyboardForSearch();
                else this.openSettings();
                return false;
            }
            this.refreshFocus(); return false;
        }
        if (a === "searchInput") {
            if (u) { this.focusArea = "topbar"; this.topIndex = 1; }
            else if (d) this.focusArea = "searchFilters";
            else if (enter) {
                if (String(this.search.query || "").replace(/^\s+|\s+$/g, "")) {
                    this.runSearchNow(this.search.query);
                    if (this.search.results.length) {
                        this.focusArea = "searchResults";
                        this.search.focusIdx = 0;
                        this.ensureSearchCardVisible(0);
                    }
                } else {
                    this.openKeyboardForSearch();
                }
            }
            this.refreshFocus(); return false;
        }
        if (a === "searchKeyboard") {
            var cols = this.search.kbCols || 7;
            var cnt = this.search.kbCount || 28;
            var idx = this.search.kbIdx;
            if (l) {
                if (idx > 0 && (idx % cols) !== 0) this.search.kbIdx--;
                else this.focusArea = "searchInput";
            }
            else if (r) {
                if (idx < cnt - 1 && (idx % cols) !== cols - 1) this.search.kbIdx++;
                else if (this.search.results.length) { this.focusArea = "searchResults"; this.search.focusIdx = 0; this.ensureSearchCardVisible(0); }
            }
            else if (u) {
                if (idx >= cols) this.search.kbIdx -= cols;
                else this.focusArea = "searchMetaFilters";
            }
            else if (d) {
                if (idx + cols < cnt) this.search.kbIdx += cols;
                else if (this.search.results.length) { this.focusArea = "searchResults"; this.search.focusIdx = 0; this.ensureSearchCardVisible(0); }
            }
            else if (enter) {
                var ki = this.search.kbIdx;
                var key = (this.search.kbKeys || [])[ki];
                if (key === "⌫") this.typeSearchBackspace(false);
                else this.typeSearchChar(key === " " ? " " : (key || String.fromCharCode(65 + ki)), false);
            }
            this.refreshFocus(); return false;
        }
        if (a === "searchFilters") {
            var defs = this.getSearchFilterDefs();
            var fn = defs.length;
            if (l) {
                this.selectSearchFilter(defs[(this.searchFilterIndex() + fn - 1) % fn].id);
                return false;
            } else if (r) {
                this.selectSearchFilter(defs[(this.searchFilterIndex() + 1) % fn].id);
                return false;
            } else if (u) {
                this.focusArea = "searchInput";
                this.focusSearchInput();
            } else if (d) {
                this.focusArea = "searchMetaFilters";
            } else if (enter) {
                this.selectSearchFilter(defs[this.searchFilterIndex()].id);
                return false;
            }
            this.refreshFocus(); return false;
        }
        if (a === "searchMetaFilters") {
            var mdefs = this.getSearchMetaDefs();
            var mn = mdefs.length;
            if (l) {
                this.search.metaIdx = ((this.search.metaIdx || 0) + mn - 1) % mn;
            } else if (r) {
                this.search.metaIdx = ((this.search.metaIdx || 0) + 1) % mn;
            } else if (u) {
                this.focusArea = "searchFilters";
            } else if (d) {
                if (this.search.results.length) {
                    this.focusArea = "searchResults";
                    this.search.focusIdx = 0;
                    this.ensureSearchCardVisible(0);
                } else {
                    this.focusArea = "searchKeyboard";
                }
            } else if (enter) {
                this.activateSearchMeta(this.search.metaIdx || 0);
                return false;
            }
            this.refreshFocus(); return false;
        }
        if (a === "searchResults") {
            var n = this.search.results.length;
            var curRow = Math.floor(this.search.focusIdx / 3);
            var lastRow = n > 0 ? Math.floor((n - 1) / 3) : 0;
            if (arguments.length >= 11 && arguments[10]) {
                var sr = this.search.results[this.search.focusIdx];
                if (sr && sr.type === "IPTV" && sr.item) {
                    this.openItemDetails(sr.item);
                    return false;
                }
            }
            if (l) {
                if (this.search.focusIdx > 0) this.search.focusIdx--;
                else this.focusArea = "searchKeyboard";
            }
            else if (r && this.search.focusIdx < n - 1) this.search.focusIdx++;
            else if (u && curRow > 0) this.search.focusIdx -= 3;
            else if (u) this.focusArea = "searchMetaFilters";
            else if (d && curRow < lastRow) this.search.focusIdx = Math.min(n - 1, this.search.focusIdx + 3);
            else if (d && curRow >= lastRow && this.canShowSearchLoadMore()) this.loadMoreSearchIptv();
            else if (enter) this.playSearchResult(this.search.focusIdx);
            if (this.focusArea === "searchResults") this.ensureSearchCardVisible(this.search.focusIdx);
            this.refreshFocus(); return false;
        }
        return false;
    },

    openHome: function() {
        if (window.Main && Main.authGateActive) { this.openAccessGate(); return; }
        this._searchReturnAfterShow = false;
        this.showView("home");
        this.focusArea = "homeHero";
        this.topIndex = 0;
        this.settings.active = false;
        this.stopLogs();
        this.loadHome(false);
        this.startViewerPoll();
        this.refreshFocus();
    },

    restoreAfterPlayer: function() {
        if (window.Main && Main.authGateActive) { this.openAccessGate(); return; }
        var which = this.screen || "home";
        this.showView(which);
        if (which === "home") {
            this.loadHome(false);
            if (window.Main && Main._vodHomeRefreshPending) {
                Main._vodHomeRefreshPending = false;
                var selfR = this;
                setTimeout(function() {
                    if (selfR.screen === "home" && selfR.proxyReady && (!window.Main || Main.view !== "player")) {
                        selfR.loadHome(true);
                    }
                }, 420);
            }
            this.startViewerPoll();
        } else if (which === "app" && this.app && this.app.tab === 1 && this.app.iptvView === "cat" && this.renderCategoryGrid) {
            this.renderCategoryGrid();
            if (window.Main && Main.syncResumesFromServer) Main.syncResumesFromServer(false);
        }
        this.refreshFocus();
    },

    /* ---------- ACCESS GATE ---------- */
    resetAccountState: function() {
        this.stopHomeLive();
        this.stopViewerPoll();
        this.proxyReady = false;
        this.home.hero = null;
        this.home.cards = [];
        this.home.favorites = [];
        this.home.continueItems = [];
        this.home.yt = [];
        this.home.files = [];
        this.home.categories = [];
        this.home.baseCategories = [];
        this.home.rows = [];
        this.home.loaded = 0;
        this.home.last = null;
        this.home.favDeduplicated = [];
        this.app.items = [];
        this.app.rows = [];
        this.app.loadedAt = 0;
        this.app.iptvCatFilterKey = "";
        this.app.catFilterCache = {};
        this.app.catFilterLoading = false;
        this.settings.iptv = null;
        this.settings.ytProfile = null;
    },

    openAccessGate: function(info) {
        if (window.Main) Main.authGateActive = true;
        this.stopHomeLive();
        this.stopViewerPoll();
        this.stopLogs();
        this.showView("access");
        this.access.busy = false;
        this.access.error = "";
        this.access.kbIdx = 0;
        this.access.btnIdx = 0;
        this.focusArea = "accessKb";
        this.renderAccessKeyboard();
        this.updateAccessCodeDisplay();
        this.setText("accessServerLabel", "Servidor " + (PROXY_URL || ""));
        if (info && info.reason === "expired") {
            this.setAccessError("Seu código expirou. Peça um novo código ao administrador.");
        } else if (info && info.reason === "revoked") {
            this.setAccessError("Este acesso foi revogado pelo administrador.");
        } else {
            this.setAccessError("");
        }
        this.refreshFocus();
    },

    bindAccessInput: function() {
        var self = this;
        var inp = document.getElementById("accessInput");
        if (!inp || self.access.bound) return;
        self.access.bound = true;
        var onChange = function() {
            if (self.screen !== "access") return;
            var clean = String(inp.value || "").toUpperCase().replace(/[^A-Z0-9\-]/g, "");
            if (inp.value !== clean) inp.value = clean;
            self.access.code = clean;
            self.updateAccessCodeDisplay();
        };
        if (inp.addEventListener) inp.addEventListener("input", onChange, false);
        else inp.oninput = onChange;
    },

    focusAccessInput: function() {
        this.focusArea = "accessCode";
        this.refreshFocus();
        if (tvKey || (window.Main && Main.isTizenTv && Main.isTizenTv())) return;
        var inp = document.getElementById("accessInput");
        if (inp && inp.focus) {
            try { inp.focus({ preventScroll: true }); }
            catch (e) { try { inp.focus(); } catch (e2) {} }
        }
    },

    renderAccessKeyboard: function() {
        var keys = [
            "1","2","3","4","5","6","7",
            "8","9","0","A","B","C","D",
            "E","F","G","H","I","J","K",
            "L","M","N","O","P","Q","R",
            "S","T","U","V","W","X","Y",
            "Z","-","⌫","OK"
        ];
        this.access.keys = keys;
        var html = "";
        for (var i = 0; i < keys.length; i++) {
            var k = keys[i];
            var cls = "mc-ak-key";
            if ((i % 7) === 6) cls += " col-end";
            if (k === "⌫") cls += " del";
            else if (k === "OK") cls += " ok";
            html += '<span id="ak-' + i + '" class="' + cls + '" onclick="UI.pressAccessKey(' + i + ');">' + this.esc(k) + '</span>';
        }
        this.setHtml("accessKeyboard", html);
    },

    pressAccessKey: function(idx) {
        var k = (this.access.keys || [])[idx];
        if (!k) return;
        this.access.kbIdx = idx;
        this.focusArea = "accessKb";
        if (k === "⌫") this.backspaceAccessCode();
        else if (k === "OK") this.submitAccessCode();
        else this.typeAccessChar(k);
        this.refreshFocus();
    },

    typeAccessChar: function(ch) {
        if (this.access.busy) return;
        var c = String(ch || "").toUpperCase().replace(/[^A-Z0-9\-]/g, "");
        if (!c) return;
        if ((this.access.code || "").length >= 32) return;
        this.access.code = (this.access.code || "") + c;
        var inp = document.getElementById("accessInput");
        if (inp) inp.value = this.access.code;
        this.setAccessError("");
        this.updateAccessCodeDisplay();
    },

    backspaceAccessCode: function() {
        if (this.access.busy) return;
        var cur = this.access.code || "";
        this.access.code = cur.slice(0, -1);
        var inp = document.getElementById("accessInput");
        if (inp) inp.value = this.access.code;
        this.setAccessError("");
        this.updateAccessCodeDisplay();
    },

    clearAccessCode: function() {
        if (this.access.busy) return;
        this.access.code = "";
        var inp = document.getElementById("accessInput");
        if (inp) inp.value = "";
        this.setAccessError("");
        this.updateAccessCodeDisplay();
        this.refreshFocus();
    },

    updateAccessCodeDisplay: function() {
        var el = document.getElementById("accessCodeText");
        if (!el) return;
        var v = this.access.code || "";
        if (v) {
            el.className = "mc-access-codetext";
            el.innerHTML = this.esc(v);
        } else {
            el.className = "mc-access-codetext placeholder";
            el.innerHTML = "ABCD-EFGH";
        }
    },

    setAccessError: function(msg) {
        this.access.error = msg || "";
        var el = document.getElementById("accessError");
        if (!el) return;
        if (!msg) {
            el.style.display = "none";
            el.innerHTML = "";
        } else {
            el.style.display = "block";
            el.innerHTML = this.esc(msg);
        }
    },

    submitAccessCode: function() {
        if (this.access.busy) return;
        var code = String(this.access.code || "").replace(/^\s+|\s+$/g, "");
        if (!code) {
            this.setAccessError("Digite o código de acesso para continuar.");
            return;
        }
        if (!window.Main || !Main.proxyOnline) {
            this.setAccessError("Proxy offline (" + (PROXY_URL || "") + "). Clique em Reconectar.");
            return;
        }
        var self = this;
        this.access.busy = true;
        this.setAccessError("");
        this.toast("Validando código...");
        Main.submitAccessCode(code, function(ok, res) {
            self.access.busy = false;
            if (!ok) {
                self.setAccessError(String(res || "Código inválido."));
                return;
            }
            var inp = document.getElementById("accessInput");
            if (inp && inp.blur) { try { inp.blur(); } catch (eb) {} }
            self.access.code = "";
            if (inp) inp.value = "";
            self.toast("Bem-vindo, " + ((res && res.name) ? res.name : "MeuTV") + "!");
        });
    },

    retryAccessProxy: function() {
        if (!window.Main || !Main.resolveProxy) return;
        var self = this;
        this.setAccessError("");
        this.setText("accessServerLabel", "Reconectando a " + (PROXY_URL || "") + "...");
        Main.resolveProxy(true, function(found) {
            if (!found) {
                self.setAccessError("Servidor não encontrado na rede.");
                self.setText("accessServerLabel", "Servidor Offline");
                return;
            }
            Main.fetchAccessInfo(function(info) {
                self.setText("accessServerLabel", "Servidor " + (PROXY_URL || ""));
                if (info && (!info.auth_required || info.authenticated)) {
                    Main.completeAuthenticatedBoot();
                } else {
                    self.setAccessError("Servidor conectado. Digite seu código de acesso.");
                }
            });
        });
    },

    handleAccessKey: function(e, l, r, u, d, enter, ret, exit, isPrintableKey) {
        var inp = document.getElementById("accessInput");
        var target = e ? (e.target || e.srcElement) : null;
        var inInput = !!(target && target.id === "accessInput");
        var code = e ? (e.keyCode || e.which || 0) : 0;
        var hasMod = !!(e && (e.ctrlKey || e.metaKey || e.altKey));
        var keyStr = (e && typeof e.key === "string") ? e.key : "";

        if (exit) {
            if (window.Main && Main.exitTvApp) Main.exitTvApp();
            else if (typeof widgetAPI !== "undefined" && widgetAPI && widgetAPI.sendExitEvent) {
                widgetAPI.sendExitEvent();
            }
            return false;
        }
        if (inInput) {
            if (enter) {
                if (inp && inp.blur) { try { inp.blur(); } catch (eb0) {} }
                this.submitAccessCode();
                return false;
            }
            if (r) {
                if (inp && inp.blur) { try { inp.blur(); } catch (eb1) {} }
                this.focusArea = "accessKb";
                this.refreshFocus();
                return false;
            }
            if (d) {
                if (inp && inp.blur) { try { inp.blur(); } catch (eb2) {} }
                this.focusArea = "accessBtns";
                this.access.btnIdx = 0;
                this.refreshFocus();
                return false;
            }
            return true;
        }

        // Physical keyboard letters/digits & Samsung remote 0-9 digit keys
        if (!hasMod) {
            var ch = "";
            if (typeof tvKey !== "undefined" && tvKey) {
                for (var ni = 0; ni <= 9; ni++) {
                    if (code === tvKey["KEY_" + ni]) { ch = String(ni); break; }
                }
            }
            if (!ch && isPrintableKey) ch = keyStr;
            if (!ch && !tvKey) {
                if (code >= 48 && code <= 57) ch = String.fromCharCode(code);
                else if (code >= 96 && code <= 105) ch = String.fromCharCode(code - 48);
                else if (code >= 65 && code <= 90) ch = String.fromCharCode(code);
                else if (code === 189 || code === 109) ch = "-";
            }
            if (ch && /^[a-zA-Z0-9\-]$/.test(ch)) {
                this.focusArea = "accessCode";
                this.typeAccessChar(ch);
                this.refreshFocus();
                this.focusAccessInput();
                return false;
            }
            if (code === 8) {
                this.backspaceAccessCode();
                this.refreshFocus();
                return false;
            }
        }
        if (ret) {
            this.backspaceAccessCode();
            this.refreshFocus();
            return false;
        }

        var a = this.focusArea || "accessKb";
        if (a === "accessCode") {
            if (r) this.focusArea = "accessKb";
            else if (d) { this.focusArea = "accessBtns"; this.access.btnIdx = 0; }
            else if (enter) {
                if (this.access.code && this.access.code.length) this.submitAccessCode();
                else this.focusAccessInput();
            }
            this.refreshFocus();
            return false;
        }
        if (a === "accessBtns") {
            var bi = this.access.btnIdx || 0;
            if (l && bi > 0) this.access.btnIdx--;
            else if (r && bi < 2) this.access.btnIdx++;
            else if (r && bi >= 2) this.focusArea = "accessKb";
            else if (u) this.focusArea = "accessCode";
            else if (enter) {
                if (bi === 0) this.submitAccessCode();
                else if (bi === 1) this.clearAccessCode();
                else this.retryAccessProxy();
            }
            this.refreshFocus();
            return false;
        }
        var cols = this.access.cols || 7;
        var total = (this.access.keys || []).length;
        var idx = this.access.kbIdx || 0;
        if (l) {
            if ((idx % cols) > 0) this.access.kbIdx--;
            else { this.focusArea = "accessBtns"; this.access.btnIdx = 0; }
        } else if (r) {
            if (idx < total - 1 && (idx % cols) < cols - 1) this.access.kbIdx++;
        } else if (u) {
            if (idx >= cols) this.access.kbIdx -= cols;
        } else if (d) {
            if (idx + cols < total) this.access.kbIdx += cols;
        } else if (enter) {
            this.pressAccessKey(idx);
            return false;
        }
        this.refreshFocus();
        return false;
    },

    /* ---------- PICKER MODAL (GÊNERO / ANO) ---------- */
    openMetaPicker: function(kind, source) {
        var self = this;
        this.pickerOpen = true;
        this.pickerKind = kind;
        this.pickerSource = source || "iptv";
        this.pickerIdx = 0;
        this.pickerScrollRow = 0;
        var modal = document.getElementById("metaPickerModal");
        var badge = document.getElementById("metaPickerBadge");
        var titleEl = document.getElementById("metaPickerTitle");
        var badgeTxt = (kind === "category") ? "CATEGORIA" : ((kind === "genre") ? "GÊNERO" : "ANO");
        var titleTxt = (kind === "category") ? "Trocar Categoria" : ((kind === "genre") ? "Filtrar por Gênero / Plataforma" : "Filtrar por Ano");
        if (badge) badge.innerHTML = badgeTxt;
        if (titleEl) titleEl.innerHTML = titleTxt;
        if (modal) modal.style.display = "block";
        var scEl = document.getElementById("metaPickerScroll");
        if (scEl) scEl.scrollTop = 0;
        var grid = document.getElementById("metaPickerGrid");
        if (grid) {
            grid.style.top = "0px";
            grid.innerHTML = '<div class="mc-row-loading">Carregando opções...</div>';
        }

        if (kind === "category") {
            var curCatName = (this.app && this.app.catName) ? this.app.catName : "";
            var targetMt = this.categoryMediaType(curCatName);
            if (!targetMt && this.app && this.app.catIsSeries) targetMt = "series";
            if (!targetMt && window.Main && Main.iptvMediaType) targetMt = Main.iptvMediaType;
            var rawCats = (this.home && this.home.baseCategories && this.home.baseCategories.length)
                ? this.home.baseCategories
                : (Main.iptvCategoryCounts || []);
            var cList = [];
            for (var ci = 0; ci < rawCats.length; ci++) {
                var c = rawCats[ci];
                if (!c || !c.name) continue;
                var cn = parseInt(c.count, 10) || 0;
                if (cn <= 0 && c.name !== curCatName) continue;
                var cmt = String(c.mediaType || "");
                if (targetMt && cmt && cmt !== targetMt) continue;
                if (targetMt === "series" && !cmt && !this.isSeriesCategory(c.name)) continue;
                cList.push({ value: c.name, label: c.name, count: cn });
            }
            if (targetMt && titleEl) {
                var tLbl = (targetMt === "movie") ? "Filmes" : (targetMt === "series" ? "Séries" : "Ao Vivo");
                titleEl.innerHTML = "Categorias de " + tLbl;
            }
            this.pickerItems = cList;
            for (var cpi = 0; cpi < cList.length; cpi++) {
                if (String(cList[cpi].value) === String(curCatName)) {
                    this.pickerIdx = cpi;
                    break;
                }
            }
            this.renderMetaPicker();
            return;
        }

        var inCat = !!(this.app && this.app.tab === 1 && this.app.iptvView === "cat" && this.app.catSubView !== "episodes");
        var facetOpts = { facet: kind };
        if (source === "search") {
            var sf = this.search.filter || "all";
            facetOpts.type = (sf.indexOf("iptv:") === 0) ? sf.substring(5) : "";
            facetOpts.qual = this.search.metaQual || "Todas";
            facetOpts.audio = this.search.metaAudio || "";
            facetOpts.noHevc = !!this.search.metaNoHevc;
            facetOpts.genre = (kind === "year") ? (this.search.metaGenre || "") : "";
            facetOpts.year = (kind === "genre") ? (this.search.metaYear || "") : "";
            facetOpts.skipEpg = true;
            facetOpts.epg = false;
        } else {
            if (inCat && this.app.catName) {
                facetOpts.cat = this.app.catName;
                facetOpts.skipType = true;
                facetOpts.type = "";
                var catMt2 = this.categoryMediaType(this.app.catName);
                facetOpts.skipEpg = !!(this.app.catIsSeries || catMt2 === "series" || catMt2 === "movie");
            }
            if (kind === "year") facetOpts.genre = (window.Main && Main.iptvGenre) ? Main.iptvGenre : "";
            else facetOpts.genre = "";
            if (kind === "genre") facetOpts.year = (window.Main && Main.iptvYear) ? Main.iptvYear : "";
            else facetOpts.year = "";
            facetOpts.minRating = (window.Main && Main.iptvMinRating) ? Main.iptvMinRating : "";
        }

        Main.loadIptvFilterFacets(facetOpts, function(facets) {
            if (!self.pickerOpen) return;
            var list = [];
            var curVal = (self.pickerSource === "search")
                ? (kind === "genre" ? (self.search.metaGenre || "") : (self.search.metaYear || ""))
                : (kind === "genre" ? (Main.iptvGenre || "") : (Main.iptvYear || ""));
            list.push({ value: "", label: "Todos", count: 0 });
            if (kind === "genre") {
                var gmap = (facets && facets.genres) ? facets.genres : {};
                var gkeys = [];
                for (var gk in gmap) {
                    if (gmap.hasOwnProperty(gk) && gk && Number(gmap[gk] || 0) > 0) {
                        gkeys.push({ k: gk, n: Number(gmap[gk] || 0) });
                    }
                }
                gkeys.sort(function(a, b) { return b.n - a.n; });
                for (var gi = 0; gi < gkeys.length && gi < 250; gi++) {
                    list.push({ value: gkeys[gi].k, label: gkeys[gi].k, count: gkeys[gi].n });
                }
            } else {
                var ymap = (facets && facets.years) ? facets.years : {};
                var ykeys = [];
                var recSum = 0;
                var clsSum = 0;
                for (var yk in ymap) {
                    if (!ymap.hasOwnProperty(yk) || !yk) continue;
                    var yn = Number(ymap[yk] || 0);
                    if (yn <= 0) continue;
                    var ynum = parseInt(yk, 10) || 0;
                    if (ynum >= 2023) recSum += yn;
                    if (ynum > 0 && ynum < 2000) clsSum += yn;
                    ykeys.push({ k: String(yk), n: yn, num: ynum });
                }
                if (recSum > 0) list.push({ value: "2023+", label: "Recentes (2023+)", count: recSum });
                if (clsSum > 0) list.push({ value: "<2000", label: "Clássicos (<2000)", count: clsSum });
                ykeys.sort(function(a, b) { return b.num - a.num; });
                for (var yi = 0; yi < ykeys.length && yi < 80; yi++) {
                    list.push({ value: ykeys[yi].k, label: ykeys[yi].k, count: ykeys[yi].n });
                }
            }
            self.pickerItems = list;
            for (var si = 0; si < list.length; si++) {
                if (String(list[si].value).toLowerCase() === String(curVal || "").toLowerCase()) {
                    self.pickerIdx = si;
                    break;
                }
            }
            self.renderMetaPicker();
        });
    },

    renderMetaPicker: function() {
        var grid = document.getElementById("metaPickerGrid");
        if (!grid) return;
        var list = this.pickerItems || [];
        var curVal = (this.pickerKind === "category")
            ? ((this.app && this.app.catName) ? this.app.catName : "")
            : ((this.pickerSource === "search")
                ? (this.pickerKind === "genre" ? (this.search.metaGenre || "") : (this.search.metaYear || ""))
                : (this.pickerKind === "genre" ? (Main.iptvGenre || "") : (Main.iptvYear || "")));
        var html = "";
        for (var i = 0; i < list.length; i++) {
            var it = list[i];
            var cls = "mc-picker-pill";
            if ((i % 4) === 3) cls += " col-end";
            if (String(it.value).toLowerCase() === String(curVal || "").toLowerCase()) cls += " active";
            if (i === this.pickerIdx) cls += " focused";
            var cntTxt = (it.count > 0) ? ('<span class="mc-picker-cnt">' + it.count + '</span>') : "";
            html += '<span id="metaPick-' + i + '" class="' + cls + '" onclick="UI.applyMetaPickerSelection(' + i + ');">' +
                cntTxt + this.esc(it.label) + '</span>';
        }
        if (list.length <= 1) {
            html += '<div class="mc-row-loading" style="margin-top:14px;font-size:12px;">' +
                'Nenhuma opção disponível para os filtros atuais. Selecione <b>Todos</b> ou limpe os filtros.' +
                '</div>';
        }
        grid.innerHTML = html;
        var row = Math.floor(this.pickerIdx / 4);
        var visibleRows = 7;
        if (row < this.pickerScrollRow) this.pickerScrollRow = row;
        if (row >= this.pickerScrollRow + visibleRows) this.pickerScrollRow = row - visibleRows + 1;
        var wantTop = this.pickerScrollRow * 48;
        var sc = document.getElementById("metaPickerScroll");
        if (sc) {
            grid.style.top = "0px";
            sc.scrollTop = wantTop;
            if (wantTop > 0 && sc.scrollHeight > sc.clientHeight && sc.scrollTop === 0) {
                grid.style.top = (-wantTop) + "px";
            }
        } else {
            grid.style.top = (-wantTop) + "px";
        }
    },

    applyMetaPickerSelection: function(idx) {
        var it = (this.pickerItems || [])[idx];
        if (!it) { this.closeMetaPicker(); return; }
        var val = it.value || "";
        var kind = this.pickerKind;
        var src = this.pickerSource;
        this.closeMetaPicker();
        if (kind === "category") {
            if (val && val !== (this.app && this.app.catName)) {
                Main.iptvGenre = "";
                this.openCategory(val, val);
            }
        } else if (src === "search") {
            if (kind === "genre") this.search.metaGenre = val;
            else this.search.metaYear = val;
            this.renderSearchMetaFilters();
            this.refreshFocus();
            if (String(this.search.query || "").replace(/^\s+|\s+$/g, "")) {
                this.refreshSearchIptvOnly();
            }
        } else if (this.app && this.app.tab === 1 && this.app.iptvView === "cat") {
            if (kind === "genre") Main.iptvGenre = val;
            else Main.iptvYear = val;
            this.focusArea = "iptvBar";
            this.reloadCategoryWithFilters();
            this.refreshFocus();
        } else {
            if (kind === "genre") Main.iptvGenre = val;
            else Main.iptvYear = val;
            this.app.catPage = 1;
            this.app.rowIdx = 0;
            this.app.rowCardIdx = 0;
            this.app.rows = [];
            this.renderIptvMetaBar();
            this.syncIptvCategories(false);
        }
    },

    closeMetaPicker: function() {
        this.pickerOpen = false;
        var modal = document.getElementById("metaPickerModal");
        if (modal) modal.style.display = "none";
        this.refreshFocus();
    },

    handlePickerKey: function(l, r, u, d, enter, ret, exit) {
        if (ret || exit) { this.closeMetaPicker(); return false; }
        var total = (this.pickerItems || []).length;
        if (!total) return false;
        var cols = 4;
        if (l) { if (this.pickerIdx > 0) this.pickerIdx--; }
        else if (r) { if (this.pickerIdx < total - 1) this.pickerIdx++; }
        else if (u) { if (this.pickerIdx >= cols) this.pickerIdx -= cols; }
        else if (d) { if (this.pickerIdx + cols < total) this.pickerIdx += cols; else this.pickerIdx = total - 1; }
        else if (enter) { this.applyMetaPickerSelection(this.pickerIdx); return false; }
        this.renderMetaPicker();
        return false;
    },

    /* ---------- MODAL DE DETALHES (SINOPSE, NOTA, TRAILER) ---------- */
    renderShowBanner: function() {
        var el = document.getElementById("catShowBanner");
        if (!el || !this.app || this.app.iptvView !== "cat" || this.app.catSubView !== "episodes") return;
        var si = this.app.catShowInfo || {};
        var firstEp = (this.app.catEpisodes && this.app.catEpisodes.length) ? this.app.catEpisodes[0] : null;
        var rawTitle = si.title || this.app.catShowTitle || "Série";
        var dispTitle = (window.Main && Main.cleanDisplayTitle) ? Main.cleanDisplayTitle(rawTitle) : rawTitle;
        var cover = si.cover || (firstEp ? firstEp.thumb : "") || si.backdrop || "";
        var metaParts = [];
        if (si.rating > 0) metaParts.push("<b>&#9733; " + this.esc(String(si.rating)) + "</b>");
        if (si.year > 0) metaParts.push(this.esc(String(si.year)));
        var epTotal = parseInt(this.app.catEpsTotal, 10) || (this.app.catEpisodes || []).length || parseInt(si.episodesCount, 10) || 0;
        if (epTotal > 0) metaParts.push(epTotal + (epTotal === 1 ? " ep" : " eps"));
        if (si.tmdbGenre) metaParts.push(this.esc(si.tmdbGenre));
        var plotTxt = si.plot || (this.app.catLoading ? "Carregando sinopse e episódios..." : "Sinopse indisponível para este título.");
        el.innerHTML = '<div class="mc-show-banner-poster"' + (cover ? (' style="background-image:url(&quot;' + this.esc(cover) + '&quot;);"') : '') + '></div>' +
            '<div class="mc-show-banner-body">' +
            '<div class="mc-show-banner-head"><span class="mc-show-banner-title">' + this.esc(dispTitle) + '</span>' +
            (metaParts.length ? ('<span class="mc-show-banner-meta">' + metaParts.join(" &nbsp;•&nbsp; ") + '</span>') : '') +
            '</div>' +
            '<div class="mc-show-banner-plot">' + this.esc(plotTxt) + '</div>' +
            '</div>' +
            '<div class="mc-show-banner-actions">' +
            '<span class="mc-banner-btn primary" onclick="UI.openShowDetails(true);">Similares</span>' +
            '<span class="mc-banner-btn" onclick="UI.openShowDetails(false);">' + (si.trailerId ? 'Trailer &amp; Info' : 'Mais detalhes') + '</span>' +
            '</div>';
    },

    fetchShowStripMeta: function(showTitle) {
        if (!showTitle || !this.app || this.app.catSubView !== "episodes") return;
        var cur = this.app.catShowInfo || {};
        if (cur.plot && (cur.tmdbGenre || cur.trailerId) && cur.cover) return;
        var self = this;
        var token = parseInt(this.app.catToken, 10) || 0;
        var wantNorm = this.cleanShowCompareKey(showTitle);
        var url = PROXY_URL + "/api/iptv/details?kind=series&show=" + encodeURIComponent(showTitle) + "&_t=" + new Date().getTime();
        Main.xhrGet(url, function(st, txt) {
            if (token !== (parseInt(self.app.catToken, 10) || 0)) return;
            if (self.app.catSubView !== "episodes" || self.cleanShowCompareKey(self.app.catShowTitle) !== wantNorm) return;
            if (st !== 200) return;
            try {
                var d = JSON.parse(txt) || {};
                if (!d.found) return;
                var prev = self.app.catShowInfo || {};
                var normUrl = function(u) {
                    if (!u) return "";
                    return (window.Main && Main.withSessionUrl && u.indexOf("/") === 0) ? Main.withSessionUrl(PROXY_URL + u) : u;
                };
                self.app.catShowInfo = {
                    title: d.title || prev.title || showTitle,
                    plot: d.plot || prev.plot || "",
                    tmdbGenre: d.tmdbGenre || prev.tmdbGenre || "",
                    rating: d.rating > 0 ? d.rating : (prev.rating || 0),
                    year: d.year > 0 ? d.year : (prev.year || 0),
                    episodesCount: d.episodesCount || prev.episodesCount || 0,
                    trailerId: d.trailerId || prev.trailerId || "",
                    backdrop: normUrl(d.backdrop) || prev.backdrop || "",
                    cover: normUrl(d.cover) || prev.cover || ""
                };
                self.renderShowBanner();
                self.refreshFocus();
            } catch (e) {}
        });
    },

    openHeroDetails: function() {
        if (this.home && this.home.hero) this.openItemDetails(this.home.hero);
    },

    openShowDetails: function(startSimilar) {
        var title = (this.app && this.app.catShowTitle) ? this.app.catShowTitle : "";
        if (!title) return;
        var firstEp = (this.app.catEpisodes && this.app.catEpisodes.length) ? this.app.catEpisodes[0] : null;
        var si = this.app.catShowInfo || {};
        var stub = {
            id: firstEp ? firstEp.id : "",
            title: title,
            showKey: title,
            isShow: true,
            source: "iptv",
            mediaType: "series",
            group: this.app.catName || "",
            thumb: si.cover ? si.cover : (firstEp ? firstEp.thumb : ""),
            backdrop: si.backdrop ? si.backdrop : "",
            plot: si.plot ? si.plot : "",
            tmdbGenre: si.tmdbGenre ? si.tmdbGenre : "",
            rating: si.rating ? si.rating : 0,
            year: si.year ? si.year : 0,
            trailerId: si.trailerId ? si.trailerId : ""
        };
        this.openItemDetails(stub, { showSimilar: !!startSimilar });
    },

    openShowByTitle: function(showTitle, groupName, opts) {
        if (!showTitle) return;
        var cameFromSearch = !!(opts && opts.fromSearch) || (this.screen === "search");
        this.closeDetails();
        if (window.Main && Main.view === "player") Main.stopPlayback(true);
        this._searchReturnAfterShow = cameFromSearch;
        var curCat = (this.app && this.app.tab === 1 && this.app.iptvView === "cat") ? (this.app.catName || "") : "";
        var targetCat = groupName || curCat || "";
        var preserveCat = !!(this.app && this.app.tab === 1 && this.app.iptvView === "cat" && this.app.catIsSeries && targetCat && curCat === targetCat);
        this.showView("app");
        this.app.tab = 1;
        this.app.iptvView = "cat";
        this.app.catName = targetCat;
        if (!preserveCat) {
            this.app.catTitle = targetCat || "Série";
            this.app.catShows = [];
            this.app.catSavedShowIdx = 0;
        } else {
            var shows = this.app.catShows || [];
            var wantK = this.cleanShowCompareKey(showTitle);
            for (var si = 0; si < shows.length; si++) {
                if (shows[si] && (shows[si].title === showTitle || this.cleanShowCompareKey(shows[si].showKey || shows[si].title) === wantK)) {
                    this.app.catSavedShowIdx = si;
                    break;
                }
            }
        }
        this.app.catIsSeries = true;
        this.app.catSubView = "episodes";
        this.app.catShowTitle = showTitle;
        this.app.catToken = (parseInt(this.app.catToken, 10) || 0) + 1;
        this.app.catShowInfo = {
            title: showTitle,
            cover: (opts && opts.cover) ? opts.cover : "",
            backdrop: (opts && opts.backdrop) ? opts.backdrop : "",
            plot: (opts && opts.plot) ? opts.plot : "",
            rating: (opts && opts.rating) ? opts.rating : 0,
            year: (opts && opts.year) ? opts.year : 0,
            tmdbGenre: (opts && opts.tmdbGenre) ? opts.tmdbGenre : "",
            trailerId: (opts && opts.trailerId) ? opts.trailerId : ""
        };
        this.app.cardIdx = 0;
        this.focusArea = "catGrid";
        this.renderApp(false);
        this.loadShowEpisodes(showTitle);
        this.fetchShowStripMeta(showTitle);
    },

    openItemDetails: function(it, opts) {
        if (!it) return;
        this.stopHomeLive();
        this.stopDetailsTrailer();
        var self = this;
        var seq = ++this.detailsSeq;
        this.detailsOpen = true;
        this.detailsBtnIdx = 0;
        this.detailsSourceItem = it;
        var isSer = !!(it.isShow || it.mediaType === "series" || (window.Main && Main.isSeriesEpisode && Main.isSeriesEpisode(it)));
        var disp = this.cardDisplay(it, false);
        var cleanTitle = (window.Main && Main.cleanDisplayTitle) ? Main.cleanDisplayTitle(it.title || "") : (it.title || "");
        var rawShowKey = isSer ? (it.showKey || ((window.Main && Main.seriesShowKey) ? Main.seriesShowKey(it.title || "") : (it.title || ""))) : "";
        var showKey = (window.Main && Main.cleanDisplayTitle) ? Main.cleanDisplayTitle(rawShowKey) : rawShowKey;
        var startSimilar = !!(opts && opts.showSimilar && (isSer || it.isVod || it.mediaType === "movie"));

        this.detailsData = {
            id: it.isShow ? "" : (it.id || ""),
            kind: isSer ? "series" : ((it.isVod || it.mediaType === "movie") ? "movie" : "live"),
            title: disp.title || cleanTitle,
            sub: (disp.sub && disp.sub !== disp.title) ? disp.sub : (it.group || ""),
            showTitle: showKey,
            rawShowKey: rawShowKey,
            group: it.group || "",
            quality: it.quality || "",
            audio: it.audio || "",
            codec: it.codec || "",
            genre: it.genre || "",
            tmdbGenre: it.tmdbGenre || "",
            year: it.year || 0,
            rating: it.rating || 0,
            duration: it.duration || "",
            plot: it.plot || "",
            showPlot: "",
            cast: it.cast || "",
            director: it.director || "",
            trailerId: it.trailerId || "",
            backdrop: it.backdrop || it.thumb || "",
            cover: it.thumb || it.fallbackThumb || "",
            nowProgram: it.nowProgram || "",
            nextProgram: it.nextProgram || "",
            provider: (window.Main && Main.providerLabel) ? Main.providerLabel(it, it.streamUrl) : (it.provider || ""),
            mirrors: [],
            mirrorIdx: -1,
            showSimilar: startSimilar,
            similarLoaded: false,
            similarLoading: false,
            similarItems: [],
            similarFocusIdx: -1,
            similarError: ""
        };
        var modal = document.getElementById("detailsModal");
        if (modal) modal.style.display = "block";
        this.renderDetailsModal();
        if (startSimilar) {
            this.loadDetailsSimilar();
        }
        if (this.detailsData.trailerId) {
            this.startDetailsTrailer(this.detailsData.trailerId);
        }

        if (!it.isShow && it.source !== "files" && window.Main && Main.xhrGet) {
            var mqs = [];
            var mTitle = it.title || it.name || "";
            if (mTitle) mqs.push("title=" + encodeURIComponent(mTitle));
            if (it.id) mqs.push("id=" + encodeURIComponent(it.id));
            if (it.url) mqs.push("url=" + encodeURIComponent(it.url));
            var b64m = /[?&]b64=([^&]+)/.exec(String(it.streamUrl || ""));
            if (!it.url && b64m && b64m[1]) mqs.push("b64=" + b64m[1]);
            var mKind = (it.kind === "direct_ts") ? (it.isVod ? "vod" : "live") : (it.kind || "");
            if (mKind) mqs.push("kind=" + encodeURIComponent(mKind));
            if (mqs.length) {
                var detRef = this.detailsData;
                var selfDet = this;
                Main.xhrGet(PROXY_URL + "/api/iptv/mirrors?" + mqs.join("&") + "&_t=" + (new Date().getTime()), function(mst, mtxt) {
                    if (selfDet.detailsData !== detRef || mst !== 200) return;
                    try {
                        var mdata = JSON.parse(mtxt);
                        var mlist = Main.mapMirrorsResponse ? Main.mapMirrorsResponse(mdata.mirrors || [], it, it.streamUrl) : [];
                        if (mlist.length > 0) {
                            detRef.mirrors = mlist;
                            var foundM = -1;
                            for (var mi = 0; mi < mlist.length; mi++) {
                                if (mlist[mi].isCurrent) { foundM = mi; break; }
                            }
                            detRef.mirrorIdx = foundM >= 0 ? foundM : 0;
                            if (!detRef.provider && mlist[detRef.mirrorIdx].provider) {
                                detRef.provider = mlist[detRef.mirrorIdx].provider;
                            }
                            selfDet.renderDetailsModal();
                        }
                    } catch (e) {}
                });
            }
        }

        var qs = [];
        if (!it.isShow && it.id) qs.push("id=" + encodeURIComponent(it.id));
        if (isSer && showKey) qs.push("show=" + encodeURIComponent(showKey));
        if (it.group) qs.push("cat=" + encodeURIComponent(it.group));
        qs.push("kind=" + encodeURIComponent(isSer ? "series" : (it.isVod ? "movie" : "live")));
        Main.xhrGet(PROXY_URL + "/api/iptv/details?" + qs.join("&") + "&_t=" + new Date().getTime(), function(st, txt) {
            if (seq !== self.detailsSeq || !self.detailsOpen) return;
            if (st !== 200) return;
            try {
                var d = JSON.parse(txt) || {};
                if (!d.found) return;
                var cur = self.detailsData || {};
                if (d.plot) cur.plot = d.plot;
                if (d.showPlot) cur.showPlot = d.showPlot;
                if (d.tmdbGenre) cur.tmdbGenre = d.tmdbGenre;
                if (d.genre && !cur.genre) cur.genre = d.genre;
                if (d.year > 0) cur.year = d.year;
                if (d.rating > 0) cur.rating = d.rating;
                if (d.duration) cur.duration = d.duration;
                if (d.cast) cur.cast = d.cast;
                if (d.director) cur.director = d.director;
                if (d.trailerId) cur.trailerId = d.trailerId;
                if (d.backdrop) cur.backdrop = (window.Main && Main.withSessionUrl && d.backdrop.indexOf("/logo") === 0) ? Main.withSessionUrl(PROXY_URL + d.backdrop) : d.backdrop;
                if (d.cover && !cur.cover) cur.cover = (window.Main && Main.withSessionUrl && d.cover.indexOf("/logo") === 0) ? Main.withSessionUrl(PROXY_URL + d.cover) : d.cover;
                if (d.nowProgram) cur.nowProgram = d.nowProgram;
                if (d.nextProgram) cur.nextProgram = d.nextProgram;
                self.renderDetailsModal();
                if (cur.trailerId) {
                    self.startDetailsTrailer(cur.trailerId);
                }
            } catch (e) {}
        });
    },

    startDetailsTrailer: function(trailerId) {
        if (!trailerId || !this.detailsOpen) return;
        try {
            if (String((window.location && window.location.search) || "").indexOf("nolive=1") !== -1) return;
        } catch (en) {}
        // Avoid competing streams when the user opened Details while already playing a video.
        if (window.Main && Main.view === "player" && Main.isPlaying) return;
        if (this.detailsTrailerId === trailerId && (this.detailsTrailerState === "loading" || this.detailsTrailerState === "playing")) return;
        var vid = document.getElementById("detailsVideo");
        var url = this.trailerPreviewUrl(trailerId);
        if (!vid || !url) return;
        var self = this;
        var reqId = trailerId;
        this.detailsTrailerId = reqId;
        this.detailsTrailerMuted = true;
        this.detailsTrailerState = "loading";
        try {
            vid.muted = true;
            vid.volume = 0;
            vid.loop = true;
            vid.onplaying = function() {
                if (!self.detailsOpen || self.detailsTrailerId !== reqId) return;
                self.detailsTrailerState = "playing";
                vid.style.display = "block";
                var bgEl = document.getElementById("detailsBackdrop");
                if (bgEl) bgEl.style.opacity = "0";
                self.renderDetailsModal();
            };
            vid.onerror = function() {
                if (self.detailsTrailerId !== reqId) return;
                self.stopDetailsTrailer("error");
            };
            vid.src = url;
            vid.load();
            var p = vid.play();
            if (p && p.catch) p.catch(function() {});
        } catch (e) {
            this.stopDetailsTrailer("error");
        }
        this.renderDetailsModal();
    },

    stopDetailsTrailer: function(nextState) {
        this.detailsTrailerId = "";
        this.detailsTrailerState = nextState || "";
        var vid = document.getElementById("detailsVideo");
        if (vid) {
            try {
                vid.onplaying = null;
                vid.onerror = null;
                vid.loop = false;
                vid.pause();
                vid.removeAttribute("src");
                vid.load();
            } catch (e) {}
            vid.style.display = "none";
        }
        var bgEl = document.getElementById("detailsBackdrop");
        if (bgEl) bgEl.style.opacity = "0.34";
    },

    toggleDetailsTrailerMute: function() {
        var vid = document.getElementById("detailsVideo");
        if (!vid) return;
        this.detailsTrailerMuted = !this.detailsTrailerMuted;
        try {
            vid.muted = !!this.detailsTrailerMuted;
            vid.volume = this.detailsTrailerMuted ? 0 : 1;
        } catch (e) {}
        this.renderDetailsModal();
    },

    renderDetailsModal: function() {
        var d = this.detailsData;
        if (!d) return;
        var prevFocusId = (this.detailsActions && this.detailsActions[this.detailsBtnIdx]) ? this.detailsActions[this.detailsBtnIdx].id : "";
        var bgEl = document.getElementById("detailsBackdrop");
        var covEl = document.getElementById("detailsCover");
        var bdgType = document.getElementById("detailsTypeBadge");
        var bdgEl = document.getElementById("detailsBadges");
        var titEl = document.getElementById("detailsTitle");
        var subEl = document.getElementById("detailsSub");
        var metaEl = document.getElementById("detailsMeta");
        var plotEl = document.getElementById("detailsPlot");
        var crewEl = document.getElementById("detailsCrew");
        var actEl = document.getElementById("detailsActions");

        if (bgEl) {
            bgEl.style.backgroundImage = d.backdrop ? ('url("' + d.backdrop + '")') : "none";
            if (this.detailsTrailerState === "playing") bgEl.style.opacity = "0";
        }
        if (covEl) covEl.style.backgroundImage = d.cover ? ('url("' + d.cover + '")') : (d.backdrop ? ('url("' + d.backdrop + '")') : "none");
        if (bdgType) {
            bdgType.innerHTML = d.kind === "series" ? "SÉRIE" : (d.kind === "movie" ? "FILME" : "AO VIVO");
            bdgType.className = "mc-badge-live" + (d.kind === "live" ? "" : " mc-badge-blue");
        }
        var badges = [];
        if (this.detailsTrailerState === "playing") badges.push('<span style="color:#4ADE80;">&#9654; TRAILER</span>');
        else if (this.detailsTrailerState === "loading") badges.push('<span style="color:#93C5FD;">CARREGANDO TRAILER...</span>');
        if (d.rating > 0) badges.push("&#9733; " + d.rating);
        if (d.year > 0) badges.push(String(d.year));
        if (d.duration) badges.push(d.duration);
        if (d.quality && d.quality !== "Auto") badges.push(d.quality);
        if (d.audio === "leg") badges.push("LEGENDADO");
        else if (d.audio === "dual") badges.push("DUAL ÁUDIO");
        else if (d.audio === "dub") badges.push("DUBLADO");
        if (bdgEl) bdgEl.innerHTML = badges.join(" &nbsp;•&nbsp; ");

        if (titEl) titEl.innerHTML = this.esc(d.title || "Sem título");
        if (subEl) subEl.innerHTML = this.esc(d.sub || d.group || "");
        var metaParts = [];
        if (d.provider) metaParts.push("Servidor: " + d.provider);
        if (d.tmdbGenre) metaParts.push(d.tmdbGenre);
        else if (d.genre) metaParts.push(d.genre);
        if (d.group && d.group !== d.genre) metaParts.push(d.group);
        if (metaEl) metaEl.innerHTML = this.esc(metaParts.join("  •  "));

        var plotTxt = d.plot || "";
        if (d.showPlot && d.showPlot !== d.plot) {
            plotTxt = plotTxt ? (plotTxt + "\n\nSérie: " + d.showPlot) : d.showPlot;
        }
        if (!plotTxt && d.nowProgram) {
            plotTxt = "Agora: " + d.nowProgram + (d.nextProgram ? (" | A seguir: " + d.nextProgram) : "");
        }
        if (plotEl) {
            plotEl.innerHTML = this.esc(plotTxt || "Sinopse indisponível para este título.");
            plotEl.style.display = d.showSimilar ? "none" : "";
        }

        var crew = [];
        if (d.director) crew.push("Direção: " + d.director);
        if (d.cast) crew.push("Elenco: " + d.cast);
        if (crewEl) {
            crewEl.innerHTML = this.esc(crew.join("  •  "));
            crewEl.style.display = d.showSimilar ? "none" : "";
        }

        var simMax = Math.min((d.similarItems || []).length, 6);
        var gridFocused = !!(d.showSimilar && simMax > 0 && d.similarFocusIdx >= 0 && d.similarFocusIdx < simMax);
        var simEl = document.getElementById("detailsSimilarWrap");
        if (simEl) {
            simEl.style.display = d.showSimilar ? "" : "none";
            if (d.showSimilar) {
                if (d.similarLoading) {
                    simEl.innerHTML = '<div class="mc-det-sim-empty">Buscando títulos parecidos...</div>';
                } else if (!simMax) {
                    simEl.innerHTML = '<div class="mc-det-sim-empty">' + this.esc(d.similarError || "Nenhum título similar encontrado neste catálogo.") + '</div>';
                } else {
                    var sh = "";
                    for (var si = 0; si < simMax; si++) {
                        var sit = d.similarItems[si];
                        var sImg = sit.thumb || sit.backdrop || "";
                        var sMetaParts = [];
                        if (sit.rating > 0) sMetaParts.push("&#9733; " + sit.rating);
                        if (sit.year > 0) sMetaParts.push(String(sit.year));
                        if (sit.episodesCount > 0) sMetaParts.push(sit.episodesCount + " eps");
                        else if (sit.count > 0) sMetaParts.push(sit.count + " eps");
                        var sTags = (sit.sharedTags && sit.sharedTags.length) ? sit.sharedTags.slice(0, 3).join(" • ") : (sit.tmdbGenre || sit.group || "");
                        var sCls = "mc-det-sim-card" + ((si % 3 === 2) ? " last" : "") + ((gridFocused && si === d.similarFocusIdx) ? " focused" : "");
                        var sTit = (window.Main && Main.cleanDisplayTitle) ? Main.cleanDisplayTitle(sit.title || "") : (sit.title || "");
                        sh += '<div id="detailsSimCard-' + si + '" class="' + sCls + '" onclick="UI.openSimilarDetailsCard(' + si + ');">' +
                            '<div class="mc-det-sim-thumb"' + (sImg ? (' style="background-image:url(&quot;' + this.esc(sImg) + '&quot;);"') : '') + '></div>' +
                            '<div class="mc-det-sim-info">' +
                            '<div class="mc-det-sim-title">' + this.esc(sTit) + '</div>' +
                            '<div class="mc-det-sim-meta">' + (sMetaParts.length ? sMetaParts.join(" • ") : this.esc(sit.group || "")) + '</div>' +
                            '<div class="mc-det-sim-tags">' + this.esc(sTags) + '</div>' +
                            '</div></div>';
                    }
                    simEl.innerHTML = sh;
                }
            }
        }

        var actions = [];
        var inPlayerSame = !!(window.Main && Main.view === "player" && Main.currentChannelMeta && this.detailsSourceItem && Main.currentChannelMeta.id === this.detailsSourceItem.id && !this.detailsSourceItem.isShow);
        var inSameEps = !!(this.screen === "app" && this.app && this.app.catSubView === "episodes" &&
            this.detailsSourceItem && this.detailsSourceItem.isShow && this.app.catEpisodes && this.app.catEpisodes.length &&
            this.cleanShowCompareKey(this.app.catShowTitle) === this.cleanShowCompareKey(d.rawShowKey || d.showTitle));
        var playLabel = (this.detailsSourceItem && this.detailsSourceItem.isShow)
            ? (inSameEps ? "Voltar aos episódios" : "Ver Episódios")
            : "Assistir agora";
        if (inPlayerSame) {
            playLabel = "Continuar assistindo";
        } else if (this.detailsSourceItem && !this.detailsSourceItem.isShow && window.Main && Main.getResumePosition) {
            var detRes = Main.getResumePosition(this.detailsSourceItem, this.detailsSourceItem.streamUrl);
            if (detRes > 3 && Main.fmtTime) playLabel = "Retomar de " + Main.fmtTime(detRes);
        }
        actions.push({
            id: "play",
            label: playLabel,
            cls: "primary"
        });
        if (d.kind === "series" || d.kind === "movie") {
            actions.push({
                id: "similar",
                label: d.showSimilar ? "Ver sinopse" : "Similares",
                cls: "similar"
            });
        }
        if (d.mirrors && d.mirrors.length > 1) {
            var mIdx = (d.mirrorIdx >= 0 && d.mirrorIdx < d.mirrors.length) ? d.mirrorIdx : 0;
            var curProvLbl = d.provider || (d.mirrors[mIdx] && d.mirrors[mIdx].provider) || "auto";
            actions.push({
                id: "switch_provider",
                label: "Servidor: " + curProvLbl + " (" + (mIdx + 1) + "/" + d.mirrors.length + ")",
                cls: ""
            });
        }
        if (this.detailsTrailerState === "playing" || this.detailsTrailerState === "loading") {
            actions.push({ id: "mute", label: this.detailsTrailerMuted ? "Som: OFF" : "Som: ON", cls: "" });
        }
        if (d.trailerId) actions.push({ id: "trailer", label: "Trailer Tela Cheia", cls: "trailer" });
        if (d.kind === "series" && d.showTitle && !(this.detailsSourceItem && this.detailsSourceItem.isShow)) {
            if (!(this.screen === "app" && this.app && this.app.catSubView === "episodes" && this.app.catShowTitle === d.showTitle)) {
                actions.push({ id: "episodes", label: "Todos os episódios", cls: "" });
            }
        }
        actions.push({ id: "close", label: "Fechar", cls: "" });
        this.detailsActions = actions;
        if (prevFocusId) {
            for (var fi = 0; fi < actions.length; fi++) {
                if (actions[fi].id === prevFocusId) { this.detailsBtnIdx = fi; break; }
            }
        }
        if (this.detailsBtnIdx >= actions.length) this.detailsBtnIdx = 0;

        if (actEl) {
            var ah = "";
            for (var ai = 0; ai < actions.length; ai++) {
                var act = actions[ai];
                var acls = "mc-det-btn" + (act.cls ? (" " + act.cls) : "") + ((ai === this.detailsBtnIdx && !gridFocused) ? " focused" : "");
                ah += '<span id="detailsAct-' + ai + '" class="' + acls + '" onclick="UI.activateDetailsAction(' + ai + ');">' + this.esc(act.label) + '</span>';
            }
            actEl.innerHTML = ah;
        }
    },

    cycleDetailsMirror: function() {
        var d = this.detailsData;
        if (!d || !d.mirrors || d.mirrors.length < 2) return;
        var nextIdx = ((d.mirrorIdx >= 0 ? d.mirrorIdx : 0) + 1) % d.mirrors.length;
        var chosen = d.mirrors[nextIdx];
        if (!chosen) return;
        d.mirrorIdx = nextIdx;
        d.provider = chosen.provider || (window.Main && Main.providerLabel ? Main.providerLabel(chosen, chosen.streamUrl) : "");
        d.group = chosen.group || d.group || "";
        d.title = chosen.title || d.title || "";
        d.quality = chosen.quality || d.quality || "";
        d.year = chosen.year || 0;
        if (chosen.thumb || chosen.fallbackThumb) {
            d.cover = chosen.thumb || chosen.fallbackThumb;
        }
        if (chosen.backdrop || chosen.thumb) {
            d.backdrop = chosen.backdrop || chosen.thumb;
        }
        this.detailsSourceItem = chosen;
        this.renderDetailsModal();
        if (window.Main && Main.showVolToast) {
            var r = (Main.getResumePosition && Main.fmtTime) ? Main.getResumePosition(chosen, chosen.streamUrl, true) : 0;
            var msg = "Servidor " + (nextIdx + 1) + "/" + d.mirrors.length + ": " + (d.provider || "") + (chosen.group ? (" • " + chosen.group) : "");
            if (r > 3) msg += " (Retomar de " + Main.fmtTime(r) + ")";
            Main.showVolToast(msg);
        }
    },

    activateDetailsAction: function(idx) {
        var act = (this.detailsActions || [])[idx];
        var d = this.detailsData;
        var src = this.detailsSourceItem;
        if (!act) { this.closeDetails(); return; }
        if (act.id === "close") { this.closeDetails(); return; }
        if (act.id === "mute") { this.toggleDetailsTrailerMute(); return; }
        if (act.id === "play") {
            this.closeDetails();
            if (src && src.isShow) {
                var targetShow = (d && (d.rawShowKey || d.showTitle)) ? (d.rawShowKey || d.showTitle) : (src.showKey || src.title);
                if (this.screen === "app" && this.app && this.app.catSubView === "episodes" && this.app.catEpisodes && this.app.catEpisodes.length &&
                    this.cleanShowCompareKey(this.app.catShowTitle) === this.cleanShowCompareKey(targetShow)) {
                    return;
                }
                if (this.screen === "app" && this.app && this.app.catIsSeries && this.app.catShows) {
                    var idxS = this.app.catShows.indexOf(src);
                    if (idxS !== -1) { this.openSeriesShow(idxS); return; }
                }
                this.openShowByTitle(targetShow, d.group || "", {
                    cover: d.cover,
                    backdrop: d.backdrop,
                    plot: d.showPlot || d.plot,
                    rating: d.rating,
                    year: d.year,
                    tmdbGenre: d.tmdbGenre,
                    trailerId: d.trailerId
                });
                return;
            }
            if (window.Main && Main.view === "player" && Main.currentChannelMeta && src && Main.currentChannelMeta.id === src.id) {
                return;
            }
            var playOriginArg = (window.Main && Main.view === "player") ? (Main.playOrigin || this.screen || "home") : (this.screen || "home");
            if (src) {
                if (window.Main && Main.view === "player" && !Main.castMode && Main.currentChannelMeta && Main.isResumableItem && Main.isResumableItem(src) && Main.getVodDisplayPosition) {
                    var curDetPos = Math.round(Main.getVodDisplayPosition() || 0);
                    if (curDetPos > 3 && isFinite(curDetPos)) {
                        var sameShowEp = false;
                        if (Main.canonicalEpisodeKey && Main.isSeriesEpisode && Main.isSeriesEpisode(src) && Main.isSeriesEpisode(Main.currentChannelMeta)) {
                            sameShowEp = (Main.canonicalEpisodeKey(src) === Main.canonicalEpisodeKey(Main.currentChannelMeta));
                        } else if (d && d.mirrors && d.mirrors.indexOf(src) !== -1) {
                            sameShowEp = true;
                        }
                        if (sameShowEp) src._switchStartOffset = curDetPos;
                    }
                }
                this.playItem(src, playOriginArg);
                if (window.Main && Main.seedPlaybackQueue && window.Main.view === "player" && (!Main.items || Main.items.length <= 1)) {
                    Main.seedPlaybackQueue(src, (d && d.mirrors) ? d.mirrors : [src], { group: src.group || "" });
                }
            }
            return;
        }
        if (act.id === "similar" && d) {
            d.showSimilar = !d.showSimilar;
            if (!d.showSimilar) {
                d.similarFocusIdx = -1;
                this.renderDetailsModal();
            } else if (!d.similarLoaded && !d.similarLoading) {
                this.loadDetailsSimilar();
            } else {
                this.renderDetailsModal();
            }
            return;
        }
        if (act.id === "switch_provider") {
            this.cycleDetailsMirror();
            return;
        }
        if (act.id === "episodes" && d && (d.rawShowKey || d.showTitle)) {
            this.openShowByTitle(d.rawShowKey || d.showTitle, d.group || "", {
                cover: d.cover,
                backdrop: d.backdrop,
                plot: d.showPlot || d.plot,
                rating: d.rating,
                year: d.year,
                tmdbGenre: d.tmdbGenre,
                trailerId: d.trailerId
            });
            return;
        }
        if (act.id === "trailer" && d && d.trailerId) {
            this.closeDetails();
            this.stopHomeLive();
            Main.playItemObj({
                kind: "cast_video",
                source: "youtube",
                videoId: d.trailerId,
                title: "Trailer • " + (d.showTitle || d.title || "Trailer"),
                sub: "YouTube Trailer",
                thumb: d.backdrop || d.cover || "",
                url: "https://www.youtube.com/watch?v=" + d.trailerId
            });
        }
    },

    loadDetailsSimilar: function() {
        var d = this.detailsData;
        if (!d || d.similarLoading) return;
        if (!window.Main || !Main.xhrGet) return;
        var self = this;
        var detRef = d;
        var seq = this.detailsSeq;
        d.similarLoading = true;
        d.similarError = "";
        this.renderDetailsModal();
        var qs = ["limit=12"];
        if (d.id) qs.push("id=" + encodeURIComponent(d.id));
        if (d.showTitle || d.title) qs.push("show=" + encodeURIComponent(d.showTitle || d.title));
        if (d.group) qs.push("cat=" + encodeURIComponent(d.group));
        qs.push("kind=" + encodeURIComponent(d.kind || "series"));
        Main.xhrGet(PROXY_URL + "/api/iptv/similar?" + qs.join("&") + "&_t=" + (new Date().getTime()), function(st, txt) {
            if (seq !== self.detailsSeq || self.detailsData !== detRef) return;
            detRef.similarLoading = false;
            detRef.similarLoaded = true;
            detRef.similarItems = [];
            if (st === 200) {
                try {
                    var res = JSON.parse(txt) || {};
                    detRef.similarItems = self.mapSimilarItems(res.items || []);
                } catch (e) {
                    detRef.similarError = "Erro ao carregar recomendações.";
                }
            } else {
                detRef.similarError = "Falha ao buscar similares.";
            }
            self.renderDetailsModal();
        });
    },

    openSimilarDetailsCard: function(idx) {
        var d = this.detailsData;
        var it = (d && d.similarItems) ? d.similarItems[idx] : null;
        if (!it) return;
        this.openItemDetails(it);
    },

    closeDetails: function() {
        this.detailsOpen = false;
        this.detailsSeq++;
        this.stopDetailsTrailer("");
        var modal = document.getElementById("detailsModal");
        if (modal) modal.style.display = "none";
        var simEl = document.getElementById("detailsSimilarWrap");
        if (simEl) simEl.style.display = "none";
        var plotEl = document.getElementById("detailsPlot");
        if (plotEl) plotEl.style.display = "";
        var crewEl = document.getElementById("detailsCrew");
        if (crewEl) crewEl.style.display = "";
        this.refreshFocus();
        if (this.screen === "home") this.startHomeLive();
    },

    handleDetailsKey: function(l, r, u, d, enter, ret, exit) {
        if (ret || exit) { this.closeDetails(); return false; }
        var dd = this.detailsData;
        var simMax = (dd && dd.showSimilar && dd.similarItems) ? Math.min(dd.similarItems.length, 6) : 0;
        if (dd && dd.showSimilar && simMax > 0) {
            if (dd.similarFocusIdx >= 0 && dd.similarFocusIdx < simMax) {
                if (l && dd.similarFocusIdx > 0) dd.similarFocusIdx--;
                else if (r && dd.similarFocusIdx < simMax - 1) dd.similarFocusIdx++;
                else if (u && dd.similarFocusIdx >= 3) dd.similarFocusIdx -= 3;
                else if (d) {
                    if (dd.similarFocusIdx + 3 < simMax) dd.similarFocusIdx += 3;
                    else dd.similarFocusIdx = -1;
                } else if (enter) {
                    this.openSimilarDetailsCard(dd.similarFocusIdx);
                    return false;
                }
                this.renderDetailsModal();
                return false;
            }
            if (u) {
                dd.similarFocusIdx = 0;
                this.renderDetailsModal();
                return false;
            }
        }
        var n = (this.detailsActions || []).length;
        if (!n) return false;
        if (l) this.detailsBtnIdx = (this.detailsBtnIdx + n - 1) % n;
        else if (r) this.detailsBtnIdx = (this.detailsBtnIdx + 1) % n;
        else if (enter) { this.activateDetailsAction(this.detailsBtnIdx); return false; }
        this.renderDetailsModal();
        return false;
    }
};
