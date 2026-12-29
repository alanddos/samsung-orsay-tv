# Plano — MeuTV para teste com a família

## Objetivo

Testar o MeuTV com parentes, sem virar produto comercial ainda. O foco é:

- cada parente/dispositivo ter seus próprios favoritos, histórico e preferências sem misturar com os dos outros;
- cada dispositivo enxergar apenas os canais/listas que forem dele;
- se o servidor ou o app travar, dar para recuperar fácil (sozinho ou com 1 ação simples);
- manter o app da TV Orsay funcionando e usar o simulador web (`/tv`) para testar.

## Escopo atual (decidido)

- **Sem** planos, assinaturas, cobrança, trial ou painel SaaS.
- **Sem** documentação extensa, landing page ou material comercial.
- **Sem** multi-tenant comercial, banco distribuído ou app Android TV por enquanto.
- Foco em poucos dispositivos de família, operação simples e estabilidade.
- Se um dia o teste der certo, aí sim avaliamos comercialização, licenciamento, cobrança e distribuição.

## Regras de isolamento por dispositivo

Cada dispositivo tem um `device_id` próprio e um nome amigável (ex.: `TV Sala`, `Celular Mãe`).

**Por dispositivo (não misturar):**

- favoritos de canais IPTV;
- histórico e tempo assistido dos canais;
- último canal assistido, qualidade preferida e “ocultar instáveis”;
- perfil do YouTube (histórico, termos buscados, canais favoritos, recomendações);
- fila/estado do player e comandos do controle remoto;
- dispositivos pareados no `/remote`.

**Compartilhado no servidor:**

- catálogo técnico de canais, EPG, logos, thumbnails, saúde dos canais e cache.

**Listas M3U:**

- Se todos usarem a mesma lista: o catálogo é compartilhado, mas favoritos/histórico continuam separados por dispositivo.
- Se cada parente tiver lista própria: vincular uma ou mais listas ao `device_id` e filtrar o catálogo para o dispositivo não ver canais dos outros.

## Identidade e pareamento

1. O cliente gera um `device_id` na primeira execução e salva em `localStorage`.
2. O dispositivo envia `X-Device-Id` nas chamadas (ou token de dispositivo).
3. No `/remote`, parear com código curto/QR ou selecionar o dispositivo na lista.
4. O `/remote` passa a controlar o dispositivo escolhido, não o servidor inteiro.
5. Migração: o perfil global atual (`iptv_profile.json` / `yt_profile.json`) vira o perfil do primeiro dispositivo; os demais começam vazios.
6. Compatibilidade: chamada sem `device_id` cai no perfil `default` para não quebrar a TV antiga durante a transição.

## Recuperação de travamentos

Meta: parente não precisa mexer em Termux/SSH.

- Watchdog do proxy/gunicorn com auto-restart e `/health` monitorado.
- Perfis salvos fora do container (pasta/volume persistente) com escrita atômica e backup simples.
- App/simulador com tentativa automática de reconexão quando a rede ou o stream cair; mensagem clara de “Reconectando...” em vez de tela preta parada.
- Comando **Recarregar app/TV** pelo `/remote` para o dispositivo pareado.
- Status online/offline de cada dispositivo no `/remote`.
- Logs básicos e rotação para diagnosticar travamento sem depender de acesso manual ao servidor.
- Teste obrigatório: derrubar o proxy, simular queda de rede e stream lento; o app deve voltar sozinho ou com no máximo 1 recarga pelo celular.

## Etapas

### Fase 0 — Decisões e preparação

- [ ] Confirmar onde fica o servidor de teste e como os parentes acessam (mesma Wi-Fi ou casas diferentes via internet).
- [ ] Confirmar dispositivos/clientes usados por cada parente (TV Orsay, navegador/celular no `/tv`, PC).
- [ ] Confirmar quantos parentes/dispositivos no piloto.
- [ ] Confirmar se cada um terá lista M3U própria ou todos usam a mesma.
- [x] Fazer backup dos perfis/playlists antes da migração (2026-12-27: `cache/backups/20261227-pre-devices/`).

### Fase 1 — Perfil por dispositivo (MVP)

- [x] Gerar/persistir `device_id` no cliente web e no app da TV.
- [x] Enviar `device_id` nas chamadas de favoritos, histórico, preferências e YouTube.
- [x] Backend resolver perfil por dispositivo (ex.: `cache/devices/<device_id>/...`), mantendo fallback `default`.
- [x] Isolar favoritos IPTV, histórico/tempo assistido, recomendações do YouTube e atribuição de histórico do cast.
  - Último canal, qualidade e “ocultar instáveis” continuam no armazenamento local de cada TV/navegador (já é isolado por dispositivo físico); fila/estado do cast por dispositivo fica para a Fase 2.
- [ ] Suporte a listas M3U por dispositivo, se necessário (por enquanto todos usam a mesma lista; deixado de lado até algum parente precisar de lista própria).
- [x] Migrar perfil global atual para o primeiro dispositivo escolhido (`claim_legacy` copia os 4 arquivos de perfil uma única vez).
- [x] Testar com 2 dispositivos simultâneos: favoritos e histórico de um não aparecem no outro (testes automatizados + smoke no proxy local).

### Fase 2 — Pareamento e `/remote` por dispositivo (concluída em 2026-12-28)

- [x] Listar dispositivos no `/remote` com status online/offline (aba Dispositivos: online/offline, último visto, cliente, conta e ações; seletor de alvo no Controle também indica `[Tocando]`/`[Online]`/`[Off]`).
- [x] Parear por código/QR; permitir renomear e remover dispositivo (código temporário de uso único com hash, QR client-side em `app/vendor/qrcode.min.js`, página pública `/parear/<código>`, vínculo à conta; renomear via PATCH; remover limpa heartbeat, comandos, fila/cast e vínculos do token).
- [x] Direcionar comandos, cast e fila para o dispositivo selecionado (`CastManager` por dispositivo físico, rotas `/cast`, `/queue*`, `/status`, transporte e `/cast_stream.*` com `device=`, botões da fila no `/remote` enviam o alvo, cliente ignora status de cast de outro dispositivo).
- [x] Permitir que o simulador web use um `device_id` próprio para testes (`/tv?device=<id>` repassa ao iframe; botão “Dispositivo: ...” permite trocar/limpar e persiste em `localStorage`; `app.js` prioriza `?device=` da URL para o simulador).

### Fase 3 — Estabilidade e suporte simples

- [ ] Garantir watchdog/auto-restart do servidor de teste.
- [ ] Persistência + backup dos perfis.
- [x] Auto-reconexão no app/simulador em falha de rede/stream (2026-12-27: aviso “SERVIDOR RECONECTANDO...”, retry automático em erro/stall do vídeo e retomada quando o `/status` volta; validado no simulador web/Chrome headless via CDP; falta validar em TV Orsay real).
- [ ] Botão/comando “Recarregar app/TV” no `/remote`.
- [ ] Status/logs básicos para saber se o dispositivo está online.
- [x] Acesso por token/convite no app (2026-12-27): link `/entrar/<token>` troca por cookie de sessão assinado; campos `name/role/plan/expires_at/revoked_at/last_device` prontos para usuários/planos futuros; `/remote` e ações de servidor/cast restritos ao papel `admin`; LAN direta continua aberta para a TV Orsay.
- [x] Publicar em subdomínio HTTPS via `cloudflared`: `https://tv.agilsystem.com.br` → `localhost:7833` (túnel `meutv`, serviço `meutv-tunnel`). Login/cookies/escopo admin×família validados via HTTPS; falta validar um stream de vídeo real pelo túnel.
- [ ] Se o parente estiver fora da mesma rede sem túnel: avaliar VPN ou camada extra (ex.: Cloudflare Access); nunca expor `/tv` e `/remote` abertos sem autenticação.

### Fase 4 — Piloto com a família

- [ ] Liberar para 2–3 parentes/dispositivos.
- [ ] Combinar suporte simples (ex.: WhatsApp) e o que fazer se travar.
- [ ] Avaliar na prática: isolamento, travamentos, canais, facilidade de uso.
- [ ] Decidir depois se vale evoluir para comercial (planos, cobrança, licenciamento, app Android TV etc.).

## Critérios de sucesso do teste

