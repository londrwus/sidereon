#!/usr/bin/env bash
# Sidereon production deploy for a fresh Ubuntu 24.04 server. One script, idempotent: re-run it to redeploy.
#
#   ssh root@2.26.99.192
#   git clone https://github.com/londrwus/sidereon.git /opt/sidereon
#   (from your PC)  scp .env root@2.26.99.192:/opt/sidereon/.env      # optional: keys; works keyless too
#   sudo bash /opt/sidereon/deploy.sh
#
# Commands:  deploy (default) | update (git pull + deploy) | status | logs | backup
# Settings (env vars, all optional): DOMAIN, SERVER_IP, LE_EMAIL, APP_DIR, APP_USER, BACKEND_PORT, RUN_TESTS=1
# Full guide: docs/DEPLOY.md
set -Eeuo pipefail

DOMAIN="${DOMAIN:-sidereon.xyz}"
SERVER_IP="${SERVER_IP:-2.26.99.192}"
LE_EMAIL="${LE_EMAIL:-}"
APP_DIR="${APP_DIR:-/opt/sidereon}"
APP_USER="${APP_USER:-sidereon}"
APP_HOME="/var/lib/$APP_USER"
BACKEND_PORT="${BACKEND_PORT:-8000}"
NODE_MAJOR=22
RUN_TESTS="${RUN_TESTS:-0}"
SRC_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
WEBROOT=/var/www/certbot
BACKUP_DIR=/var/backups/sidereon
CERT_DIR="/etc/letsencrypt/live/$DOMAIN"

c_info=$'\033[1;36m'; c_ok=$'\033[1;32m'; c_warn=$'\033[1;33m'; c_err=$'\033[1;31m'; c_off=$'\033[0m'
log()  { printf '\n%s==> %s%s\n' "$c_info" "$*" "$c_off"; }
ok()   { printf '%s  ok%s  %s\n' "$c_ok" "$c_off" "$*"; }
warn() { printf '%s  !!%s  %s\n' "$c_warn" "$c_off" "$*"; WARNINGS+=("$*"); }
die()  { printf '\n%sFAILED:%s %s\n' "$c_err" "$c_off" "$*" >&2; exit 1; }
WARNINGS=()
trap 'die "line $LINENO: $BASH_COMMAND (full log: /var/log/sidereon-deploy.log)"' ERR

# Runs a command as the app user with its own toolchains (rustup in ~/.cargo, uv, pnpm).
as_app() {
  sudo -u "$APP_USER" -H env \
    PATH="$APP_HOME/.cargo/bin:/usr/local/bin:/usr/bin:/bin" \
    CI=true COREPACK_ENABLE_DOWNLOAD_PROMPT=0 UV_NO_PROGRESS=1 \
    bash -c "set -Eeuo pipefail; $1"
}

render() {  # replaces __PLACEHOLDERS__ in a template read from stdin
  sed -e "s|__DOMAIN__|$DOMAIN|g" -e "s|__APP_DIR__|$APP_DIR|g" -e "s|__APP_USER__|$APP_USER|g" \
      -e "s|__APP_HOME__|$APP_HOME|g" -e "s|__PORT__|$BACKEND_PORT|g" -e "s|__WEBROOT__|$WEBROOT|g" \
      -e "s|__BACKUP_DIR__|$BACKUP_DIR|g"
}

env_get() { grep -E "^$1=" "$APP_DIR/.env" 2>/dev/null | tail -n1 | cut -d= -f2- | sed -e 's/^"//' -e 's/"$//' || true; }
env_set() {  # env_set KEY VALUE: replaces or appends
  local f="$APP_DIR/.env"
  if grep -qE "^$1=" "$f"; then sed -i "s|^$1=.*|$1=$2|" "$f"; else printf '%s=%s\n' "$1" "$2" >>"$f"; fi
}

