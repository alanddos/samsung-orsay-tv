"""Regression tests for frontend MSE fMP4 buffering, drain recovery, and buffer display."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
from pathlib import Path
import unittest


def _find_app_root() -> Path:
    for cand in (
        Path(os.environ.get("APP_DIR") or ""),
        Path(__file__).resolve().parents[1] / "app",
        Path(__file__).resolve().parents[2] / "app",
    ):
        if cand.is_dir() and (cand / "app.js").is_file():
            return cand
    raise RuntimeError("app.js directory not found")


def _find_node_bin() -> str:
    node = shutil.which("node")
    if node:
        return node
    playwright_node = "/home/alan/Sophia/venv/lib/python3.12/site-packages/playwright/driver/node"
    if Path(playwright_node).is_file():
        return playwright_node
    return ""


class MsePlayerTest(unittest.TestCase):
    def test_mse_syntax_and_drain_recovery(self):
        node_bin = _find_node_bin()
        self.assertTrue(node_bin, "Node binary is required to run JS VM checks")
        app_root = _find_app_root()

        js_harness = r"""
const fs = require("fs");
const path = require("path");
const vm = require("vm");
const assert = require("assert");

const appRoot = process.argv[1];
for (const fname of ["app.js", "ui.js", "player.js"]) {
    const fpath = path.join(appRoot, fname);
    if (fs.existsSync(fpath)) {
        new vm.Script(fs.readFileSync(fpath, "utf8"), { filename: fpath });
    }
}

const domMap = {};
function mkEl(id) {
    if (!domMap[id]) {
        domMap[id] = { id, innerHTML: "", className: "", style: {} };
    }
    return domMap[id];
}

class FakeMediaSource {
    constructor() {
        this.readyState = "open";
        this.listeners = {};
        this.endCalls = [];
        this.sb = null;
    }
    addEventListener(ev, fn) {
        this.listeners[ev] = this.listeners[ev] || [];
        this.listeners[ev].push(fn);
        if (ev === "sourceopen") {
            setTimeout(fn, 0);
        }
    }
    addSourceBuffer(mime) {
        const sb = {
            mime,
            updating: false,
            listeners: {},
            addEventListener(ev, fn) {
                this.listeners[ev] = this.listeners[ev] || [];
                this.listeners[ev].push(fn);
            },
            removeEventListener(ev, fn) {
                this.listeners[ev] = (this.listeners[ev] || []).filter((f) => f !== fn);
            },
            appendBuffer() {
                this.updating = false;
                for (const fn of (this.listeners.updateend || []).slice()) fn();
            },
            remove() {
                this.updating = false;
                for (const fn of (this.listeners.updateend || []).slice()) fn();
            }
        };
        this.sb = sb;
        return sb;
    }
    endOfStream(reason) {
        this.endCalls.push(reason || "ok");
        this.readyState = "ended";
    }
}
FakeMediaSource.isTypeSupported = () => true;

const storage = {};
const sandbox = {
    window: {
        location: { protocol: "https:", host: "tv.agilsystem.com.br", hostname: "tv.agilsystem.com.br", search: "" },
        MediaSource: FakeMediaSource,
        fetch: null,
        AbortController: function() { this.signal = {}; this.abort = () => {}; },
        addEventListener: () => {}
    },
    document: {
        getElementById: (id) => mkEl(id),
        querySelectorAll: () => [],
        addEventListener: () => {},
        createElement: () => ({ style: {} })
    },
    navigator: { userAgent: "Mozilla/5.0" },
    localStorage: {
        getItem: (k) => (k in storage ? storage[k] : null),
        setItem: (k, v) => { storage[k] = String(v); },
        removeItem: (k) => { delete storage[k]; }
    },
    URL: {
        createObjectURL: () => "blob:mock-mse",
        revokeObjectURL: () => {}
    },
    MediaSource: FakeMediaSource,
    AbortController: function() { this.signal = {}; this.abort = () => {}; },
    Uint8Array,
    XMLHttpRequest: function() { this.open = () => {}; this.send = () => {}; },
    setTimeout,
    clearTimeout,
    setInterval: () => 1,
    clearInterval: () => {},
    console,
    Math,
    Date,
    isFinite,
    String,
    Number,
    Array,
    Object,
    RegExp,
    JSON,
    encodeURIComponent,
    decodeURIComponent
};
sandbox.self = sandbox.window;
sandbox.location = sandbox.window.location;
sandbox.fetch = (...args) => sandbox.window.fetch(...args);

vm.createContext(sandbox);
const src = fs.readFileSync(path.join(appRoot, "app.js"), "utf8");
const uiSrc = fs.readFileSync(path.join(appRoot, "ui.js"), "utf8");
vm.runInContext(src + "\n" + uiSrc + "\nthis.__Main = Main; this.__UI = UI;", sandbox);
const Main = sandbox.__Main;
const UI = sandbox.__UI;

// Build minimal valid ftyp + moov containing avc1/avcC and mp4a so _findMoovEndOffset & _extractFmp4Mime pass.
function buildInitSegment() {
    const avcc = [
        0x61, 0x76, 0x63, 0x43, 0x01, 0x64, 0x00, 0x1f, // avcC + profile/compat/level
        0x00, 0x00, 0x00, 0x04, 0x6d, 0x70, 0x34, 0x61  // + mp4a
    ];
    const moovLen = 8 + avcc.length;
    const ftyp = [0x00, 0x00, 0x00, 0x08, 0x66, 0x74, 0x79, 0x70];
    const moovHdr = [0x00, 0x00, 0x00, moovLen, 0x6d, 0x6f, 0x6f, 0x76];
    return new Uint8Array(ftyp.concat(moovHdr, avcc));
}