- [ ] Dois dispositivos usam o sistema ao mesmo tempo sem misturar favoritos/histórico/perfis.
- [ ] Cada parente só vê os canais/listas que são dele.
- [ ] Derrubar o proxy não exige reinstalar nada: watchdog levanta e o app reconecta ou recarrega pelo celular.
- [ ] App da TV Orsay continua funcionando; simulador web continua servindo para teste.
- [ ] Nenhum controle remoto de um parente mexe na TV de outro.
- [ ] Nenhum dado sensível (listas, tokens, acessos) exposto fora da rede combinada.

## Fora de escopo por enquanto

- Planos, preços, cobrança, Pix/cartão, trial, faturas.
- Painel administrativo comercial, white-label, landing page.
- Documentação extensa para usuários.
- Licenciamento comercial de conteúdo/IP, marca e contratos.
- App Android TV/Fire TV, lojas de aplicativos e SLA.

## Diário de implementação (para continuar em outro harness)

### Como rodar os testes

Os testes ficam em `proxy/tests/` e usam `unittest` + Flask test client isolado em diretório temporário (não tocam `cache/` real).

```bash
cd /home/alan/samsung-orsay-tv
docker exec -w /app orsay-proxy python3 -m unittest discover -s tests -v
```

Para validar sintaxe sem `py_compile` (cache root sem permissão):

```bash
python3 -c "import ast; ast.parse(open('proxy/routes/remote.py', encoding='utf-8').read())"
```

### 2026-12-27 — Etapa 1.1 concluída: identidade e registro de dispositivos

Feito:
- Criado `proxy/core/device_scope.py`:
  - validação de `device_id` (`[A-Za-z0-9][A-Za-z0-9_-]{0,63}`), fallback `default`;
  - resolução por header `X-Device-Id`, query `?device=`/`?device_id=` ou JSON;
  - perfil `default` continua nos arquivos antigos na raiz de `cache/`;
  - demais dispositivos usam `cache/devices/<device_id>/`;
  - registro atômico em `cache/devices.json` com `name`, `client`, `created_at`, `last_seen`, `online`;
  - `claim_legacy`: primeiro dispositivo registrado com `claim_legacy=true` copia `iptv_profile.json`, `yt_profile.json`, `yt_history.json` e `yt_feed_cache.json` para sua pasta; os demais começam vazios;
  - `touch_device` com throttle de 30s para status online/offline.
- Criado blueprint `proxy/routes/devices.py`:
  - `GET /api/device` (dispositivo resolvido na requisição);
  - `POST /api/device/register` (registro/rename + claim opcional do perfil legado);
  - `GET /api/devices` (lista com online/offline).
- Registrado blueprint em `proxy/routes/__init__.py` e adicionado `X-Device-Id` no CORS de `proxy/server.py`.
- Adicionado `MEUTV_DISABLE_BACKGROUND=1` em `core/config.py` para desligar schedulers em testes (usado em `routes/iptv.py` e `routes/youtube.py`).
- Testes criados em `proxy/tests/test_device_scope.py` (7 testes, todos passando no container).

### 2026-12-27 — Etapas 1.2 a 1.4 concluídas: perfis isolados, stream, cliente e testes

Feito:
- `proxy/core/iptv_profile.py`: todas as funções aceitam `device_id="default"` e leem/escrevem em `device_file(device_id, "iptv_profile.json")`; `default` continua na raiz de `cache/`, demais em `cache/devices/<id>/`.
- `proxy/core/yt_profile.py`: perfil, histórico de busca, `watched_vids` e feed cache isolados por dispositivo (removidas as constantes globais; helpers `_profile_file`, `_feed_cache_file`, `_history_file`); scheduler de feed itera `known_device_ids()`; `trigger_async_feed_refresh` respeita `MEUTV_DISABLE_BACKGROUND`.
- `proxy/routes/iptv.py`: `device_from_request` propagado para catálogo, categorias (score/ordenação), feedback/meta, favoritos (GET/POST/DELETE), EPG/favorito e backfill de URL.
- `proxy/routes/youtube.py`: `device_from_request` em search, related, history, feed, feed/refresh, profile e profile/channel; histórico em arquivo do dispositivo com escrita atômica.
- `proxy/routes/stream.py`: `stream()` resolve `device_id` (header `X-Device-Id` ou `?device=`), `StreamRelay` rastreia assinantes reais por dispositivo (`_device_subs`/`_seen_devices`) e credita `record_iptv_watch(..., device_id=...)` a cada dispositivo ativo, inclusive no `_finish`; `preview=1` não conta.
  - **Limitação conhecida:** o relay de vídeo é compartilhado por URL (não por dispositivo). Se dois dispositivos assistirem ao mesmo canal ao mesmo tempo, o tempo decorrido do upstream é creditado a ambos; quem entra no meio pode herdar no máximo um intervalo de ~15s. O isolamento de favoritos/histórico entre dispositivos não é afetado.
- `proxy/core/cast_manager.py` + `proxy/routes/cast.py`: cada item da fila do cast guarda `device_id` (via header/query/JSON) e o `record_watch` do YouTube é atribuído ao dispositivo dono do item; expansão de playlist herda o dispositivo do item âncora.
- Cliente `app/app.js` (ES5): `getDeviceId()` lê/grava `meutv_device_id` em `readPrefKey`/`writePrefKey`, valida regex, gera `web-...`/`tv-...`, fallback em memória; `X-Device-Id` enviado em `xhrGet`, `xhrPost` e `xhrTabGet`; `POST /api/device/register` no boot quando o proxy é encontrado; `appendDeviceParam` adiciona `?device=<id>` em URLs `/stream.ts` e `/stream.mp4` no `openPlayer`.
- Cliente `app/ui.js`: `deleteAction` envia `X-Device-Id`.
- `proxy/core/device_scope.py`: se o `touch_device` automático criar o registro antes do `/api/device/register`, o nome placeholder “Dispositivo” é trocado pelo nome padrão do cliente (“TV”/“Navegador”).
- `proxy/core/epg.py` e `proxy/routes/thumbs.py`: agregam perfis de todos os `known_device_ids()` (incluindo `default`) para priorizar EPG curto/thumbs globalmente.
- Backup dos perfis e playlists antes da migração em `cache/backups/20261227-pre-devices/`.

Testes (todos em `proxy/tests/`, `unittest`; `CACHE_DIR` temporário por teste, sem tocar `cache/` real):
- `test_device_scope.py` (8): validação/resolução, path safety, claim legado único, registro/touch/list, upgrade de nome placeholder, rotas `/api/device`, `/api/device/register`, `/api/devices`.
- `test_iptv_profile_devices.py` (4): isolamento de favoritos/tempo assistido/categorias/meta/backfill entre `web-a`, `web-b` e `default`; `default` na raiz legada; rotas `/api/iptv/favorites` e `/api/iptv/epg` com header e `?device=`.
- `test_yt_profile_devices.py` (4): isolamento de perfil/`watched`/histórico/feed cache; claim legado de `yt_profile.json`/`yt_history.json`; rotas `/api/youtube/history`, `/api/youtube/profile`, `/api/youtube/profile/channel` e `/api/youtube/feed`.
- `test_stream_device.py` (3): crédito por dispositivo no relay (`_record_watch_for`), contagem de assinantes reais por dispositivo e propagação de `device_id` em `_get_or_create_relay`.

Comando de teste (rodar com `MEUTV_DISABLE_BACKGROUND=1`, já definido nos módulos de teste):
```bash
cd /home/alan/samsung-orsay-tv
docker exec -e MEUTV_DISABLE_BACKGROUND=1 -w /app orsay-proxy python3 -m unittest discover -s tests -v
```

Validação: 19 testes passando no container (`ast.parse` OK em todos os Python alterados; `node --check` OK em `app/app.js` e `app/ui.js` dentro do container). Smoke no proxy local reiniciado (`/health`, `/tv`, registro e favoritos isolados entre 2 dispositivos) e `/health` do Zenfone `.217` confirmado sem reiniciá-lo.

Próximo passo: **Fase 2 — Pareamento e `/remote` por dispositivo** (listar dispositivos no `/remote`, selecionar dispositivo, direcionar comandos/cast/fila, permitir `device_id` próprio no simulador web para testes).

### 2026-12-27 — Fase 3 (parcial): aviso + auto-reconexão no cliente

Motivo: após `docker compose restart` do proxy local, o stream aberto no notebook `.7` parou sem aviso nem reconexão (o app carregado ainda não tinha lógica de reconexão; o container local havia sido reiniciado às 11:15 UTC e o `.7` recarregou só às 11:34).

