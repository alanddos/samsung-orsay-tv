# MeuTV2 — Media Center & Streaming Proxy para Smart TVs Samsung Orsay (2012–2015)

Widget unificado (`MeuTV2`, ES5 puro para WebKit/Maple2012) + stack Docker de proxy e diagnóstico em tempo real para reviver Smart TVs **Samsung Orsay** (ex.: **UN40J5200**, SmartHub 7.x) com **YouTube sem anúncios**, **YouTube Music**, **IPTV (.m3u / .m3u8 / Xtream)** e **Arquivos locais do PC**.

---

## Principais Recursos

### App na TV (`app/` — Widget `MeuTV2`)
- **4 abas integradas:** `YouTube`, `Musica`, `IPTV` e `Arquivos PC` (com busca isolada por aba).
- **Teclado virtual na tela (`#tvKeyboard`) + suporte a teclado USB:** busca direto pelo controle da TV com `Apagar`, `Buscar` e `Limpar` alinhados junto ao campo de entrada.
- **Volume nativo Orsay:** integra `<object classid="clsid:SAMSUNG-INFOLINK-AUDIO">` (`SetVolumeWithKey`, `SetSystemMute`, `SetBannerState`) com fallback de software no `<video>`.
- **Painel de carregamento e saúde do stream:** exibe taxa em tempo real (`kbps`/`Mbps`), porcentagem de buffer e permite marcar canal ruim com o botão **VERMELHO**.
- **Menu lateral rápido durante o vídeo:** `CIMA`/`BAIXO` ou `CH+`/`CH-` abre recomendações relacionadas do YouTube, fila de playlist ou lista filtrada de canais sem sair do player.
- **Reconexão automática ao vivo + SSE (`/api/iptv/events`):** recupera quedas breves de canais ao vivo e recebe avisos instantâneos quando listas IPTV são atualizadas no PC.

### Proxy & Serviços (`proxy/` + `server.js`)
- **`orsay-proxy` (Flask + Gunicorn + FFmpeg + yt-dlp + ytmusicapi, porta `7833`):**
  - **YouTube & Playlists:** prioriza H.264 `<=30fps` (evitando erro `video_err=4` de decodificador 60fps em TVs 2015), expande URLs `&list=` em fila e extrai vídeos relacionados via `ytInitialData`.
  - **Relê IPTV inteligente (`StreamRelay`):** compartilha uma única sessão `ffmpeg` entre o probe do WebKit e o player nativo da TV, fecha o canal anterior ao trocar de canal (compatível com painéis de 1 sessão), converte streams Xtream `.ts` curtos para `/live/...m3u8` com **alimentador HLS que renova tokens `HTTP 302`**, buffer circular de `16 MB` e cadenciamento `-readrate 1.0`.
  - **Qualificação e categorias IPTV:** normaliza categorias, detecta resolução (`4K`, `1080p`, `720p`, `480p`, `SD`), oculta canais offline e fornece **Controle Web (`/remote`)** para celular/PC gerenciar listas M3U e playlists do YouTube.
  - **Proxy de logos & Arquivos locais:** redimensiona posters TMDB grandes para `w185` em cache local e lista/transmite vídeos e músicas do PC via `/local_stream.ts`.
- **`orsay-slow-reviewer` (microserviço separado):**
  - Revisa periodicamente canais marcados como lentos/ruins medindo TTFB e throughput real (até 256 KB de segmento), reabilitando canais que voltaram a ficar rápidos — **pausando automaticamente sempre que a TV estiver reproduzindo**.
- **`samsung-orsay-server` (Node.js, porta `80`):**
  - Serve `widgetlist.xml` e `Widget/MeuTV2.zip` para o *User Application Sync* do Smart Hub e recebe logs de diagnóstico remoto (`/log`).

---

## Como Subir (Docker Compose)