function makeFakeVideo(bufRanges, initCur) {
    return {
        currentTime: initCur || 0,
        duration: NaN,
        readyState: 4,
        networkState: 2,
        error: null,
        load: () => {},
        buffered: {
            get length() { return bufRanges.length; },
            start: (i) => bufRanges[i][0],
            end: (i) => bufRanges[i][1]
        }
    };
}

async function runTests() {
    const initBytes = buildInitSegment();

    // 1. Read drop after mimeChecked while 40s remain buffered must NOT emit endOfStream("network")
    //    and must recover cleanly only after playback drains to <= 2.5s.
    {
        const ranges = [[0, 60]];
        const v = makeFakeVideo(ranges, 20);
        const openCalls = [];
        Main.view = "player";
        Main.isPlaying = true;
        Main.isPaused = false;
        Main.hasStartedPlaying = true;
        Main.serverReconnecting = false;
        Main.vodErrorOpen = false;
        Main.mediaDuration = 1430;
        Main.directSeekOffset = 775;
        Main.castMode = false;
        Main.currentStreamUrl = "http://proxy/stream.ts?url=abc&remux=1";
        Main.currentChannelMeta = { type: "series", isVod: true, url: "http://cdn/ep.mp4" };
        Main.videoEl = v;
        Main._mseRecoverPending = false;
        Main.openPlayer = (b, t, u, m, kr, pos) => {
            openCalls.push({ u, kr, pos });
        };

        let readCount = 0;
        sandbox.window.fetch = async () => ({
            ok: true,
            status: 200,
            headers: { get: () => "video/mp4" },
            body: {
                getReader: () => ({
                    cancel: () => {},
                    read: () => {
                        readCount++;
                        if (readCount === 1) return Promise.resolve({ done: false, value: initBytes });
                        if (readCount === 2) return Promise.resolve({ done: false, value: new Uint8Array([1, 2, 3]) });
                        return Promise.reject(new Error("network drop"));
                    }
                })
            }
        });

        let fallbackReason = null;
        Main._loadFmp4MseStream(v, "/stream.ts?url=abc&remux=1", (r) => { fallbackReason = r; }, () => {});
        await new Promise((r) => setTimeout(r, 40));

        assert.strictEqual(fallbackReason, null);
        const sess = Main._mseSession;
        assert.ok(sess, "MSE session stays active while buffered frames remain");
        assert.deepStrictEqual(sess.ms.endCalls, [], "Must NOT call endOfStream(network) while 40s buffered");
        assert.strictEqual(sess.streamDropped, true);
        assert.strictEqual(openCalls.length, 0, "Must NOT wipe/restart player while 40s buffered");

        // Advance time within buffer -> still 10s ahead -> keep playing!
        v.currentTime = 50;
        Main._kickMsePump();
        await new Promise((r) => setTimeout(r, 20));
        assert.strictEqual(openCalls.length, 0, "Still 10s buffered ahead");

        // Advance near drain -> ahead = 2s (<= 2.5s) -> triggers clean recovery at resumePos!
        v.currentTime = 58;
        Main._kickMsePump();
        await new Promise((r) => setTimeout(r, 80));
        assert.strictEqual(openCalls.length, 1, "Must recover once buffer drains <= 2.5s");
        assert.strictEqual(openCalls[0].pos, 775 + 58);
        assert.strictEqual(openCalls[0].kr, true);
    }

    // 2. Pump pauses at maxAhead=70 and resumes at <52; early EOF must NOT call endOfStream(); real near-end EOF MUST.
    {
        const ranges = [[0, 100]];
        const v = makeFakeVideo(ranges, 20); // ahead = 80 (> maxAhead=70)
        Main.view = "player";
        Main.isPlaying = true;
        Main.isPaused = false;
        Main.mediaDuration = 1430;
        Main.directSeekOffset = 0;
        Main.videoEl = v;
        Main._mseRecoverPending = false;
        let rc = 0;
        sandbox.window.fetch = async () => ({
            ok: true,
            status: 200,
            headers: { get: () => "video/mp4" },
            body: {
                getReader: () => ({
                    cancel: () => {},
                    read: () => {
                        rc++;
                        if (rc === 1) return Promise.resolve({ done: false, value: initBytes });
                        return Promise.resolve({ done: true, value: undefined });
                    }
                })
            }
        });
        Main._loadFmp4MseStream(v, "/stream.ts?url=abc&remux=1", () => {}, () => {});
        await new Promise((r) => setTimeout(r, 30));
        assert.strictEqual(Main._mseSession.pausedPump, true, "Pump must pause when ahead > 70");
        assert.strictEqual(Main._mseSession.streamDropped, false, "Must wait while paused above maxAhead");

        // Advance playback so ahead = 50 (< resumeLim=52) -> _kickMsePump resumes and reads early EOF.
        v.currentTime = 50;
        Main._kickMsePump();
        await new Promise((r) => setTimeout(r, 30));
        assert.deepStrictEqual(Main._mseSession.ms.endCalls, [], "Mid-episode EOF must not call endOfStream()");
        assert.strictEqual(Main._mseSession.streamDropped, true);
        Main._teardownMseSession();

        // Near actual EOF -> endOfStream() IS called cleanly.
        const endRanges = [[0, 1425]];
        const vEnd = makeFakeVideo(endRanges, 1410);
        Main.videoEl = vEnd;
        let rc2 = 0;
        sandbox.window.fetch = async () => ({
            ok: true,
            status: 200,
            headers: { get: () => "video/mp4" },
            body: {
                getReader: () => ({
                    cancel: () => {},
                    read: () => {
                        rc2++;
                        if (rc2 === 1) return Promise.resolve({ done: false, value: initBytes });
                        return Promise.resolve({ done: true, value: undefined });
                    }
                })
            }
        });
        Main._loadFmp4MseStream(vEnd, "/stream.ts?url=abc&remux=1", () => {}, () => {});
        await new Promise((r) => setTimeout(r, 30));
        assert.deepStrictEqual(Main._mseSession.ms.endCalls, ["ok"], "Near natural end must call endOfStream()");
        Main._teardownMseSession();
    }

    // 3. updateVodBufferDisplay keeps #osdBuffer visible across <=2.5s initial PTS / fragment gap.
    {
        Main.directSeekOffset = 775;
        Main.mediaDuration = 1430;
        Main.currentChannelMeta = { type: "series", isVod: true };
        Main.isLiveChannel = () => false;
        Main.videoEl = makeFakeVideo([[1.8, 60.0]], 0.0);
        Main._vodBufferSig = null;
        mkEl("osdBuffer").innerHTML = "";
        Main.updateVodBufferDisplay(775.0);
        assert.ok(mkEl("osdBuffer").innerHTML.indexOf("progress-buf-seg") !== -1, "Buffer line must stay visible across 1.8s PTS gap");
    }

    // 4. handleVodPlaybackFailure retries native direct .mp4 once before forcing remux=1.
    {
        const calls = [];
        Main.castMode = false;
        Main.isPlaying = true;
        Main.vodErrorOpen = false;
        Main.hasStartedPlaying = true;
        Main.vodRetryCount = 0;
        Main._triedRemuxFallback = false;
        Main._offloadActive = false;
        Main.currentStreamUrl = "http://proxy/stream.ts?url=http%3A%2F%2Fcdn%2Fep.mp4";
        Main.currentChannelMeta = { type: "series", isVod: true, url: "http://cdn/ep.mp4" };
        Main.isLiveChannel = () => false;
        Main.getVodResumePosition = () => 469;
        Main.saveResumePosition = () => {};
        Main.showLoadingPanel = () => {};
        Main.showOsd = () => {};
        Main.openPlayer = (b, t, u, m, kr, pos) => calls.push({ u, kr, pos });
        Main.reconnectLiveStream = () => calls.push({ u: Main.currentStreamUrl, reconnect: true });

        // First code=3 after 469s -> must NOT switch to remux=1 yet
        Main.handleVodPlaybackFailure("err", 3);
        assert.strictEqual(Main._triedRemuxFallback, false);
        assert.strictEqual(Main.vodRetryCount, 1);

        // Wait or simulate second code=3 -> now falls back to remux=1
        Main.handleVodPlaybackFailure("err", 3);
        assert.strictEqual(Main._triedRemuxFallback, true);
        assert.ok(calls.some((c) => c.u && c.u.indexOf("remux=1") !== -1), "Second failure must switch to remux=1");
    }

    // 5. Web Audio Night Mode allows native direct passthrough on desktop browser instead of forcing 1-conn FFmpeg.
    {
        sandbox.window.AudioContext = function() {};
        Main.procMode = "auto";
        Main.nightMode = true;
        Main.castMode = false;
        assert.strictEqual(Main.canUseClientNightAudio(), true);
        assert.strictEqual(Main.isNightModeActive(), true);
        assert.strictEqual(Main.isServerNightMode(), false);
        assert.strictEqual(
            Main.isDirectBrowserVodStream("/stream.ts?b64=abc&fmt=mp4", { isVod: true, url: "http://cdn/ep.mp4" }),
            true
        );
    }

    // 6. Episode progress tracking (in-progress, completed badge, and Season 2 "Temp 2 Ep 01" sorting).
    {
        assert.deepStrictEqual(Array.from(Main.episodeSortKey("Anime Teste 2ª Temporada Ep 03")), [2, 3]);
        assert.deepStrictEqual(Array.from(Main.episodeSortKey("Anime Teste Season 2 Ep 04")), [2, 4]);
        const epP = Main.parseEpisodeTitle("Anime Teste Temp 2 Ep 03 - Virada");
        assert.strictEqual(epP.season, 2);
        assert.strictEqual(epP.episode, 3);
        assert.strictEqual(Main.parseDurationSeconds("24m"), 1440);

        const ep1 = { id: "ep1-id", isVod: true, mediaType: "series", title: "Vigilantes S01E01", url: "http://cdn/s1e1.mp4", durationSecs: 1400 };
        const ep2 = { id: "ep2-id", isVod: true, mediaType: "series", title: "Vigilantes S02E01", url: "http://cdn/s2e1.mp4" };
        storage["meutv_resume_v1"] = JSON.stringify({
            "id:ep2-id": { p: 710, d: 1420, u: Date.now() }
        });
        storage["meutv_completed_v1"] = JSON.stringify({
            "id:ep1-id": { f: 1, d: 1400, u: Date.now() }
        });

        const prog1 = Main.getItemWatchProgress(ep1, [ep1, ep2]);
        assert.strictEqual(prog1.finished, true);
        assert.strictEqual(prog1.pct, 100);
        assert.strictEqual(prog1.label, "VISTO");

        const prog2 = Main.getItemWatchProgress(ep2, [ep1, ep2]);
        assert.strictEqual(prog2.finished, false);
        assert.strictEqual(prog2.pct, 50);

        // Verify episode progress bar & badge render in ALL 3 card surfaces:
        // (a) Category Episode Grid (UI.catGridCardHtml)
        UI.app.catSubView = "episodes";
        UI.app.catEpisodes = [ep1, ep2];
        const card1 = UI.catGridCardHtml(ep1, 0, false);
        const card2 = UI.catGridCardHtml(ep2, 1, false);
        assert.ok(card1.indexOf("has-prog") !== -1 && card1.indexOf("mc-card-prog-fill done") !== -1 && card1.indexOf("VISTO") !== -1, "Grid card completed bar missing");
        assert.ok(card2.indexOf("has-prog") !== -1 && card2.indexOf("width:50%;") !== -1, "Grid card 50% bar missing");

        // (b) In-player Episode Tray Drawer (Main.renderSideMenu)
        Main.isLiveChannel = () => false;
        Main.isSeriesEpisode = () => true;
        Main.seriesEpisodes = [ep1, ep2];
        Main.currentChannelMeta = ep2;
        Main.traySections = [{ id: "series_eps", label: "Episódios", kind: "series_eps" }];
        Main.traySectionIdx = 0;
        Main.sideMenuIdx = 0;
        Main.renderSideMenu();
        const trayHtml = mkEl("trayCards").innerHTML;
        assert.ok(trayHtml.indexOf("mc-card-prog-fill done") !== -1 && trayHtml.indexOf("width:50%;") !== -1, "In-player tray cards must show progress bars");

        // (c) Search results (UI.renderSearch)
        UI.search.results = [
            { type: "IPTV", title: ep2.title, sub: "Séries", icon: "tv", item: ep2 }
        ];
        UI.search.loading = false;
        UI.screen = "search";
        UI.renderSearchResults();
        assert.ok(mkEl("searchResults").innerHTML.indexOf("width:50%;") !== -1, "Search result card must show progress bar");
    }

    // 7. Ending-credits resume clamping & clean episode advance via playSeriesEpisodeByOffset.
    {
        const epCred = { id: "ep-cred", isVod: true, mediaType: "series", title: "Vigilantes S02E03", url: "http://cdn/s2e3.mp4", streamUrl: "/stream.ts?b64=s2e3" };
        const epMid = { id: "ep-mid", isVod: true, mediaType: "series", title: "Vigilantes S02E04", url: "http://cdn/s2e4.mp4", streamUrl: "/stream.ts?b64=s2e4" };
        const movLong = { id: "mov-2h", isVod: true, mediaType: "movie", title: "Filme Longo 2025", url: "http://cdn/mov2h.mp4" };
        storage["meutv_resume_v1"] = JSON.stringify({
            "id:ep-cred": { p: 1401, d: 1420.2, u: Date.now() },
            "id:ep-mid": { p: 634, d: 1420.1, u: Date.now() },
            "id:mov-2h": { p: 6600, d: 7200, u: Date.now() }
        });
        storage["meutv_completed_v1"] = JSON.stringify({});

        assert.strictEqual(Main.getResumePosition(epCred, epCred.streamUrl), 0, "Ending-credits resume (>=91%/final 115s) must start from 0:00");
        assert.strictEqual(Main.getItemWatchProgress(epCred, [epCred, epMid]).finished, true, "Ending-credits episode must display as VISTO");
        assert.strictEqual(Main.getResumePosition(epMid, epMid.streamUrl), 634, "Mid-episode resume must be preserved");
        assert.strictEqual(Main.getResumePosition(movLong, "http://cdn/mov2h.mp4"), 6600, "2h movie with 10 min remaining must still resume");

        // Advancing from epMid (currently at 1330/1420 ending credits) to epCred (stale 1401/1420.2):
        // must mark epMid completed, clear epMid resume, and open epCred at resumeAt=0.
        const openedNext = [];
        Main.view = "player";
        Main.isPlaying = true;
        Main.castMode = false;
        Main.currentChannelMeta = epMid;
        Main.currentStreamUrl = epMid.streamUrl;
        Main.mediaDuration = 1420.1;
        Main.directSeekOffset = 900;
        Main.videoEl = { currentTime: 430, duration: 1420.1, pause: () => {}, removeAttribute: () => {}, load: () => {} };
        Main.seriesEpisodes = [epMid, epCred];
        Main.isSeriesEpisode = () => true;
        Main.xhrPost = () => {};
        Main.openPlayer = (badge, title, url, meta, keepRetries, startOffset) => {
            openedNext.push({ title, startOffset, dso: Main.directSeekOffset });
        };

        const okAdv = Main.playSeriesEpisodeByOffset(1);
        assert.strictEqual(okAdv, true);
        assert.strictEqual(openedNext.length, 1);
        assert.strictEqual(openedNext[0].title, epCred.title);
        assert.strictEqual(openedNext[0].startOffset, 0, "Advancing to episode with ending-credits resume must start at 0");
        assert.strictEqual(openedNext[0].dso, 0, "directSeekOffset must reset on episode switch");
        const compAfter = JSON.parse(storage["meutv_completed_v1"] || "{}");
        const resAfter = JSON.parse(storage["meutv_resume_v1"] || "{}");
        assert.ok(compAfter["id:ep-mid"] && compAfter["id:ep-mid"].f === 1, "Outgoing episode at ending credits must be marked completed");
        assert.strictEqual(resAfter["id:ep-mid"], undefined, "Outgoing episode must not retain ending-credits resume");
    }

    // 8. Tray drawer setTrayMode / openProvidersTray / selectTraySection & active MSE prebuffer stall grace.
    {
        Main.view = "player";
        Main.isPlaying = true;
        Main.isPaused = false;
        Main.castMode = false;
        Main.sideMenuOpen = true;
        Main.hasStartedPlaying = false;
        Main.currentChannelMeta = {
            id: "ep-tray-1",
            isVod: true,
            mediaType: "series",
            source: "iptv",
            title: "Vigilantes S02E06",
            url: "http://dbonline.tech-cdn.top:80/series/u/p/39294.mp4",
            streamUrl: "/stream.ts?b64=dGVzdA"
        };
        Main.currentStreamUrl = Main.currentChannelMeta.streamUrl;
        Main.episodeMirrors = [
            { id: "ep-tray-1", title: "Vigilantes S02E06", provider: "dbonline", isCurrent: true, _isMirror: true }
        ];
        Main._mirrorsLoaded = true;
        Main.traySections = [
            { id: "series_eps", label: "Episódios", kind: "series_eps" },
            { id: "providers", label: "Servidores", kind: "providers" }
        ];
        Main.traySectionIdx = 0;

        assert.strictEqual(typeof Main.setTrayMode, "function", "Main.setTrayMode must be defined");
        Main.setTrayMode("sections");
        assert.strictEqual(Main.trayFocusArea, "sections");

        Main.selectTraySection(1, true);
        assert.strictEqual(Main.traySectionIdx, 1);
        assert.strictEqual(Main.trayFocusArea, "cards");

        Main.setTrayMode("sections");
        Main.openProvidersTray();
        assert.strictEqual(Main.traySectionIdx, 1);
        assert.strictEqual(Main.trayFocusArea, "cards");

        // Active MSE session receiving bytes must not trigger premature 15s start stall abort.
        let vodFailures = 0;
        const origVodFail = Main.handleVodPlaybackFailure;
        Main.handleVodPlaybackFailure = () => { vodFailures++; return false; };
        Main.videoEl = { currentTime: 0, buffered: { length: 0 } };
        Main.playStartTs = Date.now() - 18000;
        Main._stallReconnectPending = false;
        Main._mseSession = { aborted: false, lastDataTs: Date.now() - 1000 };
        Main.checkPlaybackStall();
        assert.strictEqual(vodFailures, 0, "Active MSE stream still receiving data must not abort at 18s");
        Main._mseSession = null;
        Main.handleVodPlaybackFailure = origVodFail;
    }

    // 9. Category fixed header, bottom synopsis dock, per-card Sinopse trigger, and exact bottom-row scroll bounds.
    {
        domMap["catFixedHead"] = { id: "catFixedHead", innerHTML: "", className: "", style: {} };
        domMap["catFocusDock"] = { id: "catFocusDock", innerHTML: "", className: "", style: {} };
        domMap["appGridSec"] = { id: "appGridSec", innerHTML: "", className: "", style: {}, clientHeight: 0 };
        domMap["appGridScroll"] = { id: "appGridScroll", innerHTML: "", className: "", style: {}, offsetHeight: 0, scrollHeight: 0 };

        const shows = [];
        for (let si = 0; si < 20; si++) {
            shows.push({
                id: "show:Serie " + si,
                title: "Série " + si,
                sub: "12 episódios",
                isShow: true,
                count: 12,
                rating: 8.4,
                year: 2025,
                tmdbGenre: "Ação",
                plot: "Sinopse da série número " + si + " para ler direto no card.",
                source: "iptv",
                kind: "direct_ts"
            });
        }
        UI.screen = "app";
        UI.app.tab = 1;
        UI.app.iptvView = "cat";
        UI.app.catIsSeries = true;
        UI.app.catSubView = "";
        UI.app.catTitle = "Séries • Teste";
        UI.app.catShows = shows;
        UI.app.catShowLimit = 80;
        UI.app.cardIdx = 12; // middle card (row 3)
        UI.focusArea = "catGrid";
        UI.renderCategoryGrid();

        const headHtml = mkEl("catFixedHead").innerHTML;
        const gridHtml = mkEl("appGrid").innerHTML;
        const dockHtml = mkEl("catFocusDock").innerHTML;
        assert.ok(headHtml.indexOf("catBackBtn") !== -1 && headHtml.indexOf("catDetailsBtn") !== -1, "Category toolbar must stay in fixed head");
        assert.ok(gridHtml.indexOf("catBackBtn") === -1 && gridHtml.indexOf("catFocusStrip") === -1, "Header and synopsis strip must not live inside scroll grid");
        assert.ok(gridHtml.indexOf("mc-card-info-btn") !== -1 && gridHtml.indexOf("oncontextmenu=") !== -1, "Each card must expose direct Sinopse button and right-click");
        assert.ok(dockHtml.indexOf("mc-dock-plot") !== -1 && dockHtml.indexOf("Série 12") !== -1 && dockHtml.indexOf("Sinopse da série número 12") !== -1, "Bottom dock must show focused middle card synopsis");

        // Clicking Sinopse directly on card 14 must stop propagation and open details for card 14 without crossing cards.
        let detOpened = null;
        let stopCalled = 0;
        let prevCalled = 0;
        const origDet = UI.openItemDetails;
        UI.openItemDetails = (item) => { detOpened = item; };
        UI.openCategoryCardDetails(14, {
            stopPropagation: () => { stopCalled++; },
            preventDefault: () => { prevCalled++; }
        });
        assert.strictEqual(stopCalled, 1);
        assert.strictEqual(prevCalled, 1);
        assert.strictEqual(detOpened && detOpened.title, "Série 14");
        UI.openItemDetails = origDet;

        // Scrolling to the very last row must expose the full card height (no hidden bottom row).
        UI.app.cardIdx = 19; // row 4 (last of 5 rows)
        UI.updateCategoryScroll();
        const viewH = UI.categoryGridViewHeight();
        const contentH = UI.categoryGridContentHeight();
        assert.strictEqual(viewH, 350, "Category grid viewport must fit cleanly between fixed head and bottom dock");
        assert.strictEqual(UI.app.gridScrollY, Math.max(0, contentH - viewH));
        const lastRowBottom = 3 + 4 * 118 + 108 - UI.app.gridScrollY;
        assert.ok(lastRowBottom <= viewH - 18, "Last card row must fit completely above bottom edge (got bottom=" + lastRowBottom + " vs viewH=" + viewH + ")");
    }

    console.log("ALL_MSE_NODE_TESTS_OK");
}