# ---------------------------------------------------------------------------------------------------------------------
preflight() {
  [[ $EUID -eq 0 ]] || die "run as root: sudo bash $0"
  . /etc/os-release
  if [[ "${ID:-}" != "ubuntu" || "${VERSION_ID:-}" != "24.04" ]]; then
    warn "built for Ubuntu 24.04, this is ${PRETTY_NAME:-unknown}; continuing"
  fi
  [[ -f "$SRC_DIR/backend/pyproject.toml" && -f "$SRC_DIR/frontend/package.json" ]] \
    || die "deploy.sh must sit in the root of the sidereon repo"
  exec 9>/var/lock/sidereon-deploy.lock
  flock -n 9 || die "another deploy is running"
}

system_packages() {
  log "System packages"
  export DEBIAN_FRONTEND=noninteractive NEEDRESTART_MODE=a
  apt-get update -y -q
  apt-get install -y -q --no-install-recommends \
    ca-certificates curl gnupg git rsync jq dnsutils sudo build-essential pkg-config libssl-dev patchelf \
    python3.12 python3.12-dev python3.12-venv sqlite3 nginx certbot ufw fail2ban unattended-upgrades logrotate
  ok "apt packages"

  if ! command -v node >/dev/null || [[ "$(node -v)" != v${NODE_MAJOR}.* ]]; then
    install -d -m 0755 /etc/apt/keyrings
    curl -fsSL https://deb.nodesource.com/gpgkey/nodesource-repo.gpg.key \
      | gpg --dearmor --yes -o /etc/apt/keyrings/nodesource.gpg
    echo "deb [signed-by=/etc/apt/keyrings/nodesource.gpg] https://deb.nodesource.com/node_${NODE_MAJOR}.x nodistro main" \
      >/etc/apt/sources.list.d/nodesource.list
    apt-get update -y -q
    apt-get install -y -q nodejs
  fi
  ok "node $(node -v)"

  local pnpm_v
  pnpm_v="$(grep -oP '"packageManager":\s*"pnpm@\K[0-9.]+' "$SRC_DIR/frontend/package.json" || echo 10)"
  if [[ "$(pnpm -v 2>/dev/null || true)" != "$pnpm_v" ]]; then npm install -g --silent "pnpm@$pnpm_v"; fi
  ok "pnpm $(pnpm -v)"

  if ! command -v uv >/dev/null; then
    curl -LsSf https://astral.sh/uv/install.sh | env UV_INSTALL_DIR=/usr/local/bin UV_NO_MODIFY_PATH=1 sh
  else
    uv self update >/dev/null 2>&1 || true
  fi
  ok "$(uv --version)"
}

swap() {
  # The Rust engine (fat LTO) and the Vite build need headroom on small VPS plans.
  if [[ -z "$(swapon --show --noheadings)" ]]; then
    local mem_mb; mem_mb="$(free -m | awk '/^Mem:/{print $2}')"
    if (( mem_mb < 8000 )); then
      log "Swap (RAM ${mem_mb} MB, no swap): adding a 2 GB /swapfile"
      fallocate -l 2G /swapfile || dd if=/dev/zero of=/swapfile bs=1M count=2048 status=none
      chmod 600 /swapfile; mkswap /swapfile >/dev/null; swapon /swapfile
      grep -q '^/swapfile ' /etc/fstab || echo '/swapfile none swap sw 0 0' >>/etc/fstab
      echo 'vm.swappiness=10' >/etc/sysctl.d/99-sidereon-swap.conf; sysctl -q -p /etc/sysctl.d/99-sidereon-swap.conf
      ok "swap on"
    fi
  fi
}

app_user() {
  if ! id -u "$APP_USER" >/dev/null 2>&1; then
    useradd --system --create-home --home-dir "$APP_HOME" --shell /usr/sbin/nologin "$APP_USER"
  fi
  install -d -o "$APP_USER" -g "$APP_USER" -m 0750 "$APP_HOME"
  log "Rust toolchain (for the native Monte Carlo engine)"
  if [[ ! -x "$APP_HOME/.cargo/bin/rustup" ]]; then
    as_app "curl -fsSL https://sh.rustup.rs | sh -s -- -y --profile minimal --default-toolchain stable --no-modify-path"
  else
    as_app "rustup update stable --no-self-update >/dev/null && rustup default stable >/dev/null"
  fi
  ok "$(as_app 'rustc --version')"
}

