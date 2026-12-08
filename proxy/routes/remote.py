"""Web Remote Control, Server Admin & TV App Browser Preview."""
import mimetypes
from pathlib import Path
from flask import Blueprint, Response, send_from_directory

remote_bp = Blueprint("remote", __name__)
APP_DIR = (Path(__file__).resolve().parents[2] / "app").resolve()

REMOTE_HTML = r"""<!DOCTYPE html>
<html lang="pt-BR">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>Controle & Servidor - MeuTV</title>
<style>
  body { font-family: system-ui, sans-serif; background: #0b0f17; color: #e2e8f0; margin: 0; padding: 16px; max-width: 740px; margin-inline: auto; }
  .header { display: flex; justify-content: space-between; align-items: center; gap: 10px; margin-bottom: 12px; flex-wrap: wrap; }
  h1 { font-size: 20px; color: #60a5fa; margin: 0; }
  .pill { font-size: 12px; font-weight: 600; padding: 4px 10px; border-radius: 999px; background: #1e293b; color: #94a3b8; border: 1px solid #334155; }
  .pill.ok { background: #064e3b; color: #6ee7b7; border-color: #059669; }
  .pill.warn { background: #451a03; color: #fcd34d; border-color: #d97706; }
  .pill.off { background: #450a0a; color: #fca5a5; border-color: #dc2626; }
  .tabs { display: flex; gap: 8px; margin-bottom: 14px; }
  .tab-btn { flex: 1; padding: 10px 14px; border-radius: 9px; border: 1px solid #26334d; background: #111827; color: #94a3b8; font-size: 14px; font-weight: 700; cursor: pointer; margin: 0; }
  .tab-btn.active { background: #1d4ed8; color: #fff; border-color: #3b82f6; }
  .card { background: #161e2e; border: 1px solid #26334d; border-radius: 10px; padding: 14px; margin-bottom: 14px; }
  .card-title { font-size: 14px; font-weight: 700; color: #cbd5e1; margin-bottom: 10px; }
  label { display: block; font-size: 13px; color: #94a3b8; margin-bottom: 6px; }
  input[type=text], input:not([type]), select { width: 100%; box-sizing: border-box; padding: 10px 12px; border-radius: 8px; border: 1px solid #334155; background: #0f172a; color: #fff; font-size: 15px; margin-bottom: 8px; }
  input[type=file] { color: #94a3b8; font-size: 13px; margin-bottom: 8px; max-width: 100%; }
  button { padding: 10px 14px; border-radius: 8px; border: 0; background: #2563eb; color: #fff; font-size: 14px; font-weight: 600; cursor: pointer; margin-right: 6px; margin-bottom: 6px; }
  button:disabled { opacity: 0.5; cursor: not-allowed; }
  button.sec { background: #334155; }
  button.green { background: #059669; }
  button.amber { background: #d97706; }
  button.red { background: #dc2626; }
  .item { display: flex; justify-content: space-between; align-items: center; gap: 10px; padding: 8px 0; border-bottom: 1px solid #1e293b; }
  .item:last-child { border-bottom: 0; }
  .meta { font-size: 13px; color: #94a3b8; line-height: 1.45; }
  #status { font-size: 14px; color: #34d399; }
  .grid-2 { display: grid; grid-template-columns: repeat(auto-fit, minmax(210px, 1fr)); gap: 10px; margin-bottom: 10px; }
  .stat-box { background: #0f172a; border: 1px solid #1e293b; border-radius: 8px; padding: 10px 12px; }
  .stat-k { font-size: 11px; text-transform: uppercase; letter-spacing: 0.04em; color: #64748b; margin-bottom: 4px; }
  .stat-v { font-size: 14px; font-weight: 700; color: #f1f5f9; word-break: break-word; }
  .bar-track { height: 7px; background: #1e293b; border-radius: 4px; overflow: hidden; margin-top: 6px; }
  .bar-fill { height: 100%; background: #3b82f6; width: 0%; transition: width 0.25s; }
  .chk-row { display: flex; align-items: center; gap: 8px; font-size: 13px; color: #cbd5e1; margin: 8px 0 10px; cursor: pointer; }
  .chk-row input { width: auto; margin: 0; }
  .term-out { background: #090d14; border: 1px solid #1e293b; border-radius: 8px; padding: 10px 12px; font-family: ui-monospace, SFMono-Regular, Menlo, monospace; font-size: 12px; line-height: 1.45; color: #cbd5e1; white-space: pre-wrap; word-break: break-word; max-height: 300px; overflow-y: auto; margin: 8px 0 0; }
  .toolbar { display: flex; align-items: center; gap: 8px; flex-wrap: wrap; }
</style>
</head>
<body>
  <div class="header">
    <h1>MeuTV Control</h1>
    <div style="display:flex; align-items:center; gap:8px; flex-wrap:wrap;">
      <a href="/tv" style="text-decoration:none; padding:5px 11px; border-radius:999px; background:#1d4ed8; color:#fff; font-size:12px; font-weight:700;">Simulador TV (/tv)</a>
      <span id="envPill" class="pill">Conectando...</span>
    </div>
  </div>

  <div class="tabs">
    <button id="tabBtn-remote" class="tab-btn active" onclick="switchTab('remote')">Controle &amp; IPTV</button>
    <button id="tabBtn-server" class="tab-btn" onclick="switchTab('server')">Servidor &amp; Logs</button>
  </div>

  <!-- ABA 1: CONTROLE & IPTV -->
  <div id="tab-remote">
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
      <button class="sec" onclick="addYtHistoryFromInput()">Salvar Atalho na TV</button>
      <div id="ytHistoryBox" class="meta" style="margin-top:8px;"></div>
      <div id="ytProfileBox" class="meta" style="margin-top:6px;"></div>
      <div id="ytResults"></div>
    </div>

    <div class="card">
      <label>Adicionar Lista IPTV (.m3u / .m3u8 por URL)</label>
      <input id="m3uName" placeholder="Nome da lista (ex: Canais)" value="Minha Lista" />
      <input id="m3uUrl" placeholder="https://.../lista.m3u" />
      <button onclick="addM3u()">Salvar Lista IPTV</button>
      <button class="red" onclick="clearM3u()">Limpar Listas</button>

      <div style="margin-top:10px; padding-top:10px; border-top:1px solid #1e293b;">
        <label>Ou enviar arquivo .m3u / .m3u8 direto do PC/Celular (sem scp)</label>
        <div class="toolbar">
          <input id="m3uFile" type="file" accept=".m3u,.m3u8,.txt" style="margin:0;" />
          <button class="sec" onclick="uploadM3uFile()">Enviar Arquivo .m3u</button>
        </div>
      </div>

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

      <div style="margin-top:10px; padding-top:10px; border-top:1px solid #1e293b;">
        <div class="toolbar">
          <div class="meta" id="epgStatusBox">Guia EPG: verificando...</div>
          <button class="sec" style="margin:0; padding:6px 12px; font-size:12px;" onclick="refreshEpgNow()">Atualizar Guia EPG</button>
        </div>
        <div id="iptvFavBox" class="meta" style="margin-top:8px;"></div>
      </div>

      <div style="margin-top:10px; padding-top:10px; border-top:1px solid #1e293b;">
        <div class="toolbar">
          <div class="meta" style="color:#cbd5e1;font-weight:bold;">Atualizacao via GitHub (Commits)</div>
          <button class="sec" style="margin:0; padding:6px 12px; font-size:12px;" onclick="runGitSync(false)">Verificar Atualizacoes</button>
        </div>
        <label class="chk-row" style="margin-top:6px;">
          <input id="chkAutoGitSync" type="checkbox" checked onchange="saveGitSyncOpts()" />
          <span>Atualizar listas GitHub automaticamente (a cada 2h)</span>
        </label>
        <label class="chk-row" style="margin-bottom:6px;">
          <input id="chkIptvOrgSync" type="checkbox" checked onchange="saveGitSyncOpts()" />
          <span>Sincronizar canais abertos iptv-org (streams/br.m3u)</span>
        </label>
        <div id="gitSyncSummary" class="meta"></div>
        <div id="gitSyncList" class="meta" style="margin-top:4px;"></div>
      </div>

      <div id="m3uSources" style="margin-top:8px;"></div>
    </div>
  </div>

  <!-- ABA 2: SERVIDOR & LOGS -->
  <div id="tab-server" style="display:none;">
    <div class="card">
      <div class="header" style="margin-bottom:10px;">
        <div class="card-title" style="margin:0;">Status do Servidor</div>
        <button class="sec" style="margin:0; padding:6px 12px; font-size:12px;" onclick="refreshSystem()">Atualizar</button>
      </div>

      <div class="grid-2">
        <div class="stat-box">
          <div class="stat-k">Ambiente &amp; Endereco</div>
          <div class="stat-v" id="sysEnv">--</div>
          <div class="meta" id="sysUptime">--</div>
        </div>
        <div class="stat-box">
          <div class="stat-k">Codigo (Git)</div>
          <div class="stat-v" id="sysGit">--</div>
          <div class="meta" id="sysGitSubject">--</div>
        </div>
        <div class="stat-box">
          <div class="stat-k">Memoria RAM</div>
          <div class="stat-v" id="sysRam">--</div>
          <div class="bar-track"><div id="sysRamBar" class="bar-fill"></div></div>
          <div class="meta" id="sysDisk" style="margin-top:4px;">--</div>
        </div>
        <div class="stat-box">
          <div class="stat-k">Servicos</div>
          <div class="meta" id="sysServices" style="color:#e2e8f0;">Carregando...</div>
        </div>
      </div>
    </div>

    <div class="card">
      <div class="card-title">Manutencao &amp; Controle (1 clique)</div>
      <label class="chk-row">
        <input id="chkAutoCleanup" type="checkbox" checked />
        <span>Ativar limpeza automatica de canais ao reiniciar proxy</span>
      </label>
      <div>
        <button class="sec" id="btnGitCheck" onclick="sysAction('git_check')">Verificar Atualizacoes</button>
        <button id="btnGitUpdate" onclick="sysAction('git_update_restart')">Atualizar (Git) &amp; Reiniciar Proxy</button>
        <button class="sec" id="btnRestartProxy" onclick="sysAction('restart_proxy')">Reiniciar Proxy</button>
        <button class="green" id="btnReviewerToggle" onclick="toggleReviewer()">Ligar Slow Reviewer</button>
        <button class="sec" id="btnStartSsh" onclick="sysAction('start_ssh')">Garantir SSH (8022)</button>
      </div>
      <div id="sysActionMsg" class="meta" style="margin-top:6px;"></div>
      <pre id="sysActionOut" class="term-out" style="display:none;"></pre>
    </div>

    <div class="card">
      <div class="header" style="margin-bottom:8px;">
        <div class="card-title" style="margin:0;">Logs ao Vivo</div>
        <span class="meta" id="logPathLabel">--</span>
      </div>
      <div class="toolbar">
        <button id="logBtn-proxy" onclick="selectLogKind('proxy')">Proxy</button>
        <button id="logBtn-reviewer" class="sec" onclick="selectLogKind('reviewer')">Slow Reviewer</button>
        <button id="logBtn-tv" class="sec" onclick="selectLogKind('tv')">Logs da TV</button>
        <select id="logLinesSel" onchange="fetchLogs()" style="width:auto; margin:0 0 6px; padding:8px 10px; font-size:13px;">
          <option value="80">80 linhas</option>
          <option value="200" selected>200 linhas</option>
          <option value="400">400 linhas</option>
        </select>
        <button class="sec" onclick="fetchLogs()">Ler Agora</button>
      </div>
      <label class="chk-row" style="margin-top:2px;">
        <input id="chkLogAuto" type="checkbox" checked />
        <span>Auto-atualizar logs a cada 3s</span>
      </label>
      <pre id="logViewer" class="term-out" style="max-height:360px;">Selecione uma aba de log...</pre>
    </div>
  </div>

<script>
var _activeTab = 'remote';
var _logKind = 'proxy';
var _sysSnapshot = null;
var _reconnecting = false;

function esc(str) {
  return String(str == null ? '' : str)
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;');
}

function fmtUptime(sec) {
  sec = Math.max(0, Math.floor(sec || 0));
  var d = Math.floor(sec / 86400);
  var h = Math.floor((sec % 86400) / 3600);
  var m = Math.floor((sec % 3600) / 60);
  var s = sec % 60;
  if (d > 0) return d + 'd ' + h + 'h ' + m + 'm';
  if (h > 0) return h + 'h ' + m + 'm';
  if (m > 0) return m + 'm ' + s + 's';
  return s + 's';
}

function switchTab(name) {
  _activeTab = name;
  document.getElementById('tab-remote').style.display = (name === 'remote') ? 'block' : 'none';
  document.getElementById('tab-server').style.display = (name === 'server') ? 'block' : 'none';
  document.getElementById('tabBtn-remote').className = 'tab-btn' + (name === 'remote' ? ' active' : '');
  document.getElementById('tabBtn-server').className = 'tab-btn' + (name === 'server' ? ' active' : '');
  if (name === 'server') {
    refreshSystem();
    fetchLogs();
  }
}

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
  fetch('/api/youtube/history', {
    method: 'POST',
    headers: {'Content-Type': 'application/json'},
    body: JSON.stringify({query: q})
  }).then(() => loadYtHistory()).catch(() => {});
  document.getElementById('ytResults').innerHTML = 'Buscando...';
  fetch('/api/youtube/search?q=' + encodeURIComponent(q)).then(r => r.json()).then(list => {
    if (!Array.isArray(list) || !list.length) {
      document.getElementById('ytResults').innerHTML = 'Nada encontrado.';
      return;
    }
    window._ytItems = list;
    document.getElementById('ytResults').innerHTML = list.map((v, idx) =>
      '<div class="item"><div><div>' + esc(v.title) + '</div><div class="meta">' +
      esc(v.channel || '') +
      (v.published ? ' • <strong style="color:#fde68a;">' + esc(v.published) + '</strong>' : '') +
      (v.duration ? ' • ' + esc(v.duration) : '') +
      '</div></div><button onclick="playYt(' + idx + ')">Tocar</button></div>'
    ).join('');
  });
}

function loadYtHistory() {
  fetch('/api/youtube/history').then(r => r.json()).then(d => {
    var hist = (d && d.history) || [];
    window._ytHistList = hist;
    var box = document.getElementById('ytHistoryBox');
    if (!box) return;
    if (!hist.length) {
      box.innerHTML = 'Atalhos na TV: <em>nenhum ainda (pesquise ou salve acima para aparecer no app da TV)</em>';
      return;
    }
    box.innerHTML = 'Atalhos na TV: ' + hist.map((term, idx) =>
      '<span style="display:inline-flex;align-items:center;gap:4px;margin:2px 6px 2px 0;padding:3px 8px;border-radius:999px;background:#0f172a;border:1px solid #334155;">' +
      '<a href="javascript:void(0)" onclick="runHistSearch(' + idx + ')" style="color:#93c5fd;text-decoration:none;font-weight:600;">' + esc(term) + '</a>' +
      '<a href="javascript:void(0)" onclick="delYtHistoryItem(' + idx + ')" style="color:#f87171;text-decoration:none;font-weight:700;margin-left:3px;" title="Remover">&times;</a>' +
      '</span>'
    ).join('');
  }).catch(() => {});
}

function runHistSearch(idx) {
  var term = (window._ytHistList || [])[idx];
  if (!term) return;
  document.getElementById('ytQuery').value = term;
  searchYt();
}

function addYtHistoryFromInput() {
  var q = document.getElementById('ytQuery').value.trim();
  if (!q) return;
  fetch('/api/youtube/history', {
    method: 'POST',
    headers: {'Content-Type': 'application/json'},
    body: JSON.stringify({query: q})
  }).then(() => loadYtHistory());
}

function delYtHistoryItem(idx) {
  var term = (window._ytHistList || [])[idx];
  if (!term) return;
  fetch('/api/youtube/history?q=' + encodeURIComponent(term), {method: 'DELETE'})
    .then(() => loadYtHistory());
}

function loadYtProfile() {
  fetch('/api/youtube/profile').then(r => r.json()).then(d => {
    var box = document.getElementById('ytProfileBox');
    if (!box) return;
    var chans = (d && d.channels) || [];
    window._ytFavChans = chans;
    var hdr = 'Canais Favoritos (Feed da TV): ';
    if (!chans.length) {
      box.innerHTML = hdr + '<em>sera aprendido automaticamente conforme assistir videos</em>';
      return;
    }
    var pills = chans.map((c, idx) =>
      '<span style="display:inline-flex;align-items:center;gap:4px;margin:2px 6px 2px 0;padding:3px 8px;border-radius:999px;background:#172554;border:1px solid #1d4ed8;">' +
      '<span style="color:#bfdbfe;font-weight:600;">' + esc(c.name) + ' (' + (c.plays || 0) + 'x)</span>' +
      '<a href="javascript:void(0)" onclick="delYtProfileChan(' + idx + ')" style="color:#f87171;text-decoration:none;font-weight:700;margin-left:3px;" title="Remover canal">&times;</a>' +
      '</span>'
    ).join('');
    box.innerHTML = hdr + pills +
      ' <button class="sec" style="padding:3px 9px;font-size:11px;margin:2px 0;" onclick="refreshYtFeedNow()">Atualizar Feed</button>';
  }).catch(() => {});
}

function delYtProfileChan(idx) {
  var c = (window._ytFavChans || [])[idx];
  if (!c) return;
  fetch('/api/youtube/profile/channel?key=' + encodeURIComponent(c.key || c.name), {method: 'DELETE'})
    .then(() => loadYtProfile());
}

function refreshYtFeedNow() {
  var box = document.getElementById('ytProfileBox');
  if (box) box.innerHTML = 'Atualizando sugestoes dos canais favoritos...';
  fetch('/api/youtube/feed/refresh', {method: 'POST'}).then(() => loadYtProfile());
}

function loadM3uInfo() {
  fetch('/api/iptv/channels?limit=1').then(r => r.json()).then(d => {
    var box = document.getElementById('m3uSources');
    var srcs = d.sources || [];
    var stats = d.stats || {};
    var html = '<div class="meta">Canais visiveis: <strong>' + (d.total || 0) + '</strong> | Lentos: <strong>' + (stats.unstable || 0) + '</strong> | Ruins ocultos: <strong>' + (stats.hidden_bad || 0) + '</strong></div>';
    if (d.errors && d.errors.length) {
      html += '<div class="meta" style="color:#f87171;">Avisos: ' + esc(d.errors.join(' | ')) + '</div>';
    }
    html += srcs.map((s, i) =>
      '<div class="item"><div><div>' + esc(s.name || 'Lista') +
      '</div><div class="meta" style="word-break:break-all;">' + esc(s.url || '') +
      '</div></div><button class="red" onclick="removeM3u(' + i + ')">Remover</button></div>'
    ).join('');
    window._m3uSources = srcs;
    box.innerHTML = html;
  }).catch(() => {});
  refreshCleanup();
  loadIptvFavorites();
  loadPlaylistSync();
}

function renderGitSyncData(s) {
  var cAuto = document.getElementById('chkAutoGitSync');
  var cOrg = document.getElementById('chkIptvOrgSync');
  if (cAuto) cAuto.checked = !!s.auto_sync_enabled;
  if (cOrg) cOrg.checked = !!s.iptv_org_enabled;
  var sum = document.getElementById('gitSyncSummary');
  if (sum) {
    sum.style.color = s.syncing ? '#38bdf8' : '#34d399';
    sum.textContent = s.syncing ? 'Verificando commits no GitHub...' : (s.last_summary || 'Aguardando primeira verificacao.');
  }
  var lst = document.getElementById('gitSyncList');
  if (!lst) return;
  var entries = s.entries || [];
  if (!entries.length) {
    lst.innerHTML = '<span style="color:#64748b;">Nenhuma lista GitHub rastreada ainda — clique em Verificar Atualizacoes.</span>';
    return;
  }
  lst.innerHTML = entries.map(e => {
    var sha = e.sha ? e.sha.substring(0, 7) : '---';
    var stColor = (e.last_status === 'updated') ? '#34d399' : ((e.last_status === 'error') ? '#f87171' : '#94a3b8');
    var dt = e.commit_date ? e.commit_date.replace('T', ' ').replace('Z', '') : '';
    var msg = e.commit_msg ? (' • ' + esc(e.commit_msg)) : '';
    return '<div style="margin:4px 0;padding:4px 8px;background:#0b1220;border-radius:6px;border:1px solid #1e293b;">' +
      '<strong>' + esc(e.label || e.path) + '</strong> (' + (e.channels_count || 0) + ' canais) ' +
      '<span style="color:' + stColor + ';">[' + esc(sha) + (dt ? (' ' + esc(dt)) : '') + ']</span>' + msg +
      '</div>';
  }).join('');
}

function loadPlaylistSync() {
  fetch('/api/iptv/sync').then(r => r.json()).then(s => renderGitSyncData(s)).catch(() => {});
}

function saveGitSyncOpts() {
  var autoEn = document.getElementById('chkAutoGitSync').checked;
  var orgEn = document.getElementById('chkIptvOrgSync').checked;
  fetch('/api/iptv/sync', {
    method: 'POST',
    headers: {'Content-Type': 'application/json'},
    body: JSON.stringify({settings_only: true, auto_sync_enabled: autoEn, iptv_org_enabled: orgEn})
  }).then(r => r.json()).then(s => renderGitSyncData(s)).catch(() => {});
}

function runGitSync(forceDl) {
  var sum = document.getElementById('gitSyncSummary');
  if (sum) { sum.style.color = '#38bdf8'; sum.textContent = 'Consultando commits no GitHub...'; }
  fetch('/api/iptv/sync', {
    method: 'POST',
    headers: {'Content-Type': 'application/json'},
    body: JSON.stringify({force: !!forceDl})
  }).then(r => r.json()).then(s => {
    renderGitSyncData(s);
    loadM3uInfo();
  }).catch(() => {});
}

function loadIptvFavorites() {
  fetch('/api/iptv/favorites?limit=15').then(r => r.json()).then(d => {
    var box = document.getElementById('iptvFavBox');
    if (!box) return;
    var favs = (d && d.favorites) || [];
    if (!favs.length) {
      box.innerHTML = 'Canais IPTV Favoritos (tempo assistido): <span style="color:#64748b;">nenhum canal assistido por mais de 8s ainda.</span>';
      return;
    }
    var pills = favs.map(f => {
      var pg = f.nowProgram ? (' • Agora: ' + esc(f.nowProgram)) : '';
      return '<span class="hist-pill"><strong>' + esc(f.name) + '</strong> <span style="color:#fde68a;">(' + esc(f.watch_label || '') + ')</span>' + pg +
        ' <a href="#" onclick="removeIptvFav(\'' + esc(f.cid).replace(/'/g, '') + '\');return false;">&times;</a></span>';
    }).join('');
    box.innerHTML = 'Favoritos IPTV (por tempo):<br>' + pills +
      ' <a href="#" style="color:#94a3b8;font-size:11px;margin-left:6px;" onclick="clearIptvFavs();return false;">limpar</a>';
  }).catch(() => {});
  fetch('/api/iptv/epg/refresh').then(r => r.json()).then(e => {
    var eb = document.getElementById('epgStatusBox');
    if (!eb || !e) return;
    if (e.refreshing) {
      eb.style.color = '#38bdf8';
      eb.textContent = 'Guia EPG: baixando programacao... (' + (e.channels_cached || 0) + ' em cache)';
      setTimeout(loadIptvFavorites, 2500);
    } else if (e.channels_cached > 0) {
      eb.style.color = '#34d399';
      eb.textContent = 'Guia EPG: ' + e.channels_cached + ' canais com programacao (' + (e.sources || 0) + ' fonte(s)).';
    } else {
      eb.style.color = '#94a3b8';
      eb.textContent = 'Guia EPG: ' + (e.last_error || 'aguardando atualizacao');
    }
  }).catch(() => {});
}

function removeIptvFav(cid) {
  fetch('/api/iptv/favorites?cid=' + encodeURIComponent(cid), {method: 'DELETE'}).then(() => loadIptvFavorites());
}

function clearIptvFavs() {
  fetch('/api/iptv/favorites?clear=1', {method: 'DELETE'}).then(() => loadIptvFavorites());
}

function refreshEpgNow() {
  var eb = document.getElementById('epgStatusBox');
  if (eb) { eb.style.color = '#38bdf8'; eb.textContent = 'Guia EPG: atualizando programacao em segundo plano...'; }
  fetch('/api/iptv/epg/refresh', {method: 'POST'}).then(() => setTimeout(loadIptvFavorites, 1500));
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

function uploadM3uFile() {
  var fileInp = document.getElementById('m3uFile');
  var msg = document.getElementById('m3uMsg');
  if (!fileInp || !fileInp.files || !fileInp.files[0]) {
    msg.style.color = '#fbbf24';
    msg.textContent = 'Escolha um arquivo .m3u ou .m3u8 primeiro.';
    return;
  }
  var file = fileInp.files[0];
  var baseName = file.name.replace(/\.[^.]+$/, '') || 'Minha Lista';
  var customName = document.getElementById('m3uName').value.trim();
  var finalName = (customName && customName !== 'Minha Lista') ? customName : baseName;
  msg.style.color = '#94a3b8';
  msg.textContent = 'Lendo e salvando ' + file.name + '...';
  var reader = new FileReader();
  reader.onload = function(ev) {
    fetch('/api/iptv/playlist', {
      method: 'POST',
      headers: {'Content-Type': 'application/json'},
      body: JSON.stringify({name: finalName, content: ev.target.result || ''})
    }).then(r => r.json().then(d => ({ok: r.ok, d: d}))).then(res => {
      if (!res.ok || res.d.error) {
        msg.style.color = '#f87171';
        msg.textContent = 'Erro: ' + (res.d.error || 'Falha ao importar arquivo');
        return;
      }
      msg.style.color = '#34d399';
      msg.textContent = 'Arquivo importado! ' + (res.d.channels_found || 0) + ' canais salvos em ' + (res.d.saved_file || 'playlists') + '.';
      fileInp.value = '';
      loadM3uInfo();
    }).catch(e => {
      msg.style.color = '#f87171';
      msg.textContent = 'Erro de rede: ' + e;
    });
  };
  reader.readAsText(file);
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

function refreshSystem() {
  fetch('/api/system/status').then(r => r.json()).then(d => {
    _sysSnapshot = d;
    var pill = document.getElementById('envPill');
    var envMap = {termux: 'Zenfone (Termux)', docker: 'PC (Docker)', host: 'Host Local'};
    var envLabel = envMap[d.env_mode] || d.env_mode || 'Proxy';
    pill.className = 'pill ok';
    pill.textContent = envLabel + ' • ' + (d.local_ip || '') + ':' + (d.port || 7833);

    document.getElementById('sysEnv').textContent = envLabel + ' (' + (d.local_ip || '-') + ':' + (d.port || 7833) + ')';
    document.getElementById('sysUptime').textContent = 'Python ' + (d.python_version || '-') + ' | Uptime: ' + fmtUptime(d.uptime_s) + ' | Auto-Cleanup: ' + (d.auto_cleanup_enabled ? 'ON' : 'OFF');

    var chk = document.getElementById('chkAutoCleanup');
    if (chk && typeof chk._userTouched !== 'boolean') {
      chk.checked = !!d.auto_cleanup_enabled;
    }

    var git = d.git || {};
    if (git.available) {
      document.getElementById('sysGit').textContent = (git.branch || 'main') + ' @ ' + (git.commit || '?') + ' (' + (git.date || '') + ')';
      document.getElementById('sysGitSubject').textContent = git.subject || '';
    } else {
      document.getElementById('sysGit').textContent = 'Docker / Sem .git';
      document.getElementById('sysGitSubject').textContent = 'Atualize via docker compose / git no host';
    }

    var mem = d.memory || {};
    var disk = d.disk || {};
    if (mem.total_mb) {
      var pct = Math.min(100, Math.round(((mem.used_mb || 0) / mem.total_mb) * 100));
      document.getElementById('sysRam').textContent = (mem.available_mb || 0) + ' MB livres / ' + mem.total_mb + ' MB';
      var bar = document.getElementById('sysRamBar');
      bar.style.width = pct + '%';
      bar.style.background = pct > 85 ? '#ef4444' : (pct > 65 ? '#f59e0b' : '#10b981');
    } else {
      document.getElementById('sysRam').textContent = '--';
    }
    var diskTxt = disk.free_gb != null ? ('Disco: ' + disk.free_gb + ' GB livres de ' + disk.total_gb + ' GB') : '';
    if (mem.swap_total_mb) diskTxt += (diskTxt ? ' | ' : '') + 'Swap: ' + mem.swap_free_mb + '/' + mem.swap_total_mb + ' MB';
    document.getElementById('sysDisk').textContent = diskTxt || '--';

    var procs = d.processes || {};
    var px = procs.proxy || {};
    var rv = procs.reviewer || {};
    var sh = procs.sshd || {};
    var svcLines = [];
    svcLines.push('Proxy: ' + (px.running ? ('OK (PID ' + (px.pids || []).join(',') + ', streams: ' + (px.active_stream_count || 0) + ')') : 'Parado'));
    svcLines.push('Reviewer: ' + (rv.running ? ('Ativo' + (rv.pids && rv.pids.length ? (' (PID ' + rv.pids.join(',') + ')') : '')) : 'Parado'));
    if (d.env_mode === 'termux') {
      svcLines.push('SSH (8022): ' + (sh.running ? ('OK (PID ' + (sh.pids || []).join(',') + ')') : 'Parado'));
    }
    document.getElementById('sysServices').innerHTML = svcLines.map(esc).join('<br>');

    var caps = d.capabilities || {};
    document.getElementById('btnGitCheck').disabled = !caps.can_git;
    document.getElementById('btnGitUpdate').disabled = !caps.can_git;
    document.getElementById('btnRestartProxy').style.display = caps.can_restart_proxy ? 'inline-block' : 'none';
    document.getElementById('btnStartSsh').style.display = caps.can_start_ssh ? 'inline-block' : 'none';
    var revBtn = document.getElementById('btnReviewerToggle');
    if (caps.can_toggle_reviewer) {
      revBtn.style.display = 'inline-block';
      if (rv.running) {
        revBtn.className = 'red';
        revBtn.textContent = 'Desligar Slow Reviewer';
      } else {
        revBtn.className = 'green';
        revBtn.textContent = 'Ligar Slow Reviewer';
      }
    } else {
      revBtn.style.display = 'none';
    }
  }).catch(() => {
    var pill = document.getElementById('envPill');
    pill.className = 'pill off';
    pill.textContent = 'Offline / Reconectando';
  });
}

function waitReconnect() {
  if (_reconnecting) return;
  _reconnecting = true;
  var msgEl = document.getElementById('sysActionMsg');
  var pill = document.getElementById('envPill');
  pill.className = 'pill warn';
  pill.textContent = 'Reiniciando...';
  var tries = 0;
  function probe() {
    tries++;
    fetch('/health?_t=' + Date.now()).then(r => {
      if (!r.ok) throw new Error('not ready');
      _reconnecting = false;
      msgEl.style.color = '#34d399';
      msgEl.textContent = 'Proxy voltou online com sucesso!';
      refreshSystem();
      fetchLogs();
    }).catch(() => {
      if (tries >= 20) {
        _reconnecting = false;
        msgEl.style.color = '#f87171';
        msgEl.textContent = 'Demorou para responder; clique em Atualizar para checar.';
        return;
      }
      msgEl.style.color = '#38bdf8';
      msgEl.textContent = 'Proxy reiniciando... reconectando (' + tries + ')';
      setTimeout(probe, 1000);
    });
  }
  setTimeout(probe, 1300);
}

function toggleReviewer() {
  var running = _sysSnapshot && _sysSnapshot.processes && _sysSnapshot.processes.reviewer && _sysSnapshot.processes.reviewer.running;
  sysAction(running ? 'reviewer_stop' : 'reviewer_start');
}

function sysAction(action) {
  var msgEl = document.getElementById('sysActionMsg');
  var outEl = document.getElementById('sysActionOut');
  var chk = document.getElementById('chkAutoCleanup');
  msgEl.style.color = '#38bdf8';
  msgEl.textContent = 'Executando ' + action + '...';
  fetch('/api/system/action', {
    method: 'POST',
    headers: {'Content-Type': 'application/json'},
    body: JSON.stringify({action: action, auto_cleanup: chk ? !!chk.checked : true})
  }).then(r => r.json().then(d => ({ok: r.ok, d: d}))).then(res => {
    var d = res.d || {};
    if (!res.ok || d.ok === false) {
      msgEl.style.color = '#f87171';
      msgEl.textContent = d.error || 'Falha ao executar acao.';
    } else {
      msgEl.style.color = '#34d399';
      msgEl.textContent = 'Concluido!';
    }
    var txt = d.output || d.error || '';
    if (d.pending && d.pending.length) txt += '\n\nCommits pendentes:\n' + d.pending.join('\n');
    if (txt) {
      outEl.style.display = 'block';
      outEl.textContent = txt;
    } else {
      outEl.style.display = 'none';
    }
    if (d.restarting) {
      waitReconnect();
    } else {
      setTimeout(refreshSystem, 400);
    }
  }).catch(e => {
    msgEl.style.color = '#f87171';
    msgEl.textContent = 'Erro de rede: ' + e;
  });
}

function selectLogKind(kind) {
  _logKind = kind;
  ['proxy', 'reviewer', 'tv'].forEach(k => {
    var b = document.getElementById('logBtn-' + k);
    if (b) b.className = (k === kind) ? '' : 'sec';
  });
  fetchLogs();
}

function fetchLogs() {
  var lines = document.getElementById('logLinesSel').value || 200;
  fetch('/api/system/logs?kind=' + encodeURIComponent(_logKind) + '&lines=' + lines).then(r => r.json()).then(d => {
    document.getElementById('logPathLabel').textContent = d.path || '--';
    var box = document.getElementById('logViewer');
    if (!d.exists) {
      box.textContent = '(Arquivo de log ainda nao existe neste ambiente: ' + (d.path || '') + ')';
      return;
    }
    var atBottom = (box.scrollHeight - box.scrollTop - box.clientHeight) < 40;
    box.textContent = (d.lines && d.lines.length) ? d.lines.join('\n') : '(Sem linhas para este filtro ainda)';
    if (atBottom) box.scrollTop = box.scrollHeight;
  }).catch(() => {});
}

document.getElementById('chkAutoCleanup').addEventListener('change', function() {
  this._userTouched = true;
});

refreshStatus();
loadM3uInfo();
loadYtHistory();
loadYtProfile();
refreshSystem();
setInterval(refreshStatus, 4000);
setInterval(() => {
  if (_activeTab === 'server' && !_reconnecting) {
    refreshSystem();
    if (document.getElementById('chkLogAuto').checked) fetchLogs();
  }
}, 3000);
</script>
</body>
</html>
"""


