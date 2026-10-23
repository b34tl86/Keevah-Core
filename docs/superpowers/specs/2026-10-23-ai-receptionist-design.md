# NextGen Receptionist — AI Receptionist SaaS for IP-PBX Systems

**Date:** 2026-10-23  
**Status:** Approved — ready for implementation planning  
**Architect:** nj3486@gmail.com

---

## 1. Purpose & Success Criteria

Build a production-grade, multi-tenant SaaS AI Receptionist that:
- Bridges inbound SIP/RTP calls from Grandstream and Yeastar S100 IP-PBX systems to Google Gemini Live API for real-time AI conversation
- Collects structured caller information (name, company, intent, reference numbers)
- Executes warm (attended) transfers to department extensions
- Provides a secure, dark-mode admin dashboard with RBAC (super_admin / admin / viewer)
- Ships as a fully scaffolded, runnable project with README, seed script, and `.env.example`

**Success criteria:**
1. A new tenant can be provisioned, PBX connected via AMI, and the AI receptionist answering calls within 30 minutes of first boot
2. All security requirements (JWT HTTP-only cookies, CSRF, rate limiting, input validation, encrypted secrets) are implemented and enforced
3. Admin dashboard shows live active call state and full historical log with search
4. The EAGI bridge handles real-time bidirectional audio with < 500ms perceived latency under normal network conditions

---

## 2. System Architecture

### 2.1 Overview

```
Inbound Call
    │
    ▼
Grandstream/Yeastar PBX ──SIP trunk──► Asterisk (local system service)
                                             │
                              AMI control ◄─┤─► ami_listener.py (daemon)
                                             │
                              EAGI audio ───►│
                                             ▼
                                    telephony/eagi_bridge.py (per-call process)
                                             │         ▲
                              PCM 8kHz ──────►         │ PCM 8kHz TTS
                                             │         │
                                             ▼         │
                                    Gemini Live API (WebSocket)
                                    model: gemini-2.0-flash-live-001
                                             │
                              Call events ───►
                                             ▼
                                     FastAPI backend (127.0.0.1:8000)
                              ┌──────────────┴──────────────┐
                              │  SQLite DB   │  SSE events  │
                              │  (SQLAlchemy)│  dashboard   │
                              └──────────────┬──────────────┘
                                             │
                                    Admin Dashboard
                                    (Jinja2 + Tailwind CSS)
```

### 2.2 Process Boundaries

| Process | Lifecycle | Responsibility |
|---|---|---|
| `Asterisk` | System service | SIP registration with PBX, RTP audio, codec negotiation, dialplan |
| `eagi_bridge.py` | Spawned per call by Asterisk EAGI | Bidirectional audio loop, Gemini Live WebSocket, warm transfer trigger |
| `ami_listener.py` | Persistent daemon | AMI event stream → FastAPI DB updates |
| `FastAPI app` | Web server (uvicorn) | Admin dashboard, REST API, auth, call log ingestion endpoint |

### 2.3 Multi-Tenancy Model

Tenant isolation enforced at the database layer via `tenant_id` foreign key on all resource tables. Each tenant has:
- Its own PBX connection configuration (host, port, AMI credentials)
- Its own AI persona prompt and fallback extension
- Its own isolated set of users and call logs

A `super_admin` user belongs to no tenant and can manage all tenants.

---

## 3. Directory Structure

