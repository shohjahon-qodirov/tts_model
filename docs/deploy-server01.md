# Refo TTS on server01: how it was deployed

The service ran on server01 (Debian 12, 8 cores, 16 GB RAM, no GPU) until
2026-12-25. It was managed through the server panel. The panel only runs
Docker Hub images and has no shell, so each container starts from a stock
Python image and pulls this repository when it boots. Everything below is
enough to bring it back. Secret values are not stored here: generate new ones.

## Containers (panel → Docker → Docker Hub app)

Both containers use image `library/python`, tag `3.10-slim-bookworm`, app port
`8000`, HTTP on, one volume `/data`, and the same start command (args):

```
["sh","-c","mkdir -p /tmp/src && python3 -c \"import urllib.request,tarfile,io;tarfile.open(fileobj=io.BytesIO(urllib.request.urlopen('https://codeload.github.com/shohjahon-qodirov/tts_model/tar.gz/refs/heads/claude/project-thread-tx6eu6').read())).extractall('/tmp/src')\" && exec sh /tmp/src/*/scripts/bootstrap.sh"]
```

| | Main API + panel + Navoiy | Chatterbox worker |
|---|---|---|
| Name | `refo-tts-navoiy` | `refo-tts-cb` |
| Host port | `127.0.0.1:18102` | `127.0.0.1:18101` |
| Memory | 4096 MB | 5120 MB |
| Env | `API_KEY`, `PANEL_PASSWORD`, `TORCH_THREADS=8`, `MAX_CHARS=2000`, `CB_REMOTE=1`, `CB_SECRET` | `ROLE=chatterbox`, `CB_SECRET`, `TORCH_THREADS=6` |

- `CB_SECRET` must be the same random string in both (e.g. `openssl rand -hex 20`).
- `API_KEY` is the key the refo.uz backend sends as `x-api-key`. `PANEL_PASSWORD`
  is the `admin` login of the web panel. If it is left out, a password is
  generated into `/data/panel-password` and printed once in the container log.
- First start takes about 20 minutes (system packages, Python venvs, ~10 GB of
  model weights from Hugging Face). Later restarts take about 4 minutes.
- The main API finds the Chatterbox container on the Docker bridge network by
  its `/health`; no extra network setup is needed.
- One container only (8 GB, models swapped in memory): create just the main
  container with 8192 MB and without `CB_REMOTE`. Chatterbox then installs in
  the background and loads on demand.

## Website

- DNS: `tts.refo.uz` A record → server IP (the refo.uz zone was hosted on server01).
- Panel site `tts.refo.uz`, type proxy, owner `shoh`, proxy port `18102`,
  proxy timeout 600 s, max body 10 MB, Let's Encrypt certificate, HTTPS redirect.

## Data

`/data/navoiy.db` (SQLite) holds users, roles, API tokens, the request log, the
audit log and speed settings. Download it from the panel (Tezlik sozlamalari →
Zaxira nusxa) before removing a container, and restore it the same way on the
new one. It is not in this repository.

## Updating code

Push to the `claude/project-thread-tx6eu6` branch, then restart the container in
the panel. The web panel is built into `server/static` (`cd web && npm run build`)
and committed.
