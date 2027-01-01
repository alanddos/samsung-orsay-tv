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
vm.runInContext(src + "\nthis.__Main = Main;", sandbox);
const Main = sandbox.__Main;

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


if __name__ == "__main__":
    unittest.main()