```
nextgenreceptionist/
├── backend/
│   ├── main.py                    # FastAPI app entry point, middleware registration
│   ├── config.py                  # pydantic-settings: all env vars with types
│   ├── database.py                # SQLAlchemy engine, session factory, Base
│   ├── models/
│   │   ├── __init__.py
│   │   ├── tenant.py              # Tenant model
│   │   ├── user.py                # User model (role enum)
│   │   └── call_log.py            # CallLog + Transcript models
│   ├── routers/
│   │   ├── auth.py                # POST /auth/login, /auth/logout, /auth/refresh
│   │   ├── dashboard.py           # GET /dashboard (Jinja2), GET /api/metrics
│   │   ├── call_logs.py           # GET /api/call-logs (list/search/detail)
│   │   ├── tenants.py             # super_admin CRUD /api/tenants
│   │   ├── users.py               # admin CRUD /api/users
│   │   └── internal.py            # POST /internal/calls/ingest (EAGI callback)
│   ├── schemas/
│   │   ├── auth.py                # LoginRequest, TokenResponse
│   │   ├── call_log.py            # CallLogCreate, CallLogOut, TranscriptEntry
│   │   ├── tenant.py              # TenantCreate, TenantOut, TenantUpdate
│   │   └── user.py                # UserCreate, UserOut, UserUpdate
│   ├── services/
│   │   ├── auth_service.py        # JWT create/verify, bcrypt hash/verify
│   │   ├── call_service.py        # Ingest call log + transcripts, build summary
│   │   └── ami_service.py         # AMI connection pool, event subscription
│   ├── middleware/
│   │   ├── csrf.py                # CSRF double-submit cookie middleware
│   │   └── rate_limit.py          # SlowAPI rate limiter configuration
│   └── templates/
│       ├── base.html              # Base layout: nav, sidebar, theme
│       ├── login.html
│       ├── dashboard.html         # Active calls monitor + metrics tiles
│       ├── call_logs.html         # Searchable historical log table
│       └── partials/
│           ├── active_calls.html  # SSE-updated active call cards
│           └── nav.html
├── telephony/
│   ├── eagi_bridge.py             # EAGI entry: audio loop + Gemini bridge
│   ├── gemini_audio_bridge.py     # Gemini Live API WebSocket wrapper
│   ├── ami_listener.py            # Persistent AMI event monitor
│   └── warm_transfer.py           # Attended transfer via AMI Originate + Bridge
├── asterisk/
│   ├── extensions.conf.example   # Dialplan: inbound → EAGI(eagi_bridge.py)
│   └── sip.conf.example          # SIP trunk config for Grandstream/Yeastar
├── static/
│   ├── css/
│   │   └── tailwind.min.css      # Tailwind CSS (CDN fallback, or local build)
│   └── js/
│       └── dashboard.js          # SSE client for live call status updates
├── scripts/
│   ├── seed_db.py                 # Create tables, seed super-admin account
│   ├── run.sh                     # Linux: start FastAPI + AMI listener
│   └── run.ps1                    # Windows: start FastAPI + AMI listener
├── logs/                          # Runtime log files (gitignored)
├── .env.example
├── requirements.txt
└── README.md
```

---

## 4. Data Models

### 4.1 Tenant
```python
class Tenant(Base):
    id: int (PK)
    name: str                     # Display name
    subdomain: str (unique)       # For future multi-domain routing
    pbx_host: str                 # IP address of PBX
    pbx_port: int                 # AMI port (default 5038)
    ami_username: str
    ami_password_enc: str         # AES-256 encrypted, key from DB_ENCRYPT_KEY
    ai_persona_prompt: str        # Full system prompt for Gemini
    ai_fallback_extension: str    # Extension to transfer to on failure
    is_active: bool
    created_at: datetime
```

### 4.2 User
```python
class User(Base):
    id: int (PK)
    tenant_id: int | None (FK → tenants.id)  # None for super_admin
    email: str (unique)
    hashed_password: str
    full_name: str
    role: Enum("super_admin", "admin", "viewer")
    is_active: bool
    created_at: datetime
    last_login_at: datetime | None
```

### 4.3 CallLog
```python
class CallLog(Base):
    id: int (PK)
    tenant_id: int (FK → tenants.id)
    caller_id: str                # Raw caller ID from Asterisk
    caller_name: str | None       # Collected by AI
    caller_company: str | None    # Collected by AI
    reference_number: str | None  # Invoice/ticket number
    intent_detected: str | None   # e.g., "billing_inquiry", "support_request"
    disposition: Enum("completed", "transferred", "voicemail", "abandoned")
    duration_seconds: int
    started_at: datetime
    ended_at: datetime | None
    transferred_to_extension: str | None
    transfer_warm: bool           # True = attended transfer was used
    ai_summary: str | None        # Post-call summary generated by Gemini
    created_at: datetime
```

### 4.4 Transcript
```python
class Transcript(Base):
    id: int (PK)
    call_log_id: int (FK → call_logs.id)
    speaker: Enum("ai", "caller")
    text: str
    timestamp_ms: int             # Milliseconds from call start
    created_at: datetime
```

---

## 5. RBAC Matrix

| Action | super_admin | admin | viewer |
|---|---|---|---|
| Create / delete tenants | ✓ | — | — |
| Manage users (own tenant) | ✓ | ✓ | — |
| Configure PBX connection | ✓ | ✓ | — |
| Edit AI persona prompt | ✓ | ✓ | — |
| View call logs (own tenant) | ✓ | ✓ | ✓ |
| View transcripts | ✓ | ✓ | ✓ |
| Export call logs | ✓ | ✓ | — |
| View all tenants' data | ✓ | — | — |

