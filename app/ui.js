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
        status: null,
        livePlaying: false,
        liveUrl: ""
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
        loadedAt: 0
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
        results: [],
        all: [],
        focusIdx: 0,
        empty: "Digite no teclado e pressione Buscar.",
        seq: 0,
        loaded: false,
        searchReturn: "home"
    },
    kbPurpose: "search",
    _origOnKeyDown: null,

    /* ---------- boot ---------- */
    onLoad: function() {
        this.overrideMain();
        this.startClock();
        this.setRemoteUrl();
        this.renderHomeApps();
        this.showView("home");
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
        if (Main.proxyOnline) {
            self.onProxyReady(true);
            return;
        }
        if (n > 24) {
            self.onProxyReady(false);
            return;
        }
        setTimeout(function() { self.waitProxy(n + 1); }, 500);
    },

    onProxyReady: function(ok) {
        if (this.proxyReady && ok) return;
        this.proxyReady = !!ok;
        this.setServerStatus(!!ok);
        if (ok) this.startWeather();
        if (!ok) {
            this.stopHomeLive();
            this.home.hero = null;
            this.home.cards = [];
            this.renderHome();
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
        var ids = { home: "homeView", app: "browseView", settings: "settingsView", search: "searchView" };
        for (var k in ids) {
            if (!ids.hasOwnProperty(k)) continue;
            var el = document.getElementById(ids[k]);
            if (el) el.style.display = (k === which) ? "block" : "none";
        }
        this.screen = which;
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
        ["homeWeather", "appWeather", "settingsWeather", "searchWeather"].forEach(function(id) {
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

    setRemoteUrl: function() {
        var url = (typeof PROXY_URL !== "undefined" ? PROXY_URL : "") + "/remote";
        var el = document.getElementById("remoteUrlHint");
        if (el) el.innerHTML = this.esc(url);
        var el2 = document.getElementById("settingsRemoteUrl");
        if (el2) el2.innerHTML = this.esc(url);
    },

    startClock: function() {
        var self = this;
        function tick() {
            var d = new Date();
            var hh = d.getHours(); var mm = d.getMinutes();
            var txt = (hh < 10 ? "0" : "") + hh + ":" + (mm < 10 ? "0" : "") + mm;
            ["homeClock", "appClock", "settingsClock", "searchClock", "osdClock"].forEach(function(id) {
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
                else if (screen === "music") self.openApp(2);
                else if (screen === "files") self.openApp(3);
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
    renderHomeApps: function() {
        var apps = [
            { cls: "mc-app-iptv", icon: "tv", label: "Canais IPTV", tab: 1 },
            { cls: "mc-app-youtube", icon: "youtube", label: "YouTube", tab: 0 },
            { cls: "mc-app-music", icon: "music", label: "Música", tab: 2 },
            { cls: "mc-app-files", icon: "folder", label: "Arquivos PC", tab: 3 }
        ];
        var html = "";
        for (var i = 0; i < apps.length; i++) {
            var a = apps[i];
            html += '<span id="homeApp-' + i + '" class="mc-app-tile ' + a.cls + (i === apps.length - 1 ? ' last' : '') + '" onclick="UI.openApp(' + a.tab + ');">' +
                '<div class="mc-app-icon">' + this.ic(a.icon) + '</div>' +
                '<div class="mc-app-name">' + this.esc(a.label) + '</div></span>';
        }
        this.setHtml("homeApps", html);
    },

    loadHome: function(force) {
        if (!this.proxyReady) return;
        var now = new Date().getTime();
        if (!force && this.home.loaded && (now - this.home.loaded) < 20000) {
            this.renderHome();
            return;
        }
        var self = this;
        var ts = "_t=" + now;
        var pending = 4;
        var favs = [], yts = [], files = [], status = null;
        function done() {
            pending--;
            if (pending > 0) return;
            self.home.favorites = favs;
            self.home.yt = yts;
            self.home.files = files;
            self.home.status = status;
            self.applyHomeData();
        }
        Main.xhrGet(PROXY_URL + "/api/iptv/favorites?limit=8&" + ts, function(st, txt) {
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
        Main.xhrGet(PROXY_URL + "/api/local/list?" + ts, function(st, txt) {
            if (st === 200) {
                try { files = self.mapFiles((JSON.parse(txt) || {}).files || []); } catch (e3) {}
            }
            done();
        });
        Main.xhrGet(PROXY_URL + "/api/system/status?" + ts, function(st, txt) {
            if (st === 200) { try { status = JSON.parse(txt); } catch (e4) {} }
            done();
        });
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
                id: f.cid || "",
                title: f.name || "Canal",
                sub: (f.group || "IPTV") + (f.watch_label ? (" • " + f.watch_label) : ""),
                group: f.group || "IPTV",
                quality: q,
                thumb: f.cid ? (PROXY_URL + "/api/iptv/thumb/" + f.cid) : "",
                nowProgram: f.nowProgram || "",
                nowTimeRange: f.nowTimeRange || "",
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

    applyHomeData: function() {
        var self = this;
        var favItems = this.mapFavs(this.home.favorites || []);
        var last = this.readLastIptv();
        var hero = null;
        if (last) {
            for (var i = 0; i < favItems.length; i++) {
                if ((last.id && favItems[i].id === last.id) || (!last.id && favItems[i].title === last.title)) {
                    hero = favItems[i];
                    break;
                }
            }
            if (!hero && last.streamUrl) hero = last;
        }
        if (!hero && favItems.length) hero = favItems[0];
        this.home.hero = hero;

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
        this.home.railIdx = 0;
        this.home.railOffset = 0;
        this.home.loaded = new Date().getTime();
        this.renderHome();
        if (!hero && this.proxyReady) this.fetchFallbackHero();
    },

    fetchFallbackHero: function() {
        var self = this;
        if (this.home.hero || this._heroFetching) return;
        this._heroFetching = true;
        Main.xhrGet(PROXY_URL + "/api/iptv/channels?limit=2&_t=" + new Date().getTime(), function(st, txt) {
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
                if (o.streamUrl && o.streamUrl.indexOf("http") !== 0) o.streamUrl = PROXY_URL + o.streamUrl;
                return o;
            }
        } catch (e2) {}
        return null;
    },

    rememberIptv: function(it) {
        if (!it || it.kind !== "direct_ts" || it.source === "files") return;
        var data = {
            id: it.id || "",
            title: it.title || "",
            sub: it.sub || "",
            group: it.group || "",
            quality: it.quality || "",
            thumb: it.thumb || "",
            nowProgram: it.nowProgram || "",
            nowTimeRange: it.nowTimeRange || "",
            streamUrl: it.streamUrl || ""
        };
        try { writePrefKey("meutv_last_iptv", JSON.stringify(data)); } catch (e) {}
        this.home.hero = data;
    },

    renderHome: function() {
        this.renderHomeFeatured();
        this.renderHomeRail();
        var meta = document.getElementById("homeRailMeta");
        if (meta) meta.innerHTML = this.esc(this.home.cards.length ? "Favoritos + recentes" : "");
        this.renderHomeApps();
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
            if (isIptv) { badge.className = "mc-badge-live"; badge.innerHTML = "AO VIVO"; }
            else if (isYt) { badge.className = "mc-badge-live mc-badge-yt"; badge.innerHTML = "YOUTUBE"; }
            else if (isFiles) { badge.className = "mc-badge-live mc-badge-blue"; badge.innerHTML = "ARQUIVO"; }
            else { badge.className = "mc-badge-live mc-badge-yellow"; badge.innerHTML = "MÚSICA"; }
        }

        if (isIptv) {
            if (bg) bg.style.backgroundImage = "none";
            this.startHomeLive();
        } else {
            this.stopHomeLive();
            if (bg) {
                if (hero && hero.thumb) bg.style.backgroundImage = 'url("' + hero.thumb + '")';
                else if (hero) bg.style.backgroundImage = 'radial-gradient(60% 80% at 70% 40%, #1E3A8A 0%, #0B0E14 70%)';
                else bg.style.backgroundImage = 'radial-gradient(70% 90% at 30% 10%, #16243D 0%, #07090D 72%)';
            }
        }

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
                meta = hero.sub || "Música";
                title = hero.title || "Faixa";
                sub = "Toque para ouvir";
                btn = "Tocar";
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
        var vid = document.getElementById("homeLiveVideo");
        if (!vid) return;
        try {
            if (String((window.location && window.location.search) || "").indexOf("nolive=1") !== -1) {
                this.stopHomeLive();
                return;
            }
        } catch (elv) {}
        var isIptv = hero && (hero.kind === "direct_ts") && (hero.source !== "files");
        if (!isIptv || !hero.streamUrl) {
            this.stopHomeLive();
            return;
        }
        if (this.home.livePlaying && this.home.liveUrl === hero.streamUrl) return;
        var playUrl = hero.streamUrl;
        if (typeof IS_WEB_PREVIEW !== "undefined" && IS_WEB_PREVIEW && playUrl.indexOf("fmt=mp4") === -1 && (playUrl.indexOf("/stream.ts") !== -1 || playUrl.indexOf("/cast_stream.ts") !== -1)) {
            playUrl += (playUrl.indexOf("?") === -1 ? "?" : "&") + "fmt=mp4";
        }
        var sep = (playUrl.indexOf("?") === -1) ? "?_t=" : "&_t=";
        var fullUrl = playUrl + sep + (new Date().getTime());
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

    renderHomeRail: function() {
        var rail = document.getElementById("homeRail");
        if (!rail) return;
        var cards = this.home.cards || [];
        if (!cards.length) {
            rail.innerHTML = '<div class="mc-empty">Ainda não há conteúdo recente. Abra YouTube, IPTV ou Arquivos PC.</div>';
            return;
        }
        var max = Math.min(cards.length, this.home.railOffset + 4);
        var html = "";
        for (var i = this.home.railOffset; i < max; i++) {
            html += this.cardHtml(cards[i], i, "home", (i === max - 1));
        }
        rail.innerHTML = html;
        var left = document.getElementById("homeRailLeft");
        var right = document.getElementById("homeRailRight");
        if (left) left.className = "mc-arrow" + (this.home.railOffset <= 0 ? " off" : "");
        if (right) right.className = "mc-arrow" + (this.home.railOffset + 4 >= cards.length ? " off" : "");
    },

    pageHomeRail: function(dir) {
        var cards = this.home.cards || [];
        if (!cards.length) return;
        var next = this.home.railOffset + dir * 4;
        if (next < 0) next = 0;
        if (next >= cards.length) next = Math.max(0, Math.floor((cards.length - 1) / 4) * 4);
        if (next === this.home.railOffset) return;
        this.home.railOffset = next;
        this.home.railIdx = next;
        this.home.hero = cards[next];
        this.renderHomeRail();
        this.renderHomeFeatured();
        this.focusArea = "homeRail";
        this.refreshFocus();
    },

    cardHtml: function(it, idx, where, last) {
        var cls = "mc-card" + (last ? " last" : "");
        var img = it.thumb ? (' style="background-image:url(&quot;' + this.esc(it.thumb) + '&quot;);"') : "";
        var badge = "";
        var iconName = "movie";
        if (it.source === "iptv" || it.kind === "direct_ts" && it.source !== "files") {
            badge = '<span class="mc-card-badge live">AO VIVO</span>';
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
        if (this.home.hero) this.playItem(this.home.hero);
        else if (this.proxyReady) this.openApp(1);
        else { this.proxyReady = false; Main.resolveProxy(true, function(ok) { UI.onProxyReady(ok); }); }
    },

    activateCard: function(where, idx) {
        if (where === "home") {
            var it = this.home.cards[idx];
            if (it) this.playItem(it);
        } else {
            var list = this.app.viewItems || this.app.items || [];
            var it2 = list[idx];
            if (it2) this.playItem(it2);
        }
    },

    /* ---------- APP ---------- */
    openApp: function(tab) {
        this.showView("app");
        this.stopLogs();
        this.stopHomeLive();
        this.settings.active = false;
        this.app.tab = tab;
        Main.activeTab = tab;
        this.app.tab = tab;
        this.setAppHeader(tab);
        this.focusArea = this.app.items.length ? "cards" : "hero";
        this.topIndex = 0;
        var q = "";
        if (tab === 0) q = (Main.tabQueries && Main.tabQueries[0]) ? Main.tabQueries[0] : "";
        if (tab === 2) q = this.app.filter || "";
        if (tab === 3) q = "";
        Main.loadTab(tab, q);
        this.renderApp(true);
    },

    setAppHeader: function(tab) {
        var bad = { 0: ["YOUTUBE", "mc-badge-yt"], 1: ["AO VIVO", ""], 2: ["MÚSICA", "mc-badge-yellow"], 3: ["ARQUIVOS PC", "mc-badge-blue"] };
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
        } else if (tab === 2) {
            hints.innerHTML = '<span><b>SETAS</b> Navegar</span><span><b>OK</b> Tocar</span><span><b>CH+/-</b> Página</span><span class="mc-hint-right">Música</span>';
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
            var old = this.home.cards || [];
            var merged = [];
            var seen = {};
            for (var i = 0; i < old.length; i++) {
                if (old[i].source === "youtube") continue;
                var k = old[i].source + "::" + old[i].title;
                seen[k] = 1; merged.push(old[i]);
            }
            for (var j = 0; j < (list || []).length && merged.length < 8; j++) {
                var kk = "youtube::" + list[j].title;
                if (!seen[kk]) { seen[kk] = 1; merged.push(list[j]); }
            }
            this.home.cards = merged;
            this.renderHomeRail();
        }
    },

    renderApp: function(reset) {
        var tab = this.app.tab;
        var items = this.app.items || [];
        var bg = document.getElementById("appBg");
        var hero = this.app.hero;
        if (!hero && items.length) hero = items[0];
        if (bg) {
            if (hero && hero.thumb && tab !== 2 && tab !== 3) bg.style.backgroundImage = 'url("' + hero.thumb + '")';
            else if (tab === 0) bg.style.backgroundImage = "radial-gradient(70% 90% at 75% 30%, #3F0D0D 0%, #0B0E14 68%)";
            else if (tab === 1) bg.style.backgroundImage = "radial-gradient(70% 90% at 75% 30%, #122A5C 0%, #0B0E14 68%)";
            else if (tab === 2) bg.style.backgroundImage = "radial-gradient(70% 90% at 75% 30%, #3B2F0A 0%, #0B0E14 68%)";
            else bg.style.backgroundImage = "radial-gradient(70% 90% at 75% 30%, #0C3547 0%, #0B0E14 68%)";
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
        } else if (tab === 2) {
            meta = hero.sub || "Música";
            title = hero.title || "Faixa";
            sub = "Toque para ouvir no servidor";
            btn = "Tocar";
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
        } else if (tab === 2) {
            var opts = ["Top Hits Brasil", "Sertanejo", "MPB", "Rock", "Eletrônica"];
            var cur = this.app.filter || "Top Hits Brasil";
            for (var m = 0; m < opts.length; m++) {
                pills.push({ id: opts[m], label: opts[m], cls: "" });
                if (opts[m] === cur) active = m;
            }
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
            } else if (tab === 2) {
                meta.innerHTML = this.esc((this.app.items || []).length + " faixas");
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
        } else if (this.app.tab === 2) {
            this.app.filter = p.id;
            Main.loadTab(2, p.id);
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
        if (tab === 3 && this.app.filter) {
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
            var icon2 = "music";
            var dur2 = it.duration || "";
            return '<div id="' + id + '" class="' + cls + ' mc-card-textonly" onclick="UI.activateCard(\'app\',' + idx + ');">' +
                '<div class="mc-card-iconbg"></div><div class="mc-card-icon">' + this.ic(icon2) + '</div>' +
                '<span class="mc-card-dur">' + this.esc(dur2) + '</span>' +
                '<div class="mc-card-text"><div class="mc-card-title">' + this.esc(it.title || "Faixa") + '</div>' +
                '<div class="mc-card-sub">' + this.esc(it.sub || "") + '</div></div></div>';
        }
        if (tab === 3) {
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
        if (tab === 2) q = this.app.filter || "Top Hits Brasil";
        Main.loadTab(tab, q);
        this.renderApp(true);
    },

    activateAppHero: function() {
        if (this.app.hero) this.playItem(this.app.hero);
        else this.reloadApp();
    },

    playItem: function(it) {
        if (!it) return;
        this.stopHomeLive();
        if (it.kind === "direct_ts" && it.source !== "files") this.rememberIptv(it);
        Main.playItemObj(it);
    },

    /* ---------- SETTINGS ---------- */
    openSettings: function() {
        this.showView("settings");
        this.stopHomeLive();
        this.settings.active = true;
        this.focusArea = "settingsTabs";
        this.settings.tabFocus = this.settings.tabIdx;
        this.setRemoteUrl();
        this.loadSettingsStatus();
        this.loadSettingsIptv(false);
        this.loadSettingsSync();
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
        return [
            { id: "iptv", label: "IPTV & Qualidade", icon: "tv" },
            { id: "listas", label: "Listas & GitHub", icon: "list" },
            { id: "servidor", label: "Servidor Zenfone", icon: "server" },
            { id: "youtube", label: "YouTube", icon: "youtube" },
            { id: "logs", label: "Logs ao Vivo", icon: "terminal" }
        ];
    },

    tabBadge: function(id) {
        if (id === "iptv") {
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
        this.setHtml("settingsPanel", html);
        this.applyPanelFocus();
    },

    panelHead: function(title, sub, action, actionId) {
        var a = action ? ('<span id="' + actionId + '" class="mc-panel-action" onclick="UI.settingsActionById(\'' + actionId + '\');">' + action + '</span>') : "";
        return '<div class="mc-panel-head"><div class="mc-panel-title">' + this.esc(title) + '</div><div class="mc-panel-sub">' + this.esc(sub) + '</div>' + a + '</div>';
    },

    panelIptv: function() {
        var s = this.settings.iptv || {};
        var html = this.panelHead("IPTV & Qualidade", "Reprodução ao vivo, proxy HLS e guia EPG", this.ic("refresh") + "Atualizar", "cfgAct-refreshIptv");
        var total = s.total != null ? s.total : "—";
        var fav = s.favorites_count != null ? s.favorites_count : "—";
        html += '<div class="mc-cfg-grid">' +
            this.tile("Canais disponíveis", "Listas M3U ativas", total, "blue") +
            this.tile("Favoritos", "Por tempo assistido", fav, "green", true) +
            this.tile("Qualidade padrão", "Prioridade ao abrir canal", "1080p FHD", "blue") +
            this.tile("Buffer HLS", "Antitravamento Wi-Fi", "6 segundos", "", true) +
            this.tile("Proxy local", "Zenfone :7833", this.proxyReady ? "ATIVADO" : "OFFLINE", this.proxyReady ? "green" : "red") +
            this.tile("Guia EPG", "Now / Next por canal", (s.epg && s.epg.channels_cached) ? (s.epg.channels_cached + " canais") : "Automático", "green", true) +
            '</div>';
        html += '<div class="mc-cfg-btnrow">' +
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
                html += '<div class="mc-cfg-row"><span class="mc-cfg-row-title">' + this.esc(s.name || "Lista") + '</span>' +
                    '<span class="mc-cfg-row-sub">' + this.esc(this.shortUrl(s.url || "")) + '</span>' +
                    '<span class="mc-cfg-row-right green">ONLINE</span></div>';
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

    panelServidor: function() {
        var s = this.settings.status || {};
        var html = this.panelHead("Servidor Zenfone", "Saúde do host, serviços e ações de manutenção", this.ic("refresh") + "Atualizar", "cfgAct-refreshServer");
        if (!s.processes) {
            html += '<div class="mc-panel-note">Carregando status do servidor...</div>';
            return html;
        }
        var mem = s.memory || {};
        var usedMem = mem.used_mb ? (mem.used_mb + " MB") : "—";
        var up = s.uptime_s ? Math.floor(s.uptime_s / 3600) + "h" : "—";
        var git = s.git || {};
        html += '<div class="mc-cfg-grid">' +
            this.tile("CPU / RAM", "Uso atual do Zenfone", (mem.used_percent ? (mem.used_percent + "%") : usedMem), "blue") +
            this.tile("Uptime", "Proxy ativo", up, "green", true) +
            this.tile("Disco livre", "Cache e mídia", (s.disk && s.disk.free_gb ? (s.disk.free_gb + " GB") : "—"), "blue") +
            this.tile("GitHub", "Branch " + (git.branch || "main"), (git.commit ? String(git.commit).substring(0, 7) : "—"), "green", true) +
            '</div>';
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
        var html = this.panelHead("Logs ao Vivo", "Tail do proxy no Zenfone", this.ic("refresh") + "Atualizar", "cfgAct-refreshLogs");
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
        });
    },

    deleteAction: function(url) {
        var self = this;
        var xhr = new XMLHttpRequest();
        xhr.open("DELETE", PROXY_URL + url, true);
        xhr.timeout = 15000;
        xhr.onreadystatechange = function() {
            if (xhr.readyState === 4) self.toast(xhr.status === 200 ? "Concluído" : "Falha");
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
    openSearch: function() {
        if (this.screen !== "search") this.searchReturn = this.screen;
        this.showView("search");
        this.stopHomeLive();
        this.focusArea = "searchInput";
        this.search.filter = "all";
        this.search.focusIdx = 0;
        this.kbPurpose = "search";
        this.renderSearchFilters();
        this.renderSearchResults();
        this.refreshFocus();
        var inp = document.getElementById("searchInput");
        if (inp) inp.value = this.search.query || "";
    },

    closeSearch: function() {
        this.kbPurpose = "search";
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

    openKeyboardForSearch: function() {
        this.kbPurpose = "search";
        var inp = document.getElementById("searchInput");
        if (inp && inp.value && !Main.kbOpen) Main.kbText = inp.value;
        Main.openKeyboard();
        var t = document.getElementById("kbTitle");
        if (t) t.innerHTML = "BUSCA GLOBAL";
    },

    submitSearch: function() {
        var inp = document.getElementById("searchInput");
        var q = inp ? String(inp.value || "").replace(/^\s+|\s+$/g, "") : "";
        if (this.kbPurpose === "m3u") {
            this.kbPurpose = "search";
            if (q) this.addPlaylistUrl(q);
            return;
        }
        this.search.query = q;
        this.search.filter = "all";
        this.search.focusIdx = 0;
        this.focusArea = "searchResults";
        if (!q) {
            this.search.results = [];
            this.search.all = [];
            this.renderSearchFilters();
            this.renderSearchResults();
            return;
        }
        this.runSearch(q);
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

    runSearch: function(q) {
        var self = this;
        var seq = ++this.search.seq;
        this.search.all = [];
        this.search.results = [];
        this.search.loaded = false;
        this.renderSearchResults("Buscando...");
        var pending = 4;
        function done() { pending--; if (pending === 0 && seq === self.search.seq) { self.search.loaded = true; self.applySearchResults(); } }
        Main.xhrGet(PROXY_URL + "/api/iptv/channels?limit=8&q=" + encodeURIComponent(q) + "&_t=" + new Date().getTime(), function(st, txt) {
            if (seq !== self.search.seq) return;
            if (st === 200) {
                try {
                    var d = JSON.parse(txt) || {};
                    var items = Main.mapIptvArray(d.channels || []);
                    for (var i = 0; i < items.length; i++) self.search.all.push({ type: "IPTV", cls: "live", icon: "tv", title: items[i].title, sub: items[i].sub || items[i].group || "", thumb: items[i].id ? (PROXY_URL + "/api/iptv/thumb/" + items[i].id) : (items[i].thumb || ""), item: items[i] });
                } catch (e) {}
            }
            done();
        });
        Main.xhrGet(PROXY_URL + "/api/youtube/search?limit=6&q=" + encodeURIComponent(q) + "&_t=" + new Date().getTime(), function(st, txt) {
            if (seq !== self.search.seq) return;
            if (st === 200) {
                try {
                    var arr = JSON.parse(txt) || [];
                    var items = Main.mapYtArray(arr, false);
                    for (var i = 0; i < items.length; i++) self.search.all.push({ type: "YouTube", cls: "yt", icon: "youtube", title: items[i].title, sub: items[i].sub || "", thumb: items[i].thumb || "", item: items[i] });
                } catch (e) {}
            }
            done();
        });
        Main.xhrGet(PROXY_URL + "/api/music/search?q=" + encodeURIComponent(q) + "&_t=" + new Date().getTime(), function(st, txt) {
            if (seq !== self.search.seq) return;
            if (st === 200) {
                try {
                    var arr = JSON.parse(txt) || [];
                    for (var i = 0; i < arr.length; i++) {
                        var vid = arr[i].videoId;
                        var tb = arr[i].thumbnail ? Main.safeB64(arr[i].thumbnail) : "";
                        self.search.all.push({
                            type: "Música", cls: "", icon: "music", title: arr[i].title,
                            sub: (arr[i].artist || "Música"),
                            thumb: tb ? (PROXY_URL + "/logo?b64=" + tb) : "",
                            item: { kind: "cast_music", title: arr[i].title, sub: arr[i].artist || "Música", thumb: tb ? (PROXY_URL + "/logo?b64=" + tb) : "", url: "https://music.youtube.com/watch?v=" + vid }
                        });
                    }
                } catch (e) {}
            }
            done();
        });
        Main.xhrGet(PROXY_URL + "/api/local/list?q=" + encodeURIComponent(q) + "&_t=" + new Date().getTime(), function(st, txt) {
            if (seq !== self.search.seq) return;
            if (st === 200) {
                try {
                    var list = (JSON.parse(txt) || {}).files || [];
                    var items = self.mapFiles(list);
                    for (var i = 0; i < items.length; i++) self.search.all.push({ type: "Arquivo", cls: "", icon: "folder", title: items[i].title, sub: items[i].sub || "", thumb: "", item: items[i] });
                } catch (e) {}
            }
            done();
        });
    },

    applySearchResults: function() {
        var all = this.search.all || [];
        var filtered = [];
        for (var i = 0; i < all.length; i++) {
            if (this.search.filter === "all" || all[i].type === this.search.filter || (this.search.filter === "Arquivos" && all[i].type === "Arquivo")) filtered.push(all[i]);
        }
        this.search.results = filtered.slice(0, 6);
        if (this.search.focusIdx >= this.search.results.length) this.search.focusIdx = Math.max(0, this.search.results.length - 1);
        this.renderSearchFilters();
        this.renderSearchResults();
    },

    renderSearchFilters: function() {
        var all = this.search.all || [];
        var counts = { all: all.length, IPTV: 0, YouTube: 0, "Música": 0, "Arquivos": 0 };
        for (var i = 0; i < all.length; i++) {
            if (all[i].type === "Arquivo") counts.Arquivos++;
            else if (counts[all[i].type] != null) counts[all[i].type]++;
        }
        var defs = [
            { id: "all", label: "Todos" + (counts.all ? " (" + counts.all + ")" : "") },
            { id: "IPTV", label: "IPTV" + (counts.IPTV ? " (" + counts.IPTV + ")" : "") },
            { id: "YouTube", label: "YouTube" + (counts.YouTube ? " (" + counts.YouTube + ")" : "") },
            { id: "Música", label: "Música" + (counts["Música"] ? " (" + counts["Música"] + ")" : "") },
            { id: "Arquivos", label: "Arquivos" + (counts.Arquivos ? " (" + counts.Arquivos + ")" : "") }
        ];
        var html = "";
        for (var j = 0; j < defs.length; j++) {
            var d = defs[j];
            html += '<span id="searchPill-' + j + '" class="mc-pill' + (this.search.filter === d.id ? " active" : "") + '" onclick="UI.selectSearchFilter(\'' + d.id + '\');">' + this.esc(d.label) + '</span>';
        }
        this.setHtml("searchFilters", html);
    },

    selectSearchFilter: function(id) {
        this.search.filter = id;
        this.search.focusIdx = 0;
        this.applySearchResults();
        this.focusArea = "searchFilters";
        this.refreshFocus();
    },

    renderSearchResults: function(emptyText) {
        var box = document.getElementById("searchResults");
        if (!box) return;
        if (emptyText) { box.innerHTML = '<div class="mc-search-empty">' + this.esc(emptyText) + '</div>'; return; }
        if (!this.search.results.length) {
            box.innerHTML = '<div class="mc-search-empty">' + this.esc(this.search.query ? ("Nenhum resultado para \"" + this.search.query + "\".") : "Digite no teclado e pressione Buscar.") + '</div>';
            return;
        }
        var html = "";
        for (var i = 0; i < this.search.results.length; i++) {
            var r = this.search.results[i];
            var thumbHtml = r.thumb
                ? ('<div class="mc-sr-thumb" style="background-image:url(&quot;' + this.esc(r.thumb) + '&quot;);"></div>')
                : ('<div class="mc-sr-ic">' + this.ic(r.icon) + '</div>');
            html += '<div id="searchRes-' + i + '" class="mc-sr" onclick="UI.playSearchResult(' + i + ');">' +
                thumbHtml +
                '<div class="mc-sr-title">' + this.esc(r.title) + '</div>' +
                '<div class="mc-sr-sub">' + this.esc(r.sub) + '</div>' +
                '<div class="mc-sr-type ' + r.cls + '">' + this.esc(r.type) + '</div></div>';
        }
        box.innerHTML = html;
        this.refreshFocus();
    },

    playSearchResult: function(idx) {
        var r = this.search.results[idx];
        if (!r) return;
        this.search.query = "";
        this.playItem(r.item);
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
                var ri = this.home.railIdx - this.home.railOffset;
                this.addFocus("homeCard-" + ri);
            } else if (a === "homeApps") this.addFocus("homeApp-" + this.focusIndex);
            return;
        }
        if (this.screen === "app") {
            if (a === "hero") this.addFocus("appHeroBtn");
            else if (a === "pills") this.addFocus("appPill-" + this.app.pillIdx);
            else if (a === "cards") this.addFocus("appCard-" + (this.app.cardIdx - this.app.cardOffset));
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
        if (this.screen === "search") {
            if (a === "searchInput") this.addFocus("searchInput");
            else if (a === "searchGo") this.addFocus("searchInputBtn");
            else if (a === "searchFilters") this.addFocus("searchPill-" + this.searchFilterIndex());
            else if (a === "searchResults") this.addFocus("searchRes-" + this.search.focusIdx);
        }
    },

    searchFilterIndex: function() {
        var defs = ["all", "IPTV", "YouTube", "Música", "Arquivos"];
        for (var i = 0; i < defs.length; i++) if (defs[i] === this.search.filter) return i;
        return 0;
    },

    /* ---------- KEYS ---------- */
    onKeyDown: function(e) {
        var code = e ? e.keyCode : 0;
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

        var isVolUp = (code === 7 || code === 175 || code === 447 || (tvKey && code === tvKey.KEY_VOL_UP));
        var isVolDown = (code === 11 || code === 174 || code === 448 || (tvKey && code === tvKey.KEY_VOL_DOWN));
        var isMute = (code === 449 || code === 173 || code === 27 || (tvKey && code === tvKey.KEY_MUTE));
        if (isVolUp) { Main.adjustVolume(1); return false; }
        if (isVolDown) { Main.adjustVolume(-1); return false; }
        if (isMute) { Main.toggleMute(); return false; }

        if (window.Main && Main.view === "player") return this._origOnKeyDown.call(Main, e);
        if (window.Main && Main.kbOpen) return this._origOnKeyDown.call(Main, e);

        if (this.screen === "home") return this.handleHomeKey(isLeft, isRight, isUp, isDown, isEnter, isReturn, isChUp, isChDown, isExit, isRed, isBlue);
        if (this.screen === "app") return this.handleAppKey(isLeft, isRight, isUp, isDown, isEnter, isReturn, isChUp, isChDown, isExit, isRed, isGreen, isYellow, isBlue);
        if (this.screen === "settings") return this.handleSettingsKey(isLeft, isRight, isUp, isDown, isEnter, isReturn, isExit);
        if (this.screen === "search") return this.handleSearchKey(isLeft, isRight, isUp, isDown, isEnter, isReturn, isExit);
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
        if (chUp) { this.pageHomeRail(-1); return false; }
        if (chDown) { this.pageHomeRail(1); return false; }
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
            else if (d) {
                this.focusArea = "homeRail";
                if (this.home.cards && this.home.cards.length) {
                    this.home.hero = this.home.cards[this.home.railIdx] || this.home.cards[0];
                    this.renderHomeFeatured();
                }
            }
            else if (enter) this.activateHomeHero();
            this.refreshFocus(); return false;
        }
        if (a === "homeRail") {
            var cards = this.home.cards || [];
            if (l) { if (this.home.railIdx > 0) this.home.railIdx--; }
            else if (r) { if (this.home.railIdx < cards.length - 1) this.home.railIdx++; }
            else if (u) this.focusArea = "homeHero";
            else if (d) this.focusArea = "homeApps";
            else if (enter) this.activateCard("home", this.home.railIdx);
            if (this.home.railIdx < this.home.railOffset) this.home.railOffset = this.home.railIdx;
            if (this.home.railIdx > this.home.railOffset + 3) this.home.railOffset = this.home.railIdx - 3;
            if (cards[this.home.railIdx] && this.home.hero !== cards[this.home.railIdx]) {
                this.home.hero = cards[this.home.railIdx];
                this.renderHomeFeatured();
            }
            this.renderHomeRail();
            this.refreshFocus(); return false;
        }
        if (a === "homeApps") {
            if (l) this.focusIndex = (this.focusIndex + 3) % 4;
            else if (r) this.focusIndex = (this.focusIndex + 1) % 4;
            else if (u) this.focusArea = "homeRail";
            else if (enter) this.openApp([1, 0, 2, 3][this.focusIndex]);
            this.refreshFocus(); return false;
        }
        return false;
    },

    handleAppKey: function(l, r, u, d, enter, ret, chUp, chDown, exit, red, green, yellow, blue) {
        var a = this.focusArea;
        if (ret || exit) { this.openHome(); return false; }
        if (chUp) { this.pageAppRail(-1); return false; }
        if (chDown) { this.pageAppRail(1); return false; }
        if (this.app.tab === 1) {
            if (red) { Main.toggleIptvFavorites(); this.reloadApp(); return false; }
            if (green) { Main.cycleQuality(); this.reloadApp(); return false; }
            if (yellow) { Main.toggleHideUnstable(); this.reloadApp(); return false; }
        }
        if (blue && Main.pendingUpdate) { Main.applyPendingUpdate(); return false; }
        if (a === "topbar") {
            var ids = this.topIds();
            if (l) this.topIndex = (this.topIndex + ids.length - 1) % ids.length;
            else if (r) this.topIndex = (this.topIndex + 1) % ids.length;
            else if (d) this.focusArea = "hero";
            else if (enter) {
                if (this.topIndex === 0) this.openHome();
                else if (this.topIndex === 1) this.openSearch();
                else this.openSettings();
                return false;
            }
            this.refreshFocus(); return false;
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

    handleSearchKey: function(l, r, u, d, enter, ret, exit) {
        if (ret || exit) { this.closeSearch(); return false; }
        var a = this.focusArea;
        if (a === "topbar") {
            var ids = this.topIds();
            if (l) this.topIndex = (this.topIndex + ids.length - 1) % ids.length;
            else if (r) this.topIndex = (this.topIndex + 1) % ids.length;
            else if (d) this.focusArea = "searchInput";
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
            else if (enter) this.openKeyboardForSearch();
            this.refreshFocus(); return false;
        }
        if (a === "searchFilters") {
            var n = 5;
            if (l) this.search.filter = ["all", "IPTV", "YouTube", "Música", "Arquivos"][(this.searchFilterIndex() + n - 1) % n];
            else if (r) this.search.filter = ["all", "IPTV", "YouTube", "Música", "Arquivos"][(this.searchFilterIndex() + 1) % n];
            else if (u) this.focusArea = "searchInput";
            else if (d) { this.focusArea = "searchResults"; this.search.focusIdx = 0; }
            else if (enter) this.applySearchResults();
            this.applySearchResults();
            this.refreshFocus(); return false;
        }
        if (a === "searchResults") {
            if (u && this.search.focusIdx > 0) this.search.focusIdx--;
            else if (u) this.focusArea = "searchFilters";
            else if (d && this.search.focusIdx < this.search.results.length - 1) this.search.focusIdx++;
            else if (l || r) { this.focusArea = "searchFilters"; }
            else if (enter) this.playSearchResult(this.search.focusIdx);
            this.refreshFocus(); return false;
        }
        return false;
    },

    openHome: function() {
        this.showView("home");
        this.focusArea = "homeHero";
        this.topIndex = 0;
        this.settings.active = false;
        this.stopLogs();
        this.loadHome(false);
        this.refreshFocus();
    },

    restoreAfterPlayer: function() {
        var which = this.screen || "home";
        this.showView(which);
        if (which === "home") this.loadHome(false);
        this.refreshFocus();
    }
};