Feito em `app/app.js` (ES5):
- `enterServerReconnect` / `onServerRecovered`: quando o `/status` falha 3 vezes (timeout de 4s no poll), o player mostra o painel “SERVIDOR RECONECTANDO...” e esconde o prompt de offline; quando o `/status` volta a responder 200, chama `reconnectLiveStream(false)` automaticamente (~600ms depois).
- `handleLiveInterruption`: para canais ao vivo (`!isResumableItem`), erro do vídeo ou `ended` inesperado mostra “SINAL INTERROMPIDO - RECONECTANDO (n/max)...” e tenta reconectar (até 5 tentativas se já tocou ≥12s; 2 se falhou logo no início); se as tentativas acabam e o último poll falhou, entra no modo de espera do servidor em vez de abrir o prompt de offline.
- `checkPlaybackStall`: a cada poll bem-sucedido, se `videoEl.currentTime` não avança por 10s em canal ao vivo, dispara a mesma reconexão/aviso (ou espera do servidor se o proxy caiu).
- `setReconnectPanelMessage`: restaura badge/título/qualidade/hint e barra do painel de loading, sem marcar o canal como offline; `updateLoadingMetrics` e handlers de `stalled`/`waiting`/`error`/`ended` não atropelam o estado de reconexão.
- `openPlayer`/`stopPlayback`: resetam `serverReconnecting`, `lastPlaybackTime`/`lastPlaybackProgressTs` e `_stallReconnectPending`.
- O `xhrGet` ganhou 3º parâmetro opcional `timeoutMs` (usado pelo `pollStatus` com 4000ms para detectar queda mais rápido) e guarda de callback único (`done`), evitando contagem dupla de falhas quando `onreadystatechange` e `onerror`/`ontimeout` disparam juntos.

Validação:
- `node --check /app/app/app.js` OK; 19 testes Python continuam passando.
- Teste automatizado do cliente com Chrome headless + CDP (simulando proxy fora bloqueando `/status*`): após ~6,5s o app mostrou `serverReconnecting=true`, painel “SERVIDOR RECONECTANDO...”, `offlinePrompt=false`, `isPlaying=true`; ao desbloquear, `playStartTs` mudou (reconectou sozinho), painel voltou para “PREENCHENDO BUFFER NA TV...” e `offlinePrompt=false`. Teste de stall (>10s sem avançar `currentTime`) mostrou “SINAL INTERROMPIDO - RECONECTANDO (1/2)...” e chamou `openPlayer` de novo após o timer.
- Artefatos do teste removidos do `cache/devices.json`/`cache/devices/` (dispositivo real do `.7`, `web-my5ru4og-t6frzosb9twh`, mantido como dono do perfil legado).

Ressalvas operacionais:
- O `.7` precisa de um reload (`F5`) para carregar o `app.js` novo; navegadores com o JS antigo em memória não recebem a lógica de reconexão.
- Apenas o proxy local `.73` está com o código novo. O Zenfone `.217` não foi atualizado/reiniciado (não fazer sem pedido explícito).
- Ainda faltam watchdog/auto-restart do proxy, backup automático dos perfis e botão “Recarregar app/TV” no `/remote` (itens restantes da Fase 3).

### 2026-12-27 — Acesso por token/convite (base para usuários e planos)

Decisão: em vez de URL livre ou só Cloudflare Access, criar tokens de convite no próprio MeuTV. Cada token pode ter dono, papel (`family`/`admin`), plano (`teste`/etc.), validade, revogação/rotação e último dispositivo — base para no futuro ligar usuário ↔ token ↔ plano.

Feito:
- `proxy/core/access.py`:
  - tokens `mtv_...` aleatórios (`secrets.token_urlsafe(32)`), salvos como hash SHA-256 em `cache/access/tokens.json` (atômico, 0600); segredo de assinatura em `cache/access/secret.key`;
  - registro: `id`, `name`, `role`, `plan`, `created_at`, `expires_at`, `revoked_at`, `auth_version`, `token_hash`, `last_seen`, `last_device`, `notes`;
  - sessão: cookie `meutv_session` = payload assinado HMAC-SHA256 (`tid`, `role`, `ver`, `iat`, `exp`), HttpOnly/Secure (quando HTTPS)/SameSite=Lax; validade limitada à expiração do token; revogação/rotação invalidam sessões na hora;
  - CLI `python3 -m core.access` com `create`, `list`, `show`, `revoke`, `rotate`, `extend`;
  - link de convite padrão `https://tv.agilsystem.com.br/entrar/<token>` (ajustável por `MEUTV_PUBLIC_URL` ou `--base-url`).
- `proxy/routes/access.py` + `proxy/routes/__init__.py`:
  - rotas `GET /entrar/<token>` (define cookie e redireciona para `/tv` ou `/remote` se admin) e `GET /sair` (limpa cookie);
  - guard global `before_request`: em host público (domínio/túnel ou headers `CF-Connecting-IP`/`CF-Ray`) exige sessão válida; `/health`, `/entrar/*` e `/sair` ficam públicos; sem sessão → página HTML amigável em navegação e JSON 401 em `/api/*`;
  - papel `family`: usa `/tv`, APIs de perfil, `/stream.ts`, `/cast_stream.ts`, `GET /queue`; tentar `/remote`, `/api/system/*`, `/api/iptv/{playlist*,cleanup,review-slow,sync,epg/refresh}` ou controles de cast (`/cast`, `/next`, `/previous`, `/playpause`, `/stop`, `/queue` mutações) → 403; `/` redireciona para `/tv`;
  - papel `admin`: acesso total, inclusive `/remote` e administração;
  - LAN direta (localhost/IP privado sem headers Cloudflare) continua aberta para não quebrar a TV Orsay; `MEUTV_AUTH_REQUIRED=1` força autenticação em tudo e `MEUTV_AUTH_OPEN_LAN=0` desliga a exceção LAN.
- Comandos de gestão (exemplos):
  ```bash
  docker exec -w /app orsay-proxy python3 -m core.access create --name "Mae" --days 90 --plan teste
  docker exec -w /app orsay-proxy python3 -m core.access create --name "Alan" --days 365 --role admin
  docker exec -w /app orsay-proxy python3 -m core.access list
  docker exec -w /app orsay-proxy python3 -m core.access extend --id tk-xxxxxxxx --days 30
  docker exec -w /app orsay-proxy python3 -m core.access rotate --id tk-xxxxxxxx
  docker exec -w /app orsay-proxy python3 -m core.access revoke --id tk-xxxxxxxx
  ```
- Testes: `proxy/tests/test_access_tokens.py` (9 testes: hash/validação, expiração/revogação/rotação/extensão, cookie/redirect, escopo family/admin, cookie inválido/revogado, LAN bypass + envs, `MEUTV_PUBLIC_URL`). Total: 28 testes passando.
- `orsay-proxy` local reiniciado (carrega guard); smoke via curl: `/tv` LAN 200, `/remote` LAN 200, `/api/devices` LAN 200, `Host: tv.agilsystem.com.br` em `/tv` 403 e `/api/device` 401, `/health` 200. Nenhum token real criado ainda (aguardando definir subdomínio/túnel).

Próximo passo: confirmar o subdomínio público (sugestão `tv.agilsystem.com.br`), criar túnel `cloudflared` dedicado (ex.: `meutv`) apontando para `http://localhost:7833` com `network_mode: host` + DNS, gerar token admin + tokens dos parentes e validar login/stream via HTTPS. Cloudflare Access pode ser adicionado depois como camada extra só se quiser.

### 2026-12-28 — Publicação HTTPS e evolução do acesso por token/conta

