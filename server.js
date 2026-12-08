const http = require("http");
const fs = require("fs");
const path = require("path");

const PORT = 80;
const WWW_DIR = path.join(__dirname, "www");

const MIME_TYPES = {
  ".xml": "text/xml; charset=utf-8",
  ".zip": "application/zip",
  ".html": "text/html; charset=utf-8",
  ".js": "application/javascript; charset=utf-8",
  ".json": "application/json; charset=utf-8",
  ".png": "image/png",
};

function sendJson(res, statusCode, payload) {
  const body = Buffer.from(JSON.stringify(payload), "utf8");
  res.writeHead(statusCode, {
    "Content-Type": "application/json; charset=utf-8",
    "Content-Length": body.length,
    "Access-Control-Allow-Origin": "*",
  });
  res.end(body);
}

const server = http.createServer((req, res) => {
  const parsed = new URL(req.url || "/", "http://localhost");
  const urlPath = parsed.pathname;
  const remoteIp = req.socket && req.socket.remoteAddress ? req.socket.remoteAddress : "unknown";
  const ua = req.headers["user-agent"] || "-";

  if (urlPath === "/log") {
    const msg = parsed.searchParams.get("m") || "";
    console.log(`[TV_LOG ${new Date().toISOString()}] ${remoteIp} -> ${msg}`);
    const gif = Buffer.from("R0lGODlhAQABAIAAAAAAAP///yH5BAEAAAAALAAAAAABAAEAAAIBRAA7", "base64");
    res.writeHead(200, { "Content-Type": "image/gif", "Content-Length": gif.length, "Cache-Control": "no-store" });
    return res.end(gif);
  }

  console.log(`[${new Date().toISOString()}] ${remoteIp} ${req.method} ${req.url} UA="${ua}"`);

  if (urlPath === "/api/ping") {
    return sendJson(res, 200, { ok: true, server: process.env.HOST_IP || "localhost", ts: Date.now() });
  }

  const safePath = path.normalize(urlPath).replace(/^(\.\.[/\\])+/, "");
  const filePath = path.join(WWW_DIR, safePath === "/" ? "widgetlist.xml" : safePath);

  if (!filePath.startsWith(WWW_DIR)) {
    res.writeHead(403);
    return res.end("Forbidden");
  }

  fs.stat(filePath, (err, stat) => {
    if (err || !stat.isFile()) {
      res.writeHead(404);
      return res.end("Not Found");
    }
    const ext = path.extname(filePath).toLowerCase();
    res.writeHead(200, {
      "Content-Type": MIME_TYPES[ext] || "application/octet-stream",
      "Content-Length": stat.size,
      "Connection": "close",
    });
    fs.createReadStream(filePath).pipe(res);
  });
});

server.listen(PORT, "0.0.0.0", () => {
  console.log(`Samsung Orsay server listening on http://0.0.0.0:${PORT} serving ${WWW_DIR}`);
});
