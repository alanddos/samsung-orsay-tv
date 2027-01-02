"""Web Remote Control, Server Admin & TV App Browser Preview."""
import mimetypes
import os
from pathlib import Path
from flask import Blueprint, Response, redirect, send_from_directory

from .mobile_remote import MOBILE_REMOTE_HTML

remote_bp = Blueprint("remote", __name__)
APP_DIR = Path(os.environ.get("APP_DIR") or (Path(__file__).resolve().parents[2] / "app")).resolve()

REMOTE_HTML = r"""<!DOCTYPE html>
<html lang="pt-BR">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>MeuTV Contas &amp; Servidor</title>
<style>
  * { box-sizing: border-box; }
  body { font-family: system-ui, -apple-system, Segoe UI, Roboto, sans-serif; background: #0b0f17; color: #e2e8f0; margin: 0; padding: 16px; max-width: 960px; margin-inline: auto; }
  .header { display: flex; justify-content: space-between; align-items: center; gap: 10px; margin-bottom: 12px; flex-wrap: wrap; }
  h1 { font-size: 20px; color: #60a5fa; margin: 0; }
  .secret-box { background: #064e3b; border: 1px solid #059669; color: #d1fae5; border-radius: 10px; padding: 12px 14px; margin: 10px 0 14px; }
  .secret-code { font-family: ui-monospace, SFMono-Regular, Menlo, monospace; font-size: 22px; font-weight: 800; letter-spacing: 0.14em; color: #fff; margin: 6px 0; }
  .secret-link { font-family: ui-monospace, SFMono-Regular, Menlo, monospace; font-size: 12px; word-break: break-all; color: #a7f3d0; }
  .pill { display: inline-flex; align-items: center; gap: 4px; font-size: 11px; font-weight: 700; padding: 3px 9px; border-radius: 999px; background: #1e293b; color: #cbd5e1; border: 1px solid #334155; white-space: nowrap; }
  .pill.ok { background: #064e3b; color: #6ee7b7; border-color: #059669; }
  .pill.warn { background: #451a03; color: #fcd34d; border-color: #d97706; }
  .pill.off { background: #450a0a; color: #fca5a5; border-color: #dc2626; }
  .pill.blue { background: #172554; color: #93c5fd; border-color: #2563eb; }
  .pill.purple { background: #2e1065; color: #d8b4fe; border-color: #7c3aed; }
  .tabs { display: flex; gap: 8px; margin-bottom: 14px; flex-wrap: wrap; }
  .tab-btn { flex: 1; min-width: 140px; padding: 10px 14px; border-radius: 9px; border: 1px solid #26334d; background: #111827; color: #94a3b8; font-size: 14px; font-weight: 700; cursor: pointer; margin: 0; }
  .tab-btn.active { background: #1d4ed8; color: #fff; border-color: #3b82f6; }
  .card { background: #161e2e; border: 1px solid #26334d; border-radius: 12px; padding: 14px; margin-bottom: 14px; }
  .card-title { font-size: 14px; font-weight: 700; color: #cbd5e1; margin-bottom: 10px; }
  label { display: block; font-size: 12px; color: #94a3b8; margin-bottom: 5px; }
  input[type=text], input:not([type]), select { width: 100%; padding: 9px 11px; border-radius: 8px; border: 1px solid #334155; background: #0f172a; color: #fff; font-size: 14px; margin-bottom: 8px; }
  input[type=file] { color: #94a3b8; font-size: 13px; margin-bottom: 8px; max-width: 100%; }
  button { padding: 8px 13px; border-radius: 8px; border: 0; background: #2563eb; color: #fff; font-size: 13px; font-weight: 600; cursor: pointer; margin-right: 6px; margin-bottom: 6px; }
  button.sm { padding: 5px 9px; font-size: 12px; margin: 0; }
  button:disabled { opacity: 0.5; cursor: not-allowed; }
  button.sec { background: #334155; }
  button.green { background: #059669; }
  button.amber { background: #d97706; }
  button.red { background: #dc2626; }
  .item { display: flex; justify-content: space-between; align-items: center; gap: 10px; padding: 8px 0; border-bottom: 1px solid #1e293b; flex-wrap: wrap; }
  .item:last-child { border-bottom: 0; }
  .meta { font-size: 12px; color: #94a3b8; line-height: 1.45; }
  #status { font-size: 14px; color: #34d399; }
  .grid-4 { display: grid; grid-template-columns: repeat(auto-fit, minmax(160px, 1fr)); gap: 10px; margin-bottom: 14px; }
  .grid-2 { display: grid; grid-template-columns: repeat(auto-fit, minmax(220px, 1fr)); gap: 10px; margin-bottom: 10px; }
  .stat-box { background: #0f172a; border: 1px solid #1e293b; border-radius: 10px; padding: 10px 12px; }
  .stat-k { font-size: 11px; text-transform: uppercase; letter-spacing: 0.04em; color: #64748b; margin-bottom: 4px; }
  .stat-v { font-size: 16px; font-weight: 700; color: #f1f5f9; word-break: break-word; }
  .bar-track { height: 6px; background: #1e293b; border-radius: 4px; overflow: hidden; margin-top: 5px; }
  .bar-fill { height: 100%; background: #3b82f6; width: 0%; transition: width 0.25s; }
  .chk-row { display: flex; align-items: center; gap: 8px; font-size: 13px; color: #cbd5e1; margin: 8px 0 10px; cursor: pointer; }
  .chk-row input { width: auto; margin: 0; }
  .term-out { background: #090d14; border: 1px solid #1e293b; border-radius: 8px; padding: 10px 12px; font-family: ui-monospace, SFMono-Regular, Menlo, monospace; font-size: 12px; line-height: 1.45; color: #cbd5e1; white-space: pre-wrap; word-break: break-word; max-height: 300px; overflow-y: auto; margin: 8px 0 0; }
  .toolbar { display: flex; align-items: center; gap: 8px; flex-wrap: wrap; }
  .acct-card { background: #111827; border: 1px solid #26334d; border-radius: 12px; padding: 14px; margin-bottom: 12px; }
  .acct-card.live { border-color: #059669; box-shadow: 0 0 0 1px rgba(16,185,129,0.2); }
  .acct-head { display: flex; justify-content: space-between; align-items: flex-start; gap: 10px; flex-wrap: wrap; padding-bottom: 10px; border-bottom: 1px solid #1e293b; }
  .acct-title { font-size: 16px; font-weight: 800; color: #f8fafc; display: flex; align-items: center; gap: 7px; flex-wrap: wrap; }
  .acct-actions { display: flex; gap: 6px; flex-wrap: wrap; }
  .acct-grid { display: grid; grid-template-columns: repeat(auto-fit, minmax(240px, 1fr)); gap: 10px; margin-top: 10px; }
  .sub-box { background: #0b1220; border: 1px solid #1e293b; border-radius: 9px; padding: 10px; }
  .sub-h { font-size: 11px; font-weight: 700; text-transform: uppercase; letter-spacing: 0.05em; color: #64748b; margin-bottom: 7px; display: flex; justify-content: space-between; align-items: center; }
  .sub-row { display: flex; justify-content: space-between; align-items: center; gap: 6px; padding: 5px 0; border-bottom: 1px solid #162033; font-size: 12px; }
  .sub-row:last-child { border-bottom: 0; }
  .sub-name { color: #e2e8f0; font-weight: 600; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; max-width: 190px; }
  .sub-sub { font-size: 11px; color: #94a3b8; }
  .live-card { display: flex; justify-content: space-between; align-items: center; gap: 10px; flex-wrap: wrap; background: #0b1726; border: 1px solid #1e3a5f; border-radius: 10px; padding: 10px 12px; margin-bottom: 8px; }
  .chip { display: inline-flex; align-items: center; gap: 5px; background: #0f172a; border: 1px solid #26334d; border-radius: 999px; padding: 3px 8px; font-size: 11px; color: #cbd5e1; margin: 2px 4px 2px 0; }
  .chip a { color: #f87171; text-decoration: none; font-weight: 800; margin-left: 2px; }
</style>
</head>
<body>
  <div class="header">
    <div>
      <h1>MeuTV • Gerenciador de Contas</h1>
      <div class="meta">Acesso controlado por código — cada conta reúne dispositivos, favoritos e onde parou</div>
    </div>
    <div style="display:flex; align-items:center; gap:8px; flex-wrap:wrap;">
      <a href="/remote" style="text-decoration:none; padding:6px 12px; border-radius:999px; background:#059669; color:#fff; font-size:12px; font-weight:700;">Controle (/remote)</a>
      <a href="/tv" style="text-decoration:none; padding:6px 12px; border-radius:999px; background:#1d4ed8; color:#fff; font-size:12px; font-weight:700;">Abrir Player (/tv)</a>
      <a href="/sair" style="text-decoration:none; padding:6px 12px; border-radius:999px; background:#334155; color:#e2e8f0; font-size:12px; font-weight:600;">Sair</a>
      <span id="envPill" class="pill">Conectando...</span>
    </div>
  </div>

  <div class="tabs">
    <button id="tabBtn-accounts" class="tab-btn active" onclick="switchTab('accounts')">Contas &amp; Ao Vivo</button>
    <button id="tabBtn-iptv" class="tab-btn" onclick="switchTab('iptv')">IPTV &amp; Listas</button>
    <button id="tabBtn-server" class="tab-btn" onclick="switchTab('server')">Servidor &amp; Controle</button>
  </div>

  <!-- ABA 1: CONTAS & AO VIVO -->
  <div id="tab-accounts">
    <div class="grid-4">
      <div class="stat-box">
        <div class="stat-k">Assistindo Agora</div>
        <div class="stat-v" id="kpiLive" style="color:#34d399;">0</div>
      </div>
      <div class="stat-box">
        <div class="stat-k">Contas Ativas</div>
        <div class="stat-v" id="kpiAccounts">--</div>
      </div>
      <div class="stat-box">
        <div class="stat-k">Dispositivos Online</div>
        <div class="stat-v" id="kpiOnline">--</div>
      </div>
      <div class="stat-box">
        <div class="stat-k">Canais IPTV</div>
        <div class="stat-v" id="kpiChannels">--</div>
      </div>
    </div>

    <div class="card">
      <div class="header" style="margin-bottom:8px;">
        <div class="card-title" style="margin:0;">Assistindo Agora (Ao Vivo &amp; VOD)</div>
        <button class="sec sm" onclick="loadAccountsDashboard(true)">Atualizar</button>
      </div>
      <div id="liveViewersBox" class="meta">Carregando atividade ao vivo...</div>
    </div>

    <div class="card">
      <div class="header" style="margin-bottom:6px;">
        <div class="card-title" style="margin:0;">Contas &amp; Códigos de Acesso</div>
        <div class="toolbar">
          <button class="green sm" onclick="toggleCreateAccount()">+ Nova Conta</button>
          <button class="sec sm" onclick="loadAccountsDashboard(true)">Atualizar</button>
        </div>
      </div>

      <div id="accCreateBox" style="display:none; padding:12px; margin:8px 0 12px; background:#0b1220; border:1px solid #26334d; border-radius:10px;">
        <div class="grid-2">
          <div>
            <label>Nome da Conta (ex.: Alan, Mãe, Sala)</label>
            <input id="accName" placeholder="Ex: Mãe" maxlength="60" />
          </div>
          <div>
            <label>Validade</label>
            <select id="accDays">
              <option value="7">7 dias</option>
              <option value="30">30 dias</option>
              <option value="90" selected>90 dias</option>
              <option value="365">1 ano</option>
              <option value="0">Sem validade</option>
            </select>
          </div>
          <div>
            <label>Papel</label>
            <select id="accRole">
              <option value="family" selected>Parente (Só assistir TV)</option>
              <option value="admin">Administrador (Painel + TV)</option>
            </select>
          </div>
          <div>
            <label>Processamento / Buffer</label>
            <select id="accProcMode">
              <option value="auto" selected>Automático (Web ext: cliente • LAN/TV: servidor)</option>
              <option value="client">Cliente (PC / TV rápida — incl. LAN)</option>
              <option value="server">Servidor (TV antiga / Zenfone)</option>
            </select>
          </div>
          <div>
            <label>Código personalizado (opcional)</label>
            <input id="accCustomCode" placeholder="Vazio = gerar XXXX-XXXX" maxlength="24" />
          </div>
        </div>
        <button class="green" onclick="createAccess()">Gerar Código e Link</button>
        <button class="sec" onclick="toggleCreateAccount(false)">Fechar</button>
        <div id="accCreateMsg" class="meta" style="margin-top:6px;"></div>
      </div>

      <div id="accSecretBox" class="secret-box" style="display:none;"></div>
      <div id="accAccountsList" class="meta">Carregando contas...</div>
    </div>

    <div class="card" id="unassignedCard" style="display:none;">
      <div class="header" style="margin-bottom:8px;">
        <div>
          <div class="card-title" style="margin:0;">Dispositivos Avulsos / Histórico Pré-Código</div>
          <div class="meta">Dispositivos antigos sem conta vinculada; você pode migrar o histórico para uma conta existente.</div>
        </div>
      </div>
      <div id="unassignedDevicesList" class="meta"></div>
    </div>
  </div>

  <!-- ABA 2: IPTV & LISTAS -->
  <div id="tab-iptv" style="display:none;">
    <div class="card">
      <div class="card-title">Adicionar Lista IPTV (.m3u / .m3u8)</div>
      <input id="m3uName" placeholder="Nome da lista (ex: Canais)" value="Minha Lista" />
      <input id="m3uUrl" placeholder="https://.../lista.m3u" />
      <button onclick="addM3u()">Salvar Lista IPTV</button>
      <button class="red" onclick="clearM3u()">Limpar Listas</button>

      <div style="margin-top:10px; padding-top:10px; border-top:1px solid #1e293b;">
        <label>Ou enviar arquivo .m3u / .m3u8 direto do PC/Celular</label>
        <div class="toolbar">
          <input id="m3uFile" type="file" accept=".m3u,.m3u8,.txt" style="margin:0;" />
          <button class="sec" onclick="uploadM3uFile()">Enviar Arquivo .m3u</button>
        </div>
      </div>

      <div id="m3uMsg" class="meta" style="margin-top:6px;"></div>
      <div style="margin-top:10px; padding-top:10px; border-top:1px solid #1e293b;">
        <div class="meta" id="healthSummary" style="margin-bottom:8px;">Qualificação de canais: carregando...</div>
        <button class="sec" onclick="runCleanup('scan')">Verificar Servidores &amp; Limpar Offline</button>
        <button class="sec" onclick="runCleanup('scan_res')">Testar + Medir Qualidade</button>
        <button onclick="runReviewSlow('slow_and_bad')">Revisar Conexões Lentas</button>
        <button class="sec" onclick="runReviewSlow('all')">Medir Velocidade (Todos)</button>
        <button class="sec" onclick="runCleanup('reset')">Resetar Qualificações</button>
        <div id="cleanupStatus" class="meta" style="margin-top:4px;"></div>
        <div id="reviewSlowStatus" class="meta" style="margin-top:4px;"></div>
      </div>

      <div style="margin-top:10px; padding-top:10px; border-top:1px solid #1e293b;">
        <div class="toolbar">
          <div class="meta" id="epgStatusBox">Guia EPG: verificando...</div>
          <button class="sec sm" onclick="refreshEpgNow()">Atualizar Guia EPG</button>
        </div>
        <div id="iptvFavBox" class="meta" style="margin-top:8px;"></div>
      </div>

      <div style="margin-top:10px; padding-top:10px; border-top:1px solid #1e293b;">
        <div class="toolbar">
          <div class="meta" style="color:#cbd5e1;font-weight:bold;">Atualização via GitHub (Commits)</div>
          <button class="sec sm" onclick="runGitSync(false)">Verificar Atualizações</button>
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

  <!-- ABA 3: SERVIDOR & CONTROLE -->
  <div id="tab-server" style="display:none;">
    <div class="card">
      <div class="header" style="margin-bottom:10px;">
        <div class="card-title" style="margin:0;">Status do Servidor</div>
        <button class="sec sm" onclick="refreshSystem()">Atualizar</button>
      </div>

      <div class="grid-2">
        <div class="stat-box">
          <div class="stat-k">Ambiente &amp; Endereço</div>
          <div class="stat-v" id="sysEnv">--</div>
          <div class="meta" id="sysUptime">--</div>
        </div>
        <div class="stat-box">
          <div class="stat-k">Código (Git)</div>
          <div class="stat-v" id="sysGit">--</div>
          <div class="meta" id="sysGitSubject">--</div>
        </div>
        <div class="stat-box">
          <div class="stat-k">Memória RAM</div>
          <div class="stat-v" id="sysRam">--</div>
          <div class="bar-track"><div id="sysRamBar" class="bar-fill"></div></div>
          <div class="meta" id="sysDisk" style="margin-top:4px;">--</div>
        </div>
        <div class="stat-box">
          <div class="stat-k">Serviços</div>
          <div class="meta" id="sysServices" style="color:#e2e8f0;">Carregando...</div>
        </div>
      </div>
    </div>

    <div class="card">
      <div class="card-title">Manutenção &amp; Controle (1 clique)</div>
      <label class="chk-row">
        <input id="chkAutoCleanup" type="checkbox" checked />
        <span>Ativar limpeza automática de canais ao reiniciar proxy</span>
      </label>
      <div>
        <button class="sec" id="btnGitCheck" onclick="sysAction('git_check')">Verificar Atualizações</button>
        <button id="btnGitUpdate" onclick="sysAction('git_update_restart')">Atualizar (Git) &amp; Reiniciar Proxy</button>
        <button class="red" id="btnGitRollback" style="display:none;" onclick="confirmRollback()">Voltar Versão Anterior</button>
        <button class="sec" id="btnRestartProxy" onclick="sysAction('restart_proxy')">Reiniciar Proxy</button>
        <button class="green" id="btnReviewerToggle" onclick="toggleReviewer()">Ligar Slow Reviewer</button>
        <button class="sec" id="btnStartSsh" onclick="sysAction('start_ssh')">Garantir SSH (8022)</button>
      </div>
      <div id="sysRollbackBanner" class="meta" style="display:none;margin-top:8px;padding:8px 10px;border-radius:8px;background:#451a03;border:1px solid #d97706;color:#fde68a;"></div>
      <div id="sysActionMsg" class="meta" style="margin-top:6px;"></div>
      <pre id="sysActionOut" class="term-out" style="display:none;"></pre>
    </div>

    <div class="card">
      <div class="header" style="margin-bottom:8px;">
        <div class="card-title" style="margin:0;">Controle Remoto &amp; Cast na TV</div>
        <div id="status">Carregando status...</div>
      </div>
      <div style="margin-bottom:10px;">
        <button onclick="api('/playpause')">Play / Pause</button>
        <button class="sec" onclick="api('/previous')">Anterior</button>
        <button class="sec" onclick="api('/next')">Próximo</button>
        <button class="red" onclick="api('/stop')">Parar</button>
      </div>
      <label>Enviar Link direto do YouTube / Vídeo para a TV</label>
      <input id="castUrl" placeholder="https://www.youtube.com/watch?v=..." />
      <button onclick="sendCast('video')">Tocar Vídeo na TV</button>
      <button class="sec" onclick="sendCast('music')">Tocar Música</button>
      <div style="margin-top:10px; padding-top:10px; border-top:1px solid #1e293b;">
        <label>Buscar no YouTube para mandar para a TV</label>
        <input id="ytQuery" placeholder="Ex: Podpah, lo-fi, documentário..." onkeydown="if(event.key==='Enter') searchYt();" />
        <button onclick="searchYt()">Buscar</button>
        <button class="sec" onclick="addYtHistoryFromInput()">Salvar Atalho</button>
        <div id="ytHistoryBox" class="meta" style="margin-top:8px;"></div>
        <div id="ytProfileBox" class="meta" style="margin-top:6px;"></div>
        <div id="ytResults"></div>
      </div>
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
var _activeTab = 'accounts';
var _logKind = 'proxy';
var _sysSnapshot = null;
var _reconnecting = false;
var _accountsCache = [];
var _accInFlight = false;
var _accPatchBusy = 0;
var _accPatchUntil = 0;
var _m3uInFlight = false;
var _sysInFlight = false;
var _lastKpiSummaryTs = 0;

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

function fmtDuration(sec) {
  sec = Math.max(0, Math.floor(sec || 0));
  var h = Math.floor(sec / 3600);
  var m = Math.floor((sec % 3600) / 60);
  var s = sec % 60;
  if (h > 0) return h + 'h ' + (m < 10 ? '0' : '') + m + 'm';
  if (m > 0) return m + 'm';
  return s + 's';
}

function fmtDate(ts) {
  if (!ts) return 'nunca';
  try { return new Date(ts * 1000).toLocaleString('pt-BR'); } catch (e) { return String(ts); }
}

function switchTab(name) {
  _activeTab = name;
  ['accounts', 'iptv', 'server'].forEach(function(t) {
    var el = document.getElementById('tab-' + t);
    var btn = document.getElementById('tabBtn-' + t);
    if (el) el.style.display = (t === name) ? 'block' : 'none';
    if (btn) btn.className = 'tab-btn' + (t === name ? ' active' : '');
  });
  if (name === 'accounts') {
    loadAccountsDashboard();
  } else if (name === 'iptv') {
    loadM3uInfo();
  } else if (name === 'server') {
    refreshSystem();
    refreshStatus();
    loadYtHistory();
    loadYtProfile();
    fetchLogs();
  }
}

function toggleCreateAccount(force) {
  var box = document.getElementById('accCreateBox');
  if (!box) return;
  var show = (typeof force === 'boolean') ? force : (box.style.display === 'none');
  box.style.display = show ? 'block' : 'none';
}

var _lastCreatedCred = null;

function copyText(txt, msgId, label) {
  function done() {
    var el = document.getElementById(msgId);
    if (el) { el.style.color = '#34d399'; el.textContent = label + ' copiado!'; }
  }
  if (navigator.clipboard && navigator.clipboard.writeText) {
    navigator.clipboard.writeText(txt).then(done).catch(function(){});
  } else {
    var ta = document.createElement('textarea');
    ta.value = txt; document.body.appendChild(ta); ta.select();
    try { document.execCommand('copy'); done(); } catch (e) {}
    document.body.removeChild(ta);
  }
}

function copyCred(kind) {
  if (!_lastCreatedCred) return;
  if (kind === 'code') copyText(_lastCreatedCred.code || '', 'accSecretMsg', 'Código');
  else if (kind === 'link') copyText(_lastCreatedCred.invite_url || '', 'accSecretMsg', 'Link');
  else {
    var msg = 'Acesse a MeuTV pelo link: ' + (_lastCreatedCred.invite_url || '') +
      '\nOu digite o código na TV/Celular: ' + (_lastCreatedCred.code || '');
    copyText(msg, 'accSecretMsg', 'Convite');
  }
}

function showSecretBox(data, titleText) {
  _lastCreatedCred = data;
  var box = document.getElementById('accSecretBox');
  if (!box) return;
  box.style.display = 'block';
  box.innerHTML =
    '<div style="display:flex;justify-content:space-between;align-items:center;">' +
      '<div style="font-weight:700;">' + esc(titleText) + ' (salve agora — só exibido uma vez):</div>' +
      '<button class="sec sm" onclick="document.getElementById(\'accSecretBox\').style.display=\'none\'">Fechar</button>' +
    '</div>' +
    '<div class="secret-code">' + esc(data.code || '') + '</div>' +
    '<div class="secret-link">Link direto: ' + esc(data.invite_url || '') + '</div>' +
    '<div style="margin-top:10px;">' +
      '<button onclick="copyCred(\'code\')">Copiar Código</button>' +
      '<button class="sec" onclick="copyCred(\'link\')">Copiar Link</button>' +
      '<button class="sec" onclick="copyCred(\'msg\')">Copiar Mensagem</button>' +
    '</div>' +
    '<div id="accSecretMsg" class="meta" style="margin-top:6px;color:#a7f3d0;"></div>';
}

function createAccess() {
  var name = document.getElementById('accName').value.trim();
  var days = parseInt(document.getElementById('accDays').value, 10);
  var role = document.getElementById('accRole').value;
  var procModeEl = document.getElementById('accProcMode');
  var procMode = procModeEl ? procModeEl.value : 'auto';
  var code = document.getElementById('accCustomCode').value.trim();
  var msg = document.getElementById('accCreateMsg');
  if (!name) { msg.style.color = '#fbbf24'; msg.textContent = 'Informe o nome da conta.'; return; }
  msg.style.color = '#38bdf8'; msg.textContent = 'Gerando acesso...';
  fetch('/api/access/tokens', {
    method: 'POST',
    headers: {'Content-Type': 'application/json'},
    body: JSON.stringify({name: name, days: isNaN(days) ? 90 : days, role: role, proc_mode: procMode, code: code})
  }).then(function(r){ return r.json().then(function(d){ return {ok: r.ok, d: d}; }); }).then(function(res){
    if (!res.ok || !res.d.ok) {
      msg.style.color = '#f87171';
      msg.textContent = 'Erro: ' + ((res.d && res.d.error) || 'falha ao criar');
      return;
    }
    msg.style.color = '#34d399';
    msg.textContent = 'Conta criada para ' + name + '.';
    document.getElementById('accName').value = '';
    document.getElementById('accCustomCode').value = '';
    toggleCreateAccount(false);
    showSecretBox(res.d, 'Acesso para ' + name);
    loadAccountsDashboard();
  }).catch(function(e){ msg.style.color = '#f87171'; msg.textContent = 'Erro de rede: ' + e; });
}

function extendAccess(tid, days) {
  fetch('/api/access/tokens/' + encodeURIComponent(tid) + '/extend', {
    method: 'POST',
    headers: {'Content-Type': 'application/json'},
    body: JSON.stringify({days: days})
  }).then(function(){ loadAccountsDashboard(); });
}

function renameAccount(tid, oldName) {
  var nextName = prompt('Novo nome da conta:', oldName || '');
  if (!nextName || !nextName.trim()) return;
  fetch('/api/access/tokens/' + encodeURIComponent(tid), {
    method: 'PATCH',
    headers: {'Content-Type': 'application/json'},
    body: JSON.stringify({name: nextName.trim()})
  }).then(function(){ loadAccountsDashboard(); });
}

function rotateAccess(tid, name) {
  if (!confirm('Gerar novo código para "' + (name || tid) + '"? O código atual deixará de funcionar.')) return;
  fetch('/api/access/tokens/' + encodeURIComponent(tid) + '/rotate', {
    method: 'POST',
    headers: {'Content-Type': 'application/json'},
    body: JSON.stringify({})
  }).then(function(r){ return r.json().then(function(d){ return {ok: r.ok, d: d}; }); }).then(function(res){
    if (res.ok && res.d && res.d.ok) {
      showSecretBox(res.d, 'Novo código para ' + (name || tid));
      loadAccountsDashboard();
    }
  });
}

function revokeAccess(tid, name) {
  if (!confirm('Revogar acesso de "' + (name || tid) + '"? A sessão cairá imediatamente.')) return;
  fetch('/api/access/tokens/' + encodeURIComponent(tid) + '/revoke', {
    method: 'POST',
    headers: {'Content-Type': 'application/json'},
    body: '{}'
  }).then(function(){ loadAccountsDashboard(); });
}

function deleteAccess(tid, name) {
  if (!confirm('Excluir permanentemente o registro revogado "' + (name || tid) + '"?')) return;
  fetch('/api/access/tokens/' + encodeURIComponent(tid), { method: 'DELETE' })
    .then(function(){ loadAccountsDashboard(); });
}

function renameDevice(devId, oldName) {
  var next = prompt('Apelido para este dispositivo (ex.: TV da Sala, Celular):', oldName || '');
  if (!next || !next.trim()) return;
  fetch('/api/devices/' + encodeURIComponent(devId), {
    method: 'PATCH',
    headers: {'Content-Type': 'application/json'},
    body: JSON.stringify({name: next.trim()})
  }).then(function(){ loadAccountsDashboard(); });
}

function _isEditingAccounts() {
  if (_accPatchBusy > 0 || Date.now() < _accPatchUntil) return true;
  try {
    var ae = document.activeElement;
    var box = document.getElementById('accountsList');
    if (ae && box && box.contains(ae) && (ae.tagName === 'SELECT' || ae.tagName === 'INPUT')) {
      return true;
    }
  } catch (e) {}
  return false;
}

function setAccountProcMode(tid, mode) {
  _accPatchBusy++;
  _accPatchUntil = Date.now() + 3000;
  fetch('/api/access/tokens/' + encodeURIComponent(tid), {
    method: 'PATCH',
    headers: {'Content-Type': 'application/json'},
    body: JSON.stringify({proc_mode: mode || 'auto'})
  }).then(function(r){
    if (!r.ok) return r.text().then(function(t){ throw new Error('HTTP ' + r.status + ': ' + t); });
    return r.json();
  }).then(function(){
    _accPatchUntil = Date.now() + 1000;
    loadAccountsDashboard(true);
  }).catch(function(err){
    alert('Não foi possível salvar configuração da conta: ' + (err && err.message ? err.message : err));
    loadAccountsDashboard(true);
  }).finally(function(){
    _accPatchBusy = Math.max(0, _accPatchBusy - 1);
  });
}

function setDeviceProcMode(devId, mode) {
  _accPatchBusy++;
  _accPatchUntil = Date.now() + 3000;
  fetch('/api/devices/' + encodeURIComponent(devId), {
    method: 'PATCH',
    headers: {'Content-Type': 'application/json'},
    body: JSON.stringify({proc_mode: mode || ''})
  }).then(function(r){
    if (!r.ok) return r.text().then(function(t){ throw new Error('HTTP ' + r.status + ': ' + t); });
    return r.json();
  }).then(function(){
    _accPatchUntil = Date.now() + 1000;
    loadAccountsDashboard(true);
  }).catch(function(err){
    alert('Não foi possível salvar configuração do dispositivo: ' + (err && err.message ? err.message : err));
    loadAccountsDashboard(true);
  }).finally(function(){
    _accPatchBusy = Math.max(0, _accPatchBusy - 1);
  });
}

function unlinkDevice(tid, devId) {
  if (!confirm('Desvincular dispositivo "' + devId + '" desta conta?')) return;
  fetch('/api/access/tokens/' + encodeURIComponent(tid) + '/unlink-device', {
    method: 'POST',
    headers: {'Content-Type': 'application/json'},
    body: JSON.stringify({device_id: devId})
  }).then(function(){ loadAccountsDashboard(); });
}

function delAccountResume(tid, key) {
  fetch('/api/access/accounts/' + encodeURIComponent(tid) + '/resumes?key=' + encodeURIComponent(key), {
    method: 'DELETE'
  }).then(function(){ loadAccountsDashboard(); });
}

function delAccountFav(tid, cid) {
  fetch('/api/access/accounts/' + encodeURIComponent(tid) + '/favorites?cid=' + encodeURIComponent(cid), {
    method: 'DELETE'
  }).then(function(){ loadAccountsDashboard(); });
}

function migrateScopeToAccount(srcScope) {
  var sel = document.getElementById('migSel-' + srcScope);
  if (!sel || !sel.value) return;
  var tid = sel.value;
  var msg = document.getElementById('migMsg-' + srcScope);
  if (msg) msg.textContent = 'Migrando dados...';
  fetch('/api/access/tokens/' + encodeURIComponent(tid) + '/migrate', {
    method: 'POST',
    headers: {'Content-Type': 'application/json'},
    body: JSON.stringify({source_scope: srcScope})
  }).then(function(r){ return r.json(); }).then(function(res){
    if (res && res.ok) loadAccountsDashboard();
    else if (msg) msg.textContent = (res && res.error) || 'Erro na migração';
  }).catch(function(e){ if (msg) msg.textContent = 'Erro: ' + e; });
}

function renderLiveViewers(viewers) {
  var box = document.getElementById('liveViewersBox');
  if (!box) return;
  if (!viewers || !viewers.length) {
    box.innerHTML = '<span class="meta">Ninguém assistindo neste momento.</span>';
    return;
  }
  box.innerHTML = viewers.map(function(v) {
    var who = v.account_name || (v.device_id || 'Sem conta');
    var kindLabel = (v.kind === 'vod') ? 'VOD' : ((v.kind === 'local') ? 'PC' : 'AO VIVO');
    var kindCls = (v.kind === 'vod') ? 'purple' : 'ok';
    var progressTxt = '';
    if (v.pos_sec > 0) {
      progressTxt = fmtDuration(v.pos_sec) + (v.dur_sec ? (' / ' + fmtDuration(v.dur_sec)) : '');
    } else if (v.kbps > 0) {
      progressTxt = (v.kbps >= 1000 ? ((v.kbps / 1000).toFixed(1) + ' Mbps') : (Math.round(v.kbps) + ' kbps'));
    }
    var devBadge = v.device_id ? (' • ' + esc(v.device_id)) : '';
    return '<div class="live-card">' +
      '<div>' +
        '<div style="font-weight:700;color:#f8fafc;">' + esc(v.title || 'Reproduzindo') + ' ' +
          '<span class="pill ' + kindCls + '">' + kindLabel + '</span> ' +
          (v.group ? '<span class="pill">' + esc(v.group) + '</span>' : '') +
        '</div>' +
        '<div class="meta">Conta: <strong style="color:#93c5fd;">' + esc(who) + '</strong>' + devBadge + '</div>' +
      '</div>' +
      '<div style="text-align:right;">' +
        '<div style="font-weight:700;color:#34d399;font-size:13px;">' + esc(progressTxt || v.state || 'streaming') + '</div>' +
        '<div class="meta">tempo: ' + esc(fmtDuration(v.elapsed_s || 0)) + '</div>' +
      '</div>' +
    '</div>';
  }).join('');
}

function loadKpiChannelsTotal(force) {
  var now = Date.now();
  if (!force && _lastKpiSummaryTs && (now - _lastKpiSummaryTs) < 30000) return;
  _lastKpiSummaryTs = now;
  fetch('/api/iptv/summary').then(function(r){ return r.json(); }).then(function(c){
    var el = document.getElementById('kpiChannels');
    if (el && c && c.total != null) el.textContent = String(c.total);
  }).catch(function(){});
}

function loadAccountsDashboard(forceSummary) {
  if (!forceSummary && (_accInFlight || _isEditingAccounts())) return;
  if (_accInFlight && forceSummary) {
    setTimeout(function(){ loadAccountsDashboard(true); }, 250);
    return;
  }
  _accInFlight = true;
  fetch('/api/access/accounts').then(function(r){ return r.json(); }).then(function(d){
    if (!d || !d.ok) return;
    _accountsCache = d.accounts || [];
    var sum = d.summary || {};
    document.getElementById('kpiLive').textContent = String(sum.live_count || 0);
    document.getElementById('kpiAccounts').textContent = (sum.active_accounts || 0) + ' / ' + (sum.total_accounts || 0);
    document.getElementById('kpiOnline').textContent = String(sum.online_devices || 0);

    renderLiveViewers(d.live_viewers || []);

    var box = document.getElementById('accAccountsList');
    if (!_accountsCache.length) {
      box.innerHTML = 'Nenhuma conta criada ainda.';
    } else {
      box.innerHTML = _accountsCache.map(function(a) {
        var isLive = (a.watching_now || []).length > 0;
        var stCls = a.status === 'active' ? 'ok' : (a.status === 'expired' ? 'warn' : 'off');
        var roleCls = a.role === 'admin' ? 'blue' : 'purple';
        var expTxt = a.expires_at ? ('Expira: ' + fmtDate(a.expires_at)) : 'Sem validade';
        var iptv = a.iptv || {};
        var yt = a.youtube || {};
        var devs = a.devices || [];
        var resumes = iptv.resumes || [];
        var favs = iptv.favorites || [];

        var devsHtml = !devs.length
          ? '<div class="meta">Nenhum dispositivo entrou ainda com este código.</div>'
          : devs.map(function(dv) {
              var onPill = dv.online ? '<span class="pill ok">Online</span>' : '<span class="pill">Off</span>';
              var lbl = dv.client === 'tv' ? 'TV' : (dv.client === 'web' ? 'Web' : (dv.client === 'tizen' ? 'Tizen' : 'Dev'));
              var dvPm = dv.proc_mode || '';
              var effPm = dv.effective_proc_mode || a.proc_mode || 'auto';
              var effBadge = effPm === 'client'
                ? '<span class="pill ok">Cliente</span>'
                : (effPm === 'server' ? '<span class="pill blue">Servidor</span>' : '<span class="pill">Auto</span>');
              var dvSel = '<select style="width:auto;margin:0;padding:3px 6px;font-size:11px;" onchange="setDeviceProcMode(\'' + esc(dv.id) + '\', this.value)" title="Processamento / Buffer deste aparelho">' +
                '<option value=""' + (dvPm === '' ? ' selected' : '') + '>Herdar conta</option>' +
                '<option value="client"' + (dvPm === 'client' ? ' selected' : '') + '>Cliente (PC/TV)</option>' +
                '<option value="server"' + (dvPm === 'server' ? ' selected' : '') + '>Servidor (TV)</option>' +
                '<option value="auto"' + (dvPm === 'auto' ? ' selected' : '') + '>Automático</option>' +
              '</select>';
              return '<div class="sub-row">' +
                '<div style="min-width:0;">' +
                  '<div class="sub-name">' + esc(dv.name || dv.id) + ' ' + effBadge + '</div>' +
                  '<div class="sub-sub">' + esc(lbl) + ' • ' + esc(dv.id) + (dv.last_seen ? (' • ' + esc(fmtDate(dv.last_seen))) : '') + '</div>' +
                '</div>' +
                '<div style="display:flex;align-items:center;gap:4px;flex-wrap:wrap;justify-content:flex-end;">' + onPill + dvSel +
                  '<button class="sec sm" onclick="renameDevice(\'' + esc(dv.id) + '\',\'' + esc(dv.name || '') + '\')" title="Renomear">✎</button>' +
                  '<button class="red sm" onclick="unlinkDevice(\'' + esc(a.id) + '\',\'' + esc(dv.id) + '\')" title="Desvincular">&times;</button>' +
                '</div>' +
              '</div>';
            }).join('');

        var resHtml = !resumes.length
          ? '<div class="meta">Nada em andamento.</div>'
          : resumes.map(function(r) {
              var pct = r.pct || 0;
              var tm = r.pos_label + (r.dur_label ? (' / ' + r.dur_label) : '');
              return '<div class="sub-row">' +
                '<div style="flex:1;min-width:0;">' +
                  '<div class="sub-name" title="' + esc(r.title) + '">' + esc(r.title) + '</div>' +
                  '<div class="sub-sub">' + esc(tm) + (pct ? (' (' + pct + '%)') : '') + ' • ' + esc(fmtDate(r.updated_at)) + '</div>' +
                  (pct ? '<div class="bar-track" style="height:4px;margin-top:3px;"><div class="bar-fill" style="width:' + pct + '%;"></div></div>' : '') +
                '</div>' +
                '<button class="sec sm" onclick="delAccountResume(\'' + esc(a.id) + '\',\'' + esc(r.key) + '\')" title="Limpar">&times;</button>' +
              '</div>';
            }).join('');

        var favHtml = !favs.length
          ? '<div class="meta">Sem favoritos ou tempo assistido ainda.</div>'
          : favs.map(function(f) {
              return '<span class="chip"><b>' + esc(f.name) + '</b> <span style="color:#fde68a;">' + esc(f.watch_label || '') + '</span>' +
                '<a href="#" onclick="delAccountFav(\'' + esc(a.id) + '\',\'' + esc(f.cid) + '\');return false;" title="Remover">&times;</a></span>';
            }).join('');
        if (yt.channels_count > 0) {
          favHtml += '<div class="meta" style="margin-top:6px;">YouTube: ' + yt.channels_count + ' canal(is) seguidos</div>';
        }

        var liveBanner = '';
        if (isLive) {
          liveBanner = '<div style="margin-top:8px;padding:6px 10px;border-radius:8px;background:#064e3b;color:#a7f3d0;font-size:12px;">' +
            '▶ Assistindo agora: <b>' + esc(a.watching_now.map(function(w){ return w.title; }).join(', ')) + '</b></div>';
        }

        var acctPm = a.proc_mode || 'auto';
        var pmSelect = (a.status !== 'revoked')
          ? '<select style="width:auto;margin:0;padding:4px 8px;font-size:12px;" onchange="setAccountProcMode(\'' + esc(a.id) + '\', this.value)" title="Onde converter / bufferizar streams desta conta">' +
              '<option value="auto"' + (acctPm === 'auto' ? ' selected' : '') + '>Buffer: Automático</option>' +
              '<option value="client"' + (acctPm === 'client' ? ' selected' : '') + '>Buffer: Cliente (PC/TV)</option>' +
              '<option value="server"' + (acctPm === 'server' ? ' selected' : '') + '>Buffer: Servidor (TV)</option>' +
            '</select>'
          : '';
        var pmBadge = acctPm === 'client'
          ? ' <span class="pill ok">Buffer: Cliente</span>'
          : (acctPm === 'server' ? ' <span class="pill blue">Buffer: Servidor</span>' : ' <span class="pill">Buffer: Auto</span>');

        var actBtns = (a.status !== 'revoked')
          ? pmSelect +
            '<button class="sec sm" onclick="renameAccount(\'' + esc(a.id) + '\',\'' + esc(a.name) + '\')">Renomear</button>' +
            '<button class="sec sm" onclick="extendAccess(\'' + esc(a.id) + '\',30)">+30d</button>' +
            '<button class="amber sm" onclick="rotateAccess(\'' + esc(a.id) + '\',\'' + esc(a.name) + '\')">Novo Código</button>' +
            '<button class="red sm" onclick="revokeAccess(\'' + esc(a.id) + '\',\'' + esc(a.name) + '\')">Revogar</button>'
          : '<button class="red sm" onclick="deleteAccess(\'' + esc(a.id) + '\',\'' + esc(a.name) + '\')">Excluir Registro</button>';

        return '<div class="acct-card' + (isLive ? ' live' : '') + '">' +
          '<div class="acct-head">' +
            '<div>' +
              '<div class="acct-title">' + esc(a.name) +
                ' <span class="pill ' + stCls + '">' + esc(a.status) + '</span>' +
                ' <span class="pill ' + roleCls + '">' + (a.role === 'admin' ? 'Admin' : 'Família') + '</span>' +
                pmBadge +
                ' <span class="pill">⏱ ' + esc(iptv.total_watch_label || '0m') + '</span>' +
                ' <span class="pill">★ ' + (iptv.favorites_count || 0) + '</span>' +
                ' <span class="pill">▶ ' + (iptv.resumes_count || 0) + '</span>' +
              '</div>' +
              '<div class="meta" style="margin-top:4px;">' + esc(expTxt) + ' • Último uso: ' + esc(fmtDate(a.last_seen)) + ' • ID: ' + esc(a.id) + '</div>' +
            '</div>' +
            '<div class="acct-actions">' + actBtns + '</div>' +
          '</div>' +
          liveBanner +
          '<div class="acct-grid">' +
            '<div class="sub-box"><div class="sub-h"><span>Dispositivos (' + devs.length + ')</span></div>' + devsHtml + '</div>' +
            '<div class="sub-box"><div class="sub-h"><span>Onde Parou (' + (iptv.resumes_count || 0) + ')</span></div>' + resHtml + '</div>' +
            '<div class="sub-box"><div class="sub-h"><span>Favoritos &amp; Mais Vistos (' + (iptv.favorites_count || 0) + ')</span></div>' + favHtml + '</div>' +
          '</div>' +
        '</div>';
      }).join('');
    }

    var unCard = document.getElementById('unassignedCard');
    var unList = document.getElementById('unassignedDevicesList');
    var unDevs = d.unassigned_devices || [];
    if (!unDevs.length) {
      unCard.style.display = 'none';
    } else {
      unCard.style.display = 'block';
      var activeOpts = _accountsCache.filter(function(a){ return a.status === 'active'; })
        .map(function(a){ return '<option value="' + esc(a.id) + '">' + esc(a.name) + ' (' + esc(a.role) + ')</option>'; }).join('');
      unList.innerHTML = unDevs.map(function(u) {
        var ov = u.iptv || {};
        var uPm = u.proc_mode || '';
        var dataTxt = u.has_data
          ? ('Tempo: ' + esc(ov.total_watch_label || '0m') + ' • Favoritos: ' + (ov.favorites_count || 0) + ' • Onde parou: ' + (ov.resumes_count || 0))
          : 'Sem histórico salvo';
        var unPmSel = (u.id && u.id !== 'default')
          ? '<select style="width:auto;margin:0;padding:5px 8px;font-size:12px;" onchange="setDeviceProcMode(\'' + esc(u.id) + '\', this.value)">' +
              '<option value=""' + (uPm === '' ? ' selected' : '') + '>Buffer: Automático</option>' +
              '<option value="client"' + (uPm === 'client' ? ' selected' : '') + '>Buffer: Cliente (PC/TV)</option>' +
              '<option value="server"' + (uPm === 'server' ? ' selected' : '') + '>Buffer: Servidor (TV)</option>' +
            '</select>'
          : '';
        return '<div class="item">' +
          '<div>' +
            '<div><b>' + esc(u.name || u.id) + '</b> <span class="pill">' + esc(u.id) + '</span>' +
              (u.has_data ? ' <span class="pill warn">Tem histórico</span>' : '') +
            '</div>' +
            '<div class="meta">' + dataTxt + (u.last_seen ? (' • Visto em ' + esc(fmtDate(u.last_seen))) : '') + '</div>' +
            '<div class="meta" id="migMsg-' + esc(u.id) + '"></div>' +
          '</div>' +
          '<div class="toolbar">' +
            unPmSel +
            (activeOpts ? (
              '<select id="migSel-' + esc(u.id) + '" style="width:auto;margin:0;padding:6px 8px;font-size:12px;">' + activeOpts + '</select>' +
              '<button class="sm" onclick="migrateScopeToAccount(\'' + esc(u.id) + '\')">Migrar para Conta</button>'
            ) : '') +
          '</div>' +
        '</div>';
      }).join('');
    }
  }).catch(function(){}).finally(function(){
    _accInFlight = false;
  });

  loadKpiChannelsTotal(!!forceSummary);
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
  if (_m3uInFlight) return;
  _m3uInFlight = true;
  fetch('/api/iptv/summary').then(r => r.json()).then(d => {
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
  }).catch(() => {}).finally(() => {
    _m3uInFlight = false;
  });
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
    var hh = c.host_health || {};
    var hostTxt = (hh.bad > 0 || hh.ok > 0)
      ? (' | Servidores OK: ' + (hh.ok || 0) + ' • Fora do ar ocultos: ' + (hh.bad || 0))
      : '';
    document.getElementById('healthSummary').textContent =
      'Qualificados — OK: ' + (c.ok || 0) + ' | Lentos: ' + (c.unstable || 0) + ' | Ruins ocultos: ' + (c.bad || 0) + hostTxt;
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
  if (_sysInFlight) return;
  _sysInFlight = true;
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
    var upd = d.update_state || {};
    var ota = d.app_ota || {};
    if (git.available) {
      var gitTxt = (git.branch || 'main') + ' @ ' + (git.commit || '?') + ' (' + (git.date || '') + ')';
      if (ota.version) gitTxt += '  |  App OTA: ' + ota.version;
      if (upd.can_rollback && upd.prev_short) gitTxt += '  |  Rollback pronto: ' + upd.prev_short;
      document.getElementById('sysGit').textContent = gitTxt;
      document.getElementById('sysGitSubject').textContent = git.subject || '';
    } else {
      document.getElementById('sysGit').textContent = ota.version ? ('Docker  |  App OTA: ' + ota.version) : 'Docker / Sem .git';
      document.getElementById('sysGitSubject').textContent = 'TVs conectadas atualizam automatico via socket/OTA';
    }
    var rbBanner = document.getElementById('sysRollbackBanner');
    if (rbBanner) {
      if (upd.rollback_reason) {
        rbBanner.style.display = 'block';
        rbBanner.textContent = 'Aviso de Rollback: ' + upd.rollback_reason;
      } else {
        rbBanner.style.display = 'none';
      }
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
    var rbBtn = document.getElementById('btnGitRollback');
    if (rbBtn) {
      rbBtn.style.display = caps.can_rollback ? 'inline-block' : 'none';
      rbBtn.textContent = upd.prev_short ? ('Voltar para ' + upd.prev_short) : 'Voltar Versão Anterior';
    }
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
  }).finally(() => {
    _sysInFlight = false;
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

function confirmRollback() {
  var upd = (_sysSnapshot && _sysSnapshot.update_state) || {};
  var alvo = upd.prev_short || 'versão anterior';
  if (!confirm('Reverter código do servidor para ' + alvo + ' e reiniciar?')) return;
  sysAction('git_rollback');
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

loadAccountsDashboard();
refreshSystem();
setInterval(function() {
  if (_activeTab === 'accounts' && !_reconnecting) loadAccountsDashboard();
  else if (_activeTab === 'server' && !_reconnecting) refreshStatus();
}, 5000);
setInterval(function() {
  if (_activeTab === 'server' && !_reconnecting) {
    refreshSystem();
    if (document.getElementById('chkLogAuto').checked) fetchLogs();
  }
}, 3000);
</script>
</body>
</html>
"""