runTests().catch((err) => {
    console.error(err);
    process.exit(1);
});
"""

        proc = subprocess.run(
            [node_bin, "-e", js_harness, str(app_root)],
            capture_output=True,
            text=True,
            timeout=20,
        )
        self.assertEqual(
            proc.returncode,
            0,
            f"Node MSE test failed:\nSTDOUT:\n{proc.stdout}\nSTDERR:\n{proc.stderr}",
        )
        self.assertIn("ALL_MSE_NODE_TESTS_OK", proc.stdout)

    def test_workers_dev_slow_bypass_and_completed_progress_api(self):
        import io
        from unittest import mock
        import tempfile
        from core import iptv_profile
        from routes import play as play_mod

        class _FakeResp:
            def __init__(self, final_url, status=206, payload=b""):
                self._url = final_url
                self.status = status
                self._buf = io.BytesIO(payload)
            def geturl(self):
                return self._url
            def read(self, n=-1):
                return self._buf.read(n)
            def __enter__(self):
                return self
            def __exit__(self, *args):
                return False

        # 1. Slow workers.dev single connection (< 240 KB/s) -> returns "" so multi-worker passthrough handles it.
        src_slow = "http://feliznatalxp.live:80/series/u/p/slow1.mp4"
        play_mod._https_vod_cache.clear()
        calls = [0]
        def _fake_slow(req, *args, **kwargs):
            calls[0] += 1
            if calls[0] == 1:
                return _FakeResp("http://slow-edge.75rp5jqwro87.workers.dev/t/1798900000.sig/slow1.mp4", 206, b"x")
            return _FakeResp("https://slow-edge.75rp5jqwro87.workers.dev/t/1798900000.sig/slow1.mp4", 206, b"x" * 65536)

        with mock.patch("urllib.request.urlopen", side_effect=_fake_slow), \
             mock.patch("routes.play.time.time", side_effect=[100.0, 100.0, 101.0, 102.0]):
            self.assertEqual(play_mod._resolve_https_direct_vod_url(src_slow), "")

        # 2. Completed episode tracking persists across mark_continue_watching(finished=True)
        with tempfile.TemporaryDirectory() as tmp:
            orig_dir = iptv_profile.CACHE_DIR
            try:
                iptv_profile.CACHE_DIR = Path(tmp)
                dev = "web-comp-test"
                iptv_profile.mark_continue_watching(
                    title="Vigilantes S01E05",
                    url="http://cdn/ep5.mp4",
                    cid="cid-ep5",
                    duration=1420.0,
                    finished=True,
                    media_type="series",
                    device_id=dev,
                )
                comp = iptv_profile.get_completed(dev)
                self.assertIn("id:cid-ep5", comp)
                self.assertEqual(comp["id:cid-ep5"]["f"], 1)
                self.assertEqual(comp["id:cid-ep5"]["d"], 1420.0)
            finally:
                iptv_profile.CACHE_DIR = orig_dir

    def test_sanitize_transient_dns_recovery_and_seek_reconnect_flags(self):
        import socket
        from unittest import mock
        from core import sanitize
        from routes import stream as stream_mod

        url = "http://dbonline.tech-cdn.top:80/series/u/p/39294.mp4"
        pub_info = [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("178.83.141.184", 0))]
        loop_info = [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("127.0.0.1", 0))]

        sanitize._safe_host_cache.clear()
        try:
            # 1. Transient first-attempt DNS failure retries and succeeds immediately.
            with mock.patch("core.sanitize.time.sleep"), \
                 mock.patch("core.sanitize.socket.getaddrinfo", side_effect=[socket.gaierror("EAI_AGAIN"), pub_info]):
                self.assertEqual(sanitize.is_safe_remote_url(url), url)

            # 2. Persistent lookup failure fails closed briefly (_SAFE_HOST_ERR_TTL), then recovers once TTL expires.
            sanitize._safe_host_cache.clear()
            now_box = [1000.0]
            with mock.patch("core.sanitize.time.sleep"), \
                 mock.patch("core.sanitize.time.time", side_effect=lambda: now_box[0]), \
                 mock.patch("core.sanitize.socket.getaddrinfo", side_effect=[socket.gaierror("fail1"), socket.gaierror("fail2"), pub_info]) as m_dns:
                self.assertEqual(sanitize.is_safe_remote_url(url), "")
                cached = sanitize._safe_host_cache.get("dbonline.tech-cdn.top")
                self.assertIsNotNone(cached)
                self.assertLessEqual(cached[0] - now_box[0], sanitize._SAFE_HOST_ERR_TTL + 0.01)
                self.assertEqual(m_dns.call_count, 2)

                # Within 2s TTL: cached rejection avoids hammering DNS.
                now_box[0] = 1001.0
                self.assertEqual(sanitize.is_safe_remote_url(url), "")
                self.assertEqual(m_dns.call_count, 2)

                # After short error TTL expires: recovers without waiting 60s.
                now_box[0] = 1002.5
                self.assertEqual(sanitize.is_safe_remote_url(url), url)
                self.assertEqual(m_dns.call_count, 3)

            # 3. Private/loopback resolved IPs remain blocked.
            sanitize._safe_host_cache.clear()
            with mock.patch("core.sanitize.socket.getaddrinfo", return_value=loop_info):
                self.assertEqual(sanitize.is_safe_remote_url("http://evil-rebind.example/a.mp4"), "")
        finally:
            sanitize._safe_host_cache.clear()

        # 4. VOD fMP4 remux omits -reconnect_streamed when seeking (>0.5s) to avoid slow HTTP Range restarts.
        cmd_start = stream_mod._build_direct_vod_fmp4_cmd("http://cdn.example/ep6.mp4", start_offset=0.0)
        self.assertIn("-reconnect_streamed", cmd_start)
        cmd_seek = stream_mod._build_direct_vod_fmp4_cmd("http://cdn.example/ep6.mp4", start_offset=30.0)
        self.assertNotIn("-reconnect_streamed", cmd_seek)
        self.assertIn("-noaccurate_seek", cmd_seek)
        self.assertIn("30", cmd_seek)

    def test_cast_mse_token_and_canplay_recovery_plus_empty_retry(self):
        import importlib
        import io
        from unittest import mock
        cm_mod = importlib.import_module("core.cast_manager")
        from routes import cast as cast_route
        from server import app

        node_bin = _find_node_bin()
        self.assertTrue(node_bin)
        app_root = _find_app_root()

        # 1. JS regression: pbToken survives _resetVideoMediaOnly(), castMode prebuffers,
        #    _alignVideoBufferedStart aligns >0.02s starts, and canplay kicks paused cast video.
        js_check = r"""