Enforcement: `get_current_user` dependency injects the authenticated user; each router endpoint checks `user.role` and `user.tenant_id` against the resource's `tenant_id`. A `require_role(roles: list[str])` dependency factory encapsulates the check.

---

## 6. Telephony Bridge Design

### 6.1 Asterisk Dialplan

```ini
; extensions.conf.example
[ai-receptionist]
exten => _X.,1,Answer()
 same => n,EAGI(eagi_bridge.py,${TENANT_ID})
 same => n,Hangup()
```

Asterisk passes `TENANT_ID` as an argument to `eagi_bridge.py`. Tenant ID is mapped via the DID/trunk configuration.

### 6.2 EAGI Bridge Process (`eagi_bridge.py`)

Lifecycle per call:
1. Parse AGI environment variables from stdin (caller ID, channel, tenant_id arg)
2. Fetch tenant config from `GET /internal/config/{tenant_id}` (shared secret auth)
3. Open Gemini Live API WebSocket session with tenant's AI persona prompt
4. Launch three concurrent asyncio tasks:
   - `read_from_asterisk`: read 320-byte PCM frames (20ms @ 8kHz 16-bit) from stdin → upsample 8kHz→16kHz → send to Gemini
   - `write_to_asterisk`: receive 24kHz PCM frames from Gemini → downsample 24kHz→8kHz → write to stdout
   - `handle_gemini_events`: process Gemini tool calls (`collect_caller_info`, `request_warm_transfer`, `leave_voicemail_note`)
5. On `request_warm_transfer` tool call:
   - Call `warm_transfer.py` logic via AMI to originate call to target extension with whisper message
   - On agent answer: bridge caller to agent
6. On call end: POST full call record + transcript to `POST /internal/calls/ingest`

### 6.3 Audio Codec Pipeline

```
Asterisk stdin  →  slin (8kHz 16-bit PCM)
                     ↓ audioop.ratecv upsample 8k→16k
Gemini input    →  PCM 16kHz 16-bit
                     ↓ (Gemini processes, generates TTS)
Gemini output   →  PCM 24kHz 16-bit
                     ↓ audioop.ratecv downsample 24k→8k
Asterisk stdout →  slin (8kHz 16-bit PCM)
```

All resampling uses Python stdlib `audioop` — zero additional dependencies.

### 6.4 Warm Transfer Protocol

1. AMI `Originate` action dials target extension (e.g., `SIP/billing/1001`)
2. While ringing, Asterisk plays whisper audio: "AI Receptionist: {caller_name} from {company} regarding {intent}"
3. When target agent answers, `AMI Bridge` action joins caller channel + agent channel
4. EAGI process exits; Asterisk takes over bridged call

### 6.5 Gemini Tool Definitions

```json
[
  {
    "name": "collect_caller_info",
    "description": "Record collected caller information",
    "parameters": {
      "caller_name": "string",
      "caller_company": "string",
      "reference_number": "string | null",
      "intent": "string (billing_inquiry | support_request | sales | general | other)"
    }
  },
  {
    "name": "request_warm_transfer",
    "description": "Initiate attended transfer to a department",
    "parameters": {
      "department": "string",
      "urgency": "string (normal | urgent)"
    }
  },
  {
    "name": "leave_voicemail_note",
    "description": "Record a voicemail/callback note when no transfer is possible",
    "parameters": {
      "message": "string",
      "callback_number": "string | null"
    }
  }
]
```

---

## 7. Security Architecture

### 7.1 Authentication

- Passwords hashed with bcrypt (cost factor 12) via `passlib[bcrypt]`
- JWT access token: 15-minute expiry, stored as `access_token` HTTP-only Secure SameSite=Strict cookie
- JWT refresh token: 7-day expiry, stored as `refresh_token` HTTP-only Secure SameSite=Strict cookie
- Refresh endpoint rotates the refresh token on every use (prevents replay)
- `python-jose[cryptography]` for JWT encoding/decoding with HS256

### 7.2 CSRF Protection

Double-submit cookie pattern:
- On login success, server sets `csrf_token` cookie (non-HTTP-only, SameSite=Strict)
- All POST/PUT/DELETE requests must include `X-CSRF-Token: <value>` header
- Middleware compares header value to `csrf_token` cookie value; mismatch → 403
- GET/HEAD/OPTIONS requests are exempt

### 7.3 Rate Limiting

Using `slowapi` (Starlette-compatible):
- `POST /auth/login`: 5 requests/minute per IP
- `POST /auth/refresh`: 10 requests/minute per IP
- All other routes: 200 requests/minute per IP (global fallback)
- Exceeded limits: HTTP 429 with `Retry-After` header

