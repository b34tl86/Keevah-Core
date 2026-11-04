#!/usr/bin/env bash
# Install Keevah on a Linux server. It asks its questions first, shows what it will do, and changes nothing until
# you say yes.
#
#   sudo git clone https://github.com/b34tl86/Keevah-Core /opt/keevah
#   sudo bash /opt/keevah/scripts/install.sh              (--dry-run: ask the questions and show the plan, then stop)
#
# Keevah is installed where this checkout is (/opt/keevah above) and runs as the system user "keevah". The installer
# sets up the system packages, the Python environment, the dashboard build, .env with fresh keys, the first super
# admin and organisation, Asterisk wired to that organisation's PBX, the systemd services, Nginx with HTTPS and the
# firewall. Made for Ubuntu 24.04 LTS. Other apt-based systems (Ubuntu 22.04, Debian 12 and later) get the dashboard,
# and live calls too when their Asterisk is 20 or newer.
#
# Safe to run again, to change answers or add another organisation: .env keeps its keys (DB_ENCRYPT_KEY above all),
# the database is kept, and every file it changes in /etc is kept beside the new one as <name>.keevah-<time>.
# What it does after the questions is logged to /var/log/keevah-install.log.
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
# What a new organisation starts with in the dashboard (frontend/src/features/tenants/tenant-form.ts DEFAULT_PERSONA).
DEFAULT_PERSONA="You are the friendly, professional receptionist for this company. Greet callers warmly, keep answers brief, and help them reach the right team."
# backend/voice_catalog.py
VOICES=(Aoede Kore Leda Sulafat Despina Charon Fenrir Puck Achird Algieba)
VOICE_NOTES=("female, breezy" "female, firm" "female, youthful" "female, warm" "female, smooth"
             "male, informative" "male, excitable" "male, upbeat" "male, friendly" "male, smooth")

DRY_RUN=no
LOGGING=no
WARNINGS=()
REPLACED=()
GEMINI_KEY="" ADMIN_EMAIL="" ORG_ID="" PBX_HOST="" PBX_FROM="" AI_EXT="" SIP_PASS="" DEPARTMENTS="" AST_VERSION=""

if [ -t 1 ]; then
    B=$'\e[1m' RED=$'\e[31m' GRN=$'\e[32m' YEL=$'\e[33m' CYN=$'\e[36m' R=$'\e[0m'
else
    B="" RED="" GRN="" YEL="" CYN="" R=""
fi

# ------------------------------------------------------------------ output

say() { printf '%s\n' "$*"; }
section() { printf '\n%s%s%s\n' "$B$CYN" "$1" "$R"; }
step() { printf '\n%s==> %s%s\n' "$B" "$1" "$R"; }
ok() { printf '  %s✓%s %s\n' "$GRN" "$R" "$1"; }
note() { printf '  %s%s%s\n' "$YEL" "$1" "$R"; }
warn() { printf '  %s! %s%s\n' "$YEL" "$1" "$R" >&2; WARNINGS+=("$1"); }
die() { printf '\n%sError: %s%s\n' "$RED" "$1" "$R" >&2; exit 1; }
row() { printf '  %-16s %s\n' "$1" "$2"; }

on_error() {
    printf '\n%sThe installer stopped at line %s (exit status %s).%s\n' "$RED" "$2" "$1" "$R" >&2
    if [ "$LOGGING" = yes ]; then
        printf 'What it did is in %s. Fix the problem above, then run it again; it keeps what is already done:\n' "$LOG" >&2
        printf '  sudo bash %s/scripts/install.sh\n' "$APP_DIR" >&2
    fi
    exit "$1"
}
trap 'on_error $? $LINENO' ERR

# ------------------------------------------------------------------ questions

trim() { local s=$1; s=${s#"${s%%[![:space:]]*}"}; s=${s%"${s##*[![:space:]]}"}; printf '%s' "$s"; }

# read_line VAR QUESTION DEFAULT
read_line() {
    local __a
    if [ -n "$3" ]; then read -r -p "  $2 [$3]: " __a || exit 1; else read -r -p "  $2: " __a || exit 1; fi
    __a=$(trim "$__a")
    printf -v "$1" '%s' "${__a:-$3}"
}

# ask VAR QUESTION [DEFAULT] [CHECK] [HINT]: asks until the answer isn't empty and passes CHECK.
ask() {
    local __var=$1 __question=$2 __default=${3-} __check=${4-} __hint=${5-} __answer
    while :; do
        read_line __answer "$__question" "$__default"
        if [ -z "$__answer" ]; then say "    Please enter a value."; continue; fi
        if [ -n "$__check" ] && ! "$__check" "$__answer"; then say "    $__hint"; continue; fi
        break
    done
    printf -v "$__var" '%s' "$__answer"
}

# ask_optional VAR QUESTION [DEFAULT] [CHECK] [HINT]: as ask, but may be left empty ("-" clears a default).
ask_optional() {
    local __var=$1 __question=$2 __default=${3-} __check=${4-} __hint=${5-} __answer
    while :; do
        read_line __answer "$__question" "$__default"
        if [ "$__answer" = - ]; then __answer=""; fi
        if [ -n "$__answer" ] && [ -n "$__check" ] && ! "$__check" "$__answer"; then say "    $__hint"; continue; fi
        break
    done
    printf -v "$__var" '%s' "$__answer"
}

# ask_secret VAR QUESTION [confirm] [CHECK] [HINT]: typed without echo; "confirm" asks for it twice.
ask_secret() {
    local __var=$1 __question=$2 __confirm=${3-} __check=${4-} __hint=${5-} __a __b
    while :; do
        read -r -s -p "  $__question: " __a || exit 1; echo
        if [ -z "$__a" ]; then say "    Please enter a value."; continue; fi
        if [ -n "$__check" ] && ! "$__check" "$__a"; then say "    $__hint"; continue; fi
        if [ "$__confirm" = confirm ]; then
            read -r -s -p "  Again, to confirm: " __b || exit 1; echo
            if [ "$__a" != "$__b" ]; then say "    They don't match. Try again."; continue; fi
        fi
        break
    done
    printf -v "$__var" '%s' "$__a"
}

# yes_no QUESTION y|n: succeeds for yes.
yes_no() {
    local answer hint="y/N"
    if [ "$2" = y ]; then hint="Y/n"; fi
    while :; do
        read -r -p "  $1 [$hint]: " answer || exit 1
        answer=$(trim "${answer:-$2}")
        case ${answer,,} in
            y | yes) return 0 ;;
            n | no) return 1 ;;
        esac
        say "    Answer y or n."
    done
}