- Túnel Cloudflare dedicado `meutv` (`3048e436-70d9-4322-8b53-494481c95dae`) criado; CNAME `tv.agilsystem.com.br` → túnel; config em `/home/alan/.cloudflared/config-meutv.yml` e serviço `meutv-tunnel` no `docker-compose.yml` (`network_mode: host`, `http://localhost:7833`).
- Validação via `https://tv.agilsystem.com.br`: sem sessão, `/tv` e `/remote` negam (302 para `/entrar`/página de acesso) e APIs retornam 401; `/health` segue público. Login por link `/entrar/<token>` ou código curto em `/entrar` define cookie `meutv_session` (`Secure; HttpOnly; SameSite=Lax`); revogar token invalida a sessão na hora. `/api/devices` restrito a admin.
- O esquema de token evoluiu para conta de acesso: cada token tem `name`, `role` (`family`/`admin`), `plan`, validade (`expires_at`), revogação/rotação, código curto e dispositivos vinculados; perfil de favoritos/histórico/YouTube/resume unificado por conta (`acct_<id>`). Painel `/admin` e APIs `/api/access/*` gerenciam contas/tokens; contas de família e admin já criadas e em uso. `plan` ainda é metadado (sem limites/regras de plano aplicados).
- Hoje `orsay-proxy` e `meutv-tunnel` estão ativos; LAN continua aberta para a TV Orsay, mas rotas administrativas exigem sessão `admin` também na LAN.
- Pendências: validar reprodução de stream de vídeo real pelo túnel HTTPS; atualizar o restante do `PLAN.md` com o painel admin/contas e o controle remoto mobile; depois seguir para as regras de plano/limites quando decidir evoluir além do teste com a família.

### 2026-12-28 — Fase 2 concluída: `/remote` por dispositivo, pareamento por código/QR e simulador web com `device_id`

Feito no backend:
- `proxy/core/cast_manager.py`: fila/estado/processo do cast agora são por dispositivo físico (`get_cast_manager(device_id)`, `list_cast_managers`, `drop_cast_manager`, `reset_cast_managers`, mantendo o singleton legado como `default`). `QueueItem` separa `device_id` físico de `profile_id` (perfil de histórico: `acct_<id>` ou dispositivo); workers e expansão de playlist herdam ambos.
- `proxy/routes/cast.py`: `/cast`, `/queue` (GET/POST/DELETE), `/queue/clear`, `/queue/<id>`, `/queue/play`, `/next`, `/previous`, `/play`, `/pause`, `/playpause`, `/stop`, `/status` e `/cast_stream.ts|mp4` resolvem o `CastManager` pelo dispositivo físico (header `X-Device-Id`, `?device=` ou JSON) e retornam `device_id`. `/cast_stream.ts` mantém fallback para cliente antigo quando há exatamente um dispositivo não-default tocando.
- `proxy/core/device_scope.py`: códigos de pareamento temporários (10 min, uso único, hash SHA-256 em `cache/pair_codes.json`, 0600), `create_pair_code`, `redeem_pair_code` (vincula dispositivo à conta e chama `access.touch_token`), `bind_device_account`, `remove_device`.
- `proxy/core/access.py`: `unlink_device_everywhere` remove o dispositivo de todos os tokens ao excluir; `proxy/core/remote_control.py`: `forget_device` limpa snapshot e comandos pendentes.
- `proxy/routes/devices.py`: `POST /api/devices/pair-code` (admin; gera código e link considerando túnel/HTTPS), `POST /api/device/pair` (público; resgata código e vincula), `POST /api/devices/<id>/bind` (admin), `PATCH/DELETE /api/devices/<id>` (renomear/remover com limpeza de fila/cast/estado/vínculos), página pública `GET /parear` e `/parear/<código>`; `/parear` e `/api/device/pair` liberados no guard.
- `proxy/routes/mobile_remote.py`: estado/comandos/cast usam o manager do alvo selecionado; `_profile_for_target` credita o perfil da conta do alvo; fila/upload respeitam o dispositivo selecionado e o escopo `scope=all`.
- Cliente `app/app.js` (ES5): `PREVIEW_DEVICE_ID` lê `?device=` (simulador), `getDeviceId()` prioriza esse valor; `/cast_stream.ts` (incluindo seek) e `/queue` recebem `device=`; `pollStatus` ignora status de cast de outro `device_id`.
- Simulador `/tv` (`proxy/routes/remote.py`): `?device=<id>` é repassado ao iframe `/tv-app/index.html?device=...`; botão “Dispositivo: ...” permite trocar/limpar o `device_id` e persiste em `localStorage`; URL do `/parear` usa base HTTPS correta atrás do túnel (`https://tv.agilsystem.com.br/parear/...`).
- `/remote`: nova aba **Dispositivos** (lista online/offline, escopo “Minha conta”/“Todos”, controlar, vincular, renomear, remover), geração de código/QR de pareamento com `/tv-app/vendor/qrcode.min.js` (qrcode-generator 1.4.4 MIT), botões da fila (`playQueueIdx`, `removeQueueId`, `clearCastQueue`) enviam `device=`/`device_id`.

Testes e validação:
- `proxy/tests/test_mobile_remote.py`: 3 testes novos (pareamento/expiração/reuso/renomear/remover; fila/status/comandos isolados por dispositivo físico; UI de dispositivos/QR/simulador com `device_id`), total da suíte **64 testes OK** (`docker exec -e MEUTV_DISABLE_BACKGROUND=1 -w /app orsay-proxy python3 -m unittest discover -s tests`).
- `node --check` OK em `app/app.js`, `app/ui.js`, scripts inline extraídos de `TV_PREVIEW_HTML`, `MOBILE_REMOTE_HTML` e `PAIR_PAGE_HTML`; biblioteca QR validada no Node (`qrcode` global, `createSvgTag` com `scalable:true`).
- Smoke pós-restart do `orsay-proxy`: `/remote` com sessão admin contém a aba Dispositivos; `/tv-app/vendor/qrcode.min.js` 200; `/tv?device=web-live-check` 200; `POST /api/devices/pair-code` via HTTPS retorna `pair_url` `https://tv.agilsystem.com.br/parear/...`; página `/parear/<código>` 200; `/api/device/pair` via HTTPS vincula dispositivo e `DELETE /api/devices/<id>` remove; tokens/códigos temporários de validação removidos; `/remote` sem sessão continua 302 para `/entrar?next=/remote` e `/health` 200. Zenfone `.217` não foi reiniciado/sincronizado.

Pendências mantidas: validar reprodução de stream de vídeo real pelo túnel HTTPS; validar o app atualizado em TV Orsay física; watchdog/auto-restart, backup automático dos perfis e regras/limites por plano continuam para as próximas etapas.

### 2026-12-28 — Correção das travadinhas (stalls) em VOD/ao vivo + diagnóstico da rede/túnel

Diagnóstico VOD (S01E09/E10, CDN `dbonline.tech-cdn.top` via redirect `zjo.lat` → `misty-cliff-*.workers.dev`):
- O CDN resolve o redirect em ~1–4s e fecha cada conexão HTTP depois de ~1–2 MB, mesmo anunciando `Content-Length` total (~355–368 MB) e `Accept-Ranges: bytes`. O proxy antigo repassava o EOF prematuro mantendo o `Content-Length` cheio; o Chrome reabria `Range` a cada 1–2 MB (nova resolução de redirect + nova conexão), gerando rebufferings a cada ~30s e `unexpected EOF` no log do túnel.
- O arquivo E09 (`131210.mp4`) é faststart: `ftyp` (32 B) + `moov` (1.320.246 B) + `free` (8 B) + `mdat` (367.284.909 B); bitrate ~1,72 Mbps (~215 KB/s).
- O CDN tem throughput muito variável por conexão (264–1158 KB/s), mas 2–4 conexões paralelas ajudam a manter o buffer.

Correções aplicadas:
- `proxy/routes/stream.py`: `_stream_vod_passthrough` virou um **stitcher de Range com prefetch paralelo** (janelas de 1 MiB, até 4 workers, horizonte de 8 MB, chunks de 32 KB, cache da URL final do redirect por 1800s, retomada por offset quando o CDN corta a conexão, `Content-Length`/`Content-Range` exatos, cleanup no fechamento/abort e fallback one-shot quando o upstream não aceita Range). `HEAD` preserva `Content-Length`. Adicionado **slow start** (`_vod_stitch_window_allowed`): antes de entregar a primeira janela ao cliente, só 2 janelas (2 MiB) são baixadas; as outras 2 só entram depois dos primeiros 1 MiB entregues, para não dividir um uplink lento entre 4 MiB antes do `moov` (que atrasava `loadedmetadata`/seek em 2–4x).
- `app/app.js` (ES5): VOD MP4/M4V/WebM/MOV direto no preview web (`fmt=mp4`, sem `remux=1`) usa o passthrough com seek nativo do `<video>` (URL sem `start`, `directSeekOffset=0`, `pendingNativeSeek` no `loadedmetadata`, `vodResumeAt` protegendo o resume). fMP4 continua para remux/MKV/fallbacks/outros clientes. Watchdog `checkPlaybackStall` recupera VOD resumível após ~12s sem avanço (salva posição, `vodRetryCount++`, `vodResumeAt`, mensagem “STREAM TRAVOU - RETOMANDO DE …”, reabre via `reconnectLiveStream(false)`, limite ~3 tentativas). `stopPlayback` limpa o estado novo.
- Testes: `proxy/tests/test_stream_device.py` ganhou cobertura do stitcher (Range truncado, Range explícito, corpo inteiro, sufixo, redirect, 416, fallback one-shot, HEAD) e do slow start. Suíte completa: **73 testes OK** (`docker exec -e MEUTV_DISABLE_BACKGROUND=1 -w /app orsay-proxy python3 -m unittest discover -s tests`). `node --check` OK em `app/app.js` e `app/ui.js`.