### 7.4 Input Validation

- All request bodies use Pydantic v2 models with `model_config = ConfigDict(extra="forbid", strict=True)`
- Email fields validated with `pydantic[email]`
- Password minimum: 12 characters, at least one uppercase, one digit, one special character
- Path parameters typed (e.g., `tenant_id: int`) — non-integer values return 422 automatically

### 7.5 Database Security

- SQLAlchemy ORM used throughout — no raw SQL string interpolation
- `text()` constructs used only where necessary, always with named `:param` bindings
- SQLite WAL mode enabled for better concurrent read performance and crash safety
- AMI passwords encrypted at rest using `cryptography` library (Fernet AES-128-CBC + HMAC-SHA256)

### 7.6 Secret Isolation

All secrets loaded from environment variables via `pydantic-settings`. Required env vars:

```
GEMINI_API_KEY=          # Google Gemini API key
JWT_SECRET_KEY=          # Min 32-char random string for JWT signing
DB_ENCRYPT_KEY=          # Fernet key (32 url-safe base64 bytes) for AMI password encryption
INTERNAL_API_SECRET=     # Shared secret for /internal/* endpoints (EAGI → FastAPI)
DATABASE_URL=            # sqlite:///./nextgen.db
ENVIRONMENT=             # development | production
```

### 7.7 Internal Endpoint Protection

`/internal/*` routes protected by `X-Internal-Secret` header check. FastAPI bound to `127.0.0.1` in production so the internal port is not accessible from outside the server. EAGI scripts connect to `http://127.0.0.1:8000/internal/...`.

---

## 8. Dashboard UI Design

**Theme:** Dark mode, dense data layout inspired by professional monitoring dashboards.

**Dashboard page (/):**
- Top KPI tiles: Calls Today, Active Calls, Avg Duration, Transfer Rate
- Active Calls panel: real-time SSE-updated cards showing caller ID, intent, duration, disposition progress
- Recent Calls table: last 20 calls with caller, intent, disposition badge, duration, timestamp

**Call Logs page (/call-logs):**
- Server-side paginated table (25/page)
- Search: by caller ID, caller name, company, reference number, date range
- Row click → detail drawer: full transcript, AI summary, metadata
- Export to CSV (admin+ only)

**UI components:**
- Status badges: `completed` (green), `transferred` (blue), `voicemail` (amber), `abandoned` (red)
- Tailwind CSS loaded from CDN (development) — README documents how to add a local Tailwind build
- Jinja2 templates rendered server-side; no JavaScript framework required
- SSE (`/api/events/calls`) delivers live call state updates to dashboard.js

---

## 9. Key Dependencies

```
# requirements.txt (major entries)
fastapi>=0.115
uvicorn[standard]>=0.32
sqlalchemy>=2.0
pydantic>=2.9
pydantic-settings>=2.6
pydantic[email]
passlib[bcrypt]>=1.7
python-jose[cryptography]>=3.3
slowapi>=0.1
jinja2>=3.1
python-multipart>=0.0.12   # form data for login
httpx>=0.27                 # EAGI → FastAPI internal calls
google-genai>=1.0           # Gemini Live API
cryptography>=43            # Fernet for AMI password encryption
asterisk-ami>=0.1.7         # AMI connection library
```

---

## 10. Deployment Notes

- **Asterisk:** Install Asterisk 20 LTS on the same server. Configure `extensions.conf` and `sip.conf` from examples in `asterisk/`.
- **Python:** Python 3.11+. Create virtualenv, install `requirements.txt`.
- **Boot sequence:** Run `scripts/seed_db.py` once to create tables and seed super-admin. Then start `run.sh` (or `run.ps1`) which launches `uvicorn backend.main:app` and `python telephony/ami_listener.py` in parallel.
- **Production:** Bind uvicorn to `127.0.0.1`; put Nginx in front for HTTPS termination. Set `ENVIRONMENT=production` to enable Secure cookie flag.
- **EAGI path:** Asterisk must be configured with `agidir` pointing to `telephony/` directory, or use absolute paths in `extensions.conf`.

---

## 11. Open Questions / Future Scope

- SQLite is appropriate for single-server deployment; migration to PostgreSQL for horizontal scale is a future step (SQLAlchemy makes this a config change)
- Voice selection for Gemini TTS responses: currently uses Gemini default; future: per-tenant voice selection
- Voicemail audio recording: store as `.wav` file linked to CallLog; not in initial scope
- Multi-language support: Gemini handles this natively; per-tenant language config is a future feature