@remote_bp.route("/remote", methods=["GET"])
@remote_bp.route("/", methods=["GET"])
def web_remote():
    """Serve mobile/PC remote control & server admin page."""
    return Response(REMOTE_HTML, mimetype="text/html; charset=utf-8")


TV_PREVIEW_HTML = r"""<!DOCTYPE html>
<html lang="pt-BR">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>Simulador TV MeuTV (960x540)</title>
<style>
  body { font-family: system-ui, sans-serif; background: #070b12; color: #e2e8f0; margin: 0; padding: 14px; display: flex; flex-direction: column; align-items: center; }
  .top { width: 960px; max-width: 100%; display: flex; justify-content: space-between; align-items: center; gap: 10px; margin-bottom: 10px; flex-wrap: wrap; }
  .top h1 { margin: 0; font-size: 18px; color: #60a5fa; }
  .links { display: flex; gap: 8px; align-items: center; flex-wrap: wrap; }
  .btn-link { text-decoration: none; padding: 7px 12px; border-radius: 8px; background: #1e293b; color: #e2e8f0; font-size: 13px; font-weight: 600; border: 1px solid #334155; cursor: pointer; }
  .btn-link.primary { background: #1d4ed8; border-color: #3b82f6; color: #fff; }
  .tv-bezel { background: #000; border: 6px solid #1e293b; border-radius: 10px; box-shadow: 0 18px 40px rgba(0,0,0,0.65); overflow: hidden; max-width: 100%; }
  iframe { display: block; width: 960px; height: 540px; border: 0; background: #0b0f17; }
  .remote-dock { width: 960px; max-width: 100%; margin-top: 12px; background: #111827; border: 1px solid #26334d; border-radius: 10px; padding: 12px 14px; box-sizing: border-box; display: flex; justify-content: space-between; align-items: center; gap: 12px; flex-wrap: wrap; }
  .pad { display: flex; gap: 6px; align-items: center; flex-wrap: wrap; }
  button { padding: 8px 12px; border-radius: 7px; border: 0; background: #2563eb; color: #fff; font-size: 13px; font-weight: 700; cursor: pointer; }
  button.sec { background: #334155; }
  button.c-red { background: #dc2626; }
  button.c-green { background: #059669; }
  button.c-yellow { background: #d97706; }
  button.c-blue { background: #2563eb; }
  .note { font-size: 12px; color: #94a3b8; width: 960px; max-width: 100%; margin-top: 8px; line-height: 1.45; }
</style>
</head>
<body>
  <div class="top">
    <h1>Simulador TV Samsung Orsay (960x540)</h1>
    <div class="links">
      <button class="btn-link primary" onclick="reloadTv()">Recarregar App (F5)</button>
      <a class="btn-link" href="/remote">Voltar p/ Controle &amp; Admin (/remote)</a>
    </div>
  </div>

  <div class="tv-bezel">
    <iframe id="tvFrame" src="/tv-app/index.html" tabindex="0"></iframe>
  </div>

  <div class="remote-dock">
    <div class="pad">
      <button class="sec" onclick="sendTvKey(37)">&larr;</button>
      <button class="sec" onclick="sendTvKey(38)">&uarr;</button>
      <button class="sec" onclick="sendTvKey(40)">&darr;</button>
      <button class="sec" onclick="sendTvKey(39)">&rarr;</button>
      <button onclick="sendTvKey(13)">OK</button>
      <button class="sec" onclick="sendTvKey(27)">Voltar</button>
      <button class="sec" onclick="sendTvKey(10252)">Play/Pause</button>
      <button class="sec" onclick="sendTvKey(68)">CH+</button>
      <button class="sec" onclick="sendTvKey(65)">CH-</button>
    </div>
    <div class="pad">
      <button class="c-red" onclick="sendTvKey(403)">Vermelho (F1)</button>
      <button class="c-green" onclick="sendTvKey(404)">Verde (F2)</button>
      <button class="c-yellow" onclick="sendTvKey(405)">Amarelo (F3)</button>
      <button class="c-blue" onclick="sendTvKey(406)">Azul (F4)</button>
    </div>
  </div>

  <div class="note">
    <strong>Teclado do PC funciona direto na TV:</strong> Setas (&larr;&uarr;&darr;&rarr;), Enter = OK, Esc = Voltar, F1/F2/F3/F4 = Cores. No video: <strong>&larr;/&rarr;</strong> volta/avanca 30s, <strong>&darr;</strong> abre miniaturas + pesquisas, <strong>CH+/CH-</strong> proximo/anterior.
    <em>Obs:</em> no simulador, YouTube e canais H.264 tocam ao vivo via MP4 fragmentado; canais H.265/HEVC rodam apenas na TV Samsung.
  </div>

<script>
function sendTvKey(code) {
  var fr = document.getElementById('tvFrame');
  if (!fr || !fr.contentWindow) return;
  try {
    if (fr.contentWindow.Main && typeof fr.contentWindow.Main.onKeyDown === 'function') {
      fr.contentWindow.Main.onKeyDown({ keyCode: code });
    }
    fr.contentWindow.focus();
  } catch (e) {}
}
function reloadTv() {
  var fr = document.getElementById('tvFrame');
  if (fr) {
    fr.src = '/tv-app/index.html?_t=' + Date.now();
  }
}
window.addEventListener('keydown', function(ev) {
  var code = ev.keyCode || 0;
  if ([37, 38, 39, 40, 112, 113, 114, 115].indexOf(code) !== -1) {
    ev.preventDefault();
  }
  sendTvKey(code);
});
window.addEventListener('load', function() {
  var fr = document.getElementById('tvFrame');
  if (fr) setTimeout(function() { try { fr.contentWindow.focus(); } catch (e) {} }, 300);
});
</script>
</body>
</html>
"""