Validação local (sem túnel):
- Range 0–2 MB via proxy localhost byte-exato vs upstream (incluindo os primeiros 2 MB do E09) e `HEAD` com `Content-Length` cheio.
- Chrome headless em `http://localhost:7833` com E09: `loadedmetadata`/`playing` OK, seek nativo para 24s na retomada, seek manual +120s sem abrir novo `play_url`, frames avançando; watchdog sintético (congelar `currentTime` em 151s) disparou em 12s, retomou de 2:31 com `native_seek=151` e voltou a tocar. O primeiro play local levou ~13s durante a janela de testes porque o prefetch de 4 janelas disputava a rede com o stream ao vivo do `.7`; daí o slow start novo.
- O slow start foi carregado no restart do `orsay-proxy` em 14:18:57 UTC (restart disparado em janela ociosa, com `active_stream_count=0`, para não derrubar stream do `.7`). Revalidado localmente com Range aberto `bytes=0-`: primeiros 2 MB em 4,79s (~408 KB/s), HTTP 206, `sha256` do prefixo `2c13917a5cad7792` idêntico ao upstream; nenhum `unexpected EOF`/erro de Range após o restart.

Diagnóstico do caminho HTTPS (`https://tv.agilsystem.com.br`) e do ao vivo (HBO Xtreme, `dorencdn.online`):
- A origem está saudável, mas o **link Wi-Fi do host `.73` é o gargalo**: adaptador QCA9565/ath9k só 2,4 GHz, conectado em `Golf_Mike` canal 4 com 40 MHz, sinal -62 a -72 dBm, `rx bitrate` oscilando entre **6,5 Mbit/s (MCS0) e 81 Mbit/s (MCS4)**; `station dump` com ~30% de perda de beacons (13.159 perdidos / 29.863 recebidos), 400.662 retries de TX em 1,3M pacotes e latência/bufferbloat alto (ping gateway chegou a avg 173ms/max 534ms sob carga). Há vizinho forte no mesmo canal (`sunways-WiFi00301044`, sinal 97 no canal 4) e outros APs sobrepostos. A Ethernet `enp9s0` está sem cabo (`NO-CARRIER`).
- Cloudflare speedtest no host: ~1,09 MB/s de upload e ~0,63 MB/s de download; ping edge IPv4 ~52ms, IPv6 ~28ms, sem perda em repouso. As quedas do túnel `meutv-tunnel` (ex.: 13:57:09–10, 14:03:54) coincidem com quedas dos túneis `chatcat-tunnel`/`social-studio-flow-tunnel` e com as oscilações do Wi-Fi; não há `unexpected EOF` de VOD após o restart do proxy às 13:35.
- Com o host baixando o upstream e subindo o túnel pelo mesmo Wi-Fi half-duplex, o HTTPS de 2 MB ficou em **136–235 KB/s** (TTFB 1–6s, total 8–15s), contra 389–704 KB/s no localhost; em 14:20 UTC, com o Wi-Fi em MCS0 (13,5 Mbit/s) e o `.7` reproduzindo ao mesmo tempo, 1 MB exato via HTTPS levou 11,2s totais (~89 KB/s) contra 1,0s (~980 KB/s) no localhost. O vídeo precisa de ~215 KB/s, então o caminho fica no limite e qualquer queda do Wi-Fi gera stall. O notebook `.7` está na mesma LAN (ARP `192.168.100.7` via `wlp2s0`; ele já acessou `http://192.168.100.73:7833/admin` e `/remote` com sucesso): usar `http://192.168.100.73:7833` (fazendo login nessa origem) para testar na LAN evita a volta pelo túnel, ou plugar cabo Ethernet no host / trocar o Wi-Fi do roteador para canal 11 (20 MHz) ou 1.
- O relay ao vivo (`StreamRelay` compartilhado + ffmpeg remux fMP4) ficou contínuo; os `video_stalled` do `.7` entre 14:03–14:08 ocorreram durante os testes pesados deste diagnóstico somados às quedas do Wi-Fi. Depois de 14:08:01 o canal HBO Xtreme ficou tocando sem novos `video_stalled` por vários minutos. Upstream do canal e CPU do ffmpeg (~14%) normais.

Pendências/observações:
- Validar E09 completo e um seek real via HTTPS quando o Wi-Fi do host estiver em condição melhor (ou após cabo Ethernet/troca de canal); o slow start já está ativo para reduzir o atraso de `loadedmetadata` em links lentos.
- Validar o app atualizado em TV Orsay física; manter watchdog/auto-restart do proxy, backup automático dos perfis e regras/limites por plano.
- Acesso HTTPS pelo domínio continuará limitado enquanto o host estiver só no Wi-Fi 2,4 GHz interferido; cabo Ethernet (ou trocar canal do roteador) é a correção definitiva de infraestrutura.

### 2026-12-28 — Player web (`/tv`): buffer no timeline, volume no OSD, auto-hide e episódios na roda do mouse

Feito (somente arquivos estáticos `app/`, sem mudança Python):
- `app/index.html`: adicionado `#osdBuffer` (`.progress-buffer`) atrás do `#osdProgress` no `.mc-po-progress-track`; novo bloco de volume `#osdVolBox` com botão de mudo `#osdMuteBtn`/`#osdMuteIcon` e slider `#osdVolumeSlider` (0–100, `step=1`, `onkeydown` com `stopPropagation`); novos símbolos SVG `#i-volume` e `#i-mute`.
- `app/css/meutv.css`: `.mc-po-progress-track` relativo; `.progress-buffer`/`.progress-buf-seg` em cinza claro (`rgba(203,213,225,0.58)`) e `.progress-fill` absoluto com `z-index: 1`; estilos do controle de volume `.mc-po-vol`, `.mc-po-volslider` (trilho/thumb WebKit/Moz) e `.mc-po-icon.muted`.
- `app/app.js`: `updateVodBufferDisplay` desenha os trechos de `videoEl.buffered` como `.progress-buf-seg` em `%`, somando `castSeekOffset`/`directSeekOffset`, limitando à duração total (`getTotalSeekDuration()`), com cache `_vodBufferSig`; limpa no ao vivo e ao resetar o player. Chamado em `updateVodTimeDisplay`, `showOsd` e eventos `loadedmetadata`, `loadeddata`, `progress`, `seeking`, `seeked`, `emptied`, `canplay`, `durationchange`.
- Volume: helpers `getVolumeUiState`, `syncVolumeUI`, `setVolumePercent`, `onVolumeSliderInput/Change/Down/Up`; slider e botão de mudo mantêm `videoEl.volume`/`muted`, `swVolume`, valor do slider, ícone e toast sincronizados; volume 0 liga mudo e desmutar a partir de 0 restaura 10%; `adjustVolume`/`toggleMute` usam os mesmos helpers.
- Auto-hide do OSD: `showOsd()` agenda ocultação em 5s mesmo com o mouse parado sobre o OSD ou com vídeo pausado; permanece visível apenas com drag de progresso/volume (`_progressDragging`/`_volumeDragging`) ou com tray/EPG/teclado/aviso offline abertos; qualquer `mousemove` no `playerView` reexibe.
- Roda do mouse: listener `wheel` (`passive:false`) no `playerView` → `onPlayerWheel` (acumulador de delta, threshold 45, cooldown 140ms). Em episódio de série, abre o tray inferior já na seção `series_eps` (`openSeriesEpisodesTray`, aguardando `seriesLoading` ou chamando `ensureSeriesEpisodes` como fallback); com o tray de episódios aberto, roda move a seleção anterior/próximo (`sideMenuIdx ± 1`) e reinicia o timer do tray; ignora filmes/live e não interfere em outros modais. Corrigida também a duplicidade de tratamento de `series_eps` em `getSideItems`.

