#!/usr/bin/env bash
# Install Keevah on a Linux server. There is nothing to answer: it sets everything up, then prints the dashboard's
# address with a one-time setup code. The first visit to the dashboard creates the super admin, takes the Google
# Gemini key and adds the first organisation with its PBX; nothing more is typed here.
#
#   sudo git clone https://github.com/b34tl86/Keevah-Core /opt/keevah
#   sudo bash /opt/keevah/scripts/install.sh
#
# Options, all optional:
#   --domain NAME      the dashboard on NAME, with a free Let's Encrypt certificate (NAME must already point at this
#                      server). Without it: this server's IP address, with a self-signed certificate.
#   --email ADDRESS    where Let's Encrypt sends certificate expiry notices (with --domain)
#   --pbx-from ADDR    also let calls in from this PBX address or network (the firewall lets in the private
#                      networks 10/8, 172.16/12 and 192.168/16 already); for a PBX reached over the internet
#   --no-firewall      leave the firewall (ufw) as it is
#   --backup-key KEY   nightly encrypted backups to this age public key (age1...); its private key stays off here
#   --backup-dir DIR   where those backups go (default /var/backups/keevah)
#   --dry-run          show what it would do, and change nothing
#
# Keevah is installed where this checkout is (/opt/keevah above) and runs as the system user "keevah". Made for
# Ubuntu 24.04 LTS. Other apt-based systems (Ubuntu 22.04, Debian 12 and later) get the dashboard, and live calls
# too when their Asterisk is 20 or newer.
#
# Safe to run again, after an update say: .env keeps its keys (DB_ENCRYPT_KEY above all), the database is kept, and
# every file it changes in /etc is kept beside the new one as <name>.keevah-<time>. What it does is logged to
# /var/log/keevah-install.log.
set -Eeuo pipefail
shopt -s lastpipe                                 # `... | put FILE` runs put in this shell, so it can record and stop
shopt -u patsub_replacement 2>/dev/null || true  # bash 5.2+: an "&" in a ${text//from/to} replacement stays literal

APP_DIR=$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)
ENV_FILE=$APP_DIR/.env
VENV_PY=$APP_DIR/.venv/bin/python
SERVICE_USER=keevah
SERVICE_HOME=/var/lib/keevah
LOG=/var/log/keevah-install.log
STAMP=$(date +%Y%m%d-%H%M%S)
MARK="Written by Keevah's installer (scripts/install.sh)"
ACME_ROOT=/var/www/keevah-acme
NODE_MAJOR=22
AST_ETC=/etc/asterisk
# Where the backend writes each organisation's trunk and route (backend/services/asterisk_config.py).
AST_KEEVAH=$AST_ETC/keevah
PRIVATE_NETWORKS=(10.0.0.0/8 172.16.0.0/12 192.168.0.0/16)
# Updating from System health: root's folder for the updater's status and log (its request/ folder is the service
# user's), and root's own copy of scripts/update.sh, which keevah-update.service runs.
UPDATE_DIR=/var/lib/keevah-update
UPDATER=/usr/local/lib/keevah/keevah-update
# Root's own copy of scripts/restore_helper.sh, which keevah-restore.service runs (Settings → Backups → Restore).
RESTORER=/usr/local/lib/keevah/keevah-restore

DRY_RUN=no
LOGGING=no
CURRENT_STEP=""
WARNINGS=()
REPLACED=()
DOMAIN="" LE_EMAIL="" PBX_FROM="" FIREWALL=yes BACKUP_KEY="" BACKUP_FOLDER="" AST_VERSION="" CALLS=no
WEB_MODE="" SERVER_NAME="" PUBLIC_URL="" SERVER_IP="" WIRED_BEFORE=no

if [ -t 1 ]; then
    B=$'\e[1m' RED=$'\e[31m' GRN=$'\e[32m' YEL=$'\e[33m' CYN=$'\e[36m' R=$'\e[0m'
else
    B="" RED="" GRN="" YEL="" CYN="" R=""
fi

# ------------------------------------------------------------------ output

say() { printf '%s\n' "$*"; }
section() { printf '\n%s%s%s\n' "$B$CYN" "$1" "$R"; }
step() { CURRENT_STEP=$1; printf '\n%s==> %s%s\n' "$B" "$1" "$R"; }
ok() { printf '  %s✓%s %s\n' "$GRN" "$R" "$1"; }
note() { printf '  %s%s%s\n' "$YEL" "$1" "$R"; }
warn() { printf '  %s! %s%s\n' "$YEL" "$1" "$R" >&2; WARNINGS+=("$1"); }
die() { printf '\n%sError: %s%s\n' "$RED" "$1" "$R" >&2; exit 1; }
row() { printf '  %-14s %s\n' "$1" "$2"; }

on_error() {
    local where=""
    if [ -n "$CURRENT_STEP" ]; then where=" while ${CURRENT_STEP,}"; fi
    printf '\n%sThe installer stopped%s (line %s, exit status %s).%s\n' "$RED" "$where" "$2" "$1" "$R" >&2
    if [ "$1" = 243 ]; then  # npm's "permission denied" (EACCES): it says which file or folder above
        printf 'npm was refused permission to write a file or folder; the lines above name it.\n' >&2
    fi
    if [ "$LOGGING" = yes ]; then
        printf 'What it did is in %s. Fix the problem above, then run it again; it keeps what is already done:\n' "$LOG" >&2
        printf '  sudo bash %s/scripts/install.sh\n' "$APP_DIR" >&2
    fi
    exit "$1"
}
trap 'on_error $? $LINENO' ERR

# ------------------------------------------------------------------ checks