@remote_bp.route("/tv", methods=["GET"])
def tv_preview_page():
    """Serve browser-based 960x540 simulator framing the actual Samsung TV app."""
    if not (APP_DIR / "index.html").is_file():
        return Response("Pasta /app nao encontrada neste ambiente (rode no Zenfone ou monte ./app).", status=404)
    return Response(TV_PREVIEW_HTML, mimetype="text/html; charset=utf-8")


@remote_bp.route("/tv-app/", methods=["GET"])
@remote_bp.route("/tv-app/<path:asset>", methods=["GET"])
def tv_app_assets(asset: str = "index.html"):
    """Serve app/ static assets safely for browser UX testing before TV sync."""
    if "$MANAGER_WIDGET" in asset:
        return Response("/* Samsung Orsay SDK stub for browser preview */\n", mimetype="application/javascript")
    if not APP_DIR.is_dir():
        return Response("App directory not available", status=404)
    candidate = (APP_DIR / asset).resolve()
    try:
        candidate.relative_to(APP_DIR)
    except ValueError:
        return Response("Forbidden", status=403)
    if not candidate.is_file():
        return Response("Not found", status=404)
    mime, _ = mimetypes.guess_type(str(candidate))
    resp = send_from_directory(str(APP_DIR), asset, mimetype=mime or "application/octet-stream")
    resp.headers["Cache-Control"] = "no-store"
    return resp
