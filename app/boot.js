/* MeuTV Boot Loader (Strict ES5 - Zero-Sync OTA + Local Fallback) */
var MEUTV_DEFAULT_PROXY = "http://192.168.100.217:7833";
var MEUTV_LOCAL_VERSION = "local";
var MEUTV_LOCAL_SPRITE_HASH = "";

(function() {
    if (window.MeuTVBoot) return;

    var _orsayPrefsCache = null;

    function loadOrsayPrefs() {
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

    function readPref(key) {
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
            var op = loadOrsayPrefs();
            if (op && Object.prototype.hasOwnProperty.call(op, key) && op[key]) {
                return String(op[key]);
            }
        } catch (e3) {}
        return "";
    }

    function setSplash(msg) {
        var el = document.getElementById("bootSplashMsg");
        if (el && msg) el.innerHTML = String(msg);
    }

    function hideSplash() {
        var sp = document.getElementById("bootSplash");
        if (sp) sp.style.display = "none";
    }

    function fitTizenStage() {
        try {
            if (typeof tizen === "undefined" || !tizen) return;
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
    }

    function xhrText(url, timeoutMs, cb) {
        var xhr = new XMLHttpRequest();
        var done = false;
        var timer = null;
        function finish(st, txt) {
            if (done) return;
            done = true;
            if (timer) { clearTimeout(timer); timer = null; }
            xhr.onreadystatechange = null;
            xhr.ontimeout = null;
            xhr.onerror = null;
            if (st === 0 && xhr.readyState !== 4) {
                try { xhr.abort(); } catch (ea) {}
            }
            cb(st, txt || "");
        }
        try {
            xhr.open("GET", url, true);
            try { xhr.timeout = timeoutMs; } catch (et) {}
            xhr.onreadystatechange = function() {
                if (xhr.readyState === 4) finish(xhr.status || 0, xhr.responseText || "");
            };
            xhr.ontimeout = function() { finish(0, ""); };
            xhr.onerror = function() { finish(0, ""); };
            timer = setTimeout(function() { finish(0, ""); }, timeoutMs + 200);
            xhr.send(null);
        } catch (e) {
            finish(0, "");
        }
    }

    function parsePreviewProxy() {
        try {
            var qs = String((window.location && window.location.search) || "");
            var m = qs.match(/[?&]proxy=([^&]+)/);
            if (m && m[1]) {
                var u = decodeURIComponent(m[1]).replace(/\/+$/, "");
                if (u.indexOf("http") === 0) return u;
            }
        } catch (e) {}
        return "";
    }

    function buildCandidates() {
        var out = [];
        function add(u) {
            var cu = String(u || "").replace(/\/+$/, "");
            if (!cu || cu.indexOf("http") !== 0) return;
            if (out.indexOf(cu) === -1) out.push(cu);
        }
        var p = parsePreviewProxy();
        if (p) {
            add(p);
            return out;
        }
        var saved = readPref("meutv_proxy_url");
        // Always probe the baked widget proxy before any cached/discovered IP so a
        // transient restart never permanently pins a TV widget to another host.
        add(MEUTV_DEFAULT_PROXY);
        add(saved);
        return out;
    }

    function injectCss(href, id, cb) {
        var head = document.getElementsByTagName("head")[0] || document.documentElement;
        var prev = id ? document.getElementById(id) : null;
        if (prev && prev.parentNode) prev.parentNode.removeChild(prev);
        var link = document.createElement("link");
        if (id) link.id = id;
        link.rel = "stylesheet";
        link.type = "text/css";
        link.href = href;
        var done = false;
        var poller = null;
        var capTimer = null;
        function finish() {
            if (done) return;
            done = true;
            if (poller) { clearInterval(poller); poller = null; }
            if (capTimer) { clearTimeout(capTimer); capTimer = null; }
            if (cb) cb();
        }
        link.onload = finish;
        link.onerror = finish;
        head.appendChild(link);
        poller = setInterval(function() {
            try {
                if (link.sheet) finish();
            } catch (e) {}
        }, 25);
        capTimer = setTimeout(finish, 700);
    }

    function removeElById(id) {
        var el = document.getElementById(id);
        if (el && el.parentNode) el.parentNode.removeChild(el);
    }

    function isAssetHttp() {
        try {
            var p = String((window.location && window.location.protocol) || "");
            return p.indexOf("http") === 0;
        } catch (e) {
            return false;
        }
    }

    window.MeuTVBoot = {
        _booted: false,
        _uiStarted: false,
        _otaGuardTimer: null,
        _origRootHtml: "",
        _origSpriteHtml: "",

        startUIOnce: function() {
            if (this._uiStarted) return;
            if (!window.UI || typeof window.UI.onLoad !== "function") return;
            this._uiStarted = true;
            if (this._otaGuardTimer) {
                clearTimeout(this._otaGuardTimer);
                this._otaGuardTimer = null;
            }
            hideSplash();
            window.UI.onLoad();
        },

        onBundleExecuted: function() {
            this.startUIOnce();
        },

        bootLocal: function(sourceTag, matchedVersion) {
            var self = this;
            window.MEUTV_BOOT_SOURCE = sourceTag || "local";
            window.MEUTV_APP_VERSION = matchedVersion || MEUTV_LOCAL_VERSION || "";
            setSplash("Iniciando MeuTV...");
            injectCss("css/style.min.css", "meutvLocalCss", function() {
                var head = document.getElementsByTagName("head")[0] || document.documentElement;
                removeElById("meutvLocalJs");
                var sc = document.createElement("script");
                sc.id = "meutvLocalJs";
                sc.type = "text/javascript";
                sc.charset = "utf-8";
                sc.src = "bundle.min.js";
                sc.onload = function() { self.startUIOnce(); };
                sc.onreadystatechange = function() {
                    if (sc.readyState === "loaded" || sc.readyState === "complete") self.startUIOnce();
                };
                head.appendChild(sc);
            });
        },

        bootRemote: function(proxyUrl, manifest) {
            var self = this;
            var ver = String(manifest.version || "");
            var rootEl = document.getElementById("appRoot");
            var spEl = document.getElementById("appSpriteWrap");
            this._origRootHtml = rootEl ? rootEl.innerHTML : "";
            this._origSpriteHtml = spEl ? spEl.innerHTML : "";

            setSplash("Atualizando MeuTV (" + ver.substring(0, 12) + ")...");

            var needSprite = !!(
                spEl &&
                manifest.sprite_path &&
                manifest.sprite_hash &&
                (!MEUTV_LOCAL_SPRITE_HASH || manifest.sprite_hash !== MEUTV_LOCAL_SPRITE_HASH)
            );
            var bodyUrl = proxyUrl + manifest.body_path + "?v=" + encodeURIComponent(ver);

            function failRollback(reason) {
                removeElById("meutvRemoteJs");
                removeElById("meutvRemoteCss");
                if (rootEl && self._origRootHtml) rootEl.innerHTML = self._origRootHtml;
                if (spEl && self._origSpriteHtml) spEl.innerHTML = self._origSpriteHtml;
                window.MEUTV_BOOT_PROXY = "";
                try { window.Main = undefined; window.UI = undefined; } catch (eu) {}
                self.bootLocal(reason || "local-fallback");
            }

            xhrText(bodyUrl, 2800, function(st, bodyHtml) {
                if (st !== 200 || !bodyHtml || bodyHtml.indexOf('id="homeView"') === -1 || bodyHtml.indexOf('id="playerView"') === -1) {
                    failRollback("local-fallback-body");
                    return;
                }

                function proceedCssAndJs(spriteHtml) {
                    if (spEl && spriteHtml && spriteHtml.indexOf("<symbol") !== -1) {
                        try { spEl.innerHTML = spriteHtml; } catch (es) {}
                    }
                    if (rootEl) rootEl.innerHTML = bodyHtml;

                    window.MEUTV_BOOT_PROXY = proxyUrl;
                    window.MEUTV_APP_VERSION = ver;
                    window.MEUTV_BOOT_SOURCE = "ota";

                    var cssUrl = proxyUrl + manifest.css_path + "?v=" + encodeURIComponent(ver);
                    var jsUrl = proxyUrl + manifest.js_path + "?v=" + encodeURIComponent(ver);

                    injectCss(cssUrl, "meutvRemoteCss", function() {
                        var head = document.getElementsByTagName("head")[0] || document.documentElement;
                        removeElById("meutvRemoteJs");
                        var sc = document.createElement("script");
                        sc.id = "meutvRemoteJs";
                        sc.type = "text/javascript";
                        sc.charset = "utf-8";
                        sc.src = jsUrl;
                        self._otaGuardTimer = setTimeout(function() {
                            if (!self._uiStarted) failRollback("local-fallback-timeout");
                        }, 5000);
                        sc.onload = function() {
                            if (window.UI && window.Main) self.startUIOnce();
                            else failRollback("local-fallback-eval");
                        };
                        sc.onreadystatechange = function() {
                            if (sc.readyState === "loaded" || sc.readyState === "complete") {
                                if (window.UI && window.Main) self.startUIOnce();
                            }
                        };
                        sc.onerror = function() { failRollback("local-fallback-err"); };
                        head.appendChild(sc);
                    });
                }

                if (needSprite) {
                    var sprUrl = proxyUrl + manifest.sprite_path + "?v=" + encodeURIComponent(ver);
                    xhrText(sprUrl, 1800, function(sst, shtml) {
                        proceedCssAndJs((sst === 200) ? shtml : "");
                    });
                } else {
                    proceedCssAndJs("");
                }
            });
        },

        probeManifest: function(candidates, idx) {
            var self = this;
            if (!candidates || idx >= candidates.length) {
                this.bootLocal("local-offline");
                return;
            }
            var cand = candidates[idx];
            xhrText(cand + "/api/app/manifest?_t=" + (new Date().getTime()), 2500, function(st, txt) {
                if (st === 200 && txt) {
                    try {
                        var m = JSON.parse(txt);
                        if (m && m.ok && m.version && m.js_path && m.css_path && m.body_path) {
                            window.MEUTV_BOOT_PROXY = cand;
                            if (MEUTV_LOCAL_VERSION && MEUTV_LOCAL_VERSION !== "local" && String(m.version) === String(MEUTV_LOCAL_VERSION)) {
                                self.bootLocal("local-match", m.version);
                            } else {
                                self.bootRemote(cand, m);
                            }
                            return;
                        }
                    } catch (e) {}
                }
                self.probeManifest(candidates, idx + 1);
            });
        },

        start: function() {
            if (this._booted) return;
            this._booted = true;
            fitTizenStage();
            if (isAssetHttp() && window.UI && typeof window.UI.onLoad === "function") {
                // Web simulator (/tv-app/): app.js & ui.js already loaded from HTTP directly.
                var originUrl = "";
                try {
                    var locOrigin = (window.location && window.location.host) ? (window.location.protocol + "//" + window.location.host) : "";
                    var hasProxyQs = String((window.location && window.location.search) || "").indexOf("proxy=") !== -1;
                    originUrl = (hasProxyQs && window.PROXY_URL ? window.PROXY_URL : (locOrigin || window.PROXY_URL || "")).replace(/\/+$/, "");
                } catch (eo) {}
                if (originUrl) {
                    xhrText(originUrl + "/api/app/version?_t=" + (new Date().getTime()), 1500, function(st, txt) {
                        if (st === 200 && txt) {
                            try {
                                var d = JSON.parse(txt);
                                if (d && d.version) {
                                    window.MEUTV_APP_VERSION = String(d.version);
                                    if (window.Main && !window.Main.knownAppVersion) {
                                        window.Main.knownAppVersion = String(d.version);
                                    }
                                }
                            } catch (e) {}
                        }
                    });
                }
                window.MEUTV_BOOT_SOURCE = "http";
                this.startUIOnce();
                return;
            }
            this.probeManifest(buildCandidates(), 0);
        }
    };
})();