### 1. Clonar e configurar variáveis
```bash
git clone <URL_DO_SEU_REPO> samsung-orsay-tv
cd samsung-orsay-tv
cp .env.example .env
# Edite o .env com o IP local do seu PC (HOST_IP) e suas pastas de midia
```

### 2. Compilar o pacote `MeuTV2.zip` para o IP do seu servidor
```bash
chmod +x scripts/build-widget.sh
./scripts/build-widget.sh 192.168.1.100
```
*(Substitua `192.168.1.100` pelo IP LAN da máquina onde os containers vão rodar.)*

### 3. Subir os 3 serviços
```bash
docker compose up -d --build
```

Verifique se tudo subiu:
- Servidor de widget: `http://<SEU_IP>/widgetlist.xml`
- Health do proxy: `http://<SEU_IP>:7833/health`
- Controle Web (celular/PC): `http://<SEU_IP>:7833/remote`

---

## Instalação na Smart TV Samsung Orsay

1. Na TV, abra o **Smart Hub**, faça login com a conta **`develop`** (sem senha ou `000000` conforme o modelo).
2. Abra as **Configurações de Desenvolvedor (`Develop`) > `Setting Server IP`** e informe o **`HOST_IP`** do seu PC (ex.: `192.168.1.100`).
3. Execute **`User Application Sync`** (Sincronização de aplicativos do usuário).
4. O app **`MeuTV2`** aparecerá na lista de aplicativos da TV.

---

## Atalhos no Controle da TV

- **Navegação:** `Setas` + `OK` para navegar nas abas, busca, filtros e cards; `CH+` / `CH-` pagina os cards.
- **Filtros na aba IPTV:** `VERMELHO` troca categoria, `VERDE` troca qualidade, `AMARELO` alterna ocultar/mostrar lentos, `AZUL` aplica atualizações recebidas por SSE.
- **No Player:**
  - `OK`: Play / Pause (ou reconecta imediatamente se o stream ao vivo caiu);
  - `CIMA` / `BAIXO`: abre o menu lateral (Canais / Playlist / Recomendados);
  - `CH+` / `CH-`: troca para o canal anterior / próximo (ou próximo item da fila);
  - `VOL+` / `VOL-` / `MUTE`: controle de volume da TV;
  - `VERMELHO`: marca o canal atual como ruim/offline e sai para o menu;
  - `VOLTAR`: fecha o player e para o stream no servidor.

---

## Estrutura do Repositório

```text
samsung-orsay-tv/
├── app/                     # Widget Samsung Orsay (HTML + CSS 960x540 + app.js ES5)
├── proxy/
│   ├── core/                # cast_manager, channel_health, slow_reviewer, process, config
│   ├── routes/              # cast, stream, iptv, youtube, music, local, logo, remote, health
│   ├── Dockerfile
│   ├── requirements.txt
│   └── server.py
├── playlists/               # Exemplo de playlist aberta (sources.json/_cache ficam no .gitignore)
├── cache/                   # Cache de runtime e saúde dos canais (ignorado no Git)
├── scripts/
│   └── build-widget.sh      # Parametriza IP e gera MeuTV2.zip + widgetlist.xml
├── server.js                # Servidor HTTP Node.js de deploy e telemetria (/log)
├── docker-compose.yml       # Orquestra orsay-proxy, orsay-slow-reviewer e samsung-orsay-server
└── LICENSE                  # GNU General Public License v3.0 (GPLv3)
```

---

## Créditos e Licença

O backend em `proxy/` partiu originalmente da base do projeto **[bszabi05/orsay-revival](https://github.com/bszabi05/orsay-revival)** (`services/iptv-proxy`, licenciado sob **GPLv3**), e a arquitetura do app unificado `MeuTV2`, servidor de deploy, microserviço `orsay-slow-reviewer` e motor de streaming/HLS foram desenvolvidos como projeto independente a partir dessa base.

Distribuído sob a licença **[GNU General Public License v3.0](LICENSE)**.