# choose VAR QUESTION DEFAULT OPTION...: VAR gets the chosen option's number.
choose() {
    local __var=$1 __question=$2 __default=$3 __i=1 __option __answer
    shift 3
    say "  $__question"
    for __option in "$@"; do say "    $__i) $__option"; __i=$((__i + 1)); done
    while :; do
        read -r -p "  Choose 1-$# [$__default]: " __answer || exit 1
        __answer=$(trim "${__answer:-$__default}")
        if [[ $__answer =~ ^[0-9]+$ ]] && [ "$__answer" -ge 1 ] && [ "$__answer" -le $# ]; then break; fi
        say "    Enter a number from 1 to $#."
    done
    printf -v "$__var" '%s' "$__answer"
}

# ------------------------------------------------------------------ checks (the backend's own rules, where it has them)

is_email() { local re='^[^[:space:]@]+@[^[:space:]@]+\.[^[:space:]@]+$'; [[ $1 =~ $re ]]; }
is_domain() { local re='^([A-Za-z0-9]([A-Za-z0-9-]{0,61}[A-Za-z0-9])?\.)+[A-Za-z]{2,63}$'; [[ $1 =~ $re ]]; }
is_host() { local re='^[A-Za-z0-9]([A-Za-z0-9.:-]{0,253}[A-Za-z0-9])?$'; [[ $1 =~ $re ]]; }  # common.py Hostname
is_extension() { local re='^[0-9]{1,15}$'; [[ $1 =~ $re ]]; }                                 # common.py Extension
is_department() { local re='^[a-z][a-z0-9_]{0,49}$'; [[ $1 =~ $re ]]; }                       # common.py DepartmentKey
is_port() { [[ $1 =~ ^[0-9]{1,5}$ ]] && [ "$1" -ge 1 ] && [ "$1" -le 65535 ]; }
is_api_key() { local re='^[A-Za-z0-9._-]{20,200}$'; [[ $1 =~ $re ]]; }
is_age_key() { local re='^age1[a-z0-9]{50,70}$'; [[ $1 =~ $re ]]; }
is_folder_path() { [[ $1 == /* && $1 != *[[:space:]]* && $1 != / ]]; }
is_org_name() { [ "${#1}" -le 200 ]; }                                                         # common.py Name

# Subdomain (common.py), kept to 40 characters so the trunk name "<short name>-pbx" fits Asterisk's 64.
is_short_name() { local re='^[a-z0-9]([a-z0-9-]{0,38}[a-z0-9])?$'; [[ $1 =~ $re ]]; }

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

# A receptionist's name: the backend allows letters of any language, spaces, apostrophes, hyphens and full stops.
is_person_name() { local bad='[0-9<>"{}\\]'; [ "${#1}" -le 40 ] && [[ ! $1 =~ $bad ]]; }

# It becomes a password= line in pjsip.conf, where ";" starts a comment.
is_sip_password() { [[ $1 != *";"* && $1 != *[[:space:]]* ]]; }

is_time_zone() {
    local re='^[A-Za-z0-9_+-]+(/[A-Za-z0-9_+-]+)*$'
    [[ $1 =~ $re ]] || return 1
    [ ! -d /usr/share/zoneinfo ] || [ -f "/usr/share/zoneinfo/$1" ]
}

# What the password still needs under the default sign-in rules (backend/services/auth_service.py); empty: none.
password_needs() {
    local length=${#1} LC_ALL=C needs=()
    if [ "$length" -lt 12 ]; then needs+=("at least 12 characters"); fi
    if [[ ! $1 =~ [A-Z] ]]; then needs+=("an uppercase letter"); fi
    if [[ ! $1 =~ [a-z] ]]; then needs+=("a lowercase letter"); fi
    if [[ ! $1 =~ [0-9] ]]; then needs+=("a digit"); fi
    if [[ ! $1 =~ [^A-Za-z0-9] ]]; then needs+=("a symbol"); fi
    local IFS=,
    printf '%s' "${needs[*]}" | sed 's/,/, /g'
}

# 0: Google accepts the key; 1: Google refuses it; 2: couldn't ask. The key goes in a header read from stdin, so it
# never appears in a URL or the process list.
check_gemini_key() {
    local code
    code=$(printf 'header = "x-goog-api-key: %s"\n' "$1" |
        curl -sS -o /dev/null -w '%{http_code}' --max-time 15 -K - \
            https://generativelanguage.googleapis.com/v1beta/models 2>/dev/null) || return 2
    case $code in
        200) return 0 ;;
        400 | 401 | 403) return 1 ;;
        *) return 2 ;;
    esac
}

slugify() {  # "Acme Trading LLC" -> acme-trading-llc
    local s
    s=$(printf '%s' "${1,,}" | LC_ALL=C sed -e 's/[^a-z0-9]\{1,\}/-/g' -e 's/^-*//')
    printf '%s' "${s:0:40}" | sed 's/-*$//'
}

department_key() {  # "Customer Service" -> customer_service
    local s
    s=$(printf '%s' "${1,,}" | LC_ALL=C sed -e 's/[^a-z0-9]\{1,\}/_/g' -e 's/^_*//')
    printf '%s' "${s:0:50}" | sed 's/_*$//'
}

primary_ip() {
    local ip
    ip=$(hostname -I 2>/dev/null | awk '{print $1}') || true
    if [ -z "$ip" ]; then ip=$(ip route get 1.1.1.1 2>/dev/null | awk '{for (i = 1; i < NF; i++) if ($i == "src") print $(i + 1)}') || true; fi
    printf '%s' "$ip"
}

resolve_ipv4() {
    if is_ipv4 "$1"; then printf '%s' "$1"; else getent ahostsv4 "$1" 2>/dev/null | awk 'NR == 1 {print $1}' || true; fi
}

server_time_zone() {
    local tz
    tz=$(timedatectl show -p Timezone --value 2>/dev/null) || tz=""
    if [ -z "$tz" ] && [ -f /etc/timezone ]; then tz=$(cat /etc/timezone); fi
    if [ -z "$tz" ]; then tz=$(readlink /etc/localtime 2>/dev/null | sed 's|.*/zoneinfo/||') || tz=""; fi
    if is_time_zone "$tz"; then printf '%s' "$tz"; else printf 'UTC'; fi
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

has_real_gemini_key() { local key; key=$(env_get GEMINI_API_KEY); [ -n "$key" ] && [ "$key" != your-gemini-api-key-here ]; }

asterisk_files_are_ours() { grep -qF "$MARK" /etc/asterisk/extensions.conf 2>/dev/null; }

ask_questions() {
    local again=no answer problem i labels=() name key ext current folder
    if [ -f "$ENV_FILE" ]; then again=yes; fi

    section "1/7  The first super admin"
    say "  This account signs in to the dashboard and sets up every organisation."
    MAKE_ADMIN=yes
    if [ -f "$APP_DIR/keevah.db" ] && ! yes_no "Keevah already has a database here. Add another super admin?" n; then
        MAKE_ADMIN=no
    fi
    if [ "$MAKE_ADMIN" = yes ]; then
        ask ADMIN_EMAIL "Email address" "" is_email "Enter an email address, like you@example.com."
        ask ADMIN_NAME "Full name" "System Administrator"
        say "  Password: 12 or more characters, with upper and lower case letters, a digit and a symbol."
        while :; do
            ask_secret ADMIN_PASSWORD "Password" confirm
            problem=$(password_needs "$ADMIN_PASSWORD")
            if [ -z "$problem" ]; then break; fi
            say "    It still needs $problem."
        done
    fi

    section "2/7  Google Gemini"
    say "  The receptionist's voice and the call summaries come from Google Gemini. Make a key at"
    say "  https://aistudio.google.com/apikey (it needs access to the Live voice models)."
    current=$(env_get GEMINI_API_KEY)
    if has_real_gemini_key && yes_no "Keep the key already in .env (ending ${current: -4})?" y; then
        GEMINI_KEY=""
    else
        while :; do
            ask_secret GEMINI_KEY "Gemini API key" "" is_api_key "That doesn't look like an API key (letters, digits, - and _)."
            printf '  Checking it with Google... '
            answer=0
            check_gemini_key "$GEMINI_KEY" || answer=$?
            if [ "$answer" = 0 ]; then say "${GRN}it works.${R}"; break; fi
            if [ "$answer" = 2 ]; then say "${YEL}couldn't reach Google to check it; it will be used as entered.${R}"; break; fi
            say "${RED}Google refused it.${R}"
            if yes_no "Use it anyway?" n; then break; fi
        done
    fi

    section "3/7  How people open the dashboard"
    choose WEB_CHOICE "How will people reach it?" 1 \
        "A domain name with a free Let's Encrypt certificate (the domain must already point at this server)" \
        "This server's IP address, with a self-signed certificate (browsers warn once; fine on an office network)" \
        "Only on this server at http://127.0.0.1:8000 (you'll put your own proxy in front)"
    case $WEB_CHOICE in
        1)
            WEB_MODE=domain
            ask DOMAIN "Domain name" "" is_domain "Enter a domain name, like reception.example.com."
            DOMAIN=${DOMAIN,,}
            if ! getent ahosts "$DOMAIN" >/dev/null 2>&1; then
                note "$DOMAIN doesn't resolve yet. Point its DNS at this server before you install, or Let's Encrypt"
                note "will fail (the installer then uses a temporary certificate, and running it again fixes that)."
            fi
            ask LE_EMAIL "Email for Let's Encrypt's expiry notices" "$ADMIN_EMAIL" is_email "Enter an email address."
            SERVER_NAME=$DOMAIN PUBLIC_URL="https://$DOMAIN"
            ;;
        2)
            WEB_MODE=ip
            ask SERVER_IP "This server's IP address, as people will type it" "$(primary_ip)" is_ipv4 \
                "Enter an IPv4 address, like 192.168.1.20."
            SERVER_NAME=$SERVER_IP PUBLIC_URL="https://$SERVER_IP"
            ;;
        3) WEB_MODE=local SERVER_NAME=127.0.0.1 PUBLIC_URL="http://127.0.0.1:8000" ;;
    esac

    section "4/7  Live calls"
    say "  Calls reach Keevah through Asterisk on this server, which signs in to the PBX as one extension."
    AST_VERSION=$(asterisk_version)
    CALLS=no
    if [ "$(major "$AST_VERSION")" -ge 20 ]; then
        if yes_no "Set up Asterisk $AST_VERSION here for live calls?" y; then CALLS=yes; fi
    else
        if [ -z "$AST_VERSION" ]; then
            note "This system's package sources have no Asterisk."
        else
            note "This system offers Asterisk $AST_VERSION, and live calls need 20 or newer."
        fi
        note "The dashboard will be installed without live calls. For calls, use Ubuntu 24.04, or build Asterisk 20 LTS"
        note "from source (with app_audiosocket) and run this installer again."
    fi

    section "5/7  Your first organisation"
    say "  An organisation is one business whose calls Keevah answers: its PBX, departments and receptionist."
    answer=y
    if [ "$again" = yes ]; then answer=n; fi
    MAKE_ORG=no
    if yes_no "Set one up now? (you can also do it later in the dashboard)" "$answer"; then
        MAKE_ORG=yes
        ask ORG_NAME "Organisation name, as callers know it" "" is_org_name "Use 200 characters or fewer."
        ask ORG_SUB "Short name: lowercase letters, digits and hyphens" "$(slugify "$ORG_NAME")" is_short_name \
            "Use up to 40 lowercase letters, digits and hyphens, starting and ending with a letter or digit."
        choose PBX_CHOICE "Which phone system (PBX) does it use?" 1 "Grandstream UCM" "Yeastar S-Series" \
            "Another Asterisk-based PBX"
        case $PBX_CHOICE in
            1) PBX_TYPE="Grandstream UCM" PBX_PORT=7777 ;;
            2) PBX_TYPE="Yeastar S-Series" PBX_PORT=5038 ;;
            3) PBX_TYPE="PBX" PBX_PORT=5038 ;;
        esac
        ask PBX_HOST "PBX IP address or host name" "" is_host "Enter an IP address or host name, like 192.168.1.10."
        say "  The dashboard's Test connection button signs in to the PBX's AMI (its manager interface)."
        ask PBX_PORT "PBX AMI port" "$PBX_PORT" is_port "Enter a port from 1 to 65535."
        ask AMI_USER "PBX AMI username" "keevah"
        ask_secret AMI_PASS "PBX AMI password"
        if [ "$CALLS" = yes ]; then
            say "  On the PBX, the AI receptionist is an ordinary SIP extension that the inbound route rings."
            ask AI_EXT "Extension number for the AI receptionist" 8000 is_extension "Use digits only."
            ask_secret SIP_PASS "Extension $AI_EXT's SIP password (as set on the PBX)" "" is_sip_password \
                "Use a password without spaces or semicolons (;)."
        fi
        ask FALLBACK_EXT "Extension that takes the calls the AI can't (the front desk, say)" "" is_extension \
            "Use digits only."

        say "  Departments callers can ask for, like sales or billing. Leave the name empty to finish."
        DEPARTMENTS=""
        while :; do
            ask_optional name "Department name"
            if [ -z "$name" ]; then break; fi
            key=$(department_key "$name")
            if ! is_department "$key"; then say "    Use a name that starts with a letter (a-z)."; continue; fi
            ask ext "Extension for $key" "" is_extension "Use digits only."
            DEPARTMENTS+="$key=$ext"$'\n'
        done

        ask_optional RECEPTIONIST "Name the receptionist introduces itself with (optional, e.g. Sarah)" "" \
            is_person_name "Use a plain name of up to 40 letters."
        labels=()
        for i in "${!VOICES[@]}"; do labels+=("${VOICES[$i]} (${VOICE_NOTES[$i]})"); done
        choose answer "Which voice?" 1 "${labels[@]}"
        VOICE=${VOICES[$((answer - 1))]}
        ask ORG_TZ "Time zone for opening hours and call times" "$(server_time_zone)" is_time_zone \
            "Use a name like Asia/Dubai or Europe/London."
        ask_optional NOTIFY_EMAIL "Email for call summaries (optional)" "" is_email "Enter an email address."
        ask_optional ABOUT "One sentence about the business, for the receptionist (optional)"
    fi

    section "6/7  Firewall"
    FIREWALL=no
    if yes_no "Turn on the firewall (ufw) and allow only SSH, the dashboard and the PBX's calls?" y; then
        FIREWALL=yes
        if [ "$CALLS" = yes ]; then
            current=""
            if [ "$MAKE_ORG" = yes ]; then current=$(resolve_ipv4 "$PBX_HOST"); fi
            ask_optional PBX_FROM "Address the PBX's calls come from (calls are allowed only from it; empty skips)" \
                "$current" is_ipv4_or_network "Enter an IPv4 address or network, like 192.168.1.10 or 203.0.113.0/24."
        fi
    fi

    section "7/7  Backups"
    say "  Keevah can make an encrypted backup every night. It needs an age public key; its private key stays off"
    say "  this server. To make one on another computer: age-keygen -o keevah-backup.key (it prints age1...)."
    BACKUPS=no
    if yes_no "Set up nightly backups now?" n; then
        BACKUPS=yes
        ask BACKUP_KEY "age public key" "$(env_get BACKUP_AGE_RECIPIENT)" is_age_key \
            "It starts with age1, followed by about 58 lowercase letters and digits."
        current=$(env_get BACKUP_DIR)
        while :; do
            ask folder "Folder for the backups (a mounted NAS, or a local folder)" "${current:-/var/backups/keevah}" \
                is_folder_path "Enter a full path without spaces, like /var/backups/keevah."
            if [ -d "$folder" ] || yes_no "$folder doesn't exist. Create it on this server's own disk?" y; then break; fi
        done
        BACKUP_FOLDER=$folder
    fi
}