Validação:
- `node --check` OK em `app/app.js` e `app/ui.js` (container `node:20-alpine`).
- Chrome headless 960×540 em `http://localhost:7833` (token admin e dispositivo temporários, removidos ao final):
  - buffer com faixas [0–75s] e [120–150s] em VOD de 300s renderizou `0%/25%` e `40%/10%` (176px e 70px numa trilha de 704px); com offset de 60s e duração 360s, faixa [0–60] foi para `16,67%/16,67%`; ao vivo limpou os segmentos;
  - slider em 35% ajustou `videoEl.volume=0.35`, `muted=false`, slider/ícone/toast; mudo ligou/desligou restaurando 35%; slider em 0% ligou mudo e desmutar restaurou 10%; `adjustVolume` refletiu no slider;
  - OSD ocultou após 5s mesmo com pausa/`_osdHover`, reapareceu no `mousemove`; permaneceu visível durante drag de volume e ocultou 5s após soltar;
  - roda abriu o tray em `Episódios` (`series_eps`) com 10 episódios, foco inicial no E09 (índice 8, `9/10`), roda para baixo foi ao E10 (`10/10`), para cima voltou ao E09; em filme não abriu tray; sem erros JS;
  - layout VOD e ao vivo sem sobreposição entre controles esquerdos/direitos (borda direita 413/368 < esquerda direita 800/634; OSD até 960).
- `proxy/tests/test_mobile_remote.py`: novo teste de regressão `test_tv_player_ui_buffer_volume_autohide_and_wheel_hooks` cobrindo IDs/handlers de `index.html`, CSS de buffer/volume e hooks de `app.js`; suíte completa **74 testes OK** (`docker exec -e MEUTV_DISABLE_BACKGROUND=1 -w /app orsay-proxy python3 -m unittest discover -s tests`).
- Token temporário `tk-49bff008` revogado, dispositivo `web-ui-check` removido e arquivos temporários de `/tmp/opencode` limpos. `orsay-proxy` não precisou de restart (mudanças só em `app/`, servido com `Cache-Control: no-store`).

Próximo passo: dar F5 no navegador do notebook `.7` (`/tv`, preferencialmente em `http://192.168.100.73:7833/tv` logado nessa origem) e validar visualmente buffer/volume/auto-hide/roda em um episódio real; pendências de Wi-Fi/HTTPS e validação na TV Orsay física seguem em aberto.

### 2026-12-28 — Correção dos 4 bugs do player web + recuperação da música do YouTube

Bugs relatados pelo teste no notebook `.7`:
1. **Episódios sumindo no wheel-up** (`app/app.js`): em `renderSideMenu`, o tray era recolhido para 1 linha também quando o foco estava nos cards na primeira linha. Agora `visibleRows` só usa 1 linha quando o foco está em `sections` e `trayRowOffset === 0`; em `cards` usa `Math.min(maxVisibleRows, totalRows)`. A roda em episódio de série abre o tray em `series_eps` e percorre `sideMenuIdx ± 1` com cooldown/limite nas bordas.
2. **Buffer cinza desalinhado do azul** (`app/app.js`): o segmento cinza agora é apenas a cadeia contígua de `buffered` ligada à posição atual/azul (`gapTol=0.6`, `segStart=max(cur, chainStart)`), limitado à duração; faixas antigas antes do ponto atual e ilhas distantes não são mais desenhadas. A posição azul respeita `pendingNativeSeek` e `_nativeSeekInFlight` durante seek nativo/retomada. `beginNativeSeekDisplay` agenda rechecagem de 4s: se o `<video>` ainda está `seeking` mantém a posição pedida sem pular para 0; se o seek não pousou (fonte antiga/alvo clampado), limpa `pendingNativeSeek`/`vodResumeAt` para não travar o display. `loadedmetadata` mantém o seek pendente até `seeked`; `seeked` encerra a sobreposição.
3. **Falso OFFLINE em VOD** (`app/app.js` + `proxy/routes/stream.py`):
   - cliente: falhas de VOD (erro de mídia, `ended` prematuro, timeout/recovery) vão para `handleVodPlaybackFailure` → remux/fallback/retry → `showVodError` (painel “FALHA AO CARREGAR O VIDEO” com OK/VOLTAR, nunca `showOfflinePrompt`/“Marcar OFF”/botão de offline). O handler `error` roteia VOD antes do ramo de canal ao vivo; `retryVodError`/`retryLoadPanelError`/botão `#btnVodRetry` repetem a partir da posição salva.
   - servidor: removidas chamadas `stream_tracker.mark_offline` para VOD (restam só relay ao vivo e rota 404 de live); `_ensure_vod_fmp4_reachable` e `_stream_vod_passthrough` tratam `200` com `Content-Length: 0` como host morto/arquivo vazio (502 se todos falharem, sem `mark_offline`); URL final de redirect em cache (`_resolved_vod_cache`) é esquecida quando responde vazia/erro (`_forget_vod_final_url`) e o passthrough tenta a URL canônica/novo redirect.
4. **Pausa interrompendo carregamento** (`app/app.js`): `startVodPrebuffer` não retorna mais se `isPaused` e só chama `videoEl.play()` quando não está pausado; pausado, chama `startPausedBufferFill`. Para contornar o limite de ~20s de buffer pausado do Chrome, o preenchimento pausado desenha o frame atual num canvas `#pauseBufferCanvas` (`z-index:2`, abaixo do OSD/loading), silencia temporariamente e dá nudges de `currentTime` até ~180s à frente (`_pauseBufferMaxAhead=180`), restaurando posição/mudo ao retomar; se ainda não há frame/seekable, reagenda em 650ms sem chamar `play()`. Canvas fica oculto e mudo restaurado ao retomar/seek/erro/stop.

Música do YouTube (`app/app.js` + `proxy/routes/cast.py` + `proxy/core/cast_manager.py`):
- Diagnóstico confirmado nos logs: o túnel/Wi-Fi fecha conexões `/cast_stream.ts` (`http2: stream closed`) a cada poucos minutos; o navegador reabria a mesma URL sem `_t` novo, o servidor subia outro ffmpeg com `start=0` e o `<video>` ficava `stalled`/rebufferizando. O `ended` prematuro ainda chamava `playNextRecommended()`, e o handler `error` caía em “CODEC NAO SUPORTADO NO PC”.
- Recuperação nova no cliente: `recoverCastStream` (cooldown 1.2s, backoff, até 12 tentativas) reabre `/cast_stream.ts?start=<pos>` via `openPlayer` com `_t` novo e `device=`; se o servidor estiver `idle`/`error`, chama `restartCastPlayback` (`POST /cast` novo com `play_now` e retomada `castResumeOnOpen`). `checkCastPlaybackStall` detecta stall (>10s) e timeout de início (~18s), usando `getCastResumePosition` (`pendingSeekTarget`/`castSeekOffset+currentTime`/`castLastPosition`); reset do contador após ~4s tocando estável. `ended` só avança recomendação se `castDuration>0` e posição perto do fim; caso contrário recupera (`ended_early`). `error` de cast e `pollStatus` (`idle` após reconexão) usam a mesma recuperação. Guarda em `pollStatus`: status `error` recente logo após `castPlayPending`/`_castRecastTs` (<10s) é resíduo da tentativa anterior e não dispara `POST /cast` duplicado.
- Servidor: `cast_stream` retorna 409 se `idle`/`set_active_process` falhar, aguarda até 10s quando `extracting`, retorna 400 sem inputs e 500 `Extraction failed` se `curr.error`; `stop_active_stream` mata o ffmpeg mas mantém status `playing`, permitindo novo GET com `start=`. Saída de vídeo sem `-re`, fMP4 fragmentado para `fmt=mp4`; `-ss` em `start>0.5` continua com o desalinhamento A/V conhecido (áudio no ponto, vídeo ~1.2s à frente) para avaliar reencode depois sem sobrecarregar o i3-2310M.