firewall() {
  log "Firewall, fail2ban, automatic security updates"
  local p
  ufw allow 22/tcp >/dev/null
  ufw allow OpenSSH >/dev/null 2>&1 || true
  for p in $(sshd -T 2>/dev/null | awk '/^port /{print $2}' || true); do ufw allow "$p/tcp" >/dev/null; done
  ufw allow 80/tcp >/dev/null; ufw allow 443/tcp >/dev/null
  ufw --force enable >/dev/null
  ok "ufw: ssh, 80, 443 open (API port $BACKEND_PORT stays on localhost)"
  systemctl enable --now fail2ban >/dev/null 2>&1 && ok "fail2ban (ssh brute force)"
  printf 'APT::Periodic::Update-Package-Lists "1";\nAPT::Periodic::Unattended-Upgrade "1";\n' \
    >/etc/apt/apt.conf.d/20auto-upgrades
  ok "unattended security upgrades"
  install -d /etc/systemd/journald.conf.d
  printf '[Journal]\nSystemMaxUse=500M\n' >/etc/systemd/journald.conf.d/sidereon.conf
  systemctl restart systemd-journald
}

# ---------------------------------------------------------------------------------------------------------------------
sync_code() {
  log "Code -> $APP_DIR"
  if [[ "$SRC_DIR" != "$APP_DIR" ]]; then
    install -d "$APP_DIR"
    # gitignored files on the server (.env, database, key file, venv, node_modules, builds) are never touched
    rsync -a --delete --filter=':- .gitignore' \
      --exclude '.env' --exclude 'backend/sidereon.db*' --exclude 'backend/.sidereon_secret.key' \
      --exclude 'backend/.img_cache/' --exclude 'backend/.venv/' --exclude 'frontend/node_modules/' \
      --exclude 'frontend/dist*/' --exclude 'engine/target/' \
      "$SRC_DIR/" "$APP_DIR/"
    if [[ -f "$SRC_DIR/.env" && ! -f "$APP_DIR/.env" ]]; then cp "$SRC_DIR/.env" "$APP_DIR/.env"; fi
    ok "copied from $SRC_DIR (the live copy is $APP_DIR)"
  fi
  chown -R "$APP_USER:$APP_USER" "$APP_DIR"
  chmod 0755 "$APP_DIR"
  if [[ -d "$APP_DIR/.git" ]]; then
    git -C "$APP_DIR" log -1 --format='  commit %h %s (%cr)' 2>/dev/null \
      || { git config --global --add safe.directory "$APP_DIR"; git -C "$APP_DIR" log -1 --format='  commit %h %s (%cr)'; }
  fi
}

env_file() {
  log "Environment (.env)"
  local f="$APP_DIR/.env"
  if [[ ! -f "$f" ]]; then
    cp "$APP_DIR/.env.example" "$f"
    warn ".env was missing: created from .env.example (no API keys, app runs on fallbacks). Add keys, then: systemctl restart sidereon"
  fi
  sed -i -e 's/\r$//' -e '1s/^\xEF\xBB\xBF//' "$f"  # Windows line endings / BOM from an scp'd file
  [[ -n "$(tail -c1 "$f")" ]] && echo >>"$f"
  chown "$APP_USER:$APP_USER" "$f"; chmod 600 "$f"
  if [[ -n "$(env_get REDIS_URL)" ]]; then
    warn "REDIS_URL is set in .env; this deploy runs a single worker with the in-memory cache (the tested path)"
  fi
  ok "$(grep -cE '^[A-Z_]+=.+' "$f" || true) keys set"
}

build_backend() {
  log "Backend: Python deps (uv) + Rust engine (maturin)"
  as_app "cd '$APP_DIR/backend' && uv sync --frozen --inexact"
  ok "python deps"
  # uv sync never sees the engine (it is not in uv.lock), so it is built and installed after the sync.
  as_app "cd '$APP_DIR/backend' && rm -rf ../engine/target/wheels-deploy \
    && .venv/bin/maturin build --release --locked --manifest-path ../engine/Cargo.toml \
         --interpreter .venv/bin/python --out ../engine/target/wheels-deploy \
    && uv pip install --python .venv/bin/python --reinstall --no-deps ../engine/target/wheels-deploy/*.whl -q"
  as_app "cd '$APP_DIR/backend' && .venv/bin/python -c 'import sidereon_engine, app.main'"
  ok "engine built, app imports"
  if [[ "$RUN_TESTS" == 1 ]]; then
    as_app "cd '$APP_DIR/backend' && .venv/bin/python -m pytest -q -x"
    ok "backend tests"
  fi
}

