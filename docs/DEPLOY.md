# Deploying Sidereon (Ubuntu 24.04 VPS)

Server `2.26.99.192`, domain `sidereon.xyz`. Everything is done by one idempotent script, [`deploy.sh`](../deploy.sh),
at the repo root. Re-running it redeploys and never touches the database, the credential key or `.env`.

## 1. DNS (do this first)
At your domain registrar, create:

| Type | Name  | Value          |
|------|-------|----------------|
| A    | `@`   | `2.26.99.192`  |
| A    | `www` | `2.26.99.192`  |

Delete any `AAAA` record unless it points to this server. Let's Encrypt needs ports 80 and 443 open: if your VPS
provider has its own firewall panel, allow them there too. If DNS isn't live yet, the script still deploys on
`http://2.26.99.192`. Re-run it once DNS resolves to get HTTPS.

## 2. Deploy
```bash
ssh root@2.26.99.192
git clone https://github.com/londrwus/sidereon.git /opt/sidereon   # private repo: use a token or deploy key
exit

# from your PC, in the repo folder: send your API keys (never commit .env)
scp .env root@2.26.99.192:/opt/sidereon/.env

ssh root@2.26.99.192
sudo bash /opt/sidereon/deploy.sh
```
Optional: set `LE_EMAIL=you@example.com` before the command to get certificate-expiry emails.

The first run takes about 10 to 15 minutes, mostly compiling the Rust engine. It ends by checking every layer and prints
`Sidereon is live: https://sidereon.xyz`. On any error it stops and names the failing step. The full log is in
`/var/log/sidereon-deploy.log`.

## What the script sets up
| Piece | Details |
|---|---|
| Toolchains | Node 22 (NodeSource), pnpm (version from `frontend/package.json`), uv, Python 3.12, Rust stable (for the `sidereon` user) |
| Backend | `uv sync --frozen`, then the Rust engine built with maturin and installed into `backend/.venv`; checks that `import sidereon_engine` works |
| Frontend | `pnpm install --frozen-lockfile`, `tsc -b`, `vite build` into a temp folder, then swapped in. Hashed chunks from the last 14 days are kept so open tabs keep working after a deploy |
| Service | `sidereon.service`: uvicorn on `127.0.0.1:8000`, one worker, runs as the unprivileged `sidereon` user with systemd sandboxing, `Restart=always` |
| Watchdog | `sidereon-health.timer`: checks `/api/health` every 2 min, restarts after 3 failures in a row, revives the service if systemd gave up |
| Web | nginx serves `frontend/dist` and proxies `/api/`, `/mcp` and `/actions.json` (SSE-safe: no buffering, 300 s reads). `www` and HTTP redirect to `https://sidereon.xyz` |
| TLS | Let's Encrypt via webroot. `certbot.timer` renews, and a hook reloads nginx |
| `.env` | Fixes Windows line endings, sets `chmod 600`, sets `PUBLIC_BASE_URL=https://sidereon.xyz` once HTTPS works (Blinks, Solana Pay, Telegram webhook) |
| Backups | `sidereon-backup.timer` runs daily at 03:30 UTC and before every deploy: SQLite online backup + credential key + `.env` into `/var/backups/sidereon`, kept 14 days |
| Security | ufw (22, 80, 443 only), fail2ban for SSH, unattended security upgrades, journald capped at 500 MB, 2 GB swap on small plans |

Why one worker and no Redis: the market index, warmers, chat pollers and caches live in process memory. Several
workers would each run their own copy. The Redis cache path serialises values to JSON, which isn't the path tested in
development.

## Day-to-day
```bash
sudo bash /opt/sidereon/deploy.sh update   # git pull + rebuild + restart (after you push to GitHub)
sudo bash /opt/sidereon/deploy.sh status   # service, health, timers, certificate, disk, memory
sudo bash /opt/sidereon/deploy.sh logs     # follow the API log (journalctl -u sidereon -f)
sudo bash /opt/sidereon/deploy.sh backup   # backup now
nano /opt/sidereon/.env && systemctl restart sidereon   # change keys
```

## Moving your local data (optional)
The server starts with an empty database. Connected accounts are encrypted with the key file, so copy the database
and its key together, with the service stopped:
```bash
ssh root@2.26.99.192 systemctl stop sidereon
scp backend/sidereon.db backend/.sidereon_secret.key root@2.26.99.192:/opt/sidereon/backend/
ssh root@2.26.99.192 "chown sidereon: /opt/sidereon/backend/sidereon.db /opt/sidereon/backend/.sidereon_secret.key && systemctl start sidereon"
```
(If your local `.env` sets `SIDEREON_SECRET_KEY`, that's the key, and the key file isn't needed.)

## Restore a backup
```bash
systemctl stop sidereon
cd /var/backups/sidereon/<timestamp>
gunzip -c sidereon.db.gz > /opt/sidereon/backend/sidereon.db
rm -f /opt/sidereon/backend/sidereon.db-wal /opt/sidereon/backend/sidereon.db-shm
cp .sidereon_secret.key /opt/sidereon/backend/ 2>/dev/null || true
chown sidereon: /opt/sidereon/backend/sidereon.db* /opt/sidereon/backend/.sidereon_secret.key
systemctl start sidereon
```

## Settings
Environment variables for `deploy.sh`: `DOMAIN` (sidereon.xyz), `SERVER_IP` (2.26.99.192), `LE_EMAIL`, `APP_DIR`
(/opt/sidereon), `APP_USER` (sidereon), `BACKEND_PORT` (8000), `RUN_TESTS=1` (run pytest during the deploy).
`SOLANA_CLUSTER` in `.env` stays as you set it (`devnet` in `.env.example`); use `mainnet-beta` for real funds.

## Troubleshooting
- **HTTPS missing**: `dig +short sidereon.xyz` must print `2.26.99.192`, and port 80 must be reachable from the internet. Then re-run.
- **API down**: `journalctl -u sidereon -n 100`. The watchdog log is `journalctl -t sidereon-health`.
- **Build killed (out of memory)**: the script adds swap automatically when there is none. On 1 GB plans, check with `free -h`.