Testes e validação:
- Novos testes: `test_stream_device.py` — rejeição de `200` `Content-Length: 0` com 502 sem `mark_offline`, esquecimento de redirect final vazio, VOD 404 sem `mark_offline`; `test_mobile_remote.py` — hooks dos 4 bugs e da recuperação de cast (wheel/visibleRows, buffer contíguo/native seek, painel VOD, canvas/pause buffer, `recoverCastStream`/`restartCastPlayback`/`checkCastPlaybackStall`, guarda de `pollStatus`). Suíte completa: **83 testes OK** (`docker exec -e MEUTV_DISABLE_BACKGROUND=1 -w /app orsay-proxy python3 -m unittest discover -s tests`). `node --check` OK em `app/app.js`/`app/ui.js`; `py_compile` OK em `routes/stream.py`, `routes/cast.py`, `core/cast_manager.py`.
- Chrome headless 960×540 + CDP em `http://localhost:7833` (token/dispositivo temporários, removidos ao final):
  - wheel-up em E05 de 8 episódios manteve tray `rows-2` com 8 cards ao mover foco para cards e voltar ao topo; foco em `sections` na linha 0 usa `rows-1`;
  - buffer sintético com faixas [0–20],[49.5–70],[80–95] em 100s e posição 50 desenhou só 50%/20%; com faixas [0–20],[21–30] e posição 10 desenhou 10%/10%; `pendingNativeSeek=90`/seek em voo mostraram 90% e `seeked` limpou a sobreposição;
  - `showVodError` manteve `offlinePromptOpen=false`, painel `vod-error`, ações VOD visíveis e `showOfflinePrompt` não chamado; `startVodPrebuffer` pausado não chamou `play()` e agendou `startPausedBufferFill`;
  - `pollStatus` com status `error` e `castPlayPending` recente não gerou recast; sem o pendente, agendou `restartCastPlayback("server_error", 42)`.
  - E09 real (dblonline via proxy localhost): retomada em 90s com pausa durante carregamento manteve `pendingNativeSeek`/display em 90 enquanto buscava o Range, depois preencheu buffer pausado com canvas `block:2` sem auto-play; ao retomar tocou de 90s com canvas oculto; seek para 30s mostrou azul em 30s e cinza só no trecho contíguo a partir de ~30s (não incluiu a faixa antiga 26.8–30s).
- `orsay-proxy` reiniciado em janela ociosa (`active_stream_count=0`) para carregar `stream.py`; `/health` OK com 0 streams ativos. Smoke E09 pela URL primária via proxy localhost: `206`, `bytes 0-65535/368605195`, 64 KB em ~0.9s. Testes unitários cobrem `Content-Length: 0` → 502; o fallback `feliznatalxp.live` respondeu conteúdo real no smoke (comportamento do provedor mudou), então a rejeição de vazio fica garantida pelos testes de servidor.
- Token temporário `tk-4b1134cb` revogado/excluído e dispositivo `web-diag-tmp` removido; artefatos temporários de `/tmp/opencode` e `/tmp/mp4exp`/`/tmp/synctest` limpos. Zenfone `.217` não foi tocado.

Próximo passo: dar F5 no navegador do notebook `.7` (`/tv`, preferencialmente em `http://192.168.100.73:7833/tv` logado nessa origem) e testar: wheel-up até o primeiro episódio, retomada/seek em E09 observando azul/cinza, pausa durante carregamento e música do YouTube deixada tocando por quedas; as pendências de Wi-Fi 2,4 GHz/HTTPS, validação na TV Orsay física e avaliação de reencode em seeks do cast (`start>0.5`) seguem em aberto.

### 2026-12-29 — Duplicidade de espectador no Gerenciador (`/admin`)

- Diagnóstico: o gerenciador listava duas entradas para o mesmo canal HBO — uma `stream:N` anônima do relay compartilhado (`begin_stream` sem conta/dispositivo) e outra do heartbeat do dispositivo de Alan. A UI `renderLiveViewers` caía no fallback `Dispositivo` para a entrada sem conta, parecendo outra conta conectada.
- Correção: `LiveStreamTracker.get_active_viewers()` agora omite a entrada anônima do relay quando existe espectador rastreado com mesmo `cid`/título (mantendo vários espectadores reais e mantendo o fallback para TV sem heartbeat); fallback da UI mudou para `Sem conta`. Teste de regressão em `test_stream_device.py` (`test_active_viewers_dedupe_anonymous_shared_relay_against_tracked_viewer`). Também removidos os 3 dispositivos temporários de teste (`Chrome (Linux • Web)`) que estavam ligados ao token temporário já excluído.
- Pendente: reiniciar `orsay-proxy` em janela ociosa para carregar `core/channel_health.py`/`routes/remote.py` (durante a correção havia streams HBO ativos; não reiniciar com transmissão ativa).

### 2026-12-29 — Offload direto controlado por linha IPTV + página pública `/play` (HTTP)

Objetivo: escalar vários familiares online ao mesmo tempo, cada um na sua rede/IP, tocando o stream direto do provedor quando o navegador permite, sem estourar o orçamento de conexões simultâneas da linha IPTV, com fallback automático para o proxy (que também serve de caminho para HTTP em página HTTPS via `/play`).

Backend:
- `proxy/core/iptv_offload.py` (novo): leases de curta duração assinadas com HMAC (`access._sign`, token `ls-...<sig>`, hash/segredo já existentes em `cache/access/secret.key`), vinculadas a dispositivo físico, conta e linha IPTV. `line_key_for_url` identifica linhas Xtream (`/live|movie|series|hls/user/pass/...` ou `/user/pass/id.ts`) por host:porta + SHA-256(user/pass), sem guardar credenciais; outras URLs caem em `host:<hostname>`. Orçamento por linha: `MEUTV_IPTV_MAX_CONNECTIONS` (default `0` = ilimitado) soma leases diretas ativas (`direct_active`) + conexões ativas do proxy (`routes/stream.py:active_upstream_connections()`), descontando o próprio dispositivo ao trocar de canal. TTL deslizante `MEUTV_IPTV_LEASE_TTL_SEC` (default 180s), heartbeat 5s, um lease por dispositivo (troca substitui), `open_lease` para `/play`, `heartbeat_lease` (aceita `offload` no topo ou em `playing`), `release_lease`, `release_device_leases`, `authorize_proxy_stream_request` (autoriza `/stream.ts|.mp4?lt=...` só para o `b64` exatamente igual à URL do lease).
- `proxy/routes/play.py` (novo): `POST /api/iptv/resolve` (autenticado) escolhe upstream via `stream._select_upstream_url`, classifica fontes em `native` (MP4/M4V/WebM/MOV), `hls` (m3u8) e `mpegts` (TS/ao vivo), cria o lease e devolve `sources`, `proxy_url` (`fmt=mp4`, `lt=...`), `lease_token`, `lease_id`, `start_sec`, `is_vod`, `proxy_native_vod`. Sem verba/limite ou VOD não navegável (ex.: MKV/AVI) devolve `offload:false` com `proxy_url` sem lease. Página HTTPS + fonte HTTP → `mixed_content:true` e `play_url: http://<host>/play#<lease_token>` (fragmento não vai ao servidor). Também expõe `POST /api/iptv/lease/open|heartbeat|release` (públicos, autenticados pela lease assinada, validando conta ativa/revogada), `GET /play` (página pública mínima com `<video controls>`, `Referrer-Policy: no-referrer`, vendors e `player.js`), `/play/player.js` e `/play/vendor/<hls|mpegts>.min.js` (whitelist). O heartbeat da lease também atualiza dispositivo/conta e `remote_control.update_heartbeat`.
- `proxy/routes/access.py`: guard libera `GET /play`, `/play/player.js`, `/play/vendor/*` e `/api/iptv/lease/open|heartbeat|release` sem sessão; `POST /play` continua sendo o controle de cast admin (`cast.py` restrito a `POST`). `/stream.ts`/`/stream.mp4` com `?lt=` válido casando `b64` autoriza a requisição sem cookie e popula `g.access_token` com a conta do lease (histórico/crédito corretos no fallback proxy).
- `proxy/routes/devices.py`: `/api/device/heartbeat` renova a lease quando recebe `lease_token`/`lt` e retorna `lease_ok`; `DELETE /api/devices/<id>` libera leases do dispositivo removido (`release_device_leases`).
- `proxy/routes/stream.py`: `_track_vod_host_enter/exit` passam a rastrear também a URL ativa (retorno `(host, url)`, aceitando string legada) e novo `active_upstream_connections()` lista cada relay ativo (compartilhado conta 1) + cada conexão VOD ativa, usado pelo orçamento por linha. Removida chamada duplicada de tracking em `_stream_vod_fmp4`.
- `app/vendor/hls.min.js` (hls.js 1.5.17) e `app/vendor/mpegts.min.js` (mpegts.js 1.8.0) vendorizados.