build_frontend() {
  log "Frontend: pnpm install + build"
  as_app "cd '$APP_DIR/frontend' && pnpm install --frozen-lockfile --reporter=silent"
  as_app "cd '$APP_DIR/frontend' && rm -rf dist.next && pnpm exec tsc -b \
    && pnpm exec vite build --outDir dist.next --emptyOutDir --logLevel warn"
  [[ -f "$APP_DIR/frontend/dist.next/index.html" ]] || die "frontend build produced no index.html"
  # Keep the last 14 days of hashed chunks so tabs opened before this deploy can still lazy-load their screens.
  as_app "cd '$APP_DIR/frontend' && if [ -d dist/assets ]; then \
      find dist/assets -maxdepth 1 -type f -mtime -14 -print0 \
        | xargs -0 -r cp -p --update=none -t dist.next/assets/ ; fi \
    && rm -rf dist.prev && { [ ! -d dist ] || mv dist dist.prev; } && mv dist.next dist && rm -rf dist.prev"
  ok "frontend/dist ($(du -sh "$APP_DIR/frontend/dist" | cut -f1))"
}

# ---------------------------------------------------------------------------------------------------------------------
nginx_site() {  # $1 = http | https
  install -d -m 0755 "$WEBROOT"
  render >/etc/nginx/snippets/sidereon-app.conf <<'EOF'
# Generated by deploy.sh: static SPA + API reverse proxy
root __APP_DIR__/frontend/dist;
index index.html;
client_max_body_size 25m;

add_header X-Content-Type-Options "nosniff" always;
add_header Referrer-Policy "strict-origin-when-cross-origin" always;

gzip on;
gzip_vary on;
gzip_proxied any;
gzip_comp_level 5;
gzip_min_length 1024;
gzip_types text/plain text/css text/xml application/javascript application/json application/xml application/wasm image/svg+xml;

location ^~ /.well-known/acme-challenge/ { root __WEBROOT__; default_type text/plain; }

# API, MCP server and the Solana Actions manifest live in FastAPI
location /api/        { include snippets/sidereon-proxy.conf; }
location /mcp         { include snippets/sidereon-proxy.conf; }
location = /actions.json { include snippets/sidereon-proxy.conf; }

# Vite content-hashed bundles never change
location ~* "^/assets/.+-[A-Za-z0-9_-]{8,}\.(?:js|mjs|css|wasm|woff2?)$" {
    expires 1y;
    add_header Cache-Control "public, max-age=31536000, immutable" always;
    add_header X-Content-Type-Options "nosniff" always;
    try_files $uri =404;
}
location /assets/ { expires 7d; try_files $uri =404; }
location /fonts/  { expires 30d; try_files $uri =404; }
location = /index.html { expires -1; }
location ~ /\.(?!well-known) { deny all; }

# client-side routes (/app/*, /protect/*, ...)
location / { try_files $uri $uri/ /index.html; }
EOF
  render >/etc/nginx/snippets/sidereon-proxy.conf <<'EOF'
proxy_pass http://sidereon_api;
proxy_http_version 1.1;
proxy_set_header Host $host;
proxy_set_header X-Real-IP $remote_addr;
proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
proxy_set_header X-Forwarded-Proto $scheme;
proxy_set_header X-Forwarded-Host $host;
proxy_set_header Connection "";
# chat answers and the MCP transport stream (SSE): no buffering, long reads
proxy_buffering off;
proxy_cache off;
proxy_read_timeout 300s;
proxy_send_timeout 300s;
proxy_connect_timeout 10s;
EOF

  local www="$2" names="$DOMAIN"
  [[ "$www" == 1 ]] && names="$DOMAIN www.$DOMAIN"
  {
    render <<'EOF'
# Generated by deploy.sh
upstream sidereon_api {
    server 127.0.0.1:__PORT__;
    keepalive 32;
}
EOF
    if [[ "$1" == http ]]; then
      cat <<EOF
server {
    listen 80 default_server;
    listen [::]:80 default_server;
    server_name $names $SERVER_IP _;
    include snippets/sidereon-app.conf;
}
EOF
    else
      cat <<EOF
server {
    listen 80 default_server;
    listen [::]:80 default_server;
    server_name _;
    location ^~ /.well-known/acme-challenge/ { root $WEBROOT; default_type text/plain; }
    location / { return 301 https://$DOMAIN\$request_uri; }
}
server {
    listen 443 ssl http2 default_server;
    listen [::]:443 ssl http2 default_server;
    server_name $DOMAIN;
    include snippets/sidereon-tls.conf;
    add_header Strict-Transport-Security "max-age=31536000" always;
    include snippets/sidereon-app.conf;
}
EOF
      if [[ "$www" == 1 ]]; then
        cat <<EOF
server {
    listen 443 ssl http2;
    listen [::]:443 ssl http2;
    server_name www.$DOMAIN;
    include snippets/sidereon-tls.conf;
    return 301 https://$DOMAIN\$request_uri;
}
EOF
      fi
    fi
  } >/etc/nginx/sites-available/sidereon
  render >/etc/nginx/snippets/sidereon-tls.conf <<'EOF'
ssl_certificate     /etc/letsencrypt/live/__DOMAIN__/fullchain.pem;
ssl_certificate_key /etc/letsencrypt/live/__DOMAIN__/privkey.pem;
ssl_protocols TLSv1.2 TLSv1.3;
ssl_prefer_server_ciphers off;
ssl_session_cache shared:SidereonTLS:10m;
ssl_session_timeout 1d;
ssl_session_tickets off;
EOF
  # hosts without IPv6 cannot bind [::]
  [[ -f /proc/net/if_inet6 ]] || sed -i '/listen \[::\]/d' /etc/nginx/sites-available/sidereon
  ln -sf /etc/nginx/sites-available/sidereon /etc/nginx/sites-enabled/sidereon
  rm -f /etc/nginx/sites-enabled/default
  nginx -t -q || die "nginx config test failed (nginx -t)"
  systemctl enable nginx >/dev/null 2>&1
  systemctl reload nginx 2>/dev/null || systemctl restart nginx
}

dns_points_here() {  # $1 = host name
  local ips; ips="$(dig +short A "$1" @1.1.1.1 2>/dev/null | grep -E '^[0-9.]+$' || true)"
  [[ -n "$ips" ]] || ips="$(getent ahostsv4 "$1" 2>/dev/null | awk '{print $1}' | sort -u || true)"
  [[ -n "$ips" ]] && grep -qx "$SERVER_IP" <<<"$ips"
}

https_setup() {
  log "Web server + HTTPS for $DOMAIN"
  local www=0
  dns_points_here "www.$DOMAIN" && www=1
  if [[ -f "$CERT_DIR/fullchain.pem" ]]; then
    nginx_site https "$www"   # renew/expand below keeps serving meanwhile
  else
    nginx_site http "$www"
  fi

  if ! dns_points_here "$DOMAIN"; then
    warn "DNS: $DOMAIN does not resolve to $SERVER_IP yet (A record). Serving plain HTTP on http://$SERVER_IP; re-run this script after DNS updates to get HTTPS"
    [[ -f "$CERT_DIR/fullchain.pem" ]] && TLS=1 || TLS=0
    return 0
  fi
  if dig +short AAAA "$DOMAIN" @1.1.1.1 2>/dev/null | grep -q ':'; then
    warn "DNS: $DOMAIN has an AAAA (IPv6) record; Let's Encrypt prefers it, so it must point to this server too (or delete it)"
  fi
  local hosts=(-d "$DOMAIN"); [[ "$www" == 1 ]] && hosts+=(-d "www.$DOMAIN")
  local email=(--register-unsafely-without-email); [[ -n "$LE_EMAIL" ]] && email=(--email "$LE_EMAIL")
  if certbot certonly --webroot -w "$WEBROOT" "${hosts[@]}" --cert-name "$DOMAIN" --expand --keep-until-expiring \
       --non-interactive --agree-tos "${email[@]}" -q; then
    nginx_site https "$www"
    install -d /etc/letsencrypt/renewal-hooks/deploy
    printf '#!/bin/sh\nsystemctl reload nginx\n' >/etc/letsencrypt/renewal-hooks/deploy/reload-nginx
    chmod +x /etc/letsencrypt/renewal-hooks/deploy/reload-nginx
    systemctl enable --now certbot.timer >/dev/null 2>&1 || true
    TLS=1
    ok "certificate for ${hosts[*]//-d /} (auto-renews via certbot.timer)"
    if [[ "$www" == 0 ]]; then
      warn "www.$DOMAIN has no A record to $SERVER_IP: only the bare domain is served (add it and re-run to include www)"
    fi
  else
    warn "certbot failed (is port 80 open at your VPS provider's firewall?). Serving HTTP only; re-run to retry"
    [[ -f "$CERT_DIR/fullchain.pem" ]] && TLS=1 || TLS=0
  fi
}

public_url() {
  if [[ "${TLS:-0}" == 1 ]]; then
    local want="https://$DOMAIN" cur; cur="$(env_get PUBLIC_BASE_URL)"
    if [[ "$cur" != "$want" ]]; then
      env_set PUBLIC_BASE_URL "$want"
      ok "PUBLIC_BASE_URL=$want (Blinks, Solana Pay QR, chat webhooks)${cur:+ (was $cur)}"
    fi
  fi
}

# ---------------------------------------------------------------------------------------------------------------------
services() {
  log "systemd: API service, health watchdog, daily backups"
  render >/etc/systemd/system/sidereon.service <<'EOF'
[Unit]
Description=Sidereon API (FastAPI / uvicorn)
After=network-online.target
Wants=network-online.target
StartLimitIntervalSec=300
StartLimitBurst=10

[Service]
Type=simple
User=__APP_USER__
Group=__APP_USER__
WorkingDirectory=__APP_DIR__/backend
Environment=HOME=__APP_HOME__
Environment=PYTHONUNBUFFERED=1
Environment=MALLOC_ARENA_MAX=2
# One worker on purpose: market index, caches, warmers and chat pollers live in process memory.
ExecStart=__APP_DIR__/backend/.venv/bin/uvicorn app.main:app --host 127.0.0.1 --port __PORT__ \
    --proxy-headers --forwarded-allow-ips 127.0.0.1 --timeout-keep-alive 75 \
    --timeout-graceful-shutdown 15 --no-server-header --log-level info
Restart=always
RestartSec=3
TimeoutStopSec=30
LimitNOFILE=65536
NoNewPrivileges=true
PrivateTmp=true
ProtectSystem=strict
ProtectHome=true
ReadWritePaths=__APP_DIR__/backend __APP_HOME__
ProtectKernelTunables=true
ProtectKernelModules=true
ProtectControlGroups=true
RestrictSUIDSGID=true
LockPersonality=true

[Install]
WantedBy=multi-user.target
EOF

  render >/usr/local/bin/sidereon-healthcheck <<'EOF'
#!/bin/sh
# Restarts the API after 3 failed health checks in a row (2 min apart); revives it if systemd gave up.
STATE=/run/sidereon-health.fails
if systemctl is-failed --quiet sidereon; then
  logger -t sidereon-health "service failed: reset + start"; systemctl reset-failed sidereon; systemctl start sidereon; exit 0
fi
systemctl is-active --quiet sidereon || exit 0
if curl -fsS -m 20 http://127.0.0.1:__PORT__/api/health >/dev/null 2>&1; then echo 0 >"$STATE"; exit 0; fi
n=$(( $(cat "$STATE" 2>/dev/null || echo 0) + 1 )); echo "$n" >"$STATE"
logger -t sidereon-health "health check failed ($n/3)"
if [ "$n" -ge 3 ]; then logger -t sidereon-health "restarting sidereon"; echo 0 >"$STATE"; systemctl restart sidereon; fi
EOF
  chmod 755 /usr/local/bin/sidereon-healthcheck

  render >/usr/local/bin/sidereon-backup <<'EOF'
#!/bin/sh
# Online SQLite backup + credential key + .env, 14 days kept. Restore: see docs/DEPLOY.md.
set -eu
D=__BACKUP_DIR__; A=__APP_DIR__; TS=$(date -u +%Y%m%dT%H%M%SZ)
DB=$(grep -E '^DATABASE_PATH=' "$A/.env" 2>/dev/null | tail -n1 | cut -d= -f2-)
[ -n "$DB" ] || DB="$A/backend/sidereon.db"
KEY=$(grep -E '^SIDEREON_SECRET_KEY_FILE=' "$A/.env" 2>/dev/null | tail -n1 | cut -d= -f2-)
[ -n "$KEY" ] || KEY="$(dirname "$DB")/.sidereon_secret.key"
umask 077; mkdir -p "$D/$TS"
[ -f "$DB" ] && sqlite3 "$DB" ".backup '$D/$TS/sidereon.db'" && gzip "$D/$TS/sidereon.db"
[ -f "$KEY" ] && cp "$KEY" "$D/$TS/"
[ -f "$A/.env" ] && cp "$A/.env" "$D/$TS/env"
find "$D" -mindepth 1 -maxdepth 1 -type d -mtime +14 -exec rm -rf {} +
echo "backup: $D/$TS"
EOF
  chmod 755 /usr/local/bin/sidereon-backup

  cat >/etc/systemd/system/sidereon-health.service <<'EOF'
[Unit]
Description=Sidereon API health watchdog
[Service]
Type=oneshot
ExecStart=/usr/local/bin/sidereon-healthcheck
EOF
  cat >/etc/systemd/system/sidereon-health.timer <<'EOF'
[Unit]
Description=Sidereon API health watchdog (every 2 min)
[Timer]
OnBootSec=3min
OnUnitActiveSec=2min
[Install]
WantedBy=timers.target
EOF
  cat >/etc/systemd/system/sidereon-backup.service <<'EOF'
[Unit]
Description=Sidereon database backup
[Service]
Type=oneshot
ExecStart=/usr/local/bin/sidereon-backup
EOF
  cat >/etc/systemd/system/sidereon-backup.timer <<'EOF'
[Unit]
Description=Sidereon daily database backup
[Timer]
OnCalendar=*-*-* 03:30:00
RandomizedDelaySec=15min
Persistent=true
[Install]
WantedBy=timers.target
EOF

  systemctl daemon-reload
  systemctl enable sidereon sidereon-health.timer sidereon-backup.timer >/dev/null 2>&1
  [[ -f "$APP_DIR/backend/sidereon.db" ]] && /usr/local/bin/sidereon-backup >/dev/null && ok "pre-deploy backup in $BACKUP_DIR"
  systemctl reset-failed sidereon 2>/dev/null || true
  systemctl restart sidereon
  systemctl start sidereon-health.timer sidereon-backup.timer
  ok "sidereon.service (re)started"
}

# ---------------------------------------------------------------------------------------------------------------------
verify() {
  log "Verifying"
  local health="" i
  for i in $(seq 1 60); do
    health="$(curl -fsS -m 10 "http://127.0.0.1:$BACKEND_PORT/api/health" 2>/dev/null || true)"
    [[ -n "$health" ]] && break
    systemctl is-active --quiet sidereon || { journalctl -u sidereon -n 40 --no-pager; die "sidereon.service stopped while starting (log above)"; }
    sleep 2
  done
  [[ -n "$health" ]] || { journalctl -u sidereon -n 40 --no-pager; die "API did not answer /api/health within 120 s"; }
  [[ "$(jq -r .status <<<"$health")" == ok ]] || die "health says: $health"
  ok "API up: $health"
  [[ "$(jq -r .engine <<<"$health")" == rust ]] || warn "engine is $(jq -r .engine <<<"$health"), expected rust"

  local base curl_args=()
  if [[ "${TLS:-0}" == 1 ]]; then
    base="https://$DOMAIN"; curl_args=(--resolve "$DOMAIN:443:127.0.0.1")
  else
    base="http://$DOMAIN"; curl_args=(--resolve "$DOMAIN:80:127.0.0.1")
  fi
  local page
  page="$(curl -fsS -m 10 "${curl_args[@]}" "$base/" || true)"
  [[ "$page" == *'id="root"'* ]] || die "nginx does not serve the frontend at $base/"
  ok "frontend via nginx: $base/"
  page="$(curl -fsS -m 10 "${curl_args[@]}" "$base/app/today" || true)"
  [[ "$page" == *'id="root"'* ]] || die "SPA fallback broken ($base/app/today)"
  ok "client-side routes"
  curl -fsS -m 20 "${curl_args[@]}" "$base/api/health" >/dev/null || die "nginx -> API proxy broken ($base/api/health)"
  ok "API via nginx: $base/api/health"
  page="$(curl -fsS -m 10 "${curl_args[@]}" "$base/actions.json" || true)"
  [[ "$page" == *rules* ]] || warn "$base/actions.json not served"
  [[ "${TLS:-0}" == 1 ]] && ok "HTTPS certificate expires $(openssl x509 -enddate -noout -in "$CERT_DIR/fullchain.pem" | cut -d= -f2)"
  return 0
}

summary() {
  local url="http://$SERVER_IP"; [[ "${TLS:-0}" == 1 ]] && url="https://$DOMAIN"
  printf '\n%s================ Sidereon is live: %s ================%s\n' "$c_ok" "$url" "$c_off"
  cat <<EOF
  App          $url/app
  MCP server   $url/mcp
  Logs         journalctl -u sidereon -f        (deploy log: /var/log/sidereon-deploy.log)
  Status       sudo bash $APP_DIR/deploy.sh status
  Update       sudo bash $APP_DIR/deploy.sh update     (git pull + rebuild + restart)
  Keys         edit $APP_DIR/.env, then: systemctl restart sidereon
  Backups      daily 03:30 UTC to $BACKUP_DIR (now: sudo sidereon-backup)
EOF
  if (( ${#WARNINGS[@]} )); then
    printf '\n%sWarnings:%s\n' "$c_warn" "$c_off"; printf '  - %s\n' "${WARNINGS[@]}"
  fi
}

status() {
  systemctl --no-pager status sidereon | head -n 12 || true
  echo; curl -fsS -m 10 "http://127.0.0.1:$BACKEND_PORT/api/health" && echo || echo "health: no answer"
  echo; systemctl list-timers --no-pager 'sidereon-*' certbot.timer || true
  [[ -f "$CERT_DIR/fullchain.pem" ]] && echo && openssl x509 -enddate -noout -in "$CERT_DIR/fullchain.pem"
  echo; df -h / | tail -n1; free -h | head -n2
}

# ---------------------------------------------------------------------------------------------------------------------
main() {
  local cmd="${1:-deploy}"
  case "$cmd" in
    status) status; exit 0 ;;
    logs)   exec journalctl -u sidereon -f ;;
    backup) exec /usr/local/bin/sidereon-backup ;;
    update)
      preflight
      git config --global --get-all safe.directory 2>/dev/null | grep -qx "$SRC_DIR" \
        || git config --global --add safe.directory "$SRC_DIR"
      log "git pull ($SRC_DIR)"
      git -C "$SRC_DIR" pull --ff-only
      flock -u 9; exec bash "$SRC_DIR/deploy.sh" deploy ;;  # run the freshly pulled script
    deploy) ;;
    *) die "unknown command '$cmd' (deploy | update | status | logs | backup)" ;;
  esac

  preflight
  exec > >(tee -a /var/log/sidereon-deploy.log) 2>&1
  printf '\n######## deploy %s ########\n' "$(date -u +%FT%TZ)"
  TLS=0
  system_packages
  swap
  app_user
  firewall
  sync_code
  env_file
  build_backend
  build_frontend
  https_setup
  public_url
  services
  verify
  summary
}

main "$@"