const fs = require("fs");
const path = require("path");
const vm = require("vm");
const assert = require("assert");

const appRoot = process.argv[1];
const listeners = {};
const mkEl = (id) => ({
    id, innerHTML: "", className: "", style: {}, children: [],
    addEventListener: (ev, fn) => { listeners[ev] = listeners[ev] || []; listeners[ev].push(fn); },
    removeEventListener: () => {},
    pause: () => {}, removeAttribute: () => {}, load: () => {},
});
const videoEl = mkEl("videoPlayer");
videoEl.readyState = 4;
videoEl.paused = true;
videoEl.currentTime = 0;
videoEl.duration = 120;
videoEl.buffered = { length: 1, start: () => 0.033, end: () => 2.5 };
let playCalls = 0;
videoEl.play = () => {
    playCalls++;
    videoEl.paused = false;
    return Promise.resolve();
};

const dom = { videoPlayer: videoEl };
const sandbox = {
    console, setTimeout, clearTimeout, setInterval, clearInterval,
    Uint8Array, JSON, Math, Date, Number, String, Boolean, Array, Object, RegExp, Error, Promise,
    encodeURIComponent, decodeURIComponent, isFinite, parseInt, parseFloat,
    IS_WEB_PREVIEW: true, IS_TIZEN: false, IS_CLIENT_PROCESSING: false,
    PROXY_URL: "http://127.0.0.1:7833",
    tvKey: null,
    logToPC: () => {},
    appendDeviceParam: (u) => u,
    getDeviceId: () => "web-test",
    readPrefKey: () => "",
    writePrefKey: () => {},
    localStorage: { getItem: () => null, setItem: () => {}, removeItem: () => {} },
    location: { protocol: "http:", host: "127.0.0.1:7833", hostname: "127.0.0.1", href: "http://127.0.0.1:7833/tv" },
    navigator: { userAgent: "Chrome/159" },
    document: {
        getElementById: (id) => (dom[id] = dom[id] || mkEl(id)),
        querySelectorAll: () => [],
        addEventListener: () => {},
        createElement: () => mkEl("dyn"),
    },
    URL: { createObjectURL: () => "blob:test", revokeObjectURL: () => {} },
    AbortController: function() { this.signal = {}; this.abort = () => {}; },
    MediaSource: function() { this.readyState = "open"; this.addEventListener = () => {}; },
    fetch: () => Promise.resolve({ ok: true, status: 200, headers: { get: () => "video/mp4" }, body: { getReader: () => ({ read: () => new Promise(() => {}) }) } }),
};
sandbox.window = sandbox;
sandbox.MediaSource.isTypeSupported = () => true;
vm.createContext(sandbox);
vm.runInContext(fs.readFileSync(path.join(appRoot, "app.js"), "utf8"), sandbox);