is_email() { local re='^[^[:space:]@]+@[^[:space:]@]+\.[^[:space:]@]+$'; [[ $1 =~ $re ]]; }
is_domain() { local re='^([A-Za-z0-9]([A-Za-z0-9-]{0,61}[A-Za-z0-9])?\.)+[A-Za-z]{2,63}$'; [[ $1 =~ $re ]]; }
is_age_key() { local re='^age1[a-z0-9]{50,70}$'; [[ $1 =~ $re ]]; }
is_folder_path() { [[ $1 == /* && $1 != *[[:space:]]* && $1 != / ]]; }

is_ipv4() {
    local re='^([0-9]{1,3})\.([0-9]{1,3})\.([0-9]{1,3})\.([0-9]{1,3})$' octet
    [[ $1 =~ $re ]] || return 1
    for octet in "${BASH_REMATCH[@]:1}"; do [ "$((10#$octet))" -le 255 ] || return 1; done
}

is_ipv4_or_network() {
    if [[ $1 == */* ]]; then
        [[ ${1#*/} =~ ^[0-9]{1,2}$ ]] && [ "${1#*/}" -le 32 ] || return 1
    fi
    is_ipv4 "${1%/*}"
}

primary_ip() {
    local ip
    ip=$(hostname -I 2>/dev/null | awk '{print $1}') || true
    if [ -z "$ip" ]; then ip=$(ip route get 1.1.1.1 2>/dev/null | awk '{for (i = 1; i < NF; i++) if ($i == "src") print $(i + 1)}') || true; fi
    printf '%s' "$ip"
}

# The Asterisk this system has, or else the one its package sources offer, as "20.6.0"; empty: none.
asterisk_version() {
    local v=""
    if command -v asterisk >/dev/null 2>&1; then v=$(asterisk -V 2>/dev/null | awk '{print $2}') || v=""; fi
    if [ -z "$v" ]; then v=$(apt-cache policy asterisk 2>/dev/null | awk '/Candidate:/ {print $2}') || v=""; fi
    if [ "$v" = "(none)" ]; then v=""; fi
    v=${v#*:}
    printf '%s' "${v%%[~+-]*}"
}

major() { local m=${1%%.*}; if [[ $m =~ ^[0-9]+$ ]]; then printf '%s' "$m"; else printf 0; fi; }

# The value of KEY in .env without its quotes; empty when it isn't set.
env_get() {
    local line
    line=$(grep -E "^$1=" "$ENV_FILE" 2>/dev/null | tail -n 1) || true
    line=${line#*=}
    line=${line%$'\r'}
    case $line in
        "'"*"'" | '"'*'"') line=${line:1:${#line}-2} ;;
    esac
    printf '%s' "$line"
}

needs_secret() { local v; v=$(env_get "$1"); [ -z "$v" ] || [[ ${v,,} == change-me* ]]; }

# Our Asterisk files, and from this version (the organisations live in $AST_KEEVAH, written from the dashboard).
asterisk_files_are_ours() { grep -qF "$MARK" "$AST_ETC/extensions.conf" 2>/dev/null; }
asterisk_files_include_keevah() { grep -q '^#include keevah/extensions.conf' "$AST_ETC/extensions.conf" 2>/dev/null; }

# ------------------------------------------------------------------ what to do

parse_args() {
    while [ $# -gt 0 ]; do
        case $1 in
            --domain) DOMAIN=${2:-}; shift ;;
            --email) LE_EMAIL=${2:-}; shift ;;
            --pbx-from) PBX_FROM=${2:-}; shift ;;
            --no-firewall) FIREWALL=no ;;
            --backup-key) BACKUP_KEY=${2:-}; shift ;;
            --backup-dir) BACKUP_FOLDER=${2:-}; shift ;;
            --dry-run) DRY_RUN=yes ;;
            -h | --help) sed -n '2,/^set -/p' "${BASH_SOURCE[0]}" | sed -e '$d' -e 's/^# \{0,1\}//'; exit 0 ;;
            *) die "Unknown option $1 (try --help)." ;;
        esac
        shift
    done
    DOMAIN=${DOMAIN,,}
    if [ -n "$DOMAIN" ] && ! is_domain "$DOMAIN"; then die "--domain needs a domain name, like reception.example.com."; fi
    if [ -n "$LE_EMAIL" ] && ! is_email "$LE_EMAIL"; then die "--email needs an email address."; fi
    if [ -n "$PBX_FROM" ] && ! is_ipv4_or_network "$PBX_FROM"; then
        die "--pbx-from needs an IPv4 address or network, like 203.0.113.10 or 203.0.113.0/24."
    fi
    if [ -n "$BACKUP_KEY" ] && ! is_age_key "$BACKUP_KEY"; then
        die "--backup-key needs an age public key: age1 followed by about 58 lowercase letters and digits."
    fi
    if [ -n "$BACKUP_FOLDER" ] && ! is_folder_path "$BACKUP_FOLDER"; then
        die "--backup-dir needs a full path without spaces, like /var/backups/keevah."
    fi
    if [ -n "$BACKUP_FOLDER" ] && [ -z "$BACKUP_KEY" ]; then die "--backup-dir goes with --backup-key."; fi
}