show_summary() {
    local departments
    section "Ready to install"
    row "Keevah folder" "$APP_DIR, run by the system user $SERVICE_USER"
    row "Dashboard" "$PUBLIC_URL"
    if [ "$MAKE_ADMIN" = yes ]; then row "Super admin" "$ADMIN_NAME <$ADMIN_EMAIL>"; fi
    if [ -n "$GEMINI_KEY" ]; then row "Gemini key" "ending ${GEMINI_KEY: -4}"; else row "Gemini key" "the one in .env"; fi
    if [ "$CALLS" = yes ]; then row "Live calls" "Asterisk $AST_VERSION on this server"; else row "Live calls" "off"; fi
    if [ "$MAKE_ORG" = yes ]; then
        row "Organisation" "$ORG_NAME ($ORG_SUB)"
        row "PBX" "$PBX_TYPE at $PBX_HOST, AMI port $PBX_PORT, user $AMI_USER"
        if [ "$CALLS" = yes ]; then row "AI extension" "$AI_EXT (Asterisk trunk $ORG_SUB-pbx, route from-$ORG_SUB)"; fi
        row "Fallback" "extension $FALLBACK_EXT"
        departments=$(printf '%s' "$DEPARTMENTS" | sed 's/=/ → /' | paste -sd, - | sed 's/,/, /g')
        row "Departments" "${departments:-none yet}"
        row "Receptionist" "${RECEPTIONIST:-no name}, voice $VOICE, $ORG_TZ"
        row "Call summaries" "${NOTIFY_EMAIL:-not emailed}"
    fi
    if [ "$FIREWALL" = yes ]; then row "Firewall" "on${PBX_FROM:+, calls allowed from $PBX_FROM}"; else row "Firewall" "unchanged"; fi
    if [ "$BACKUPS" = yes ]; then row "Backups" "nightly, into $BACKUP_FOLDER"; else row "Backups" "not now"; fi
    if [ "$CALLS" = yes ] && [ -f /etc/asterisk/extensions.conf ] && ! asterisk_files_are_ours; then
        note "Asterisk's manager.conf, pjsip.conf and extensions.conf will be replaced by Keevah's."
        note "The current ones are kept as <name>.keevah-$STAMP."
    fi
    echo
    if [ "$DRY_RUN" = yes ]; then say "Dry run: nothing was changed."; exit 0; fi
    if ! yes_no "Install now?" y; then say "Nothing was changed."; exit 0; fi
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

needs_secret() { local v; v=$(env_get "$1"); [ -z "$v" ] || [[ ${v,,} == change-me* ]]; }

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
    local packages=(git curl ca-certificates openssl tzdata python3 python3-venv)
    if [ "$WEB_MODE" != local ]; then packages+=(nginx); fi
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
    chown -R "$SERVICE_USER:$SERVICE_USER" "$APP_DIR"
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
    # The first super admin is handed to scripts.seed_db directly and never stored; the example's would block a start.
    sed -i '/^SUPER_ADMIN_/d' "$ENV_FILE"
    if needs_secret JWT_SECRET_KEY; then env_set JWT_SECRET_KEY "$("$VENV_PY" -c 'import secrets; print(secrets.token_urlsafe(48))')"; fi
    if needs_secret INTERNAL_API_SECRET; then env_set INTERNAL_API_SECRET "$("$VENV_PY" -c 'import secrets; print(secrets.token_urlsafe(32))')"; fi
    if needs_secret ASTERISK_AMI_SECRET; then env_set ASTERISK_AMI_SECRET "$("$VENV_PY" -c 'import secrets; print(secrets.token_urlsafe(32))')"; fi
    if needs_secret DB_ENCRYPT_KEY; then
        env_set DB_ENCRYPT_KEY "$("$VENV_PY" -c 'from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())')"
    fi
    if [ -n "$GEMINI_KEY" ]; then env_set GEMINI_API_KEY "$GEMINI_KEY"; fi
    env_set ENVIRONMENT production
    env_set PUBLIC_BASE_URL "$PUBLIC_URL"
    if [ "$WEB_MODE" = local ]; then env_set COOKIE_SECURE false; else env_set COOKIE_SECURE true; fi
    env_set ASTERISK_AMI_USERNAME keevah  # the [keevah] user in asterisk/manager.conf.example
    if [ "$CALLS" = yes ]; then env_set TELEPHONY_ENABLED true; else env_set TELEPHONY_ENABLED false; fi
    if [ "$BACKUPS" = yes ]; then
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

seed_database() {
    step "Creating the database"
    if [ "$MAKE_ADMIN" = yes ]; then
        export SUPER_ADMIN_EMAIL=$ADMIN_EMAIL SUPER_ADMIN_NAME=$ADMIN_NAME SUPER_ADMIN_PASSWORD=$ADMIN_PASSWORD
    fi
    as_app "$VENV_PY" -m scripts.seed_db
    unset SUPER_ADMIN_EMAIL SUPER_ADMIN_NAME SUPER_ADMIN_PASSWORD
}

create_organisation() {
    if [ "$MAKE_ORG" != yes ]; then return 0; fi
    step "Creating the organisation"
    local trunk="" route="" organisation
    if [ "$CALLS" = yes ]; then trunk=$ORG_SUB-pbx route=from-$ORG_SUB; fi
    # Built by Python so every answer is quoted properly; the passwords travel in the environment and on stdin only.
    organisation=$(K_NAME=$ORG_NAME K_SUB=$ORG_SUB K_HOST=$PBX_HOST K_PORT=$PBX_PORT K_AMI_USER=$AMI_USER \
        K_AMI_PASS=$AMI_PASS K_PERSONA="$DEFAULT_PERSONA${ABOUT:+ $ABOUT}" K_VOICE=$VOICE K_NAME_SAID=$RECEPTIONIST \
        K_TZ=$ORG_TZ K_FALLBACK=$FALLBACK_EXT K_DEPARTMENTS=$DEPARTMENTS K_NOTIFY=$NOTIFY_EMAIL K_TRUNK=$trunk \
        K_ROUTE=$route "$VENV_PY" -c '
import json, os
e = os.environ
print(json.dumps({
    "name": e["K_NAME"], "subdomain": e["K_SUB"], "pbx_host": e["K_HOST"], "pbx_port": int(e["K_PORT"]),
    "ami_username": e["K_AMI_USER"], "ami_password": e["K_AMI_PASS"], "ai_persona_prompt": e["K_PERSONA"],
    "ai_voice": e["K_VOICE"], "receptionist_name": e["K_NAME_SAID"] or None, "time_zone": e["K_TZ"],
    "ai_fallback_extension": e["K_FALLBACK"],
    "department_extensions": dict(line.split("=", 1) for line in e["K_DEPARTMENTS"].splitlines() if line),
    "notification_email": e["K_NOTIFY"] or None, "asterisk_trunk": e["K_TRUNK"], "asterisk_context": e["K_ROUTE"],
}))')
    if ORG_ID=$(printf '%s' "$organisation" | as_app "$VENV_PY" -m scripts.create_org); then
        ok "$ORG_NAME is organisation $ORG_ID"
    else
        ORG_ID=""
        warn "The organisation wasn't created (the reason is above). Add it in the dashboard (Settings → Organisations),
    then run this installer again with the same short name to wire it to Asterisk."
    fi
}

# Asterisk's configuration, made from the examples in asterisk/ so the dialplan stays the one this release expects.
pjsip_transport() { awk '/^; -+ Tenant/ {exit} {print}' "$APP_DIR/asterisk/pjsip.conf.example"; }

pjsip_trunk() {
    local text
    text=$(awk '/^; -+ Tenant/ {p = 1} p' "$APP_DIR/asterisk/pjsip.conf.example")
    # Placeholders first, then values, so a value that happens to contain "acme" or "8000" is left alone.
    text=$(fill "$text" CHANGE_ME_EXTENSION_8000_PASSWORD @@PASSWORD@@ 192.168.1.10 @@HOST@@ 8000 @@EXTENSION@@ \
        acme @@NAME@@)
    [[ $text == *"[@@NAME@@-pbx]"* && $text == *@@PASSWORD@@* ]] ||
        die "asterisk/pjsip.conf.example has changed: scripts/install.sh needs updating to match it."
    fill "$text" @@HOST@@ "$PBX_HOST" @@EXTENSION@@ "$AI_EXT" @@NAME@@ "$ORG_SUB" @@PASSWORD@@ "$SIP_PASS"
}

dialplan_base() { awk '/^\[from-acme\]/ {skip = 1} skip && /^$/ {skip = 0; next} !skip' "$APP_DIR/asterisk/extensions.conf.example"; }

dialplan_route() {
    local text
    text=$(awk '/^\[from-acme\]/ {p = 1} p && /^$/ {exit} p' "$APP_DIR/asterisk/extensions.conf.example")
    text=$(fill "$text" from-acme @@ROUTE@@ acme-pbx @@TRUNK@@ "Set(TENANT_ID=1)" @@TENANT@@ \
        "Set(FALLBACK_EXT=100)" @@FALLBACK@@)
    [[ $text == *@@ROUTE@@* && $text == *@@TENANT@@* && $text == *@@FALLBACK@@* ]] ||
        die "asterisk/extensions.conf.example has changed: scripts/install.sh needs updating to match it."
    fill "$text" @@ROUTE@@ "from-$ORG_SUB" @@TRUNK@@ "$ORG_SUB-pbx" @@TENANT@@ "Set(TENANT_ID=$ORG_ID)" \
        @@FALLBACK@@ "Set(FALLBACK_EXT=$FALLBACK_EXT)"
}

wait_for_asterisk() {
    local i
    for i in $(seq 1 30); do
        if asterisk -rx "core show version" >/dev/null 2>&1; then return 0; fi
        sleep 1
    done
    return 1
}

configure_asterisk() {
    if [ "$CALLS" != yes ]; then return 0; fi
    step "Setting up Asterisk"
    local etc=/etc/asterisk manager pjsip dialplan modules chan_sip
    local wire=no
    if [ "$MAKE_ORG" = yes ] && [ -n "$ORG_ID" ]; then wire=yes; fi
    systemctl enable asterisk >/dev/null 2>&1 || true

    if ! asterisk_files_are_ours; then
        manager=$(fill "$(cat "$APP_DIR/asterisk/manager.conf.example")" CHANGE_ME_LOCAL_AMI_SECRET "$(env_get ASTERISK_AMI_SECRET)")
        pjsip=$(pjsip_transport)
        dialplan=$(dialplan_base)
        if [ "$wire" = yes ]; then
            pjsip+=$'\n'$(pjsip_trunk)
            dialplan+=$'\n\n'$(dialplan_route)
        fi
        printf '; %s from asterisk/manager.conf.example.\n%s\n' "$MARK" "$manager" | put "$etc/manager.conf" 640 root:asterisk
        printf '; %s from asterisk/pjsip.conf.example.\n; Organisations added later are at the end.\n%s\n' "$MARK" "$pjsip" |
            put "$etc/pjsip.conf" 640 root:asterisk
        printf '; %s from asterisk/extensions.conf.example.\n; Organisations added later are at the end.\n%s\n' "$MARK" "$dialplan" |
            put "$etc/extensions.conf" 640 root:asterisk
        # chan_sip, where this Asterisk still has it, would take port 5060 from PJSIP.
        chan_sip=$(find /usr/lib -path '*asterisk/modules/chan_sip.so' -print -quit 2>/dev/null) || chan_sip=""
        if [ -n "$chan_sip" ] && [ -f "$etc/modules.conf" ] && ! grep -q '^noload *=> *chan_sip.so' "$etc/modules.conf"; then
            modules=$(awk '{print} /^\[modules\]/ {print "noload => chan_sip.so  ; Keevah: PJSIP owns port 5060"}' "$etc/modules.conf")
            printf '%s\n' "$modules" | put "$etc/modules.conf"
        fi
        systemctl restart asterisk
    elif [ "$wire" = yes ]; then
        if grep -q "^\[from-$ORG_SUB\]" "$etc/extensions.conf"; then
            ok "Asterisk already has a route for $ORG_SUB; left as it is"
        else
            pjsip=$(cat "$etc/pjsip.conf")$'\n\n'$(pjsip_trunk)
            dialplan=$(cat "$etc/extensions.conf")$'\n\n'$(dialplan_route)
            printf '%s\n' "$pjsip" | put "$etc/pjsip.conf"
            printf '%s\n' "$dialplan" | put "$etc/extensions.conf"
        fi
        systemctl start asterisk
        if wait_for_asterisk; then asterisk -rx "core reload" >/dev/null; fi
    else
        systemctl start asterisk
    fi

    wait_for_asterisk || die "Asterisk didn't start. Its log: journalctl -u asterisk -n 50"
    if asterisk -rx "module show like audiosocket" 2>/dev/null | grep -q app_audiosocket; then
        ok "Asterisk is running, with AudioSocket"
    else
        warn "This Asterisk has no app_audiosocket module, which live calls need. Build Asterisk 20 LTS from source with it."
    fi
    if [ "$wire" = yes ]; then ok "Wired to $PBX_HOST as extension $AI_EXT (trunk $ORG_SUB-pbx, route from-$ORG_SUB)"; fi
}

configure_backups() {
    if [ "$BACKUPS" != yes ]; then return 0; fi
    step "Setting up the backup folder"
    mkdir -p "$BACKUP_FOLDER"
    if chown "$SERVICE_USER:$SERVICE_USER" "$BACKUP_FOLDER" && chmod 700 "$BACKUP_FOLDER"; then
        ok "$BACKUP_FOLDER (only $SERVICE_USER can open it)"
    else
        warn "Couldn't give $BACKUP_FOLDER to $SERVICE_USER with mode 700; backups need it writable by $SERVICE_USER."
    fi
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
    local port start end
    for port in $(ssh_ports); do ufw allow "$port/tcp" comment "SSH" >/dev/null; done
    if [ "$WEB_MODE" != local ]; then
        ufw allow 80/tcp comment "Keevah: HTTPS redirect and certificate renewal" >/dev/null
        ufw allow 443/tcp comment "Keevah dashboard" >/dev/null
    fi
    if [ "$CALLS" = yes ] && [ -n "$PBX_FROM" ]; then
        start=$(awk -F= '/^rtpstart/ {gsub(/[^0-9]/, "", $2); print $2}' /etc/asterisk/rtp.conf 2>/dev/null) || start=""
        end=$(awk -F= '/^rtpend/ {gsub(/[^0-9]/, "", $2); print $2}' /etc/asterisk/rtp.conf 2>/dev/null) || end=""
        ufw allow from "$PBX_FROM" to any port 5060 proto udp comment "Keevah: SIP from the PBX" >/dev/null
        ufw allow from "$PBX_FROM" to any port "${start:-10000}:${end:-20000}" proto udp \
            comment "Keevah: call audio from the PBX" >/dev/null
    fi
    ufw --force enable >/dev/null
    local open="SSH"
    if [ "$WEB_MODE" != local ]; then open+=", 80 and 443"; fi
    if [ "$CALLS" = yes ] && [ -n "$PBX_FROM" ]; then open+=", and SIP and call audio from $PBX_FROM"; fi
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
    if [ "$WEB_MODE" = local ]; then return 0; fi
    step "Setting up Nginx and HTTPS"
    local site=/etc/nginx/sites-available/keevah
    mkdir -p "$ACME_ROOT"
    rm -f /etc/nginx/sites-enabled/default  # Nginx's welcome page would otherwise answer on this address
    ln -sf "$site" /etc/nginx/sites-enabled/keevah
    if [ "$WEB_MODE" = domain ]; then
        CERT=/etc/letsencrypt/live/$DOMAIN/fullchain.pem KEY=/etc/letsencrypt/live/$DOMAIN/privkey.pem
        if [ ! -f "$CERT" ]; then
            nginx_site | put "$site"
            reload_nginx
            if certbot certonly --webroot -w "$ACME_ROOT" -d "$DOMAIN" -m "$LE_EMAIL" --agree-tos -n --no-eff-email \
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
    local i code
    for i in $(seq 1 45); do
        if curl -s -o /dev/null http://127.0.0.1:8000/; then break; fi
        sleep 1
    done
    if curl -s -o /dev/null http://127.0.0.1:8000/; then
        ok "The backend answers on 127.0.0.1:8000"
    else
        warn "The backend isn't answering. Its log: sudo journalctl -u keevah-backend -n 50"
        journalctl -u keevah-backend -n 20 --no-pager 2>/dev/null || true
    fi
    if [ "$WEB_MODE" != local ]; then
        code=$(curl -ks -o /dev/null -w '%{http_code}' --resolve "$SERVER_NAME:443:127.0.0.1" "https://$SERVER_NAME/") || code=000
        if [[ $code == [23]* ]]; then ok "Nginx answers on https://$SERVER_NAME"; else warn "Nginx answered $code on https://$SERVER_NAME."; fi
    fi
    if [ "$CALLS" = yes ]; then
        if systemctl is-active --quiet keevah-telephony; then
            ok "The telephony service is running"
        else
            warn "The telephony service isn't running. Its log: sudo journalctl -u keevah-telephony -n 50"
        fi
    fi
}

pbx_steps() {
    local me
    me=$(primary_ip)
    if [ "$CALLS" = yes ]; then
        case $PBX_TYPE in
            "Grandstream UCM")
                say "  1. Extension/Trunk → Extensions → Add: SIP extension $AI_EXT (\"AI Receptionist\") with the SIP"
                say "     password you entered here. Allow it to call internal extensions."
                say "  2. Extension/Trunk → Inbound Routes: send the main number (or the IVR's operator option) to $AI_EXT."
                say "  3. Value-added Features → AMI: turn AMI on and add user $AMI_USER (the password you entered here),"
                say "     with read permission, allowed from $me. Port $PBX_PORT."
                ;;
            "Yeastar S-Series")
                say "  1. Settings → PBX → Extensions → Add: SIP extension $AI_EXT with the SIP password you entered here."
                say "  2. Settings → PBX → Call Control → Inbound Routes: set the destination to extension $AI_EXT."
                say "  3. Turn on the AMI interface (Settings → System or API on most firmware): user $AMI_USER, allowed"
                say "     from $me. Port $PBX_PORT."
                ;;
            *)
                say "  1. Add SIP extension $AI_EXT with the SIP password you entered here."
                say "  2. Send inbound calls (the main number, or an IVR option) to extension $AI_EXT."
                say "  3. Allow the AMI login $AMI_USER from $me on port $PBX_PORT."
                ;;
        esac
    else
        say "  Allow the AMI login $AMI_USER from $me on port $PBX_PORT (the dashboard's Test connection uses it)."
    fi
}