const Main = sandbox.Main;
Main.videoEl = videoEl;
Main.view = "player";
Main.castMode = true;
Main.isPlaying = true;
Main.isPaused = false;
Main._vodPrebufPending = false;
Main._vodPrebufToken = 10;
Main.ensureStreamToken = (cb) => cb && cb();
Main.pollStatusNow = () => {};
Main.pushRemoteHeartbeat = () => {};

let capturedOnReady = null;
Main._loadFmp4MseStream = (v, url, onFallback, onReadyStart) => {
    capturedOnReady = onReadyStart;
};
let prebufCalls = 0;
let prebufTokenPassed = null;
Main.startVodPrebuffer = (tok, badge, title, qual) => {
    prebufCalls++;
    prebufTokenPassed = tok;
    Main._vodPrebufPending = false;
    Main._playVideoSafe(videoEl, tok);
};

Main._loadProxyMedia("YOUTUBE", "Test Cast", "/cast_stream.ts", null, 0, false);
assert.ok(typeof capturedOnReady === "function");
capturedOnReady();
assert.strictEqual(prebufCalls, 1, "castMode MSE must trigger short prebuffer before play");
assert.strictEqual(prebufTokenPassed, Main._vodPrebufToken, "pbToken must be captured AFTER _resetVideoMediaOnly");
assert.strictEqual(playCalls, 1, "_playVideoSafe must call vid.play() rather than dropping stale pbToken");
assert.ok(videoEl.currentTime > 0.033 && videoEl.currentTime < 0.05, "buffered.start(0) > 0 must align currentTime");