# What a first run decides, a later run keeps: the domain it was given, the backups it was told about.
decide() {
    local previous host
    previous=$(env_get PUBLIC_BASE_URL)
    host=${previous#https://}
    host=${host%%/*}
    if [ -z "$DOMAIN" ] && [[ $previous == https://* ]] && is_domain "$host"; then DOMAIN=$host; fi
    if [ -n "$DOMAIN" ]; then
        WEB_MODE=domain SERVER_NAME=$DOMAIN PUBLIC_URL="https://$DOMAIN"
    else
        SERVER_IP=$(primary_ip)
        is_ipv4 "$SERVER_IP" || die "Couldn't tell this server's IP address. Give it a domain name with --domain."
        WEB_MODE=ip SERVER_NAME=$SERVER_IP PUBLIC_URL="https://$SERVER_IP"
    fi
    if [ -n "$BACKUP_KEY" ]; then BACKUP_FOLDER=${BACKUP_FOLDER:-$(env_get BACKUP_DIR)}; BACKUP_FOLDER=${BACKUP_FOLDER:-/var/backups/keevah}; fi
    AST_VERSION=$(asterisk_version)
    if [ "$(major "$AST_VERSION")" -ge 20 ]; then CALLS=yes; fi
    if asterisk_files_are_ours && ! asterisk_files_include_keevah; then WIRED_BEFORE=yes; fi
}

show_plan() {
    section "What the installer will do"
    row "Keevah folder" "$APP_DIR, run by the system user $SERVICE_USER"
    if [ "$WEB_MODE" = domain ]; then
        row "Dashboard" "$PUBLIC_URL, with a Let's Encrypt certificate"
    else
        row "Dashboard" "$PUBLIC_URL, with a self-signed certificate (browsers warn once)"
    fi
    if [ "$CALLS" = yes ]; then
        row "Live calls" "Asterisk $AST_VERSION on this server, wired from the dashboard"
    elif [ -z "$AST_VERSION" ]; then
        row "Live calls" "off: this system's package sources have no Asterisk (Ubuntu 24.04 has 20)"
    else
        row "Live calls" "off: this system offers Asterisk $AST_VERSION, and live calls need 20 or newer"
    fi
    if [ "$FIREWALL" = yes ]; then
        local calls=""
        if [ "$CALLS" = yes ]; then calls=", and calls from private networks${PBX_FROM:+ and $PBX_FROM}"; fi
        row "Firewall" "on: SSH, the dashboard$calls"
    else
        row "Firewall" "left as it is"
    fi
    if [ -n "$BACKUP_KEY" ]; then row "Backups" "nightly, encrypted, into $BACKUP_FOLDER"; else row "Backups" "off (see --help)"; fi
    row "Updates" "from the dashboard: System health → Updates"
    if [ "$CALLS" = yes ] && [ -f "$AST_ETC/extensions.conf" ] && ! asterisk_files_include_keevah; then
        note "Asterisk's manager.conf, pjsip.conf and extensions.conf will be replaced by Keevah's;"
        note "the current ones are kept as <name>.keevah-$STAMP."
    fi
    if [ "$DRY_RUN" = yes ]; then echo; say "Dry run: nothing was changed."; exit 0; fi
}

# ------------------------------------------------------------------ installing

# Runs a command as the service user in the Keevah folder (npm and pip keep their caches in its home).
as_app() { (cd "$APP_DIR" && runuser -u "$SERVICE_USER" -- env HOME="$SERVICE_HOME" "$@"); }

# put FILE [MODE] [OWNER:GROUP]: standard input becomes FILE. A FILE that differs is kept as FILE.keevah-<time>, and
# the new one keeps its owner and mode.
put() {
    local file=$1 mode=${2:-644} owner=${3:-root:root} tmp
    tmp=$(mktemp)
    cat >"$tmp"
    if [ -f "$file" ]; then
        if cmp -s "$tmp" "$file"; then rm -f "$tmp"; return 0; fi
        cp -p "$file" "$file.keevah-$STAMP"
        REPLACED+=("$file")
        mode=$(stat -c %a "$file") owner=$(stat -c %U:%G "$file")
    fi
    install -m "$mode" -o "${owner%%:*}" -g "${owner##*:}" "$tmp" "$file"
    rm -f "$tmp"
}

# fill TEXT FROM TO [FROM TO ...]: TEXT with each FROM replaced, literally, by its TO.
fill() {
    local text=$1
    shift
    while [ $# -ge 2 ]; do text=${text//"$1"/"$2"}; shift 2; done
    printf '%s\n' "$text"
}

# env_set KEY VALUE: sets KEY in .env, on its own line or its commented-out example's, else at the end.
env_set() {
    local tmp
    if [[ $2 == *"'"* || $2 == *$'\n'* ]]; then die "$1 can't contain a quote or a line break."; fi
    tmp=$(mktemp)
    KEEVAH_VALUE="'$2'" awk -v key="$1" '
        { lines[NR] = $0 }
        $0 ~ "^" key "=" { set = NR }
        !set && !example && $0 ~ "^#[[:space:]]*" key "=" { example = NR }
        END {
            line = key "=" ENVIRON["KEEVAH_VALUE"]; at = set ? set : example
            for (i = 1; i <= NR; i++) print (i == at ? line : lines[i])
            if (!at) print line
        }' "$ENV_FILE" >"$tmp"
    cat "$tmp" >"$ENV_FILE"
    rm -f "$tmp"
}

start_log() {
    touch "$LOG"
    chmod 600 "$LOG"
    printf '\n===== %s  Keevah installer =====\n' "$(date -Is)" >>"$LOG"
    exec > >(tee -a "$LOG") 2>&1
    LOGGING=yes
}

pick_python() {
    local candidate
    for candidate in python3 python3.13 python3.12 python3.11; do
        if command -v "$candidate" >/dev/null 2>&1 &&
            "$candidate" -c 'import sys; sys.exit(sys.version_info < (3, 11))' 2>/dev/null; then
            PY_SYS=$(command -v "$candidate")
            return 0
        fi
    done
    return 1
}

install_packages() {
    step "Installing system packages"
    # ffmpeg converts MP3, M4A and OGG waiting audio uploads for phone lines (WAV needs nothing extra).
    local packages=(git curl ca-certificates openssl tzdata python3 python3-venv nginx ffmpeg)
    if [ "$WEB_MODE" = domain ]; then packages+=(certbot); fi
    if [ "$FIREWALL" = yes ]; then packages+=(ufw); fi
    if [ "$CALLS" = yes ]; then packages+=(asterisk); fi
    apt-get install -y -q "${packages[@]}"
    if ! pick_python; then
        say "  This system's python3 is older than 3.11; installing Python 3.11"
        apt-get install -y -q python3.11 python3.11-venv ||
            die "Keevah needs Python 3.11 or newer, and this system doesn't offer it. Use Ubuntu 24.04."
        pick_python || die "Keevah needs Python 3.11 or newer."
    fi
    if ! "$PY_SYS" -c 'import ensurepip' >/dev/null 2>&1; then apt-get install -y -q "$(basename "$PY_SYS")-venv"; fi
    timedatectl set-ntp true >/dev/null 2>&1 || true  # two-step sign-in codes need the right time
    ok "System packages ready ($("$PY_SYS" --version))"
}

create_service_user() {
    step "Creating the service user"
    if ! id -u "$SERVICE_USER" >/dev/null 2>&1; then
        useradd --system --user-group --create-home --home-dir "$SERVICE_HOME" --shell /usr/sbin/nologin "$SERVICE_USER"
    fi
    # Where npm and pip keep their caches (as_app sets HOME to it). Made every time: a keevah user that already
    # existed (made by hand, or left from another install) may have no such folder, or one root owns, and npm then
    # stops with "permission denied" (exit status 243).
    install -d -m 750 -o "$SERVICE_USER" -g "$SERVICE_USER" "$SERVICE_HOME"
    chown -R "$SERVICE_USER:$SERVICE_USER" "$SERVICE_HOME" "$APP_DIR"
    ok "Keevah runs as $SERVICE_USER and owns $APP_DIR"
}

install_python_env() {
    step "Installing Keevah's Python packages"
    if [ -x "$VENV_PY" ] && ! "$VENV_PY" -c 'import sys; sys.exit(sys.version_info < (3, 11))' 2>/dev/null; then
        rm -rf "$APP_DIR/.venv"
    fi
    if [ ! -x "$VENV_PY" ]; then as_app "$PY_SYS" -m venv .venv; fi
    as_app "$VENV_PY" -m pip install -q --upgrade pip
    as_app "$VENV_PY" -m pip install -q -r requirements.txt
    ok "Python packages installed in .venv"
}

write_env() {
    step "Writing the settings (.env)"
    if [ ! -f "$ENV_FILE" ]; then cp "$APP_DIR/.env.example" "$ENV_FILE"; fi
    chown "$SERVICE_USER:$SERVICE_USER" "$ENV_FILE"
    chmod 600 "$ENV_FILE"
    if needs_secret DB_ENCRYPT_KEY && [ -f "$APP_DIR/keevah.db" ]; then
        die "keevah.db exists but .env has no DB_ENCRYPT_KEY, so its encrypted data couldn't be read with a new key.
Put back the .env that belongs to this database, or move keevah.db away to start afresh."
    fi
    # The first super admin is made on the dashboard's first visit; the example's would block a start.
    sed -i '/^SUPER_ADMIN_/d' "$ENV_FILE"
    secret() { "$VENV_PY" -c "import secrets; print(secrets.token_urlsafe($1))"; }
    if needs_secret JWT_SECRET_KEY; then env_set JWT_SECRET_KEY "$(secret 48)"; fi
    if needs_secret INTERNAL_API_SECRET; then env_set INTERNAL_API_SECRET "$(secret 32)"; fi
    if needs_secret ASTERISK_AMI_SECRET; then env_set ASTERISK_AMI_SECRET "$(secret 32)"; fi
    if needs_secret DB_ENCRYPT_KEY; then
        env_set DB_ENCRYPT_KEY "$("$VENV_PY" -c 'from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())')"
    fi
    # The code the dashboard's first visit asks for: 12 letters and digits nobody confuses (no 0/O, 1/I/L).
    if needs_secret SETUP_CODE; then
        env_set SETUP_CODE "$("$VENV_PY" -c 'import secrets
a = "ABCDEFGHJKMNPQRSTUVWXYZ23456789"
c = "".join(secrets.choice(a) for _ in range(12))
print(c[:4] + "-" + c[4:8] + "-" + c[8:])')"
    fi
    # The Gemini key is entered in the dashboard (it is stored there, encrypted); the example's placeholder isn't one.
    if [ "$(env_get GEMINI_API_KEY)" = your-gemini-api-key-here ]; then env_set GEMINI_API_KEY ""; fi
    env_set ENVIRONMENT production
    env_set PUBLIC_BASE_URL "$PUBLIC_URL"
    env_set COOKIE_SECURE true
    env_set ASTERISK_AMI_USERNAME keevah  # the [keevah] user in asterisk/manager.conf.example
    if [ "$CALLS" = yes ]; then
        env_set TELEPHONY_ENABLED true
        env_set ASTERISK_CONFIG_DIR "$AST_KEEVAH"
    else
        env_set TELEPHONY_ENABLED false
    fi
    env_set UPDATE_DIR "$UPDATE_DIR"
    if [ -n "$BACKUP_KEY" ]; then
        env_set BACKUP_DIR "$BACKUP_FOLDER"
        env_set BACKUP_AGE_RECIPIENT "$BACKUP_KEY"
    fi
    ok "$ENV_FILE (only $SERVICE_USER can read it)"
}

dashboard_is_current() {
    (cd "$APP_DIR" && [ -f frontend/dist/index.html ] && [ -z "$(find frontend/src frontend/public frontend/index.html \
        frontend/package-lock.json frontend/vite.config.ts -newer frontend/dist/index.html -print -quit 2>/dev/null)" ])
}

node_is_new_enough() {
    command -v node >/dev/null 2>&1 &&
        node -e 'const [a, b] = process.versions.node.split(".").map(Number); process.exit(a > 20 || (a === 20 && b >= 19) ? 0 : 1)'
}

build_dashboard() {
    step "Building the dashboard"
    if dashboard_is_current; then ok "Already built"; return 0; fi
    if ! node_is_new_enough; then
        say "  Installing Node.js $NODE_MAJOR from NodeSource (needed only to build the dashboard)"
        local setup
        setup=$(mktemp)
        curl -fsSL "https://deb.nodesource.com/setup_$NODE_MAJOR.x" -o "$setup"
        bash "$setup" >/dev/null
        rm -f "$setup"
        apt-get install -y -q nodejs
        node_is_new_enough || die "Building the dashboard needs Node.js 20.19 or newer, and installing it didn't work."
    fi
    as_app bash -c 'cd frontend && npm ci --no-audit --no-fund --loglevel=error && npm run build'
    ok "Built into frontend/dist"
}

create_database() {
    step "Creating the database"
    as_app "$VENV_PY" -m scripts.seed_db  # tables only: without SUPER_ADMIN_* it makes no account
}

# "yes" while nobody can sign in: the dashboard's first visit is still to come.
first_visit_pending() {
    as_app "$VENV_PY" -c '
from backend.database import SessionLocal
from backend.services.bootstrap import needs_first_admin
with SessionLocal() as db:
    print("yes" if needs_first_admin(db) else "no")' 2>/dev/null || echo unknown
}

# Asterisk's own files, from the examples in asterisk/ (so the dialplan is the one this release expects). Each
# organisation's trunk and route are #included from $AST_KEEVAH, which the backend writes from the dashboard.
pjsip_transport() { awk '/^; -+ Tenant/ {exit} {print}' "$APP_DIR/asterisk/pjsip.conf.example"; }
dialplan_base() { awk '/^\[from-acme\]/ {skip = 1} skip && /^$/ {skip = 0; next} !skip' "$APP_DIR/asterisk/extensions.conf.example"; }
# A context's lines, from its [heading] to the first empty line or the next heading.
context_of() { awk -v name="[$1]" '$0 == name {on = 1; print; next} on && (/^$/ || /^\[/) {exit} on' "$2"; }

# Older installs: their extensions.conf (the installer's) has the old [ai-transfer], which played
# Asterisk's default music on transfers instead of the organisation's waiting audio (AI_MOH_CLASS). Brought up to
# date with the example's; one the installer didn't write is left alone, with a warning.
refresh_transfer_context() {
    local file=$AST_ETC/extensions.conf wanted updated
    wanted=$(context_of ai-transfer "$APP_DIR/asterisk/extensions.conf.example")
    if [ "$(context_of ai-transfer "$file")" = "$wanted" ]; then return 0; fi
    if ! asterisk_files_are_ours; then
        warn "Your own $file: copy [ai-transfer] from asterisk/extensions.conf.example into it (it plays each
    organisation's waiting audio on transfers), then run: asterisk -rx \"dialplan reload\""
        return 0
    fi
    updated=$(KEEVAH_BLOCK="$wanted" awk '
        $0 == "[ai-transfer]" {print ENVIRON["KEEVAH_BLOCK"]; skip = 1; next}
        skip && (/^$/ || /^\[/) {skip = 0}
        !skip' "$file")
    printf '%s\n' "$updated" | put "$file" 640 root:asterisk
    asterisk -rx "dialplan reload" >/dev/null 2>&1 || true
    ok "[ai-transfer] updated: transfers play each organisation's waiting audio"
}

# Asterisk runs a manager action only when the user's "write" holds its class. The trunk lookups behind test calls
# and line alerts are "system", which installs before 1.16.4 put under "read", where it does nothing. Reading who is in
# a meeting's room (ConfbridgeList) is "reporting".
refresh_manager_permissions() {
    local file=$AST_ETC/manager.conf updated
    if grep -q '^write = call,originate,system,reporting$' "$file" 2>/dev/null; then return 0; fi
    if ! grep -qF "$MARK" "$file" 2>/dev/null; then
        warn "Your own $file: give Keevah's manager user write = call,originate,system,reporting (test calls, line
    alerts and meetings read the trunk and the rooms with it), then run: asterisk -rx \"manager reload\""
        return 0
    fi
    updated=$(sed -e 's/^write = call,originate$/write = call,originate,system,reporting/' -e 's/^write = call,originate,system$/write = call,originate,system,reporting/' -e 's/^read = call,system$/read = call/' "$file")
    printf '%s\n' "$updated" | put "$file" 640 root:asterisk
    asterisk -rx "manager reload" >/dev/null 2>&1 || true
    ok "manager.conf updated: test calls, line alerts and meetings can read the trunk and the rooms"
}

# Each organisation's waiting audio as Asterisk music on hold, written by the backend into $AST_KEEVAH
# (backend/services/transfer_audio.py), so cold transfers, press 0 and the fallback play it (issue #30).
music_on_hold() {
    local moh=$AST_ETC/musiconhold.conf
    install -d -m 2750 -o "$SERVICE_USER" -g asterisk "$AST_KEEVAH/moh"
    if [ ! -f "$AST_KEEVAH/musiconhold.conf" ]; then  # the backend fills it in when it starts
        printf '; Written by Keevah from the dashboard. No organisation is wired yet.\n' |
            put "$AST_KEEVAH/musiconhold.conf" 640 "$SERVICE_USER:asterisk"
    fi
    if ! grep -q '^#include keevah/musiconhold.conf' "$moh" 2>/dev/null; then
        { if [ -f "$moh" ]; then cat "$moh"; else printf '[default]\nmode=files\ndirectory=moh\n'; fi
          printf '\n; Each organisation'"'"'s waiting audio, written by Keevah from the dashboard.\n#include keevah/musiconhold.conf\n'
        } | put "$moh" 640 root:asterisk
        asterisk -rx "module reload res_musiconhold.so" >/dev/null 2>&1 || true  # Asterisk not running: read at start
    fi
}

wait_for_asterisk() {
    for _ in $(seq 1 30); do
        if asterisk -rx "core show version" >/dev/null 2>&1; then return 0; fi
        sleep 1
    done
    return 1
}

reload_unit() {
    local asterisk
    asterisk=$(command -v asterisk)
    cat <<EOF
# $MARK
# Reloads Asterisk when Keevah's backend has rewritten the organisations' trunks and routes in $AST_KEEVAH
# (keevah-asterisk-reload.path watches its reload file), so the backend itself needs no Asterisk privileges.
[Unit]
Description=Reload Asterisk's PJSIP and dialplan configuration for Keevah
After=asterisk.service
Requisite=asterisk.service

[Service]
Type=oneshot
ExecStart=$asterisk -rx "module reload res_pjsip.so"
ExecStart=$asterisk -rx "module reload res_pjsip_outbound_registration.so"
ExecStart=$asterisk -rx "dialplan reload"
ExecStart=$asterisk -rx "module reload res_musiconhold.so"
EOF
}

reload_path() {
    cat <<EOF
# $MARK
[Unit]
Description=Watch for Keevah's changes to Asterisk's trunks and routes

[Path]
PathChanged=$AST_KEEVAH/reload

[Install]
WantedBy=multi-user.target
EOF
}

configure_asterisk() {
    if [ "$CALLS" != yes ]; then return 0; fi
    step "Setting up Asterisk"
    local manager pjsip dialplan modules chan_sip name
    systemctl enable asterisk >/dev/null 2>&1 || true

    # The folder the backend writes, readable by Asterisk (setgid: new files are asterisk's group too).
    install -d -m 2750 -o "$SERVICE_USER" -g asterisk "$AST_KEEVAH"
    for name in pjsip.conf extensions.conf; do
        if [ ! -f "$AST_KEEVAH/$name" ]; then  # the backend fills them in when it starts
            printf '; Written by Keevah from the dashboard. No organisation is wired yet.\n' |
                put "$AST_KEEVAH/$name" 640 "$SERVICE_USER:asterisk"
        fi
    done
    if ! runuser -u "$SERVICE_USER" -- test -x "$AST_ETC"; then usermod -aG asterisk "$SERVICE_USER"; fi
    music_on_hold

    if ! asterisk_files_include_keevah; then
        manager=$(fill "$(cat "$APP_DIR/asterisk/manager.conf.example")" CHANGE_ME_LOCAL_AMI_SECRET "$(env_get ASTERISK_AMI_SECRET)")
        pjsip=$(pjsip_transport)
        dialplan=$(dialplan_base)
        printf '; %s from asterisk/manager.conf.example.\n%s\n' "$MARK" "$manager" | put "$AST_ETC/manager.conf" 640 root:asterisk
        printf '; %s from asterisk/pjsip.conf.example.\n%s\n\n; Each organisation'"'"'s trunk, written by Keevah from the dashboard.\n#include keevah/pjsip.conf\n' \
            "$MARK" "$pjsip" | put "$AST_ETC/pjsip.conf" 640 root:asterisk
        printf '; %s from asterisk/extensions.conf.example.\n%s\n\n; Each organisation'"'"'s route, written by Keevah from the dashboard.\n#include keevah/extensions.conf\n' \
            "$MARK" "$dialplan" | put "$AST_ETC/extensions.conf" 640 root:asterisk
        # chan_sip, where this Asterisk still has it, would take port 5060 from PJSIP.
        chan_sip=$(find /usr/lib -path '*asterisk/modules/chan_sip.so' -print -quit 2>/dev/null) || chan_sip=""
        if [ -n "$chan_sip" ] && [ -f "$AST_ETC/modules.conf" ] && ! grep -q '^noload *=> *chan_sip.so' "$AST_ETC/modules.conf"; then
            modules=$(awk '{print} /^\[modules\]/ {print "noload => chan_sip.so  ; Keevah: PJSIP owns port 5060"}' "$AST_ETC/modules.conf")
            printf '%s\n' "$modules" | put "$AST_ETC/modules.conf"
        fi
        systemctl restart asterisk
    else
        systemctl start asterisk
        refresh_transfer_context
        refresh_manager_permissions
        # The dialplan sections warm transfers and meetings use, when an older install lacks them (an update never
        # rewrote them, so a conference call rang nobody). Adds only what is missing, keeps a dated copy; never fatal.
        bash "$APP_DIR/scripts/fix-asterisk.sh" || warn "scripts/fix-asterisk.sh found something it could not fix; run it again by hand: sudo bash $APP_DIR/scripts/fix-asterisk.sh"
    fi
    reload_unit | put /etc/systemd/system/keevah-asterisk-reload.service
    reload_path | put /etc/systemd/system/keevah-asterisk-reload.path
    systemctl daemon-reload
    systemctl enable --now keevah-asterisk-reload.path >/dev/null 2>&1

    wait_for_asterisk || die "Asterisk didn't start. Its log: journalctl -u asterisk -n 50"
    if asterisk -rx "module show like audiosocket" 2>/dev/null | grep -q app_audiosocket; then
        ok "Asterisk is running, with AudioSocket; organisations are wired from the dashboard"
    else
        warn "This Asterisk has no app_audiosocket module, which live calls need. Build Asterisk 20 LTS from source with it."
    fi
    if [ "$WIRED_BEFORE" = yes ]; then
        warn "Organisations the earlier installer wired into Asterisk need their AI extension and SIP password entered
    in the dashboard: Settings → Reception settings → PBX → Phone system wiring. The old files are kept as
    <name>.keevah-$STAMP in $AST_ETC."
    fi
}

configure_backups() {
    if [ -z "$BACKUP_KEY" ]; then return 0; fi
    step "Setting up the backup folder"
    mkdir -p "$BACKUP_FOLDER"
    if chown "$SERVICE_USER:$SERVICE_USER" "$BACKUP_FOLDER" && chmod 700 "$BACKUP_FOLDER"; then
        ok "$BACKUP_FOLDER (only $SERVICE_USER can open it)"
    else
        warn "Couldn't give $BACKUP_FOLDER to $SERVICE_USER with mode 700; backups need it writable by $SERVICE_USER."
    fi
}

update_unit() {
    cat <<EOF
# $MARK
# Installs the release a super admin asked for in System health: keevah-update.path starts it when the backend
# writes $UPDATE_DIR/request/update.json. It runs root's own copy of scripts/update.sh.
[Unit]
Description=Update Keevah to the release asked for in System health
Wants=network-online.target
After=network-online.target

[Service]
Type=oneshot
ExecStart=$UPDATER
TimeoutStartSec=45min
EOF
}

update_path() {
    cat <<EOF
# $MARK
[Unit]
Description=Watch for an update asked for in Keevah's System health

[Path]
PathExists=$UPDATE_DIR/request/update.json

[Install]
WantedBy=multi-user.target
EOF
}

configure_updates() {
    step "Setting up updates from the dashboard"
    local tmp
    # The status and log are root's (the backend only reads them); only request/ is the service user's.
    install -d -m 755 -o root -g root "$UPDATE_DIR" "$(dirname "$UPDATER")"
    install -d -m 700 -o "$SERVICE_USER" -g "$SERVICE_USER" "$UPDATE_DIR/request"
    # Root's own copy, pointing at this checkout: the service user can change the checkout, never this file.
    tmp=$(mktemp)
    fill "$(cat "$APP_DIR/scripts/update.sh")" '${KEEVAH_APP_DIR:-/opt/keevah}' "\${KEEVAH_APP_DIR:-$APP_DIR}" >"$tmp"
    install -m 755 -o root -g root "$tmp" "$UPDATER"
    rm -f "$tmp"
    update_unit | put /etc/systemd/system/keevah-update.service
    update_path | put /etc/systemd/system/keevah-update.path
    seed_history
    systemctl daemon-reload
    systemctl enable --now keevah-update.path >/dev/null 2>&1
    ok "Super admins can update Keevah from System health → Updates"
}

# The versions installed here (UPDATE_DIR/history.json, root's), which Settings → Version offers to roll back to.
# The updater adds to it. Started here when there's none yet: when an updater from before 1.15 is running this
# installer for an update, its status names the version being left, so that one can be rolled back to as well.
seed_history() {
    [ -e "$UPDATE_DIR/history.json" ] && return 0
    python3 -I - "$UPDATE_DIR" "$(sed -n 's/^version = "\(.*\)"$/\1/p' "$APP_DIR/pyproject.toml" | head -n 1)" <<'PY'
import json, os, sys, tempfile
from datetime import datetime, timezone
folder, version = sys.argv[1:3]
now = datetime.now(timezone.utc).replace(tzinfo=None).isoformat(timespec="seconds")
installs = []
try:
    with open(os.path.join(folder, "status.json")) as source:
        status = json.load(source)
except (OSError, ValueError):
    status = {}
if isinstance(status, dict) and status.get("to") == version and not status.get("outcome") and status.get("from"):
    by = status.get("requested_by")
    installs = [{"version": status["from"], "at": None, "by": None, "how": "before", "backup": None},
                {"version": version, "at": now, "by": by if isinstance(by, int) else None, "how": "update",
                 "backup": None}]
elif version:
    installs = [{"version": version, "at": now, "by": None, "how": "install", "backup": None}]
handle, temp = tempfile.mkstemp(dir=folder, prefix=".history-", suffix=".tmp")
with os.fdopen(handle, "w") as out:
    json.dump({"installs": installs}, out)
os.chmod(temp, 0o644)
os.replace(temp, os.path.join(folder, "history.json"))
PY
}

restore_unit() {
    cat <<EOF
# $MARK
# Restores the backup a super admin checked in Settings → Backups: keevah-restore.path starts it when the backend
# writes $UPDATE_DIR/request/restore.json. It runs root's own copy of scripts/restore_helper.sh, which stops
# Keevah, swaps the files in as $SERVICE_USER, starts Keevah and puts the old files back if it doesn't come up.
[Unit]
Description=Restore the Keevah backup asked for in Settings → Backups

[Service]
Type=oneshot
Environment=KEEVAH_APP_DIR=$APP_DIR KEEVAH_UPDATE_DIR=$UPDATE_DIR KEEVAH_SERVICE_USER=$SERVICE_USER
ExecStart=$RESTORER
TimeoutStartSec=2h
EOF
}

restore_path() {
    cat <<EOF
# $MARK
[Unit]
Description=Watch for a restore asked for in Keevah's Settings → Backups

[Path]
PathExists=$UPDATE_DIR/request/restore.json

[Install]
WantedBy=multi-user.target
EOF
}

configure_restore() {
    step "Setting up restores from the dashboard"
    local tmp
    install -d -m 700 -o "$SERVICE_USER" -g "$SERVICE_USER" "$APP_DIR/data" "$APP_DIR/data/restore"
    tmp=$(mktemp)
    cat "$APP_DIR/scripts/restore_helper.sh" >"$tmp"
    install -m 755 -o root -g root "$tmp" "$RESTORER"
    rm -f "$tmp"
    restore_unit | put /etc/systemd/system/keevah-restore.service
    restore_path | put /etc/systemd/system/keevah-restore.path
    # The backend offers Restore only where this marker says the helper is installed.
    echo "Installed by scripts/install.sh. keevah-restore.path runs $RESTORER." >"$UPDATE_DIR/restore-helper"
    chmod 644 "$UPDATE_DIR/restore-helper"
    systemctl daemon-reload
    systemctl enable --now keevah-restore.path >/dev/null 2>&1
    ok "Super admins can restore a backup from Settings → Backups"
}

backend_unit() {
    cat <<EOF
# $MARK
[Unit]
Description=Keevah backend (dashboard and API)
After=network-online.target
Wants=network-online.target

[Service]
User=$SERVICE_USER
Group=$SERVICE_USER
WorkingDirectory=$APP_DIR
# One worker: the live-call registry and the scheduler live in this one process.
ExecStart=$VENV_PY -m uvicorn backend.main:app --host 127.0.0.1 --port 8000 --workers 1 --proxy-headers --forwarded-allow-ips=127.0.0.1
Restart=always
RestartSec=3
NoNewPrivileges=true
PrivateTmp=true

[Install]
WantedBy=multi-user.target
EOF
}

telephony_unit() {
    cat <<EOF
# $MARK
[Unit]
Description=Keevah telephony (FastAGI and AudioSocket for Asterisk)
After=network-online.target asterisk.service keevah-backend.service
Wants=network-online.target keevah-backend.service

[Service]
User=$SERVICE_USER
Group=$SERVICE_USER
WorkingDirectory=$APP_DIR
ExecStart=$VENV_PY -m telephony.server
Restart=always
RestartSec=3
NoNewPrivileges=true
PrivateTmp=true

[Install]
WantedBy=multi-user.target
EOF
}

install_services() {
    step "Starting Keevah's services"
    backend_unit | put /etc/systemd/system/keevah-backend.service
    if [ "$CALLS" = yes ]; then telephony_unit | put /etc/systemd/system/keevah-telephony.service; fi
    systemctl daemon-reload
    systemctl enable keevah-backend >/dev/null 2>&1
    systemctl restart keevah-backend
    if [ "$CALLS" = yes ]; then
        systemctl enable keevah-telephony >/dev/null 2>&1
        systemctl restart keevah-telephony
        ok "keevah-backend and keevah-telephony are running, and start with the server"
    else
        if [ -f /etc/systemd/system/keevah-telephony.service ]; then
            systemctl disable --now keevah-telephony >/dev/null 2>&1 || true
        fi
        ok "keevah-backend is running, and starts with the server"
    fi
}

ssh_ports() { { sshd -T 2>/dev/null | awk '$1 == "port" {print $2}' || true; echo 22; } | sort -un; }

configure_firewall() {
    if [ "$FIREWALL" != yes ]; then return 0; fi
    step "Setting up the firewall"
    local port start end from sources=()
    for port in $(ssh_ports); do ufw allow "$port/tcp" comment "SSH" >/dev/null; done
    ufw allow 80/tcp comment "Keevah: HTTPS redirect and certificate renewal" >/dev/null
    ufw allow 443/tcp comment "Keevah dashboard" >/dev/null
    if [ "$CALLS" = yes ]; then
        # The PBX isn't known yet (it is entered in the dashboard): calls are let in from the private networks an
        # office PBX sits on, and from --pbx-from for one reached over the internet.
        sources=("${PRIVATE_NETWORKS[@]}")
        if [ -n "$PBX_FROM" ]; then sources+=("$PBX_FROM"); fi
        start=$(awk -F= '/^rtpstart/ {gsub(/[^0-9]/, "", $2); print $2}' "$AST_ETC/rtp.conf" 2>/dev/null) || start=""
        end=$(awk -F= '/^rtpend/ {gsub(/[^0-9]/, "", $2); print $2}' "$AST_ETC/rtp.conf" 2>/dev/null) || end=""
        for from in "${sources[@]}"; do
            ufw allow from "$from" to any port 5060 proto udp comment "Keevah: SIP from the PBX" >/dev/null
            ufw allow from "$from" to any port "${start:-10000}:${end:-20000}" proto udp \
                comment "Keevah: call audio from the PBX" >/dev/null
        done
    fi
    ufw --force enable >/dev/null
    local open="SSH, 80 and 443"
    if [ "$CALLS" = yes ]; then open+=", and SIP and call audio from private networks${PBX_FROM:+ and $PBX_FROM}"; fi
    ok "Firewall on. Open: $open"
}

# self_signed NAME: a 10-year certificate for an IP address or host name; sets CERT and KEY.
self_signed() {
    local san="DNS:$1"
    if is_ipv4 "$1"; then san="IP:$1"; fi
    CERT=/etc/ssl/certs/keevah-selfsigned.crt KEY=/etc/ssl/private/keevah-selfsigned.key
    if [ ! -f "$CERT" ] || ! openssl x509 -in "$CERT" -noout -subject 2>/dev/null | grep -qF "CN = $1"; then
        openssl req -x509 -newkey rsa:2048 -nodes -days 3650 -subj "/CN=$1" -addext "subjectAltName=$san" \
            -keyout "$KEY" -out "$CERT" 2>/dev/null
        chmod 600 "$KEY"
    fi
}

# nginx_site [CERT KEY]: Keevah's site. Without a certificate, only the port-80 part (so Let's Encrypt can reach it).
nginx_site() {
    local name=$SERVER_NAME default=""
    if [ "$WEB_MODE" = ip ]; then name=_ default=" default_server"; fi
    cat <<EOF
# $MARK. See README.md, "Production deployment".
server {
    listen 80$default;
    listen [::]:80$default;
    server_name $name;
    location /.well-known/acme-challenge/ { root $ACME_ROOT; }
    location / { return 301 https://\$host\$request_uri; }
}
EOF
    if [ $# -lt 2 ]; then return 0; fi
    cat <<EOF

server {
    listen 443 ssl http2$default;
    listen [::]:443 ssl http2$default;
    server_name $name;
    ssl_certificate     $1;
    ssl_certificate_key $2;
    ssl_protocols TLSv1.2 TLSv1.3;

    client_max_body_size 21m;                         # uploads are up to 20 MB; refuse bigger bodies before they arrive

    location /internal/ { return 404; }              # telephony-only API: never expose

    location /api/events/ {                           # live dashboard stream (SSE)
        proxy_pass http://127.0.0.1:8000;
        proxy_http_version 1.1;
        proxy_set_header Connection "";
        proxy_buffering off;
        proxy_read_timeout 1h;
        proxy_set_header Host \$host;
        proxy_set_header X-Forwarded-For \$remote_addr;
        proxy_set_header X-Forwarded-Proto https;
    }

    location / {
        proxy_pass http://127.0.0.1:8000;
        proxy_set_header Host \$host;
        proxy_set_header X-Forwarded-For \$remote_addr;
        proxy_set_header X-Forwarded-Proto https;
    }
}
EOF
}

reload_nginx() {
    if ! nginx -t >/dev/null 2>&1; then nginx -t || true; die "Nginx refused the configuration above."; fi
    systemctl enable nginx >/dev/null 2>&1
    systemctl reload-or-restart nginx
}

configure_web() {
    step "Setting up Nginx and HTTPS"
    local site=/etc/nginx/sites-available/keevah email_args=(--register-unsafely-without-email)
    mkdir -p "$ACME_ROOT"
    rm -f /etc/nginx/sites-enabled/default  # Nginx's welcome page would otherwise answer on this address
    ln -sf "$site" /etc/nginx/sites-enabled/keevah
    if [ "$WEB_MODE" = domain ]; then
        CERT=/etc/letsencrypt/live/$DOMAIN/fullchain.pem KEY=/etc/letsencrypt/live/$DOMAIN/privkey.pem
        if [ ! -f "$CERT" ]; then
            nginx_site | put "$site"
            reload_nginx
            if [ -n "$LE_EMAIL" ]; then email_args=(-m "$LE_EMAIL" --no-eff-email); fi
            if certbot certonly --webroot -w "$ACME_ROOT" -d "$DOMAIN" "${email_args[@]}" --agree-tos -n \
                --deploy-hook "systemctl reload nginx"; then
                ok "Let's Encrypt certificate for $DOMAIN (it renews by itself)"
            else
                warn "Let's Encrypt couldn't issue a certificate for $DOMAIN. Check that its DNS points here and that port 80
    is open (in any cloud firewall too), then run the installer again. Until then the site uses a self-signed one."
                self_signed "$DOMAIN"
            fi
        fi
    else
        self_signed "$SERVER_IP"
    fi
    nginx_site "$CERT" "$KEY" | put "$site"
    reload_nginx
    ok "Nginx serves $PUBLIC_URL"
}

check_install() {
    step "Checking"
    local code
    for _ in $(seq 1 45); do
        if curl -s -o /dev/null http://127.0.0.1:8000/; then break; fi
        sleep 1
    done
    if curl -s -o /dev/null http://127.0.0.1:8000/; then
        ok "The backend answers on 127.0.0.1:8000"
    else
        warn "The backend isn't answering. Its log: sudo journalctl -u keevah-backend -n 50"
        journalctl -u keevah-backend -n 20 --no-pager 2>/dev/null || true
    fi
    code=$(curl -ks -o /dev/null -w '%{http_code}' --resolve "$SERVER_NAME:443:127.0.0.1" "https://$SERVER_NAME/") || code=000
    if [[ $code == [23]* ]]; then ok "Nginx answers on https://$SERVER_NAME"; else warn "Nginx answered $code on https://$SERVER_NAME."; fi
    if [ "$CALLS" = yes ]; then
        if systemctl is-active --quiet keevah-telephony; then
            ok "The telephony service is running"
        else
            warn "The telephony service isn't running. Its log: sudo journalctl -u keevah-telephony -n 50"
        fi
    fi
}

finish() {
    local file warning code pending
    pending=$(first_visit_pending)
    code=$(env_get SETUP_CODE)
    section "Keevah is installed"
    if [ "$pending" != no ] && [ -n "$code" ]; then
        say "  Open this in your browser to finish setting up:"
        echo
        say "    ${B}$PUBLIC_URL/welcome#code=$code${R}"
        echo
        row "Setup code" "$code (the link fills it in; it works once)"
        say "  The first visit creates your super admin account, then asks for the Google Gemini key"
        say "  (make one at https://aistudio.google.com/apikey) and adds the first organisation."
    else
        row "Dashboard" "$PUBLIC_URL"
    fi
    if [ "$WEB_MODE" = ip ]; then note "Browsers warn once about the self-signed certificate: continue to the site."; fi
    echo
    say "  ${B}Keep DB_ENCRYPT_KEY safe.${R} It's in $ENV_FILE and encrypts transcripts and passwords;"
    say "  without it they can't be recovered. Copy it into a password manager now."

    if [ "$CALLS" = yes ]; then
        section "For live calls, on each organisation's PBX (Grandstream UCM, Yeastar or another Asterisk-based one)"
        say "  1. Add an ordinary SIP extension for the AI receptionist (8000, say) and send inbound calls to it."
        say "  2. Turn on AMI and add a login allowed from $(primary_ip) (it is used for the connection test)."
        say "  Then enter both in the dashboard: Settings → Reception settings → PBX. Keevah wires Asterisk itself."
        if [ "$FIREWALL" = yes ] && [ -z "$PBX_FROM" ]; then
            say "  A PBX outside this server's private network? Run this again with --pbx-from <its address>."
        fi
    fi

    section "Good to know"
    say "  Updates: System health → Updates in the dashboard. By hand: sudo -u $SERVICE_USER git -C $APP_DIR fetch --tags,"
    say "  then sudo -u $SERVICE_USER git -C $APP_DIR checkout vX.Y.Z, then run this again: sudo bash $APP_DIR/scripts/install.sh"
    if [ "$CALLS" = yes ]; then
        say "  Service status:  sudo systemctl status keevah-backend keevah-telephony asterisk"
    else
        say "  Service status:  sudo systemctl status keevah-backend"
    fi
    say "  Backend log:     sudo journalctl -u keevah-backend -f"
    if [ "$CALLS" = yes ]; then
        say "  Telephony log:   sudo tail -f $APP_DIR/logs/telephony.log"
        say "  If the PBX reaches this server through NAT (one-way or no audio), add external_media_address and"
        say "  external_signaling_address to [transport-udp] in $AST_ETC/pjsip.conf."
    fi
    say "  This install's log:  $LOG"
    if [ ${#REPLACED[@]} -gt 0 ]; then
        say "  Files replaced (the old ones are kept as <name>.keevah-$STAMP):"
        for file in "${REPLACED[@]}"; do say "    $file"; done
    fi
    if [ ${#WARNINGS[@]} -gt 0 ]; then
        section "Worth a look"
        for warning in "${WARNINGS[@]}"; do say "  ! $warning"; done
    fi
    echo
}

# ------------------------------------------------------------------ start

reachable_by_others() {  # every folder above $1 lets other users through (the service user needs to reach it)
    local dir=$1 perms
    while [ "$dir" != / ]; do
        dir=$(dirname "$dir")
        perms=$(stat -c %A "$dir")
        case ${perms:9:1} in x | t) ;; *) return 1 ;; esac
    done
}

preflight() {
    if [ "$(id -u)" -ne 0 ] && [ "$DRY_RUN" != yes ]; then die "Run it as root: sudo bash $APP_DIR/scripts/install.sh"; fi
    if [ ! -f "$APP_DIR/backend/main.py" ] || [ ! -f "$APP_DIR/.env.example" ]; then
        die "Run the copy inside a Keevah checkout."
    fi
    case $APP_DIR in *[[:space:]]*) die "Move Keevah to a folder without spaces, like /opt/keevah." ;; esac
    reachable_by_others "$APP_DIR" || die "The service user can't reach $APP_DIR, inside a private folder like /root or a
home folder. Move it, then run the installer from there:
  sudo mv $APP_DIR /opt/keevah && sudo bash /opt/keevah/scripts/install.sh"
    command -v apt-get >/dev/null 2>&1 || die "This installer is for Ubuntu and Debian (apt)."
    if [ "$DRY_RUN" != yes ]; then
        [ -d /run/systemd/system ] || die "This installer needs a system running systemd."
        export DEBIAN_FRONTEND=noninteractive
        say "Checking package sources..."
        apt-get update -qq
        if ! command -v curl >/dev/null 2>&1; then apt-get install -y -qq curl ca-certificates >/dev/null; fi
    fi
}

intro() {
    printf '\n%sKeevah installer%s\n' "$B" "$R"
    say "This sets up Keevah, the AI receptionist, on this server. Nothing to answer here: when it's done it prints"
    say "the dashboard's address, and the rest (your account, the Gemini key, the first organisation) is set up there."
    if [ -f "$ENV_FILE" ]; then note "Keevah is already set up here: its keys in .env and all its data are kept."; fi
}

main() {
    parse_args "$@"
    intro
    preflight
    decide
    show_plan
    start_log
    install_packages
    create_service_user
    install_python_env
    write_env
    build_dashboard
    create_database
    configure_asterisk
    configure_backups
    configure_updates  # before the services start: the backend looks for the update folder when it starts
    configure_restore
    install_services
    configure_firewall
    configure_web
    check_install
    finish
}

main "$@"