finish() {
    local file warning
    section "Keevah is installed"
    row "Dashboard" "$PUBLIC_URL"
    if [ "$MAKE_ADMIN" = yes ]; then row "Sign in as" "$ADMIN_EMAIL"; fi
    if [ "$WEB_MODE" = ip ]; then note "Browsers warn about the self-signed certificate once; continue to the site."; fi
    if [ "$WEB_MODE" = local ]; then
        note "It answers only on this server. From your computer: ssh -L 8000:127.0.0.1:8000 you@$(primary_ip)"
        note "then open http://127.0.0.1:8000"
    fi
    echo
    say "  ${B}Keep DB_ENCRYPT_KEY safe.${R} It's in $ENV_FILE and encrypts transcripts and PBX passwords;"
    say "  without it they can't be recovered. Copy it into a password manager now."

    if [ "$MAKE_ORG" = yes ] && [ -n "$ORG_ID" ]; then
        section "Next, on the $PBX_TYPE at $PBX_HOST"
        pbx_steps
        if [ "$CALLS" = yes ]; then
            section "Then check"
            say "  sudo asterisk -rx \"pjsip show registrations\"   → $ORG_SUB-pbx should say Registered"
            say "  Dashboard → Settings → Reception settings → Test connection (signs in to the PBX's AMI)"
            say "  Dashboard → Settings → Organisation → Setup → Ring this number (a test call through the real line)"
        fi
    fi

    section "In the dashboard"
    say "  Settings → Email server: needed for invites, password resets and outage alerts."
    say "  Settings → Users: add each organisation's admin."
    say "  Settings → Reception settings: opening hours, transfer options, the receptionist's instructions."
    if [ "$CALLS" = yes ] && [ "$MAKE_ORG" != yes ]; then
        say "  To wire an organisation to Asterisk, run this installer again and set it up there."
    fi

    section "Good to know"
    say "  Change answers or add an organisation:  sudo bash $APP_DIR/scripts/install.sh"
    if [ "$CALLS" = yes ]; then
        say "  Service status:  sudo systemctl status keevah-backend keevah-telephony asterisk"
    else
        say "  Service status:  sudo systemctl status keevah-backend"
    fi
    say "  Backend log:     sudo journalctl -u keevah-backend -f"
    if [ "$CALLS" = yes ]; then
        say "  Telephony log:   sudo tail -f $APP_DIR/logs/telephony.log"
        say "  If the PBX reaches this server through NAT (one-way or no audio), add external_media_address and"
        say "  external_signaling_address to [transport-udp] in /etc/asterisk/pjsip.conf."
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
    [ -t 0 ] || die "Run it in a terminal: it asks questions."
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
    say "This sets up Keevah, the AI receptionist, on this server. It asks a few questions first, shows a summary,"
    say "and changes nothing until you say yes. Press Ctrl+C to stop at any time."
    if [ -f "$ENV_FILE" ]; then
        note "Keevah is already set up here. Running again keeps the keys in .env and all data: change your answers,"
        note "or add another organisation."
    fi
    say "Have ready: a Google Gemini API key, the PBX's IP address and an AMI login on it, and for live calls the SIP"
    say "password of an extension for the AI (like 8000)."
}

main() {
    case ${1:-} in
        "") ;;
        --dry-run) DRY_RUN=yes ;;
        -h | --help) sed -n '2,/^set -/p' "${BASH_SOURCE[0]}" | sed -e '$d' -e 's/^# \{0,1\}//'; exit 0 ;;
        *) die "Unknown option $1 (try --help)." ;;
    esac
    intro
    preflight
    ask_questions
    show_summary
    start_log
    install_packages
    create_service_user
    install_python_env
    write_env
    build_dashboard
    seed_database
    create_organisation
    configure_asterisk
    configure_backups
    install_services
    configure_firewall
    configure_web
    check_install
    finish
}

main "$@"