@remote_bp.route("/admin", methods=["GET"])
def web_admin():
    """Serve server admin & account manager page (admin-only)."""
    resp = Response(REMOTE_HTML, mimetype="text/html; charset=utf-8")
    resp.headers["Cache-Control"] = "no-store"
    return resp


@remote_bp.route("/remote", methods=["GET"])
def web_remote():
    """Serve Stitch mobile remote control interface (admin-only)."""
    resp = Response(MOBILE_REMOTE_HTML, mimetype="text/html; charset=utf-8")
    resp.headers["Cache-Control"] = "no-store"
    return resp


@remote_bp.route("/", methods=["GET"])
def root_to_tv():
    """Keep root pointing to the TV player rather than exposing management."""
    return redirect("/tv", code=302)


TV_PREVIEW_HTML = r"""<!DOCTYPE html>
<html lang="pt-BR">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>Simulador TV MeuTV</title>
<style>
  * { box-sizing: border-box; }
  html, body { margin: 0; padding: 0; width: 100%; height: 100%; overflow: hidden; background: #04060A; }
  .tv-shell { position: fixed; inset: 0; overflow: hidden; background: radial-gradient(circle at center, #0c1220 0%, #04060a 100%); }
  .tv-viewport { position: absolute; left: 0; top: 0; width: 100%; height: 100%; overflow: hidden; }
  .tv-bezel { position: absolute; left: 0; top: 0; width: 960px; height: 540px; background: #07090D; overflow: hidden; transform-origin: top left; box-shadow: 0 20px 64px rgba(0,0,0,0.75); }
  body.is-fullscreen .tv-shell { background: #000; }
  body.is-fullscreen .tv-bezel { background: #000; box-shadow: none; }
  iframe { display: block; width: 960px; height: 540px; border: 0; background: #0b0f17; }
</style>
</head>
<body>
  <div class="tv-shell" id="tvShell">
    <div class="tv-viewport" id="tvViewport">
      <div class="tv-bezel" id="tvBezel">
        <iframe id="tvFrame" src="about:blank" tabindex="0" allowfullscreen></iframe>
      </div>
    </div>
  </div>
<script>
var tvFrame = document.getElementById('tvFrame');
var tvViewport = document.getElementById('tvViewport');
var tvBezel = document.getElementById('tvBezel');
var FRAME_W = 960, FRAME_H = 540;
var railWheel = { dy: 0, t: 0 };
var wheelGridHold = { y: null, until: 0, kind: '' };

function isNativeFullscreen() {
  return !!(document.fullscreenElement || document.webkitFullscreenElement || document.mozFullScreenElement || document.msFullscreenElement);
}
function isFullscreenActive() {
  return isNativeFullscreen() || document.body.className.indexOf('pseudo-fullscreen') !== -1;
}
function getViewportSize() {
  var vv = window.visualViewport;
  var vw = (vv && vv.width) ? vv.width : (window.innerWidth || document.documentElement.clientWidth || FRAME_W);
  var vh = (vv && vv.height) ? vv.height : (window.innerHeight || document.documentElement.clientHeight || FRAME_H);
  return { w: Math.max(1, vw), h: Math.max(1, vh) };
}
function fitStage() {
  if (!tvViewport || !tvBezel) return;
  var vp = getViewportSize();
  var vw = vp.w, vh = vp.h;
  // Preserve 16:9 TV proportions on every screen/window ratio without stretching.
  var scale = Math.min(vw / FRAME_W, vh / FRAME_H);
  if (!isFinite(scale) || scale <= 0) scale = 1;
  var left = Math.max(0, Math.round((vw - FRAME_W * scale) / 2));
  var top = Math.max(0, Math.round((vh - FRAME_H * scale) / 2));
  tvViewport.style.width = vw + 'px';
  tvViewport.style.height = vh + 'px';
  tvBezel.style.left = left + 'px';
  tvBezel.style.top = top + 'px';
  tvBezel.style.transformOrigin = 'top left';
  tvBezel.style.transform = 'scale(' + scale + ')';
}
function syncFullscreenState() {
  var active = isFullscreenActive();
  if (active) {
    if (document.body.className.indexOf('is-fullscreen') === -1) document.body.className += ' is-fullscreen';
  } else {
    document.body.className = document.body.className.replace(/\s*is-fullscreen/g, '');
  }
  fitStage();
  try {
    var win = tvFrame && tvFrame.contentWindow;
    if (win && win.Main && typeof win.Main.updateOsdFocusUI === 'function') {
      win.Main.updateOsdFocusUI();
    }
  } catch (eSync) {}
  setTimeout(focusTv, 60);
}
function enterFullscreen() {
  var el = document.documentElement;
  var fn = el.requestFullscreen || el.webkitRequestFullscreen || el.mozRequestFullScreen || el.msRequestFullscreen;
  if (!fn) {
    document.body.className += ' pseudo-fullscreen';
    syncFullscreenState();
    return;
  }
  try {
    var p = fn.call(el);
    if (p && typeof p.catch === 'function') {
      p.catch(function() {
        document.body.className += ' pseudo-fullscreen';
        syncFullscreenState();
      });
    }
  } catch (e) {
    document.body.className += ' pseudo-fullscreen';
    syncFullscreenState();
  }
}
function exitFullscreen() {
  if (isNativeFullscreen()) {
    var fn = document.exitFullscreen || document.webkitExitFullscreen || document.mozCancelFullScreen || document.msExitFullscreen;
    if (fn) {
      try {
        var p = fn.call(document);
        if (p && typeof p.catch === 'function') p.catch(function() {});
      } catch (e) {}
    }
    return;
  }
  document.body.className = document.body.className.replace(/\s*pseudo-fullscreen/g, '');
  syncFullscreenState();
}
function toggleFullscreen() {
  if (isFullscreenActive()) exitFullscreen(); else enterFullscreen();
}
function focusTv() {
  if (!tvFrame) return;
  try {
    var doc = tvFrame.contentDocument || (tvFrame.contentWindow && tvFrame.contentWindow.document);
    if (doc && isEditableTarget(doc.activeElement)) return;
    tvFrame.focus();
    if (tvFrame.contentWindow) tvFrame.contentWindow.focus();
  } catch (e) {}
}
function sendTvKey(keyArg) {
  if (!tvFrame || !tvFrame.contentWindow) return;
  try {
    var evObj;
    if (keyArg && typeof keyArg === 'object') {
      var code = keyArg.keyCode || keyArg.which || 0;
      evObj = {
        keyCode: code,
        which: code,
        key: keyArg.key,
        code: keyArg.code,
        charCode: keyArg.charCode || 0,
        shiftKey: !!keyArg.shiftKey,
        ctrlKey: !!keyArg.ctrlKey,
        altKey: !!keyArg.altKey,
        metaKey: !!keyArg.metaKey
      };
    } else {
      evObj = { keyCode: Number(keyArg) || 0 };
    }
    if (tvFrame.contentWindow.Main && typeof tvFrame.contentWindow.Main.onKeyDown === 'function') {
      tvFrame.contentWindow.Main.onKeyDown(evObj);
    }
    focusTv();
  } catch (e) {}
}
var SIM_DEVICE_KEY = 'meutv_device_id';
var simParams = (function() {
  var out = {};
  var qs = String(window.location.search || '').replace(/^\?/, '');
  if (!qs) return out;
  var parts = qs.split('&');
  for (var i = 0; i < parts.length; i++) {
    if (!parts[i]) continue;
    var kv = parts[i].split('=');
    var k = decodeURIComponent((kv[0] || '').replace(/\+/g, ' '));
    var v = decodeURIComponent((kv.slice(1).join('=') || '').replace(/\+/g, ' '));
    if (k) out[k] = v;
  }
  return out;
})();
function isValidSimDevice(v) {
  return /^[A-Za-z0-9][A-Za-z0-9_-]{0,63}$/.test(String(v || ''));
}
var simDevice = '';
try {
  if (isValidSimDevice(simParams.device) && simParams.device !== 'default') {
    simDevice = simParams.device;
    localStorage.setItem(SIM_DEVICE_KEY, simDevice);
  } else {
    var savedSimDev = localStorage.getItem(SIM_DEVICE_KEY) || '';
    if (isValidSimDevice(savedSimDev) && savedSimDev !== 'default') simDevice = savedSimDev;
  }
} catch (eSim) {}
function buildTvFrameSrc(cacheBust) {
  var qs = [];
  if (simDevice) qs.push('device=' + encodeURIComponent(simDevice));
  if (simParams.proxy) qs.push('proxy=' + encodeURIComponent(simParams.proxy));
  if (cacheBust) qs.push('_t=' + Date.now());
  return '/tv-app/index.html' + (qs.length ? ('?' + qs.join('&')) : '');
}
function reloadTv() {
  if (tvFrame) tvFrame.src = buildTvFrameSrc(true);
}
tvFrame.src = buildTvFrameSrc(false);
function isEditableTarget(el) {
  if (!el) return false;
  var tag = String(el.tagName || '').toUpperCase();
  return tag === 'INPUT' || tag === 'TEXTAREA' || tag === 'SELECT';
}
var lastSideBackAt = 0;
function armHistoryTrap() {
  try {
    if (!window.history || !window.history.pushState) return;
    if (window.history.state && window.history.state.meutvGuard) return;
    window.history.pushState({ meutvGuard: 1 }, '', window.location.href);
  } catch (e) {}
}
armHistoryTrap();
window.addEventListener('popstate', function() {
  armHistoryTrap();
  sendTvKey(27);
});
function onBrowserMouseBack(ev) {
  armHistoryTrap();
  var b = ev ? ev.button : -1;
  if (b !== 3 && b !== 4) return;
  if (ev.preventDefault) ev.preventDefault();
  if (ev.stopPropagation) ev.stopPropagation();
  if (ev.stopImmediatePropagation) ev.stopImmediatePropagation();
  if (b === 3 && ev.type !== 'mousedown') {
    var now = Date.now();
    if (now - lastSideBackAt > 180) {
      lastSideBackAt = now;
      sendTvKey(27);
    }
  }
}
window.addEventListener('pointerdown', armHistoryTrap, true);
window.addEventListener('mousedown', onBrowserMouseBack, true);
window.addEventListener('mouseup', onBrowserMouseBack, true);
window.addEventListener('auxclick', onBrowserMouseBack, true);
function onFrameKeyCapture(ev) {
  armHistoryTrap();
  var code = ev.keyCode || ev.which || 0;
  wheelGridHold.y = null;
  if (code === 8 && !isEditableTarget(ev.target)) {
    ev.preventDefault();
  }
  if (ev.altKey && code === 13) {
    ev.preventDefault();
    ev.stopPropagation();
    if (ev.stopImmediatePropagation) ev.stopImmediatePropagation();
    toggleFullscreen();
    return;
  }
  if (isFullscreenActive() && code === 27) {
    if (document.body.className.indexOf('pseudo-fullscreen') !== -1) {
      ev.preventDefault();
      ev.stopPropagation();
      if (ev.stopImmediatePropagation) ev.stopImmediatePropagation();
      exitFullscreen();
    } else {
      // Native fullscreen: Esc exits fullscreen in the browser, but should
      // not also act as "Voltar" inside the TV app (which could stop video).
      ev.stopPropagation();
      if (ev.stopImmediatePropagation) ev.stopImmediatePropagation();
    }
  }
}

/* ---------- Mouse wheel scrolling (web preview only) ---------- */
function clampNum(v, lo, hi) { return Math.max(lo, Math.min(hi, v)); }
function normalizeWheel(ev) {
  var dy = (typeof ev.deltaY === 'number') ? ev.deltaY : (-(ev.wheelDelta || 0));
  var mode = ev.deltaMode || 0;
  if (mode === 1) dy *= 36;
  else if (mode === 2) dy *= 400;
  if (!dy && ev.deltaX) {
    dy = ev.deltaX;
    if (mode === 1) dy *= 36;
    else if (mode === 2) dy *= 400;
  }
  return dy;
}
function readScrollTop(el, fallback) {
  if (el && el.style && el.style.top) {
    var t = parseFloat(el.style.top);
    if (isFinite(t)) return Math.max(0, -t);
  }
  return Math.max(0, Number(fallback) || 0);
}
function applyScroll(el, y) {
  if (el) el.style.top = (-y) + 'px';
}
function rememberGridWheel(kind, y) {
  wheelGridHold.kind = kind;
  wheelGridHold.y = y;
  wheelGridHold.until = Date.now() + 1500;
}
function applyGridWheelHold(win, UI, doc) {
  if (wheelGridHold.y == null || Date.now() > wheelGridHold.until) return;
  if (!UI || UI.screen !== 'app') return;
  var kindOk = (wheelGridHold.kind === 'yt' && UI.app.tab === 0) ||
               (wheelGridHold.kind === 'cat' && UI.app.tab === 1 && UI.app.iptvView === 'cat');
  if (!kindOk) return;
  var scrollEl = doc.getElementById('appGridScroll');
  if (!scrollEl) return;
  var gridSec = doc.getElementById('appGridSec');
  var fallbackViewH = (wheelGridHold.kind === 'cat' && UI.categoryGridViewHeight) ? UI.categoryGridViewHeight() : 476;
  var viewH = (gridSec && gridSec.clientHeight > 0) ? gridSec.clientHeight : fallbackViewH;
  var fallbackH;
  if (wheelGridHold.kind === 'yt') {
    fallbackH = Math.ceil((UI.app.items || []).length / 4) * 118 + 40;
  } else if (UI.categoryGridContentHeight) {
    fallbackH = UI.categoryGridContentHeight();
  } else {
    var catItems = UI.visibleCatItems ? UI.visibleCatItems() : (UI.app.catItems || []);
    fallbackH = Math.ceil(catItems.length / 4) * 118 + 20;
  }
  var domH = scrollEl.offsetHeight || scrollEl.scrollHeight || 0;
  var contentH = Math.max(domH, fallbackH);
  var maxScroll = Math.max(0, contentH - viewH);
  var y = Math.min(wheelGridHold.y, maxScroll);
  scrollEl.style.top = (-y) + 'px';
  UI.app.gridScrollY = y;
}
function scrollYoutubeGrid(doc, UI, dy) {
  var scrollEl = doc.getElementById('appGridScroll');
  var items = UI.app.items || [];
  if (!scrollEl || !items.length) return false;
  var gridSec = doc.getElementById('appGridSec');
  var viewH = (gridSec && gridSec.clientHeight > 0) ? gridSec.clientHeight : 476;
  var totalRows = Math.ceil(items.length / 4);
  var domH = scrollEl.offsetHeight || scrollEl.scrollHeight || 0;
  var contentH = Math.max(domH, totalRows * 118 + 40);
  var maxScroll = Math.max(0, contentH - viewH);
  var cur = Math.min(maxScroll, readScrollTop(scrollEl, UI.app.gridScrollY));
  var next = clampNum(cur + dy, 0, maxScroll);
  UI.app.gridScrollY = next;
  applyScroll(scrollEl, next);
  rememberGridWheel('yt', next);
  var oldRow = Math.floor((parseInt(UI.app.cardIdx, 10) || 0) / 4);
  var newRow = clampNum(Math.floor((next + 60) / 118), 0, Math.max(0, totalRows - 1));
  if (newRow !== oldRow) {
    var col = (parseInt(UI.app.cardIdx, 10) || 0) % 4;
    UI.app.cardIdx = Math.min(items.length - 1, newRow * 4 + col);
    if (UI.clearFocus) UI.clearFocus();
  }
  if (dy > 0 && next + viewH >= contentH - 280) {
    if (UI.maybeLoadMoreYt) UI.maybeLoadMoreYt();
  }
  return true;
}
function scrollCategoryGrid(doc, UI, dy, ev) {
  var scrollEl = doc.getElementById('appGridScroll');
  if (!scrollEl) return false;
  var items = UI.visibleCatItems ? UI.visibleCatItems() : (UI.app.catItems || []);
  if (!items.length) return false;
  var gridSec = doc.getElementById('appGridSec');
  var fallbackViewH = UI.categoryGridViewHeight ? UI.categoryGridViewHeight() : 350;
  var viewH = (gridSec && gridSec.clientHeight > 0) ? gridSec.clientHeight : fallbackViewH;
  var totalRows = Math.ceil(items.length / 4);
  var domH = scrollEl.offsetHeight || scrollEl.scrollHeight || 0;
  var fallbackH = UI.categoryGridContentHeight ? UI.categoryGridContentHeight() : (totalRows * 118 + 20);
  var contentH = Math.max(domH, fallbackH);
  var maxScroll = Math.max(0, contentH - viewH);
  var cur = Math.min(maxScroll, readScrollTop(scrollEl, UI.app.gridScrollY));
  var next = clampNum(cur + dy, 0, maxScroll);
  UI.app.gridScrollY = next;
  applyScroll(scrollEl, next);
  rememberGridWheel('cat', next);
  var hoveredIdx = -1;
  if (ev && typeof ev.clientX === 'number' && typeof ev.clientY === 'number' && doc.elementFromPoint) {
    try {
      var hit = doc.elementFromPoint(ev.clientX, ev.clientY);
      var cardEl = hit && hit.closest ? hit.closest('.mc-card') : null;
      if (cardEl && cardEl.id && cardEl.id.indexOf('catGridCard-') === 0) {
        var parsedIdx = parseInt(cardEl.id.substring(12), 10);
        if (!isNaN(parsedIdx) && parsedIdx >= 0 && parsedIdx < items.length) hoveredIdx = parsedIdx;
      }
    } catch (eHit) {}
  }
  if (hoveredIdx >= 0 && UI.hoverCategoryCard) {
    UI.hoverCategoryCard(hoveredIdx);
  } else {
    var oldRow = Math.floor((parseInt(UI.app.cardIdx, 10) || 0) / 4);
    var newRow = clampNum(Math.floor((next + Math.floor(viewH / 2)) / 118), 0, Math.max(0, totalRows - 1));
    if (newRow !== oldRow) {
      var col = (parseInt(UI.app.cardIdx, 10) || 0) % 4;
      UI.app.cardIdx = Math.min(items.length - 1, newRow * 4 + col);
      if (UI.clearFocus) UI.clearFocus();
      if (UI.updateCatFocusStrip) UI.updateCatFocusStrip();
    }
  }
  if (dy > 0 && next + viewH >= contentH - 200) {
    if (UI.app.catSubView === 'episodes') {
      var eps = UI.app.catEpisodes || [];
      if ((items.length < eps.length || UI.app.catEpsHasMore) && !UI.app.catEpsLoading && !UI.app.catLoading && UI.showMoreEpisodes) {
        UI.showMoreEpisodes();
      }
    } else if (UI.app.catIsSeries && (UI.app.catShows || []).length > items.length) {
      if (UI.showMoreShows) UI.showMoreShows();
    } else if (UI.app.catHasMore && !UI.app.catLoading && UI.loadMoreCategory) {
      UI.loadMoreCategory(false);
    }
  }
  return true;
}
function scrollHomeBy(doc, UI, dy) {
  var scrollEl = doc.getElementById('homeScroll');
  if (!scrollEl) return false;
  var rows = UI.home.rows || [];
  var contentH = 168 + rows.length * 148 + 26;
  var maxScroll = Math.max(0, contentH - 476);
  var cur = Math.min(maxScroll, readScrollTop(scrollEl, UI.home.scrollY));
  var next = clampNum(cur + dy, 0, maxScroll);
  UI.home.scrollY = next;
  applyScroll(scrollEl, next);
  if (rows.length) {
    var oldRow = parseInt(UI.home.rowIdx, 10) || 0;
    var newRow = clampNum(Math.floor(next / 148), 0, rows.length - 1);
    if (UI.focusArea !== 'homeRail' || newRow !== oldRow) {
      UI.focusArea = 'homeRail';
      UI.home.rowIdx = newRow;
      var row = rows[newRow];
      if (row) {
        var total = (row.items || []).length;
        if (total) {
          var off = row.offset || 0;
          if (UI.home.cardIdx < off) UI.home.cardIdx = off;
          if (UI.home.cardIdx > off + 3) UI.home.cardIdx = off + 3;
          if (UI.home.cardIdx >= total) UI.home.cardIdx = total - 1;
        } else {
          UI.home.cardIdx = 0;
        }
        if (UI.ensureHomeRow) {
          UI.ensureHomeRow(newRow);
          UI.ensureHomeRow(newRow + 1);
        }
      }
      if (UI.clearFocus) UI.clearFocus();
    }
  }
  return true;
}
function scrollIptvRows(doc, UI, dy) {
  var scrollEl = doc.getElementById('appScroll');
  if (!scrollEl) return false;
  var rows = UI.app.rows || [];
  if (!rows.length) return false;
  var rowsSec = doc.getElementById('appRowsSec');
  var fallbackViewH = (UI.app.tab === 1 && UI.app.iptvView !== 'cat') ? 438 : 476;
  var viewH = (rowsSec && rowsSec.clientHeight > 0) ? rowsSec.clientHeight : fallbackViewH;
  var domH = scrollEl.offsetHeight || scrollEl.scrollHeight || 0;
  var contentH = Math.max(domH, rows.length * 148 + 26);
  var maxScroll = Math.max(0, contentH - viewH);
  var cur = Math.min(maxScroll, readScrollTop(scrollEl, UI.app.rowScrollY));
  var next = clampNum(cur + dy, 0, maxScroll);
  UI.app.rowScrollY = next;
  applyScroll(scrollEl, next);
  var newRow = clampNum(Math.floor(next / 148), 0, rows.length - 1);
  if (newRow !== (parseInt(UI.app.rowIdx, 10) || 0)) {
    UI.app.rowIdx = newRow;
    var row = rows[newRow];
    UI.app.rowCardIdx = row ? (row.offset || 0) : 0;
    if (UI.ensureAppRow) {
      for (var i = 0; i < 5; i++) UI.ensureAppRow(newRow + i);
    }
    if (UI.clearFocus) UI.clearFocus();
  }
  return true;
}
function scrollAppRail(UI, dy) {
  var items = UI.app.viewItems || UI.app.items || [];
  if (!items.length) return false;
  var now = Date.now();
  if ((railWheel.dy > 0 && dy < 0) || (railWheel.dy < 0 && dy > 0)) railWheel.dy = 0;
  railWheel.dy += dy;
  if (Math.abs(railWheel.dy) >= 80 && now - railWheel.t > 110) {
    var dir = railWheel.dy > 0 ? 1 : -1;
    railWheel.dy = 0;
    railWheel.t = now;
    if (UI.pageAppRail) UI.pageAppRail(dir);
    if (UI.clearFocus) UI.clearFocus();
  }
  return true;
}
function onFrameWheel(ev) {
  if (ev.ctrlKey) return;
  var win = ev.view || (tvFrame && tvFrame.contentWindow);
  if (!win) return;
  var doc = win.document;
  var UI = win.UI, Main = win.Main;
  if (!UI || !Main) return;
  if (Main.view === 'player' || Main.kbOpen) return;
  var dy = normalizeWheel(ev);
  if (!dy) return;
  var handled = false;
  try {
    if (UI.screen === 'home') {
      handled = scrollHomeBy(doc, UI, dy);
    } else if (UI.screen === 'app') {
      var tab = UI.app.tab;
      var gridSec = doc.getElementById('appGridSec');
      var rowsSec = doc.getElementById('appRowsSec');
      var railSec = doc.getElementById('appRailSec');
      var gridVisible = gridSec && gridSec.style.display !== 'none';
      var rowsVisible = rowsSec && rowsSec.style.display !== 'none';
      var railVisible = railSec && railSec.style.display !== 'none';
      if (tab === 0 && gridVisible) handled = scrollYoutubeGrid(doc, UI, dy);
      else if (tab === 1 && UI.app.iptvView === 'cat' && gridVisible) handled = scrollCategoryGrid(doc, UI, dy, ev);
      else if (tab === 1 && rowsVisible) handled = scrollIptvRows(doc, UI, dy);
      else if (railVisible) handled = scrollAppRail(UI, dy);
    } else if (UI.screen === 'search') {
      if (UI.scrollSearchBy) handled = !!UI.scrollSearchBy(dy);
    }
  } catch (e) {}
  if (handled) ev.preventDefault();
}

function attachFrameHooks() {
  var doc = null;
  try { doc = tvFrame.contentDocument || (tvFrame.contentWindow && tvFrame.contentWindow.document); } catch (e) {}
  if (!doc || tvFrame.getAttribute('data-hooks') === '1') return;
  try {
    doc.addEventListener('keydown', onFrameKeyCapture, true);
    doc.addEventListener('pointerdown', armHistoryTrap, true);
    doc.addEventListener('mousedown', onBrowserMouseBack, true);
    doc.addEventListener('mouseup', onBrowserMouseBack, true);
    doc.addEventListener('auxclick', onBrowserMouseBack, true);
    var wheelOpts = { passive: false, capture: true };
    try { doc.addEventListener('wheel', onFrameWheel, wheelOpts); }
    catch (e) { doc.addEventListener('wheel', onFrameWheel, false); }
    var win = tvFrame.contentWindow;
    var UI = win && win.UI;
    if (UI && !UI._webWheelHooked) {
      UI._webWheelHooked = true;
      var origGridUpdate = UI.updateAppGridScroll;
      if (origGridUpdate) {
        UI.updateAppGridScroll = function() {
          origGridUpdate.apply(this, arguments);
          try { applyGridWheelHold(win, UI, doc); } catch (e2) {}
        };
      }
      var origCatUpdate = UI.updateCategoryScroll;
      if (origCatUpdate) {
        UI.updateCategoryScroll = function() {
          origCatUpdate.apply(this, arguments);
          try { applyGridWheelHold(win, UI, doc); } catch (e3) {}
        };
      }
    }
    if (!doc.getElementById('tvWebMouseCss')) {
      var mouseCss = doc.createElement('style');
      mouseCss.id = 'tvWebMouseCss';
      mouseCss.textContent = '.mc-card,.mc-pill,.mc-arrow,.mc-tb-btn,.mc-tb-icon,.mc-btn-primary,' +
        '.mc-cfg-tab,.mc-cfg-btn,.mc-panel-action,.mc-kf-key,.mc-kb-key,' +
        '.mc-recent-pill,.mc-sr-card,.mc-search-clear,.mc-search-mic,.mc-po-ctl,.mc-po-voltar,.mc-po-icon,' +
        '.mc-epg-btn,.mc-app-tile,.mc-tray-card,.mc-tray-sec-btn,' +
        '.mc-tray-empty-btn,.mc-grid-load,.mc-sec-head > span,.mc-card-info-btn,.mc-dock-btn,video.video-player { cursor: pointer; }' +
        '#searchBar { cursor: text; }' +
        '.mc-card:hover,.mc-sr-card:hover { border-color: rgba(248,250,252,0.85); box-shadow: 0 0 0 1px rgba(248,250,252,0.35); }' +
        '.mc-pill:hover,.mc-tb-btn:hover,.mc-tb-icon:hover,.mc-cfg-tab:hover,.mc-cfg-row:hover { border-color: #FFFFFF; color: #F8FAFC; }' +
        '.mc-btn-primary:hover,.mc-cfg-btn:hover,.mc-panel-action:hover,.mc-kb-key:hover,.mc-recent-pill:hover,.mc-arrow:hover { background-color: #FFFFFF; color: #0B0E14; }';
      (doc.head || doc.documentElement).appendChild(mouseCss);
    }
    var vidEl = doc.querySelector('video.video-player') || (win && win.Main && win.Main.videoEl);
    if (vidEl && !vidEl.getAttribute('data-web-click')) {
      vidEl.setAttribute('data-web-click', '1');
      var videoClickTimer = null;
      vidEl.addEventListener('click', function() {
        var w = tvFrame.contentWindow;
        if (!w || !w.Main || !w.Main.isPlaying) return;
        if (videoClickTimer) clearTimeout(videoClickTimer);
        videoClickTimer = setTimeout(function() {
          videoClickTimer = null;
          if (w.Main && w.Main.togglePlayPause) w.Main.togglePlayPause();
        }, 220);
      });
      vidEl.addEventListener('dblclick', function() {
        if (videoClickTimer) {
          clearTimeout(videoClickTimer);
          videoClickTimer = null;
        }
      });
    }
    doc.addEventListener('dblclick', function(ev) {
      var t = ev.target || null;
      if (t && t.closest && t.closest('.mc-card,.mc-pill,.mc-btn-primary,.mc-tb-btn,.mc-tb-icon,.mc-arrow,.mc-kf-key,.mc-kb-key,.mc-sr-card,#searchBar,.mc-search-clear,.mc-search-mic,.mc-recent-pill,.mc-cfg-btn,.mc-panel-action,.mc-po-ctl,.mc-po-voltar,.mc-po-icon,.mc-po-progress,.mc-epg-btn,.mc-app-tile,.mc-tray-card,.mc-grid-load,a,button,input,select,textarea')) return;
      ev.preventDefault();
      toggleFullscreen();
    }, true);
    tvFrame.setAttribute('data-hooks', '1');
  } catch (e) {}
}
tvFrame.addEventListener('load', function() {
  wheelGridHold.y = null;
  railWheel.dy = 0;
  tvFrame.removeAttribute('data-hooks');
  attachFrameHooks();
  setTimeout(focusTv, 80);
});
window.addEventListener('keydown', function(ev) {
  var code = ev.keyCode || 0;
  if (ev.altKey && code === 13) {
    ev.preventDefault();
    toggleFullscreen();
    return;
  }
  if (isFullscreenActive() && code === 27) {
    if (document.body.className.indexOf('pseudo-fullscreen') !== -1) {
      ev.preventDefault();
      exitFullscreen();
    }
    return;
  }
  if (isEditableTarget(ev.target)) return;
  if (ev.ctrlKey || ev.metaKey || ev.altKey) return;
  if ([37,38,39,40,13,27,32,8,112,113,114,115].indexOf(code) !== -1) ev.preventDefault();
  sendTvKey(ev);
}, true);
document.addEventListener('fullscreenchange', syncFullscreenState);
document.addEventListener('webkitfullscreenchange', syncFullscreenState);
document.addEventListener('mozfullscreenchange', syncFullscreenState);
document.addEventListener('MSFullscreenChange', syncFullscreenState);
window.addEventListener('resize', fitStage);
window.addEventListener('orientationchange', fitStage);
if (window.visualViewport) window.visualViewport.addEventListener('resize', fitStage);
window.addEventListener('load', function() {
  fitStage();
  attachFrameHooks();
  setTimeout(focusTv, 300);
  setTimeout(fitStage, 500);
});
fitStage();
</script>
</body>
</html>
"""


@remote_bp.route("/tv", methods=["GET"])
def tv_preview_page():
    """Serve browser-based 960x540 simulator framing the actual Samsung TV app."""
    if not (APP_DIR / "index.html").is_file():
        return Response("Pasta /app nao encontrada neste ambiente (rode no Zenfone ou monte ./app).", status=404)
    resp = Response(TV_PREVIEW_HTML, mimetype="text/html; charset=utf-8")
    resp.headers["Cache-Control"] = "no-store"
    return resp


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
