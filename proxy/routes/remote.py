"""Web Remote Control Page for Phone / PC Browser."""
from flask import Blueprint, Response

remote_bp = Blueprint("remote", __name__)

REMOTE_HTML = """<!DOCTYPE html>
<html lang="pt-BR">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>Controle MeuTV (Samsung UN40J5200)</title>
<style>
  body { font-family: system-ui, sans-serif; background: #0b0f17; color: #e2e8f0; margin: 0; padding: 16px; max-width: 680px; margin-inline: auto; }
  h1 { font-size: 20px; color: #60a5fa; margin: 0 0 12px; }
  .card { background: #161e2e; border: 1px solid #26334d; border-radius: 10px; padding: 14px; margin-bottom: 14px; }
  label { display: block; font-size: 13px; color: #94a3b8; margin-bottom: 6px; }
  input { width: 100%; box-sizing: border-box; padding: 10px 12px; border-radius: 8px; border: 1px solid #334155; background: #0f172a; color: #fff; font-size: 15px; margin-bottom: 8px; }
  button { padding: 10px 14px; border-radius: 8px; border: 0; background: #2563eb; color: #fff; font-size: 14px; font-weight: 600; cursor: pointer; margin-right: 6px; margin-bottom: 6px; }
  button.sec { background: #334155; }
  button.red { background: #dc2626; }
  .item { display: flex; justify-content: space-between; align-items: center; gap: 10px; padding: 8px 0; border-bottom: 1px solid #1e293b; }
  .item:last-child { border-bottom: 0; }
  .meta { font-size: 13px; color: #94a3b8; }
  #status { font-size: 14px; color: #34d399; }
</style>
</head>
<body>
  <h1>Controle Web - MeuTV</h1>
  <div class="card">
    <div id="status">Carregando status...</div>
    <div style="margin-top:10px;">
      <button onclick="api('/playpause')">Play / Pause</button>
      <button class="sec" onclick="api('/previous')">Anterior</button>
      <button class="sec" onclick="api('/next')">Proximo</button>
      <button class="red" onclick="api('/stop')">Parar</button>
    </div>
  </div>

  <div class="card">
    <label>Enviar Link direto do YouTube / Video para a TV</label>
    <input id="castUrl" placeholder="https://www.youtube.com/watch?v=..." />
    <button onclick="sendCast('video')">Tocar Video na TV</button>
    <button class="sec" onclick="sendCast('music')">Tocar Musica</button>
  </div>

  <div class="card">
    <label>Buscar no YouTube pelo celular/PC e mandar para a TV</label>
    <input id="ytQuery" placeholder="Ex: Podpah, lo-fi, documentario..." onkeydown="if(event.key==='Enter') searchYt();" />
    <button onclick="searchYt()">Buscar</button>
    <div id="ytResults"></div>
  </div>

  <div class="card">
    <label>Adicionar Lista IPTV (.m3u / .m3u8)</label>
    <input id="m3uName" placeholder="Nome da lista (ex: Canais)" value="Minha Lista" />
    <input id="m3uUrl" placeholder="https://.../lista.m3u" />
    <button onclick="addM3u()">Salvar Lista IPTV</button>
    <button class="red" onclick="clearM3u()">Limpar Listas</button>
    <div id="m3uMsg" class="meta" style="margin-top:6px;"></div>
    <div style="margin-top:10px; padding-top:10px; border-top:1px solid #1e293b;">
      <div class="meta" id="healthSummary" style="margin-bottom:8px;">Qualificacao de canais: carregando...</div>
      <button class="sec" onclick="runCleanup('scan')">Limpar Canais Offline</button>
      <button class="sec" onclick="runCleanup('scan_res')">Testar + Medir Qualidade</button>
      <button onclick="runReviewSlow('slow_and_bad')">Revisar Conexoes Lentas</button>
      <button class="sec" onclick="runReviewSlow('all')">Medir Velocidade (Todos)</button>
      <button class="sec" onclick="runCleanup('reset')">Resetar Qualificacoes</button>
      <div id="cleanupStatus" class="meta" style="margin-top:4px;"></div>
      <div id="reviewSlowStatus" class="meta" style="margin-top:4px;"></div>
    </div>
    <div id="m3uSources" style="margin-top:8px;"></div>
  </div>

<script>
function api(path, method, body) {
  return fetch(path, {
    method: method || 'POST',
    headers: body ? {'Content-Type': 'application/json'} : {},
    body: body ? JSON.stringify(body) : undefined
  }).then(r => r.json()).then(d => { refreshStatus(); return d; });
}
function refreshStatus() {
  fetch('/status').then(r => r.json()).then(s => {
    var qInfo = (s.queue_count && s.queue_count > 1) ? (' [' + ((s.queue_index || 0) + 1) + '/' + s.queue_count + ']') : '';
    var txt = 'Status: ' + (s.status || 'idle') + qInfo + (s.title ? ' | ' + s.title : '') + (s.error ? ' | ERRO: ' + s.error : '');
    if (s.stream_stats && s.stream_stats.active) {
      var st = s.stream_stats;
      txt += ' | Stream: ' + (st.mbps >= 1 ? (st.mbps + ' Mbps') : (Math.round(st.kbps) + ' kbps')) + ' (' + st.buffer_pct + '% buf)';
    }
    document.getElementById('status').textContent = txt;
  }).catch(() => {});
}
function sendCast(type) {
  var u = document.getElementById('castUrl').value.trim();
  if (!u) return;
  api('/cast', 'POST', {url: u, type: type, play_now: true});
}
function playYt(idx) {
  var v = (window._ytItems || [])[idx];
  if (!v) return;
  api('/cast', 'POST', {url: v.url, type: 'video', title: v.title, play_now: true});
}
function searchYt() {
  var q = document.getElementById('ytQuery').value.trim();
  if (!q) return;
  document.getElementById('ytResults').innerHTML = 'Buscando...';
  fetch('/api/youtube/search?q=' + encodeURIComponent(q)).then(r => r.json()).then(list => {
    if (!Array.isArray(list) || !list.length) {
      document.getElementById('ytResults').innerHTML = 'Nada encontrado.';
      return;
    }
    window._ytItems = list;
    document.getElementById('ytResults').innerHTML = list.map((v, idx) =>
      '<div class="item"><div><div>' + v.title.replace(/</g,'&lt;') + '</div><div class="meta">' +
      (v.channel || '') + (v.duration ? ' • ' + v.duration : '') +
      '</div></div><button onclick="playYt(' + idx + ')">Tocar</button></div>'
    ).join('');
  });
}
function loadM3uInfo() {
  fetch('/api/iptv/channels?limit=1').then(r => r.json()).then(d => {
    var box = document.getElementById('m3uSources');
    var srcs = d.sources || [];
    var stats = d.stats || {};
    var html = '<div class="meta">Canais visiveis: <strong>' + (d.total || 0) + '</strong> | Lentos: <strong>' + (stats.unstable || 0) + '</strong> | Ruins ocultos: <strong>' + (stats.hidden_bad || 0) + '</strong></div>';
    if (d.errors && d.errors.length) {
      html += '<div class="meta" style="color:#f87171;">Avisos: ' + d.errors.join(' | ').replace(/</g,'&lt;') + '</div>';
    }
    html += srcs.map((s, i) =>
      '<div class="item"><div><div>' + (s.name || 'Lista').replace(/</g,'&lt;') +
      '</div><div class="meta" style="word-break:break-all;">' + (s.url || '').replace(/</g,'&lt;') +
      '</div></div><button class="red" onclick="removeM3u(' + i + ')">Remover</button></div>'
    ).join('');
    window._m3uSources = srcs;
    box.innerHTML = html;
  }).catch(() => {});
  refreshCleanup();
}
function refreshCleanup() {
  fetch('/api/iptv/cleanup').then(r => r.json()).then(c => {
    document.getElementById('healthSummary').textContent =
      'Qualificados — OK: ' + (c.ok || 0) + ' | Lentos: ' + (c.unstable || 0) + ' | Ruins ocultos: ' + (c.bad || 0);
    var cl = c.cleanup || {};
    var cs = document.getElementById('cleanupStatus');
    if (cl.running) {
      cs.style.color = '#38bdf8';
      cs.textContent = 'Testando canais: ' + (cl.checked || 0) + ' / ' + (cl.total || 0) + ' (' + (cl.removed || 0) + ' offline, ' + (cl.unstable || 0) + ' lentos)...';
      setTimeout(refreshCleanup, 2000);
    } else if (cl.last_summary) {
      cs.style.color = '#34d399';
      cs.textContent = cl.last_summary;
    }
  }).catch(() => {});
  refreshReviewSlow();
}
function refreshReviewSlow() {
  fetch('/api/iptv/review-slow').then(r => r.json()).then(d => {
    var rv = (d && d.reviewer) || {};
    var el = document.getElementById('reviewSlowStatus');
    if (!el) return;
    var badge = rv.service_online ? '[Servico Ativo] ' : '[Fallback] ';
    if (rv.running) {
      el.style.color = '#38bdf8';
      var spd = rv.avg_kbps >= 1000 ? ((rv.avg_kbps / 1000).toFixed(2) + ' Mbps') : (Math.round(rv.avg_kbps || 0) + ' kbps');
      el.textContent = badge + 'Revisando conexoes: ' + (rv.checked || 0) + '/' + (rv.total || 0) +
        ' | Recuperados: ' + (rv.recovered || 0) + ' | Lentos: ' + (rv.still_slow || 0) + ' | Media: ' + spd;
      setTimeout(refreshReviewSlow, 2000);
    } else if (rv.last_summary) {
      el.style.color = rv.paused_for_playback ? '#fbbf24' : '#94a3b8';
      el.textContent = badge + rv.last_summary;
    }
  }).catch(() => {});
}
function runReviewSlow(scope) {
  var el = document.getElementById('reviewSlowStatus');
  if (el) { el.style.color = '#38bdf8'; el.textContent = 'Disparando revisao de conexoes lentas...'; }
  fetch('/api/iptv/review-slow', {
    method: 'POST',
    headers: {'Content-Type': 'application/json'},
    body: JSON.stringify({scope: scope || 'slow_and_bad'})
  }).then(() => {
    setTimeout(refreshReviewSlow, 1200);
    setTimeout(loadM3uInfo, 3000);
  });
}
function runCleanup(mode) {
  fetch('/api/iptv/cleanup', {
    method: 'POST',
    headers: {'Content-Type': 'application/json'},
    body: JSON.stringify({mode: mode})
  }).then(() => {
    refreshCleanup();
    setTimeout(loadM3uInfo, 1200);
  });
}
function addM3u() {
  var name = document.getElementById('m3uName').value.trim();
  var url = document.getElementById('m3uUrl').value.trim();
  var msg = document.getElementById('m3uMsg');
  if (!url) return;
  msg.style.color = '#94a3b8';
  msg.textContent = 'Baixando e validando lista (pode levar alguns segundos)...';
  fetch('/api/iptv/playlist', {
    method: 'POST',
    headers: {'Content-Type': 'application/json'},
    body: JSON.stringify({name: name, url: url})
  }).then(r => r.json().then(d => ({ok: r.ok, d: d}))).then(res => {
    if (!res.ok || res.d.error) {
      msg.style.color = '#f87171';
      msg.textContent = 'Erro: ' + (res.d.error || 'Falha ao salvar');
      return;
    }
    msg.style.color = '#34d399';
    msg.textContent = 'Salva! ' + (res.d.channels_found || 0) + ' canais carregados. Clique em "Atualizar" na aba IPTV da TV.';
    document.getElementById('m3uUrl').value = '';
    loadM3uInfo();
  }).catch(e => {
    msg.style.color = '#f87171';
    msg.textContent = 'Erro de rede: ' + e;
  });
}
function removeM3u(idx) {
  var s = (window._m3uSources || [])[idx];
  if (!s) return;
  fetch('/api/iptv/playlist/remove', {
    method: 'POST',
    headers: {'Content-Type': 'application/json'},
    body: JSON.stringify({url: s.url})
  }).then(() => loadM3uInfo());
}
function clearM3u() {
  fetch('/api/iptv/playlist/clear', {method: 'POST'}).then(() => {
    document.getElementById('m3uMsg').textContent = 'Listas personalizadas removidas.';
    loadM3uInfo();
  });
}
refreshStatus();
loadM3uInfo();
setInterval(refreshStatus, 4000);
</script>
</body>
</html>
"""


@remote_bp.route("/remote", methods=["GET"])
@remote_bp.route("/", methods=["GET"])
def web_remote():
    """Serve mobile/PC remote control page."""
    return Response(REMOTE_HTML, mimetype="text/html; charset=utf-8")