// canplay must also recover paused castMode when _vodPrebufPending is clear.
videoEl.paused = true;
Main.bindVideoEvents();
assert.ok((listeners.canplay || []).length > 0);
listeners.canplay[0]();
assert.strictEqual(playCalls, 2, "canplay must re-invoke _playVideoSafe even in castMode when paused");
"""
        proc = subprocess.run(
            [node_bin, "-e", js_check, str(app_root)],
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(proc.returncode, 0, proc.stderr or proc.stdout)

        # 2. Backend: extracted User-Agent flows into QueueItem & build_cast_ffmpeg_cmd,
        #    and /cast_stream.ts retries once on empty first read or returns 502 instead of 200 0B.
        custom_ua = "Mozilla/5.0 (iPhone; VisionOS Test) AppleWebKit/605"
        cmd = cast_route.build_cast_ffmpeg_cmd(
            ["https://googlevideo.example/v", "https://googlevideo.example/a"],
            fmt="mp4",
            user_agent=custom_ua,
        )
        self.assertIn(custom_ua, cmd[0])

        dev = "test-empty-retry"
        cm_mod.reset_cast_managers()
        mgr = cm_mod.get_cast_manager(dev)
        with mgr.lock:
            it = cm_mod.QueueItem(1, "https://www.youtube.com/watch?v=abc123def45", "Test YT", device_id=dev)
            it.direct_stream_url = "https://stale.example/v"
            it.direct_audio_url = "https://stale.example/a"
            it.direct_user_agent = custom_ua
            it.video_codec = "avc1.4d401f"
            it.status = "ready"
            mgr.queue = [it]
            mgr.queue_index = 0
            mgr.status = "ready"

        class _FakeProc:
            def __init__(self, payload: bytes):
                self.stdout = io.BytesIO(payload)
            def poll(self):
                return 0
            def terminate(self):
                pass
            def kill(self):
                pass
            def wait(self, timeout=None):
                return 0

        refreshed_ext = {
            "direct_v_url": "https://fresh.example/v",
            "direct_a_url": "https://fresh.example/a",
            "user_agent": custom_ua,
            "has_video": True,
            "video_codec": "avc1.4d401f",
        }
        with app.test_client() as client, \
             mock.patch("core.access.has_active_admin", return_value=False), \
             mock.patch("routes.cast.subprocess.Popen", side_effect=[_FakeProc(b""), _FakeProc(b"ftypmoovdata")]), \
             mock.patch("core.cast_manager.extract_youtube_media", return_value=refreshed_ext) as m_ext:
            r_ok = client.get(f"/cast_stream.ts?device={dev}&fmt=mp4", base_url="http://127.0.0.1:7833")
            self.assertEqual(r_ok.status_code, 200)
            self.assertEqual(r_ok.data, b"ftypmoovdata")
            self.assertEqual(m_ext.call_count, 1)

        with app.test_client() as client, \
             mock.patch("core.access.has_active_admin", return_value=False), \
             mock.patch("routes.cast.subprocess.Popen", side_effect=[_FakeProc(b""), _FakeProc(b"")]), \
             mock.patch("core.cast_manager.extract_youtube_media", return_value=refreshed_ext):
            r_fail = client.get(f"/cast_stream.ts?device={dev}&fmt=mp4", base_url="http://127.0.0.1:7833")
            self.assertEqual(r_fail.status_code, 502)

        cm_mod.reset_cast_managers()


if __name__ == "__main__":
    unittest.main()