Cliente:
- `app/app.js` (ES5): `shouldResolveOffload` cobre preview web de IPTV/VOD/direct_ts (exceto cast/files/local/cast_stream e após `_disableOffloadForCurrent`); `openPlayer` incrementa `_playSeq`, limpa engine/lease e chama `/api/iptv/resolve`; toca fontes diretas em sequência (`native`, `hls` via hls.js carregado sob demanda de `/tv-app/vendor/hls.min.js`, `mpegts` via mpegts.js + `/tv-app/vendor/mpegts.min.js`) com watchdog e retomada de posição em VOD (`pendingNativeSeek`/`vodResumeAt`); em erro/CORS/codec/mixed content cai para `_fallbackOffloadToProxy` e depois ao proxy. No fallback a lease é mantida viva (para autorizar `/stream.ts?...&lt=`) mas os heartbeats mandam `playing.offload=false` (libera a vaga direta e evita crédito duplicado; o stream proxy credita normalmente). Seek/retry usa `currentStreamUrl` proxy correto; mixed content navega para `play_url` sem liberar a lease no unload (`_offloadNavAway`); stop/unload/troca liberam a lease (`sendBeacon`/XHR). Heartbeat do dispositivo envia `lease_token`; `_offloadActive` continua presente nos hooks existentes.
- `app/player.js` (novo, ES5 estrito): lê `lease_token` do fragmento (`#<token>` ou `?lt=`), chama `/api/iptv/lease/open`, toca `sources` em sequência (`native`/`hls.js`/`mpegts.js`) com fallback para `proxy_url`; retoma `start_sec` apenas em VOD direto ou proxy nativo (`proxy_native_vod`, pois remux com `?start=` já começa em 0); heartbeat a cada `heartbeat_interval` enviando `offload: !usingProxy`, posição/duração/volume/mudo; release em `pagehide`/`beforeunload`/fim de VOD via `sendBeacon`; mostra mensagens de lease expirada/revogada e gate de autoplay bloqueado.

Testes/validação:
- `proxy/tests/test_iptv_offload.py` (novo, 12 testes): `line_key_for_url` (Xtream/host/porta/hash sem segredo), orçamento por linha com substituição por dispositivo e conexões proxy ativas, TTL/heartbeat/release/expiração/limpeza por dispositivo, autorização exata `b64` do proxy, classificação native/HLS/MPEG-TS/MKV, mixed content + `play_url`, fallback `line_budget`, `/play` público + POST cast admin + assets whitelist, `/stream.ts?lt=` autorizando só URL da lease e populando a conta (inclui LAN e revogação), open/heartbeat/release/revogação de conta, crédito de histórico compartilhado entre `/api/device/heartbeat` e `/api/iptv/lease/heartbeat` sem duplicar e sem creditar em proxy, hooks do SPA e tracking de conexões ativas. Suíte completa: **96 testes OK** (`docker exec -e MEUTV_DISABLE_BACKGROUND=1 -w /app orsay-proxy python3 -m unittest discover -s tests`).
- `node --check` OK em `app/app.js`, `app/ui.js` e `app/player.js`; `py_compile` OK nos módulos Python alterados/novos.

Pendências/próximo passo:
- `orsay-proxy` ainda roda a imagem antiga (`--threads 32`, sem as rotas novas): no fechamento deste registro havia `active_stream_count=2` (dois ffmpeg ativos), então **não reiniciar agora**. Em janela ociosa rechecar `/health`/streams e recriar o serviço (`docker compose up -d --no-deps orsay-proxy`, não só `restart`, para aplicar `--threads 64`), validar `/health`, testar offload direto na LAN HTTP (`http://192.168.100.73:7833/tv`), `/play` HTTP pelo domínio (`http://tv.agilsystem.com.br/play#...`) e fallback proxy; confirmar na prática o limite/regra real do provedor IPTV para definir `MEUTV_IPTV_MAX_CONNECTIONS`.

### 2026-12-29 — Validação pós-deploy do offload e do player público `/play`

Deploy em janela ociosa:
- `orsay-proxy` recriado às 01:14:48 (horário local) com `--threads 64` quando `/health` ficou em `active_stream_count=0` por ~6s; `/health` voltou OK sem erros nos logs. Smoke: `/play` local e público HTTP 200, `player.js`/`hls.min.js`/`mpegts.min.js` 200, lease inválida 404 `lease_expired`, `/api/iptv/resolve` sem auth 401, `/stream.ts` sem auth 403. O player de um cliente reconectou sozinho após a recriação.

Testes executados depois do deploy:
- Suíte completa novamente: **96 testes OK**.
- Integração ao vivo via API (**29/29 checks**): `resolve` de MP4 público (`offload:true`, `mode:native`, `proxy_native_vod:true`), HLS (`mode:hls`) e TS público (`mode:mpegts`); `lease/open` local e via `http://tv.agilsystem.com.br` 200; `lease/heartbeat` (offload true/false) 200; `/stream.ts` com `lt` servindo MP4 (Range/206, `ftyp`); sem `lt`, com `b64` diferente ou assinatura inválida → 403; `release` idempotente e `open` pós-release 404 `lease_expired`; segundo `resolve` no mesmo dispositivo substitui a lease anterior; canal real do catálogo (HBO 4K/live) retornou `offload:true`/`mode:mpegts` com fonte direta `http://dorencdn.online` e GET com `Origin` respondendo `200`/`video/mp2t`/`Access-Control-Allow-Origin: *` (HEAD não trouxe ACAO, GET trouxe; `governosptx.org` também respondeu `*` em GET); mixed content com `page_https:true` devolveu `play_url: http://tv.agilsystem.com.br/play#<lease>`, página e `lease/open` via domínio HTTP 200; dispositivos de teste removidos ao final (5 dispositivos originais preservados).
- Headless Chrome 158 no `/play` (**19/19 checks**): toca MP4 nativo direto (badge `MEUTV • DIRETO`, `currentTime` avançando), envia `lease/open` e heartbeat de 5s, libera lease no `pagehide` via sendBeacon (`open` vira 404); com URL direta bloqueada via CDP cai sozinho no proxy (`/stream.ts...&lt=`, badge `PROXY`, `sub` “via proxy”) e continua tocando; HLS direto via hls.js e MPEG-TS direto via mpegts.js ambos tocam com `blob:` MSE e badge `DIRETO`. Canal IPTV real (HBO XTREME HD, `sources: ['hls','mpegts']`) aberto por `/play#lease` tocou direto (`MEUTV • DIRETO`, blob MSE, posição avançando, sub “HBO”) e foi liberado em seguida.
- Logs do SPA real mostraram o fallback automático funcionando quando as duas fontes diretas falharam (`hls_networkError` → `mpegts_NetworkError_Exception` → proxy). O upstream `governosptx.org` apresentou um 502 transitório no teste com `Origin` e depois respondeu 200/*; ou seja, fallback cobre a instabilidade do provedor.

Achado importante (browser x origem HTTP pública):
- O Chrome 158 faz upgrade automático de `http://tv.agilsystem.com.br/play` para `https://tv.agilsystem.com.br/play` (HTTPS by Default/HttpsUpgrades), mesmo sem HSTS. Em `/play` HTTPS, fontes IPTV `http://` são mixed content e o `player.js` cai no proxy (funciona, mas não faz offload direto). IP literal na LAN (`http://192.168.100.73:7833/...`) permanece HTTP e faz offload direto. Para familiares remotos terem offload direto de fontes HTTP em Chrome moderno será preciso uma origem HTTP que o browser não faça upgrade (ex.: IP público literal + porta) ou outra alternativa; enquanto isso o fallback proxy garante a reprodução.

Pendências/próximo passo:
- Definir `MEUTV_IPTV_MAX_CONNECTIONS` após confirmar na prática o limite/regra do provedor IPTV (continua default 0 = ilimitado).
- Decidir se vale expor uma origem HTTP alternativa para offload remoto em fontes HTTP (o domínio público atual é promovido a HTTPS pelo Chrome) ou manter o fallback proxy para familiares remotos e offload direto na LAN/IP.
