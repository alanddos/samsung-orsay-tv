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
    home: {
        hero: null,
        cards: [],
        apps: [],
        railIdx: 0,
        railOffset: 0,
        loaded: 0,
        favorites: [],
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
        liveTimer: null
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
        this.overrideMain();
        this.bindSearchInput();
        this.bindAccessInput();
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
        var pending = 5;
        var applied = false;
        var homeTimer = null;
        var favs = [], yts = [], files = [], status = null, cats = [];
        function done() {
            pending--;
            if (pending > 0) return;
            if (homeTimer) { clearTimeout(homeTimer); homeTimer = null; }
            if (applied) return;
            applied = true;
            self.home.favorites = favs;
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

    homeRowCardHtml: function(it, id, last, rowIdx, itemIdx) {
        var cls = "mc-card" + (last ? " last" : "");
        if (it.isSeeAll) {
            var saClick = ' onclick="UI.activateHomeRowCard(' + rowIdx + ',' + itemIdx + ');"';
            return '<div id="' + id + '" class="' + cls + ' mc-card-seeall"' + saClick + '>' +
                '<div class="mc-card-iconbg"></div><div class="mc-card-icon">' + this.ic("grid") + '</div>' +
                '<div class="mc-card-text"><div class="mc-card-title">Ver todos</div>' +
                '<div class="mc-card-sub">' + this.esc(it.title || "Abrir") + '</div></div></div>';
        }
        var img = it.thumb ? (' style="background-image:url(&quot;' + this.esc(it.thumb) + '&quot;);"') : "";
        var badge = "";
        var iconName = "movie";
        if (it.source === "iptv" || (it.kind === "direct_ts" && it.source !== "files")) {
            badge = it.isShow ? '<span class="mc-card-badge vod">SÉRIE</span>' : '<span class="mc-card-badge ' + (it.isVod ? 'vod' : 'live') + '">' + (it.isVod ? 'SOB DEMANDA' : 'AO VIVO') + '</span>';
            iconName = "tv";
        } else if (it.source === "youtube") {
            badge = '<span class="mc-card-badge yt">YOUTUBE</span>';
            iconName = "youtube";
            if (it.duration) badge += '<span class="mc-card-badge dur">' + this.esc(it.duration) + '</span>';
        } else if (it.source === "files") {
            badge = '<span class="mc-card-badge">ARQUIVO</span>';
            iconName = "folder";
        }
        var title = it.title || "Sem título";
        var sub = it.nowProgram || it.sub || "";
        var click = ' onclick="UI.activateHomeRowCard(' + rowIdx + ',' + itemIdx + ');"';
        if (it.thumb || it.fallbackThumb) {
            var mediaHtml = '<div class="mc-card-iconbg"></div>';
            if (it.fallbackThumb && it.fallbackThumb !== it.thumb) {
                mediaHtml += '<div class="mc-card-img" style="background-image:url(&quot;' + this.esc(it.fallbackThumb) + '&quot;);"></div>';
            }
            if (it.thumb) {
                mediaHtml += '<div class="mc-card-img"' + img + '></div>';
            }
            mediaHtml += '<div class="mc-card-shade"></div>';
            return '<div id="' + id + '" class="' + cls + '"' + click + '>' + mediaHtml +
                badge + '<div class="mc-card-text"><div class="mc-card-title">' + this.esc(title) + '</div>' +
                '<div class="mc-card-sub">' + this.esc(sub) + '</div></div></div>';
        }
        return '<div id="' + id + '" class="' + cls + ' mc-card-textonly"' + click + '>' +
            '<div class="mc-card-iconbg"></div><div class="mc-card-icon">' + this.ic(iconName) + '</div>' +
            (it.duration ? ('<span class="mc-card-dur">' + this.esc(it.duration) + '</span>') : badge) +
            '<div class="mc-card-text"><div class="mc-card-title">' + this.esc(title) + '</div>' +
            '<div class="mc-card-sub">' + this.esc(sub) + '</div></div></div>';
    },

    homeRowCardsHtml: function(row, rowIdx) {
        var items = row.items || [];
        if (row.loading && !items.length) return '<div class="mc-row-loading">Carregando...</div>';
        if (!items.length) return "";
        var total = items.length;
        var maxOffset = Math.max(0, total - 4);
        if (row.offset > maxOffset) row.offset = maxOffset;
        if (row.offset < 0) row.offset = 0;
        var start = row.offset || 0;
        var max = Math.min(total, start + 4);
        var html = "";
        for (var i = start; i < max; i++) {
            html += this.homeRowCardHtml(items[i], "homeRowCard-" + rowIdx + "-" + (i - start), (i === max - 1), rowIdx, i);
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
            var meta = row.loaded ? (row.total ? (row.total + " " + (row.unit || (row.kind === "iptv" ? "canais" : "itens"))) : "") : "";
            html += '<section class="mc-hrow" id="homeRowSec-' + i + '">' +
                '<div class="mc-sec-head"><span>' + this.esc(row.title) + '</span>' +
                '<span class="mc-sec-meta" id="homeRowMeta-' + i + '">' + this.esc(meta) + '</span></div>' +
                '<div class="mc-rail-wrap">' +
                '<span class="mc-arrow' + ((row.offset || 0) <= 0 ? ' off' : '') + '" id="homeRowLeft-' + i + '" onclick="UI.pageHomeRow(' + i + ',-1);">' + this.ic("chev-left") + '</span>' +
                '<div class="mc-rail" id="homeRowRail-' + i + '">' + this.homeRowCardsHtml(row, i) + '</div>' +
                '<span class="mc-arrow mc-arrow-r' + ((row.offset || 0) + 4 >= (row.items ? row.items.length : 0) ? ' off' : '') + '" id="homeRowRight-' + i + '" onclick="UI.pageHomeRow(' + i + ',1);">' + this.ic("chev-right") + '</span>' +
                '</div></section>';
        }
        wrap.innerHTML = html;
    },

    renderHomeRow: function(idx) {
        var row = this.home.rows[idx];
        if (!row) return;
        var rail = document.getElementById("homeRowRail-" + idx);
        if (rail) rail.innerHTML = this.homeRowCardsHtml(row, idx);
        var meta = document.getElementById("homeRowMeta-" + idx);
        if (meta) meta.innerHTML = this.esc(row.loaded ? (row.total ? (row.total + " " + (row.unit || (row.kind === "iptv" ? "canais" : "itens"))) : "") : "");
        var left = document.getElementById("homeRowLeft-" + idx);
        if (left) left.className = "mc-arrow" + ((row.offset || 0) <= 0 ? " off" : "");
        var right = document.getElementById("homeRowRight-" + idx);
        if (right) right.className = "mc-arrow mc-arrow-r" + ((row.offset || 0) + 4 >= (row.items ? row.items.length : 0) ? " off" : "");
    },

    ensureHomeRow: function(idx) {
        var rows = this.home.rows || [];
        var row = rows[idx];
        if (!row || row.kind !== "iptv" || row.loaded || row.loading) return;
        var self = this;
        row.loading = true;
        this.renderHomeRow(idx);
        var url = PROXY_URL + "/api/iptv/channels?compact=1&limit=40&_t=" + new Date().getTime();
        if (row.query) url += "&cat=" + encodeURIComponent(row.query);
        Main.xhrGet(url, function(st, txt) {
            row.loading = false;
            row.loaded = true;
            if (st === 200) {
                try {
                    var d = JSON.parse(txt) || {};
                    row.items = Main.mapIptvArray(d.channels || []);
                    row.total = (typeof d.total === "number") ? d.total : row.items.length;
                } catch (e) { row.items = []; }
            }
            if (!row.items || !row.items.length) {
                var at = -1;
                for (var i = 0; i < self.home.rows.length; i++) {
                    if (self.home.rows[i] === row) { at = i; break; }
                }
                if (at !== -1) {
                    self.home.rows.splice(at, 1);
                    if (at < self.home.rowIdx) self.home.rowIdx--;
                    else if (at === self.home.rowIdx) {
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
            var focused = (self.focusArea === "homeRail" && self.home.rowIdx === idx);
            if (focused) {
                if (self.home.cardIdx >= row.items.length) self.home.cardIdx = row.items.length - 1;
                if (self.home.cardIdx < 0) self.home.cardIdx = 0;
                var off = row.offset || 0;
                if (self.home.cardIdx < off) row.offset = self.home.cardIdx;
                if (self.home.cardIdx > off + 3) row.offset = self.home.cardIdx - 3;
                self.setHomeHeroItem(row.items[self.home.cardIdx]);
            }
            self.renderHomeRow(idx);
            if (focused) self.refreshFocus();
        });
    },

    pageHomeRow: function(idx, dir) {
        var row = this.home.rows[idx];
        if (!row || !row.items || !row.items.length) return;
        var total = row.items.length;
        var maxOffset = Math.max(0, total - 4);
        var next = (row.offset || 0) + dir * 4;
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
        this.playItem(it, "home");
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
                var off = row.offset || 0;
                if (this.home.cardIdx < off) row.offset = this.home.cardIdx;
                if (this.home.cardIdx > off + 3) row.offset = this.home.cardIdx - 3;
                if (row.offset > Math.max(0, row.items.length - 4)) row.offset = Math.max(0, row.items.length - 4);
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
        var contentH = 168 + rows.length * 148 + 26;
        var max = Math.max(0, contentH - 476);
        var scroll = (this.focusArea === "homeRail") ? (this.home.rowIdx * 148) : 0;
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

        if (hero) {
            var meta = "", title = "", sub = "", btn = "Assistir";
            if (isIptv) {
                meta = (hero.title || "Canal") + (hero.quality ? (" • " + hero.quality) : "");
                title = hero.nowProgram || hero.title || "Ao vivo";
                if (hero.nowTimeRange) sub = hero.nowTimeRange;
                if (hero.group) sub += (sub ? " • " : "") + hero.group;
                if (!sub) sub = "Canal ao vivo em reprodução";
                btn = "Assistir";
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
    },

    startHomeLive: function() {
        var hero = this.home.hero;
        var isIptv = hero && (hero.kind === "direct_ts") && (hero.source !== "files");
        if (!isIptv || hero.isVod || !hero.streamUrl) { this.stopHomeLive(); return; }
        // Test-only flag to skip autoplay (headless/preview debugging).
        try {
            if (String((window.location && window.location.search) || "").indexOf("nolive=1") !== -1) {
                this.stopHomeLive();
                return;
            }
        } catch (elv) {}
        if (this.home.livePlaying && this.home.liveUrl === hero.streamUrl) return;
        // Don't auto-play until we know nobody is watching; also skip if busy.
        if (!this.home.realViewersKnown || this.home.realViewers > 0) { this.stopHomeLive(); return; }
        var vid = document.getElementById("homeLiveVideo");
        if (!vid) return;
        var playUrl = hero.streamUrl;
        if (typeof IS_WEB_PREVIEW !== "undefined" && IS_WEB_PREVIEW && playUrl.indexOf("fmt=mp4") === -1 && (playUrl.indexOf("/stream.ts") !== -1 || playUrl.indexOf("/cast_stream.ts") !== -1)) {
            playUrl += (playUrl.indexOf("?") === -1 ? "?" : "&") + "fmt=mp4";
        }
        if (typeof appendDeviceParam === "function") playUrl = appendDeviceParam(playUrl);
        var fullUrl = playUrl + (playUrl.indexOf("?") === -1 ? "?" : "&") + "preview=1&_t=" + (new Date().getTime());
        if (window.Main && Main.withSessionUrl) fullUrl = Main.withSessionUrl(fullUrl);
        try {
            vid.muted = true;
            vid.volume = 0;
            vid.style.display = "block";
            vid.src = fullUrl;
            vid.load();
            var p = vid.play();
            if (p && p.catch) p.catch(function() {});
        } catch (e) {}
        this.home.livePlaying = true;
        this.home.liveUrl = hero.streamUrl;
    },

    stopHomeLive: function() {
        this.home.livePlaying = false;
        this.home.liveUrl = "";
        var vid = document.getElementById("homeLiveVideo");
        if (!vid) return;
        try {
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
        if (it.source === "iptv" || it.kind === "direct_ts" && it.source !== "files") {
            badge = it.isShow ? '<span class="mc-card-badge vod">SÉRIE</span>' : '<span class="mc-card-badge ' + (it.isVod ? 'vod' : 'live') + '">' + (it.isVod ? 'SOB DEMANDA' : 'AO VIVO') + '</span>';
            iconName = "tv";
        } else if (it.source === "youtube") {
            badge = '<span class="mc-card-badge yt">YOUTUBE</span>';
            iconName = "youtube";
            if (it.duration) badge += '<span class="mc-card-badge dur">' + this.esc(it.duration) + '</span>';
        } else if (it.source === "files") {
            badge = '<span class="mc-card-badge">ARQUIVO</span>';
            iconName = "folder";
        }
        var title = it.title || "Sem título";
        var sub = it.nowProgram || it.sub || "";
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
        if (this.home.hero) this.playItem(this.home.hero, "home");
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
            if (it) this.playItem(it, "home");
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
        var heroEl = document.getElementById("appHero");
        var pillSec = document.getElementById("appPillSec");
        var railSec = document.getElementById("appRailSec");
        var rowsSec = document.getElementById("appRowsSec");
        var gridSec = document.getElementById("appGridSec");
        var metaBar = document.getElementById("iptvMetaBar");
        if (heroEl) heroEl.style.display = (isRows || isGrid) ? "none" : "block";
        if (pillSec) pillSec.style.display = (isRows || isGrid) ? "none" : "block";
        if (railSec) railSec.style.display = (isRows || isGrid) ? "none" : "block";
        if (metaBar) metaBar.style.display = (isRows && !isCat) ? "block" : "none";
        if (rowsSec) {
            rowsSec.style.display = (isRows && !isCat) ? "block" : "none";
            rowsSec.className = (isRows && !isCat) ? "mc-app-rows with-iptv-bar" : "mc-app-rows";
        }
        if (gridSec) gridSec.style.display = (isGrid || isCat) ? "block" : "none";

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
        var cc = Main.iptvCategoryCounts || [];
        for (var i = 0; i < cc.length; i++) {
            if (cc[i] && cc[i].name === name) return String(cc[i].mediaType || "");
        }
        return "";
    },

    isSeriesCategory: function(name) {
        if (this.categoryMediaType(name) === "series") return true;
        return /s[eé]rie|series|novela|dorama|turca|crunch|anime/i.test(name || "");
    },

    iptvAudioLabel: function(val) {
        if (val === "dub") return "Dublado";
        if (val === "leg") return "Legendado";
        return "Todos";
    },

    iptvBarItems: function() {
        var curType = (window.Main && Main.iptvMediaType) ? Main.iptvMediaType : "";
        var curQual = (window.Main && Main.iptvQualities) ? (Main.iptvQualities[Main.iptvQualIdx] || "Todas") : "Todas";
        var curAudio = (window.Main && Main.iptvAudio) ? Main.iptvAudio : "";
        var noHevc = !!(window.Main && Main.iptvNoHevc);
        return [
            { id: "type:", label: "Todos", active: curType === "" },
            { id: "type:live", label: "Ao Vivo", active: curType === "live" },
            { id: "type:movie", label: "Filmes", active: curType === "movie" },
            { id: "type:series", label: "Séries", active: curType === "series" },
            { id: "qual", label: "Qual: " + curQual, active: curQual !== "Todas" },
            { id: "audio", label: "Áudio: " + this.iptvAudioLabel(curAudio), active: curAudio !== "" },
            { id: "nohevc", label: noHevc ? "Sem HEVC ✓" : "Sem HEVC", active: noHevc }
        ];
    },

    renderIptvMetaBar: function() {
        var defs = this.iptvBarItems();
        var html = "";
        for (var i = 0; i < defs.length; i++) {
            var d = defs[i];
            html += '<span id="iptvBarPill-' + i + '" class="mc-pill' + (d.active ? " active" : "") + '" onclick="UI.activateIptvBarPill(' + i + ');">' + this.esc(d.label) + '</span>';
        }
        this.setHtml("iptvMetaBar", html);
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

    activateIptvBarPill: function(idx) {
        var defs = this.iptvBarItems();
        if (idx < 0 || idx >= defs.length) return;
        this.app.barIdx = idx;
        var id = defs[idx].id;
        if (id.indexOf("type:") === 0) {
            Main.iptvMediaType = id.substring(5);
        } else if (id === "qual" && Main.iptvQualities) {
            Main.iptvQualIdx = (Main.iptvQualIdx + 1) % Main.iptvQualities.length;
        } else if (id === "audio" && Main.cycleIptvAudio) {
            var order = ["", "dub", "leg"];
            var ai = order.indexOf(Main.iptvAudio || "");
            Main.iptvAudio = order[(ai + 1) % order.length];
        } else if (id === "nohevc") {
            Main.iptvNoHevc = !Main.iptvNoHevc;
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

    appRowCardHtml: function(it, id, last, rowIdx, itemIdx) {
        var cls = "mc-card" + (last ? " last" : "");
        if (it.isSeeAll || it.isMoreCats) {
            var saClick = ' onclick="UI.activateAppRowCard(' + rowIdx + ',' + itemIdx + ');"';
            var saTitle = it.isMoreCats ? "Ver mais categorias" : "Ver mais";
            var saSub = it.isMoreCats ? (it.remaining + " restantes") : (it.title || "Abrir");
            return '<div id="' + id + '" class="' + cls + ' mc-card-seeall"' + saClick + '>' +
                '<div class="mc-card-iconbg"></div><div class="mc-card-icon">' + this.ic("grid") + '</div>' +
                '<div class="mc-card-text"><div class="mc-card-title">' + saTitle + '</div>' +
                '<div class="mc-card-sub">' + this.esc(saSub) + '</div></div></div>';
        }
        var img = it.thumb ? (' style="background-image:url(&quot;' + this.esc(it.thumb) + '&quot;);"') : "";
        var badge = it.isShow ? '<span class="mc-card-badge vod">SÉRIE</span>' : '<span class="mc-card-badge ' + (it.isVod ? 'vod' : 'live') + '">' + (it.isVod ? 'SOB DEMANDA' : 'AO VIVO') + '</span>';
        var title = it.title || "Sem título";
        var sub = it.nowProgram || it.sub || "";
        var click = ' onclick="UI.activateAppRowCard(' + rowIdx + ',' + itemIdx + ');"';
        if (it.thumb || it.fallbackThumb) {
            var mediaHtml = '<div class="mc-card-iconbg"></div>';
            if (it.fallbackThumb && it.fallbackThumb !== it.thumb) {
                mediaHtml += '<div class="mc-card-img" style="background-image:url(&quot;' + this.esc(it.fallbackThumb) + '&quot;);"></div>';
            }
            if (it.thumb) {
                mediaHtml += '<div class="mc-card-img"' + img + '></div>';
            }
            mediaHtml += '<div class="mc-card-shade"></div>';
            return '<div id="' + id + '" class="' + cls + '"' + click + '>' + mediaHtml +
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
        var total = items.length;
        var max = Math.min(total, 4);
        var html = "";
        for (var i = 0; i < max; i++) {
            html += this.appRowCardHtml(items[i], "appRowCard-" + rowIdx + "-" + i, (i === max - 1), rowIdx, i);
        }
        return html;
    },

    renderAppRows: function() {
        var wrap = document.getElementById("appRows");
        if (!wrap) return;
        var rows = this.app.rows || [];
        if (!rows.length) {
            var emptyTxt = "Nenhuma categoria. Adicione listas M3U.";
            if (this.app.catFilterLoading) emptyTxt = "Carregando categorias filtradas...";
            else if (!Main.iptvCategories || Main.iptvCategories.length <= 1) emptyTxt = "Carregando categorias...";
            else if (this.hasIptvFilterQuery()) emptyTxt = "Nenhuma categoria encontrada para os filtros selecionados.";
            wrap.innerHTML = '<div class="mc-row-loading" style="height:120px;line-height:120px;">' + emptyTxt + '</div>';
            return;
        }
        var html = "";
        for (var i = 0; i < rows.length; i++) {
            var row = rows[i];
            var meta = row.loaded ? (row.total ? (row.total + " " + (row.unit || "canais")) : "") : "";
            html += '<section class="mc-hrow" id="appRowSec-' + i + '">' +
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
                            var s = raw[i] || {};
                            var title = s.title || "";
                            if (!title) continue;
                            var count = parseInt(s.count, 10) || 0;
                            var logo = s.logo || "";
                            shows.push({
                                id: "show:" + title,
                                title: title,
                                sub: count + (count === 1 ? " episódio" : " episódios"),
                                isShow: true,
                                showKey: title,
                                source: "iptv",
                                kind: "direct_ts",
                                thumb: logo ? (/^https?:\/\//i.test(logo) ? logo : ((window.Main && Main.withSessionUrl) ? Main.withSessionUrl(PROXY_URL + logo) : (PROXY_URL + logo))) : "",
                                fallbackThumb: ""
                            });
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
                    .concat(shows.slice(0, 3));
                self.dedupeAppRows();
                curIdx = self.app.rows ? self.app.rows.indexOf(row) : curIdx;
                if (curIdx === -1) return;
                self.renderAppRow(curIdx);
                if (self.focusArea === "appRows" && self.app.rowIdx === curIdx) self.refreshFocus();
            });
            return;
        }
        var url = PROXY_URL + "/api/iptv/channels?compact=1&limit=3&_t=" + new Date().getTime() + filterQs;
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
                .concat(chans.slice(0, 3));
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
        var total = row.items.length;
        var maxOffset = Math.max(0, total - 4);
        var next = (row.offset || 0) + dir * 4;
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
                var off = row.offset || 0;
                if (this.app.rowCardIdx < off) row.offset = this.app.rowCardIdx;
                if (this.app.rowCardIdx > off + 3) row.offset = this.app.rowCardIdx - 3;
                if (row.offset > Math.max(0, row.items.length - 4)) row.offset = Math.max(0, row.items.length - 4);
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
        var rows = this.app.rows || [];
        var viewH = (this.app.tab === 1 && this.app.iptvView !== "cat") ? 438 : 476;
        var contentH = rows.length * 148 + 26;
        var max = Math.max(0, contentH - viewH);
        var scroll = (this.focusArea === "appRows") ? (this.app.rowIdx * 148) : 0;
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
    },

    updateAppGridScroll: function() {
        var el = document.getElementById("appGridScroll");
        if (!el) return;
        var items = this.app.items || [];
        var rowH = 118;
        var cols = 4;
        var totalRows = Math.ceil(items.length / cols);
        var contentH = totalRows * rowH + 40;
        var max = Math.max(0, contentH - 476);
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
        this.app.catToken = (parseInt(this.app.catToken, 10) || 0) + 1;
        this.app.prevItems = Main.items || [];
        this.app.prevCardIdx = Main.cardIdx || 0;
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
        this.app.cardIdx = 0;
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
        this.renderApp(true);
        if (this.categoryCount(catName) === 0) return;
        if (this.app.catIsSeries) this.loadSeriesShows();
        else this.loadMoreCategory(true);
    },

    closeCategory: function() {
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
        if (this.app.tab === 1 && this.app.iptvView === "cat") { this.closeCategory(); return; }
        this.openHome();
    },

    loadMoreCategory: function(reset, done) {
        if (this.app.catLoading) return;
        var self = this;
        var token = parseInt(this.app.catToken, 10) || 0;
        var offset = reset ? 0 : this.app.catOffset;
        this.app.catLoading = true;
        if (reset) { this.app.catItems = []; this.app.catOffset = 0; this.renderCategoryGrid(); }
        var filterQs = (window.Main && Main.buildIptvFilterQuery) ? Main.buildIptvFilterQuery({ skipType: true }) : "";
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
        var filterQs = (window.Main && Main.buildIptvFilterQuery) ? Main.buildIptvFilterQuery({ skipType: true }) : "";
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
                        var s = raw[i] || {};
                        var title = s.title || "";
                        if (!title) continue;
                        var count = parseInt(s.count, 10) || 0;
                        var logo = s.logo || "";
                        shows.push({
                            id: "show:" + title,
                            title: title,
                            count: count,
                            isShow: true,
                            sub: count + (count === 1 ? " episódio" : " episódios"),
                            thumb: logo ? (/^https?:\/\//i.test(logo) ? logo : ((window.Main && Main.withSessionUrl) ? Main.withSessionUrl(PROXY_URL + logo) : (PROXY_URL + logo))) : "",
                            fallbackThumb: ""
                        });
                    }
                    self.app.catShows = shows;
                } catch (e) { self.app.catShows = []; }
            }
            self.renderCategoryGrid();
            self.updateCategoryScroll();
            if (self.focusArea === "catGrid") self.refreshFocus();
        });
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
        this.app.catShowTitle = show.title;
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
        this.renderCategoryGrid();
        this.updateCategoryScroll();
        this.refreshFocus();
        this.loadShowEpisodes(show.title);
    },

    loadShowEpisodes: function(title, offset) {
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
            this.app.catLoading = true;
        } else {
            this.app.catEpsLoading = true;
        }
        var filterQs = (window.Main && Main.buildIptvFilterQuery) ? Main.buildIptvFilterQuery({ skipType: true }) : "";
        var url = PROXY_URL + "/api/iptv/channels?compact=1&limit=500&offset=" + start + "&_t=" + new Date().getTime() + filterQs;
        if (this.app.catName) url += "&cat=" + encodeURIComponent(this.app.catName);
        url += "&q=" + encodeURIComponent(title || "");
        Main.xhrGet(url, function(st, txt) {
            if (token !== (parseInt(self.app.catToken, 10) || 0)) return;
            if (self.app.catSubView !== "episodes" || self.app.catShowTitle !== title) return;
            self.app.catLoading = false;
            self.app.catEpsLoading = false;
            if (st !== 200) {
                self.renderCategoryGrid();
                return;
            }
            try {
                var d = JSON.parse(txt) || {};
                var batch = Main.mapIptvArray(d.channels || []);
                var raw = batch.length;
                var episodes = first ? [] : (self.app.catEpisodes || []);
                for (var i = 0; i < batch.length; i++) {
                    if (self.seriesShowKey(batch[i].title || "") !== title) continue;
                    episodes.push(batch[i]);
                }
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
                if (first) self.app.catEpisodes = [];
            }
            self.renderCategoryGrid();
            self.updateCategoryScroll();
            self.refreshFocus();
        });
    },

    closeSeriesShow: function() {
        this.app.catSubView = "";
        this.app.catEpisodes = [];
        this.app.catEpsTotal = 0;
        this.app.catEpsOffset = 0;
        this.app.catEpLimit = 100;
        this.app.catEpsHasMore = false;
        this.app.catEpsLoading = false;
        this.app.catLoading = false;
        this.app.cardIdx = 0;
        this.renderCategoryGrid();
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
        var showMode = this.app.catIsSeries && this.app.catSubView !== "episodes";
        var items = this.visibleCatItems();
        var totalShows = showMode
            ? (this.app.catShows || []).length
            : (this.app.catSubView === "episodes"
                ? (parseInt(this.app.catEpsTotal, 10) || items.length)
                : items.length);
        var headTitle = showMode
            ? this.app.catTitle
            : (this.app.catSubView === "episodes"
                ? ("Séries • " + (this.app.catShowTitle || ""))
                : this.app.catTitle);
        var backLabel = (this.app.catSubView === "episodes") ? "Todas as séries" : "Voltar";
        var html = '<div class="mc-sec-head" style="margin:0 0 8px 0;">' +
            '<span id="catBackBtn" onclick="UI.catBackAction();">' + backLabel + '</span>' +
            '<span id="catSearchBtn" onclick="UI.openCategorySearch();">Buscar</span>' +
            '<span class="mc-sec-meta">' + this.esc(headTitle || "") + (totalShows ? " (" + totalShows + ")" : "") + '</span></div>';
        if (!items.length) {
            var emptyMsg = "Nenhum canal nesta categoria.";
            if (this.app.catLoading) {
                emptyMsg = showMode ? "Carregando séries..." : "Carregando episódios...";
            } else if (this.app.catSubView === "episodes") {
                emptyMsg = "Nenhum episódio encontrado.";
            } else if (this.categoryCount(this.app.catName) === 0) {
                emptyMsg = this.isAdminUser()
                    ? "Servidores desta categoria estão fora do ar no momento. Aguarde a rechecagem ou gerencie as listas em /admin."
                    : "Canais desta categoria estão temporariamente indisponíveis no momento.";
            }
            grid.innerHTML = html + '<div class="mc-row-loading">' + this.esc(emptyMsg) + '</div>';
            return;
        }
        var cols = 4;
        for (var i = 0; i < items.length; i += cols) {
            html += '<div class="mc-grid-row">';
            var rowEnd = Math.min(i + cols, items.length);
            for (var j = i; j < rowEnd; j++) {
                html += this.catGridCardHtml(items[j], j, (j === rowEnd - 1));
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
    },

    catGridCardHtml: function(it, idx, last) {
        var cls = "mc-card" + (last ? " last" : "");
        var img = it.thumb ? (' style="background-image:url(&quot;' + this.esc(it.thumb) + '&quot;);"') : "";
        var badge = it.isShow ? '<span class="mc-card-badge vod">SÉRIE</span>' : '<span class="mc-card-badge ' + (it.isVod ? 'vod' : 'live') + '">' + (it.isVod ? 'SOB DEMANDA' : 'AO VIVO') + '</span>';
        var title = it.title || "Sem título";
        var sub = it.nowProgram || it.sub || "";
        var click = ' onclick="UI.catGridActivate(' + idx + ');"';
        if (it.thumb || it.fallbackThumb) {
            var mediaHtml = '<div class="mc-card-iconbg"></div>';
            if (it.fallbackThumb && it.fallbackThumb !== it.thumb) {
                mediaHtml += '<div class="mc-card-img" style="background-image:url(&quot;' + this.esc(it.fallbackThumb) + '&quot;);"></div>';
            }
            if (it.thumb) {
                mediaHtml += '<div class="mc-card-img"' + img + '></div>';
            }
            mediaHtml += '<div class="mc-card-shade"></div>';
            return '<div id="catGridCard-' + idx + '" class="' + cls + '"' + click + '>' + mediaHtml +
                badge + '<div class="mc-card-text"><div class="mc-card-title">' + this.esc(title) + '</div>' +
                '<div class="mc-card-sub">' + this.esc(sub) + '</div></div></div>';
        }
        return '<div id="catGridCard-' + idx + '" class="' + cls + ' mc-card-textonly"' + click + '>' +
            '<div class="mc-card-iconbg"></div><div class="mc-card-icon">' + this.ic("tv") + '</div>' +
            badge + '<div class="mc-card-text"><div class="mc-card-title">' + this.esc(title) + '</div>' +
            '<div class="mc-card-sub">' + this.esc(sub) + '</div></div></div>';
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
    },

    openCategorySearch: function() {
        this.openSearch();
    },

    updateCategoryScroll: function() {
        var el = document.getElementById("appGridScroll");
        if (!el) return;
        var items = this.visibleCatItems();
        var rowH = 118;
        var cols = 4;
        var totalRows = Math.ceil(items.length / cols);
        var headerH = 30;
        var contentH = headerH + totalRows * rowH + 40;
        var max = Math.max(0, contentH - 476);
        var focusedRow = Math.floor(this.app.cardIdx / cols);
        var scroll = (this.focusArea === "catGrid") ? (headerH + focusedRow * rowH - 60) : 0;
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
        if (!this.isAdminUser()) {
            var htmlFam = this.panelHead("Preferências de Reprodução", "Qualidade padrão, áudio, codec e estabilidade", this.ic("refresh") + "Atualizar", "cfgAct-refreshIptv");
            htmlFam += '<div class="mc-cfg-grid">' +
                this.tile("Qualidade preferida", "Filtro ao abrir IPTV", qualLabel, "blue") +
                this.tile("Áudio / Legenda", "Preferência de idioma", audioLabel, "blue", true) +
                this.tile("Codec HEVC (H.265)", "Compatibilidade TV", noHevc ? "Ocultar H.265" : "Permitir todos", noHevc ? "green" : "") +
                this.tile("Canais lentos", "Evitar links instáveis", hideUnst ? "Ocultados" : "Mostrar todos", hideUnst ? "green" : "", true) +
                this.tile("Catálogo ativo", "Canais, filmes e séries", total !== "—" ? this.fmtNum(total) : "—", "blue") +
                this.tile("Favoritos", "Salvos no seu perfil", fav, "green", true) +
                '</div>';
            htmlFam += '<div class="mc-cfg-btnrow">' +
                '<span id="cfgAct-cycleQuality" class="mc-cfg-btn" onclick="UI.settingsActionById(\'cfgAct-cycleQuality\');">Qualidade: ' + this.esc(qualLabel) + '</span>' +
                '<span id="cfgAct-cycleAudio" class="mc-cfg-btn" onclick="UI.settingsActionById(\'cfgAct-cycleAudio\');">Áudio: ' + this.esc(audioLabel) + '</span>' +
                '</div>' +
                '<div class="mc-cfg-btnrow">' +
                '<span id="cfgAct-toggleHevc" class="mc-cfg-btn" onclick="UI.settingsActionById(\'cfgAct-toggleHevc\');">' + (noHevc ? "Permitir H.265" : "Ocultar H.265") + '</span>' +
                '<span id="cfgAct-toggleUnstable" class="mc-cfg-btn" onclick="UI.settingsActionById(\'cfgAct-toggleUnstable\');">' + (hideUnst ? "Mostrar instáveis" : "Ocultar instáveis") + '</span>' +
                '</div>';
            return htmlFam;
        }
        var html = this.panelHead("IPTV & Qualidade", "Reprodução ao vivo, metadados, proxy e guia EPG", this.ic("refresh") + "Atualizar", "cfgAct-refreshIptv");
        var stats = s.stats || {};
        var raw = stats.source_raw_total || 0;
        var chanSub = raw ? ("de " + this.fmtNum(raw) + " entradas brutas") : "Listas M3U ativas";
        var st = this.settings.status || {};
        var hostLabel = st.local_ip ? (st.local_ip + ":" + (st.port || 7833)) : "Proxy conectado";
        html += '<div class="mc-cfg-grid">' +
            this.tile("Canais disponíveis", chanSub, total, "blue") +
            this.tile("Favoritos", "Por tempo assistido", fav, "green", true) +
            this.tile("Qualidade / Áudio", audioLabel + " • " + (noHevc ? "Sem H.265" : "H.265 OK"), qualLabel, "blue") +
            this.tile("Canais instáveis", "Filtro automático", hideUnst ? "Ocultados" : "Visíveis", hideUnst ? "green" : "", true) +
            this.tile("Proxy de mídia", hostLabel, this.proxyReady ? "ATIVADO" : "OFFLINE", this.proxyReady ? "green" : "red") +
            this.tile("Guia EPG", "Now / Next por canal", (s.epg && s.epg.channels_cached) ? (s.epg.channels_cached + " canais") : "Automático", "green", true) +
            '</div>';
        html += '<div class="mc-cfg-btnrow">' +
            '<span id="cfgAct-cycleQuality" class="mc-cfg-btn" onclick="UI.settingsActionById(\'cfgAct-cycleQuality\');">Qualidade: ' + this.esc(qualLabel) + '</span>' +
            '<span id="cfgAct-cycleAudio" class="mc-cfg-btn" onclick="UI.settingsActionById(\'cfgAct-cycleAudio\');">Áudio: ' + this.esc(audioLabel) + '</span>' +
            '<span id="cfgAct-toggleHevc" class="mc-cfg-btn" onclick="UI.settingsActionById(\'cfgAct-toggleHevc\');">' + (noHevc ? "Permitir H.265" : "Ocultar H.265") + '</span>' +
            '</div>' +
            '<div class="mc-cfg-btnrow">' +
            '<span id="cfgAct-toggleUnstable" class="mc-cfg-btn" onclick="UI.settingsActionById(\'cfgAct-toggleUnstable\');">' + (hideUnst ? "Mostrar instáveis" : "Ocultar instáveis") + '</span>' +
            '<span id="cfgAct-sync" class="mc-cfg-btn" onclick="UI.settingsActionById(\'cfgAct-sync\');">Sincronizar listas</span>' +
            '<span id="cfgAct-epg" class="mc-cfg-btn" onclick="UI.settingsActionById(\'cfgAct-epg\');">Atualizar EPG</span>' +
            '</div>';
        return html;
    },

    tile: function(label, sub, val, color, alt) {
        return '<div class="mc-cfg-tile' + (alt ? " alt" : "") + '">' +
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
        html += '<div class="mc-cfg-grid">' +
            this.tile("RAM usada", envLabel + " • " + serverIp, ramLabel, "blue") +
            this.tile("Uptime", "Proxy ativo", up, "green", true) +
            this.tile("Disco livre", "Cache e mídia", (s.disk && s.disk.free_gb ? (s.disk.free_gb + " GB") : "—"), "blue") +
            this.tile("GitHub", "Branch " + (git.branch || "main"), (git.commit ? String(git.commit).substring(0, 7) : "—"), "green", true) +
            '</div>';
        html += '<div class="mc-cfg-row"><span class="mc-status-circle' + (isZenfone ? "" : " off") + '"></span><span class="mc-cfg-row-title">Servidor</span><span class="mc-cfg-row-sub">' + this.esc(envLabel) + '</span><span class="mc-cfg-row-right ' + (isZenfone ? "green" : "red") + '">' + this.esc(serverAddr) + '</span></div>';
        html += '<div class="mc-cfg-row"><span class="mc-status-circle' + (s.processes.proxy && s.processes.proxy.running ? "" : " off") + '"></span><span class="mc-cfg-row-title">Proxy HLS</span><span class="mc-cfg-row-sub">porta ' + this.esc(String(s.port || 7833)) + '</span><span class="mc-cfg-row-right ' + (s.processes.proxy && s.processes.proxy.running ? "green" : "red") + '">' + (s.processes.proxy && s.processes.proxy.running ? "ATIVO" : "PARADO") + '</span></div>';
        html += '<div class="mc-cfg-row"><span class="mc-status-circle' + (s.processes.reviewer && s.processes.reviewer.running ? "" : " off") + '"></span><span class="mc-cfg-row-title">Slow Reviewer</span><span class="mc-cfg-row-sub">revisão de canais lentos</span><span class="mc-cfg-row-right ' + (s.processes.reviewer && s.processes.reviewer.running ? "green" : "") + '">' + (s.processes.reviewer && s.processes.reviewer.running ? "RODANDO" : "PARADO") + '</span></div>';
        html += '<div class="mc-cfg-row"><span class="mc-status-circle' + (s.processes.sshd && s.processes.sshd.running ? "" : " off") + '"></span><span class="mc-cfg-row-title">SSH Termux</span><span class="mc-cfg-row-sub">acesso remoto</span><span class="mc-cfg-row-right ' + (s.processes.sshd && s.processes.sshd.running ? "green" : "") + '">' + (s.processes.sshd && s.processes.sshd.running ? "ATIVO" : "PARADO") + '</span></div>';
        html += '<div class="mc-cfg-btnrow">' +
            '<span id="cfgAct-gitPull" class="mc-cfg-btn" onclick="UI.settingsActionById(\'cfgAct-gitPull\');">Baixar atualização</span>' +
            '<span id="cfgAct-restart" class="mc-cfg-btn" onclick="UI.settingsActionById(\'cfgAct-restart\');">Reiniciar proxy</span>' +
            '<span id="cfgAct-reviewer" class="mc-cfg-btn" onclick="UI.settingsActionById(\'cfgAct-reviewer\');">' + (s.processes.reviewer && s.processes.reviewer.running ? "Parar reviewer" : "Iniciar reviewer") + '</span>' +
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
        if (id === "cfgAct-refreshServer") { this.loadSettingsStatus(); this.renderSettingsPanel(); return; }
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
        Main.xhrGet(PROXY_URL + "/api/iptv/channels?limit=1&_t=" + new Date().getTime(), function(st, txt) {
            if (st !== 200) return;
            try {
                var d = JSON.parse(txt) || {};
                self.settings.iptv = d;
                self.settings.sources = d.sources || [];
                if (self.screen === "settings") self.renderSettingsTabs();
                if (self.screen === "settings" && self.settings.tab === "iptv") self.renderSettingsPanel();
                if (self.screen === "settings" && self.settings.tab === "listas") self.renderSettingsPanel();
            } catch (e) {}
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
        if (tvKey) return;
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
        if (!tvKey) this.focusSearchInput();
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
        if (!tvKey) setTimeout(function() { if (self.screen === "search") self.focusSearchInput(); }, 30);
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
            this.focusArea = "cards";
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

    searchIptvQueryUrl: function(q) {
        var f = this.search.filter || "all";
        var typeParam = (f.indexOf("iptv:") === 0) ? f.substring(5) : "";
        var metaQs = (window.Main && Main.buildIptvFilterQuery)
            ? Main.buildIptvFilterQuery({
                type: typeParam,
                qual: this.search.metaQual || "Todas",
                audio: this.search.metaAudio || "",
                noHevc: !!this.search.metaNoHevc
            })
            : "";
        return PROXY_URL + "/api/iptv/channels?compact=1&limit=60&q=" + encodeURIComponent(q) + metaQs + "&_t=" + new Date().getTime();
    },

    parseSearchIptvPayload: function(txt) {
        var list = [], total = 0, hasMore = false;
        try {
            var d = JSON.parse(txt) || {};
            var items = Main.mapIptvArray(d.channels || []);
            for (var i = 0; i < items.length; i++) {
                var ipThumb = items[i].id ? ((window.Main && Main.withSessionUrl) ? Main.withSessionUrl(PROXY_URL + "/api/iptv/thumb/" + items[i].id) : (PROXY_URL + "/api/iptv/thumb/" + items[i].id)) : (items[i].thumb || "");
                list.push({ type: "IPTV", cls: "live", icon: "tv", title: items[i].title, sub: items[i].sub || items[i].group || "", thumb: ipThumb, item: items[i] });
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
        var h = !!this.search.metaNoHevc;
        var defs = [
            { id: "qual", label: "Qualidade: " + (q || "Todas"), active: q !== "" },
            { id: "audio", label: "Áudio: " + this.iptvAudioLabel(a), active: a !== "" },
            { id: "nohevc", label: h ? "Sem H.265 ✓" : "Sem H.265", active: h }
        ];
        if (q || a || h) defs.push({ id: "clear", label: "Limpar filtros", active: false });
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

    updateSearchScroll: function() {
        var scrollEl = document.getElementById("searchResultsScroll");
        if (!scrollEl) return;
        var n = (this.search.results || []).length;
        var totalRows = n > 0 ? Math.ceil(n / 3) : 0;
        var contentH = totalRows > 0 ? (totalRows * 124 - 16) : 0;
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
        var n = (this.search.results || []).length;
        var totalRows = n > 0 ? Math.ceil(n / 3) : 0;
        var maxScroll = Math.max(0, (totalRows * 124 - 16) - 310);
        if (maxScroll <= 0) return false;
        var nextY = Math.max(0, Math.min(maxScroll, (Number(this.search.scrollY) || 0) + dy * 0.85));
        this.search.scrollY = nextY;
        this.updateSearchScroll();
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
            var img = r.thumb
                ? ('<div class="mc-card-img" style="background-image:url(&quot;' + this.esc(r.thumb) + '&quot;);"></div><div class="mc-card-shade"></div>')
                : ('<div class="mc-card-iconbg"></div><div class="mc-card-icon">' + this.ic(r.icon) + '</div>');
            html += '<div id="searchRes-' + i + '" class="mc-sr-card' + last + '" onclick="UI.playSearchResult(' + i + ');">' +
                img + this.searchBadge(r) +
                '<div class="mc-card-text"><div class="mc-card-title">' + this.esc(r.title) + '</div>' +
                '<div class="mc-card-sub">' + this.esc(r.sub) + '</div></div></div>';
        }
        html += '</div>';
        box.innerHTML = html;
        this.updateSearchScroll();
        this.refreshFocus();
    },

    searchBadge: function(r) {
        var label = "ARQUIVOS", cls = "files";
        if (r.type === "IPTV") {
            var it = r.item || {};
            var mt = it.mediaType || (it.isVod ? "movie" : "live");
            if (mt === "movie") { label = "FILME"; cls = "vod"; }
            else if (mt === "series") { label = "SÉRIE"; cls = "vod"; }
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
        this.playItem(r.item, "search");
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
            if (a === "homeHero") this.addFocus("homeHeroBtn");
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
            else if (a === "iptvBar") this.addFocus("iptvBarPill-" + (this.app.barIdx || 0));
            else if (a === "pills") this.addFocus("appPill-" + this.app.pillIdx);
            else if (a === "cards") this.addFocus("appCard-" + (this.app.cardIdx - this.app.cardOffset));
            else if (a === "grid") this.addFocus("appGridCard-" + this.app.cardIdx);
            else if (a === "catGrid") this.addFocus("catGridCard-" + this.app.cardIdx);
            else if (a === "catHead") this.addFocus(this.app.catHeadIdx ? "catSearchBtn" : "catBackBtn");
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
        var isReturn = ((tvKey && code === KEY_RETURN) || (!isPrintableKey && code === 88) || code === 10009 || (!tvKey && code === 27));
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

        if (window.Main && Main.view === "player") return this._origOnKeyDown.call(Main, e);
        if (window.Main && Main.kbOpen) return this._origOnKeyDown.call(Main, e);

        if (this.screen === "access" || (window.Main && Main.authGateActive)) {
            return this.handleAccessKey(e, isLeft, isRight, isUp, isDown, isEnter, isReturn, isExit, isPrintableKey);
        }
        if (this.screen === "home") return this.handleHomeKey(isLeft, isRight, isUp, isDown, isEnter, isReturn, isChUp, isChDown, isExit, isRed, isBlue);
        if (this.screen === "app") return this.handleAppKey(isLeft, isRight, isUp, isDown, isEnter, isReturn, isChUp, isChDown, isExit, isRed, isGreen, isYellow, isBlue);
        if (this.screen === "settings") return this.handleSettingsKey(isLeft, isRight, isUp, isDown, isEnter, isReturn, isExit);
        if (this.screen === "search") return this.handleSearchKey(e, isLeft, isRight, isUp, isDown, isEnter, isReturn, isExit, inSearchInput, isPrintableKey);
        return false;
    },

    handleHomeKey: function(l, r, u, d, enter, ret, chUp, chDown, exit, red, blue) {
        var a = this.focusArea;
        if (ret || exit) {
            if (exit && widgetAPI && widgetAPI.sendExitEvent) widgetAPI.sendExitEvent();
            else if (widgetAPI && widgetAPI.sendReturnEvent) widgetAPI.sendReturnEvent();
            return false;
        }
        if (red && this.proxyReady) { this.loadHome(true); return false; }
        if (blue && Main.pendingUpdate) { Main.applyPendingUpdate(); return false; }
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
            if (u) { this.focusArea = "topbar"; this.topIndex = 0; }
            else if (d) { this.focusArea = "homeRail"; }
            else if (enter) this.activateHomeHero();
            this.updateHomeScroll();
            this.refreshFocus(); return false;
        }
        if (a === "homeRail") {
            var rows = this.home.rows || [];
            var row = rows[this.home.rowIdx];
            if (!row) { this.focusArea = "homeHero"; this.refreshFocus(); return false; }
            var total = (row.items || []).length;
            if (l) {
                if (this.home.cardIdx > 0) this.home.cardIdx--;
            } else if (r) {
                if (this.home.cardIdx < total - 1) {
                    this.home.cardIdx++;
                    if (this.home.cardIdx > (row.offset || 0) + 3) row.offset = this.home.cardIdx - 3;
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
            if (row.offset > Math.max(0, total - 4)) row.offset = Math.max(0, total - 4);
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
            if (green) { Main.cycleQuality(); return false; }
            if (yellow) { Main.toggleHideUnstable(); return false; }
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
        if (blue && Main.pendingUpdate) { Main.applyPendingUpdate(); return false; }
        if (a === "topbar") {
            var ids = this.topIds();
            if (l) this.topIndex = (this.topIndex + ids.length - 1) % ids.length;
            else if (r) this.topIndex = (this.topIndex + 1) % ids.length;
            else if (d) this.focusArea = (this.app.tab === 1) ? (this.app.iptvView === "cat" ? "catGrid" : "iptvBar") : (this.app.tab === 0 ? "grid" : "hero");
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
                if (l) this.app.catHeadIdx = 0;
                else if (r) this.app.catHeadIdx = 1;
                else if (d) { this.focusArea = "catGrid"; this.app.cardIdx = 0; }
                else if (enter) {
                    if (this.app.catHeadIdx) this.openCategorySearch();
                    else this.catBackAction();
                    return false;
                } else if (ret) { this.catBackAction(); return false; }
                this.refreshFocus(); return false;
            }
            if (a === "catGrid") {
                var vis = this.visibleCatItems();
                var cn = vis.length;
                var hasMoreShows = (this.app.catIsSeries && this.app.catSubView !== "episodes" &&
                    (this.app.catShows || []).length > cn);
                var hasMoreEpisodes = (this.app.catSubView === "episodes" &&
                    ((this.app.catEpisodes || []).length > cn || this.app.catEpsHasMore));
                var expanded = false;
                if (l) {
                    if (this.app.cardIdx > 0) this.app.cardIdx--;
                } else if (r) {
                    if (this.app.cardIdx < cn - 1) this.app.cardIdx++;
                } else if (u) {
                    if (this.app.catSubView === "episodes" && this.app.cardIdx < 4) this.closeSeriesShow();
                    else if (this.app.cardIdx >= 4) this.app.cardIdx -= 4;
                    else { this.focusArea = "catHead"; this.app.catHeadIdx = 0; }
                } else if (d) {
                    if (this.app.cardIdx + 4 < cn) this.app.cardIdx += 4;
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
                if (!expanded && hasMoreShows && this.app.cardIdx >= cn - 4) this.showMoreShows();
                else if (!expanded && hasMoreEpisodes && this.app.cardIdx >= cn - 4) this.showMoreEpisodes();
                else if (this.app.cardIdx >= cn - 4 && this.app.catSubView !== "episodes" && this.app.catHasMore && !this.app.catLoading) this.loadMoreCategory(false);
                return false;
            }
            if (a === "iptvBar") {
                var barDefs = this.iptvBarItems();
                var bn = barDefs.length;
                if (l) this.app.barIdx = (this.app.barIdx + bn - 1) % bn;
                else if (r) this.app.barIdx = (this.app.barIdx + 1) % bn;
                else if (u) this.focusArea = "topbar";
                else if (d && (this.app.rows || []).length) { this.focusArea = "appRows"; this.updateAppScroll(); }
                else if (enter) { this.activateIptvBarPill(this.app.barIdx || 0); return false; }
                this.refreshFocus(); return false;
            }
            if (a === "appRows") {
                var rows = this.app.rows || [];
                var row = rows[this.app.rowIdx];
                if (!row) { this.focusArea = "iptvBar"; this.refreshFocus(); return false; }
                var total = (row.items || []).length;
                if (l) {
                    if (this.app.rowCardIdx > 0) this.app.rowCardIdx--;
                } else if (r) {
                    if (this.app.rowCardIdx < total - 1) {
                        this.app.rowCardIdx++;
                        if (this.app.rowCardIdx > (row.offset || 0) + 3) row.offset = this.app.rowCardIdx - 3;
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
                if (row.offset > Math.max(0, total - 4)) row.offset = Math.max(0, total - 4);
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
            if (l) {
                if (this.search.focusIdx > 0) this.search.focusIdx--;
                else this.focusArea = "searchKeyboard";
            }
            else if (r && this.search.focusIdx < n - 1) this.search.focusIdx++;
            else if (u && curRow > 0) this.search.focusIdx -= 3;
            else if (u) this.focusArea = "searchMetaFilters";
            else if (d && curRow < lastRow) this.search.focusIdx = Math.min(n - 1, this.search.focusIdx + 3);
            else if (enter) this.playSearchResult(this.search.focusIdx);
            if (this.focusArea === "searchResults") this.ensureSearchCardVisible(this.search.focusIdx);
            this.refreshFocus(); return false;
        }
        return false;
    },

    openHome: function() {
        if (window.Main && Main.authGateActive) { this.openAccessGate(); return; }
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
            this.startViewerPoll();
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
        if (tvKey) return;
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
            if (typeof widgetAPI !== "undefined" && widgetAPI && widgetAPI.sendExitEvent) {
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
    }
};
