# AI Receptionist SaaS — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Scaffold and build a production-grade multi-tenant AI Receptionist SaaS that bridges inbound SIP/RTP calls (via Asterisk EAGI) to Google Gemini Live API, backed by a FastAPI admin dashboard with RBAC and full security hardening.

**Architecture:** Asterisk handles SIP registration with Grandstream/Yeastar PBX and spawns `eagi_bridge.py` per call; that script runs a bidirectional PCM audio loop with Gemini Live API (`gemini-2.0-flash-live-001`) and reports call events to FastAPI over localhost. FastAPI serves a Jinja2/Tailwind admin dashboard with JWT authentication, CSRF protection, and RBAC (super_admin / admin / viewer).

**Tech Stack:** Python 3.11+, FastAPI 0.115+, SQLAlchemy 2.0 (SQLite WAL), Pydantic v2, pydantic-settings, passlib[bcrypt], python-jose[cryptography], slowapi, Jinja2, google-genai, asterisk-ami, cryptography (Fernet), httpx, Tailwind CSS (CDN).

**Spec:** `docs/superpowers/specs/2026-10-23-ai-receptionist-design.md`

---

## Global Constraints

- Python 3.11+ required; all type hints use `str | None` not `Optional[str]`
- Pydantic v2 models: `model_config = ConfigDict(extra="forbid", strict=True)` on all schemas
- Passwords: bcrypt cost factor **12** via `passlib[bcrypt]`
- JWT: HS256, access token **15-minute** expiry, refresh token **7-day** expiry
- JWT stored in HTTP-only Secure SameSite=Strict cookies named `access_token` and `refresh_token`
- CSRF cookie name: `csrf_token` (non-HTTP-only, SameSite=Strict)
- Rate limits: login 5/min per IP, refresh 10/min per IP, global 200/min per IP
- All secrets from env vars via pydantic-settings; no hardcoded values
- SQLAlchemy ORM only; no raw SQL string interpolation
- Audio resampling via stdlib `audioop.ratecv` only — no extra audio deps
- Gemini model: `gemini-2.0-flash-live-001`
- EAGI PCM frame size: **320 bytes** (20ms @ 8kHz 16-bit mono)
- Internal endpoints protected by `X-Internal-Secret` header
- AMI passwords stored AES-256 encrypted using Fernet from `DB_ENCRYPT_KEY` env var

---

## Review Focus

1. **CSRF on login form** — the login POST is the first state-changing request before a session exists; the middleware must generate and set the `csrf_token` cookie on the login page GET so it's available when the form submits. Test: GET /login sets `csrf_token` cookie; POST /auth/login without matching header returns 403.
2. **JWT logout invalidation** — clearing the cookie client-side does not invalidate the token server-side; the spec uses short (15-min) access tokens to mitigate this. Test: after logout (cookie cleared), a request with the old token in the `Authorization: Bearer` header is still rejected (no bearer auth in this design — cookie-only path), confirming the design relies on cookie deletion.
3. **Viewer CSV export blocked** — RBAC matrix forbids viewers from exporting. Test: authenticated viewer calls `GET /api/call-logs/export` → 403.
4. **super_admin cross-tenant log access** — super_admin has no `tenant_id`; the call log list query must not filter by tenant_id when the user is super_admin. Test: super_admin sees logs from multiple tenants; admin sees only their own.
5. **Rate limit 429 includes Retry-After** — spec requires `Retry-After` header on 429. Test: exceed login limit → response has `Retry-After` header with a positive integer value.

---

## File Map

```
backend/
  config.py               Settings (pydantic-settings, all env vars)
  database.py             Engine, SessionLocal, Base, WAL mode pragma
  main.py                 FastAPI app, middleware registration, router mounts
  models/
    __init__.py           Re-exports all models
    tenant.py             Tenant ORM model
    user.py               User ORM model + UserRole enum
    call_log.py           CallLog + Transcript ORM models + enums
  schemas/
    auth.py               LoginRequest, TokenResponse
    tenant.py             TenantCreate, TenantOut, TenantUpdate
    user.py               UserCreate, UserOut, UserUpdate
    call_log.py           CallLogCreate, CallLogOut, TranscriptEntry, CallLogIngest
  services/
    auth_service.py       hash_password, verify_password, create_token, decode_token
    call_service.py       ingest_call, get_call_log, list_call_logs, encrypt_ami_pw, decrypt_ami_pw
    ami_service.py        AmiConnection (async context manager wrapping asterisk-ami)
  middleware/
    csrf.py               CSRFMiddleware (double-submit cookie)
    rate_limit.py         limiter instance + attach_to_app()
  routers/
    auth.py               POST /auth/login, POST /auth/logout, POST /auth/refresh
    dashboard.py          GET /, GET /api/metrics, GET /api/events/calls (SSE)
    call_logs.py          GET /call-logs, GET /api/call-logs, GET /api/call-logs/{id}, GET /api/call-logs/export
    tenants.py            GET/POST /api/tenants, GET/PUT/DELETE /api/tenants/{id}
    users.py              GET/POST /api/users, GET/PUT/DELETE /api/users/{id}
    internal.py           GET /internal/config/{tenant_id}, POST /internal/calls/ingest
  dependencies.py         get_db, get_current_user, require_role(roles)
  templates/
    base.html             Layout shell: dark theme, nav, Tailwind CDN
    login.html            Login form with CSRF hidden field
    dashboard.html        KPI tiles, active calls panel, recent calls table
    call_logs.html        Paginated search table + detail drawer
    partials/
      nav.html            Sidebar navigation links
      active_calls.html   SSE-updated call card template

telephony/
  gemini_audio_bridge.py  GeminiLiveBridge class (WebSocket session, tool dispatch)
  eagi_bridge.py          EAGI entry: parse env, audio tasks, call lifecycle
  warm_transfer.py        execute_warm_transfer(ami, channel, target_ext, whisper_text)
  ami_listener.py         Persistent daemon: AMI events → FastAPI /internal/calls/ingest

static/
  css/tailwind.min.css    (downloaded at setup time or CDN)
  js/dashboard.js         EventSource client, active call DOM updates

asterisk/
  extensions.conf.example  Dialplan for AI receptionist context
  sip.conf.example          SIP trunk config for Grandstream/Yeastar S100

scripts/
  seed_db.py              Create tables, seed super-admin from env vars
  run.sh                  Linux boot: uvicorn + ami_listener.py
  run.ps1                 Windows boot: uvicorn + ami_listener.py

tests/
  conftest.py             pytest fixtures: test DB, test client, seeded users
  test_models.py          ORM model creation + relationships
  test_auth_service.py    hash/verify, create/decode token
  test_auth_router.py     login flow, logout, refresh, rate limit, CSRF
  test_call_service.py    ingest, list, Fernet encrypt/decrypt
  test_tenants_router.py  CRUD + RBAC
  test_users_router.py    CRUD + RBAC
  test_call_logs_router.py list/search/export + RBAC
  test_internal_router.py config endpoint + ingest endpoint
  test_gemini_bridge.py   GeminiLiveBridge (mocked WebSocket)
  test_eagi_bridge.py     audio resample helpers (no Asterisk needed)
  test_warm_transfer.py   execute_warm_transfer (mocked AMI)

.env.example
requirements.txt
.gitignore
README.md
```

---

### Task 1: Project Scaffold

**Files:**
- Create: `.env.example`
- Create: `requirements.txt`
- Create: `.gitignore`
- Create: `backend/config.py`
- Create all empty `__init__.py` files and `logs/` directory

**Interfaces:**
- Produces: `settings` singleton from `backend.config` — all tasks import from here

- [ ] **Step 1: Create `.env.example`**

```
GEMINI_API_KEY=your-gemini-api-key-here
JWT_SECRET_KEY=change-me-min-32-chars-random-string
DB_ENCRYPT_KEY=change-me-fernet-key-base64-32-bytes
INTERNAL_API_SECRET=change-me-internal-shared-secret
DATABASE_URL=sqlite:///./nextgen.db
ENVIRONMENT=development
SUPER_ADMIN_EMAIL=admin@example.com
SUPER_ADMIN_PASSWORD=ChangeMe!2024Admin
SUPER_ADMIN_NAME=System Administrator
```

- [ ] **Step 2: Create `requirements.txt`**

```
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
python-multipart>=0.0.12
httpx>=0.27
google-genai>=1.0
cryptography>=43
asterisk-ami>=0.1.7
pytest>=8.0
pytest-asyncio>=0.24
httpx
```

- [ ] **Step 3: Create `.gitignore`**

Include: `.env`, `*.db`, `*.db-wal`, `*.db-shm`, `logs/`, `__pycache__/`, `.venv/`, `*.pyc`, `*.egg-info/`

- [ ] **Step 4: Create `backend/config.py`**

```python
class Settings(BaseSettings):
    gemini_api_key: str
    jwt_secret_key: str
    db_encrypt_key: str
    internal_api_secret: str
    database_url: str = "sqlite:///./nextgen.db"
    environment: str = "development"
    super_admin_email: str
    super_admin_password: str
    super_admin_name: str
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

settings = Settings()
```

- [ ] **Step 5: Create directory skeleton**

Create all empty directories and `__init__.py` files per the File Map. Create `logs/.gitkeep`.

- [ ] **Step 6: Write failing test for config**

```python
# tests/test_config.py
def test_settings_loads_required_fields(monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "test-key")
    monkeypatch.setenv("JWT_SECRET_KEY", "a" * 32)
    monkeypatch.setenv("DB_ENCRYPT_KEY", "test-fernet-key")
    monkeypatch.setenv("INTERNAL_API_SECRET", "secret")
    monkeypatch.setenv("SUPER_ADMIN_EMAIL", "a@b.com")
    monkeypatch.setenv("SUPER_ADMIN_PASSWORD", "Password!1234")
    monkeypatch.setenv("SUPER_ADMIN_NAME", "Admin")
    from backend.config import Settings
    s = Settings()
    assert s.gemini_api_key == "test-key"
    assert s.environment == "development"
```

- [ ] **Step 7: Run test**

```bash
pytest tests/test_config.py -v
```
Expected: PASS

- [ ] **Step 8: Commit**

```bash
git add .env.example requirements.txt .gitignore backend/ tests/
git commit -m "feat: project scaffold — config, requirements, directory structure"
```

---

### Task 2: Database Models + Seed Script

**Files:**
- Create: `backend/database.py`
- Create: `backend/models/tenant.py`
- Create: `backend/models/user.py`
- Create: `backend/models/call_log.py`
- Create: `backend/models/__init__.py`
- Create: `scripts/seed_db.py`
- Create: `tests/conftest.py`
- Create: `tests/test_models.py`

**Interfaces:**
- Produces: `SessionLocal`, `Base`, `engine` from `backend.database`
- Produces: `Tenant`, `User`, `CallLog`, `Transcript` ORM classes
- Produces: `UserRole` enum with values `"super_admin"`, `"admin"`, `"viewer"`
- Produces: `Disposition` enum with values `"completed"`, `"transferred"`, `"voicemail"`, `"abandoned"`
- Produces: `Speaker` enum with values `"ai"`, `"caller"`

- [ ] **Step 1: Write failing tests**

```python
# tests/test_models.py
def test_create_tenant(db):
    t = Tenant(name="Acme Corp", subdomain="acme",
               pbx_host="192.168.1.1", pbx_port=5038,
               ami_username="admin", ami_password_enc="enc",
               ai_persona_prompt="You are...", ai_fallback_extension="0",
               is_active=True)
    db.add(t); db.commit(); db.refresh(t)
    assert t.id is not None
    assert t.created_at is not None

def test_create_user_with_role(db):
    u = User(email="admin@test.com", hashed_password="hashed",
             full_name="Admin User", role=UserRole.admin, is_active=True)
    db.add(u); db.commit()
    assert u.role == UserRole.admin
    assert u.tenant_id is None

def test_create_call_log_with_transcript(db, tenant):
    cl = CallLog(tenant_id=tenant.id, caller_id="+15551234567",
                 disposition=Disposition.completed, duration_seconds=120,
                 started_at=datetime.utcnow(), transfer_warm=False)
    db.add(cl); db.commit()
    tr = Transcript(call_log_id=cl.id, speaker=Speaker.ai,
                    text="Hello", timestamp_ms=0)
    db.add(tr); db.commit()
    assert tr.call_log_id == cl.id
```

- [ ] **Step 2: Run tests — expect FAIL**

```bash
pytest tests/test_models.py -v
```

- [ ] **Step 3: Implement `backend/database.py`**

`get_engine(url: str) -> Engine` — create engine with `connect_args={"check_same_thread": False}` and execute `PRAGMA journal_mode=WAL` on connect via `event.listen`. Export `engine = get_engine(settings.database_url)`, `SessionLocal = sessionmaker(...)`, `Base = declarative_base()`.

- [ ] **Step 4: Implement `backend/models/tenant.py`**

`Tenant(Base)` — all columns from spec. `created_at` defaults to `datetime.utcnow`. `pbx_port` defaults to `5038`.

- [ ] **Step 5: Implement `backend/models/user.py`**

`UserRole(str, Enum)` with values `super_admin`, `admin`, `viewer`. `User(Base)` — all columns from spec. `tenant_id` nullable FK. `is_active` defaults True.

- [ ] **Step 6: Implement `backend/models/call_log.py`**

`Disposition(str, Enum)` and `Speaker(str, Enum)`. `CallLog(Base)` and `Transcript(Base)` — all columns from spec. `transfer_warm` defaults False.

- [ ] **Step 7: Create `backend/models/__init__.py`**

Re-export: `from .tenant import Tenant`, `from .user import User, UserRole`, `from .call_log import CallLog, Transcript, Disposition, Speaker`

- [ ] **Step 8: Create `tests/conftest.py`**

```python
@pytest.fixture
def db():
    engine = create_engine("sqlite:///:memory:", connect_args={"check_same_thread": False})
    Base.metadata.create_all(engine)
    with Session(engine) as session:
        yield session
    Base.metadata.drop_all(engine)

@pytest.fixture
def tenant(db):
    t = Tenant(name="Test Corp", subdomain="test", pbx_host="127.0.0.1",
               ami_username="ami", ami_password_enc="enc",
               ai_persona_prompt="prompt", ai_fallback_extension="0", is_active=True)
    db.add(t); db.commit(); db.refresh(t)
    return t
```

- [ ] **Step 9: Run tests — expect PASS**

```bash
pytest tests/test_models.py -v
```

- [ ] **Step 10: Implement `scripts/seed_db.py`**

Script reads `settings.super_admin_email/password/name`, calls `Base.metadata.create_all(engine)`, checks if super_admin user already exists (skip if so), creates `User(role=UserRole.super_admin, tenant_id=None, ...)` with bcrypt-hashed password. Print success message with login credentials.

- [ ] **Step 11: Commit**

```bash
git add backend/database.py backend/models/ scripts/seed_db.py tests/
git commit -m "feat: database models — Tenant, User, CallLog, Transcript + seed script"
```

---

### Task 3: Auth Service + Security Middleware

**Files:**
- Create: `backend/services/auth_service.py`
- Create: `backend/schemas/auth.py`
- Create: `backend/middleware/csrf.py`
- Create: `backend/middleware/rate_limit.py`
- Create: `tests/test_auth_service.py`

**Interfaces:**
- Consumes: `settings.jwt_secret_key` from `backend.config`
- Produces: `hash_password(plain: str) -> str`
- Produces: `verify_password(plain: str, hashed: str) -> bool`
- Produces: `create_access_token(data: dict) -> str` — 15-min expiry
- Produces: `create_refresh_token(data: dict) -> str` — 7-day expiry
- Produces: `decode_token(token: str) -> dict` — raises `HTTPException(401)` on invalid/expired
- Produces: `CSRFMiddleware(app)` — Starlette middleware class
- Produces: `limiter` instance + `attach_to_app(app)` from `backend.middleware.rate_limit`

- [ ] **Step 1: Write failing tests**

```python
# tests/test_auth_service.py
def test_hash_and_verify_password():
    hashed = hash_password("TestPassword!123")
    assert hashed != "TestPassword!123"
    assert verify_password("TestPassword!123", hashed) is True
    assert verify_password("wrong", hashed) is False

def test_create_and_decode_access_token():
    token = create_access_token({"sub": "user@test.com", "role": "admin"})
    payload = decode_token(token)
    assert payload["sub"] == "user@test.com"
    assert payload["role"] == "admin"

def test_expired_token_raises_401():
    with freeze_time("2026-01-01"):
        token = create_access_token({"sub": "u@t.com"})
    with freeze_time("2026-01-02"):  # > 15 min later
        with pytest.raises(HTTPException) as exc:
            decode_token(token)
        assert exc.value.status_code == 401

def test_refresh_token_has_7_day_expiry():
    token = create_refresh_token({"sub": "u@t.com"})
    payload = decode_token(token)
    exp = datetime.fromtimestamp(payload["exp"], tz=timezone.utc)
    now = datetime.now(tz=timezone.utc)
    assert (exp - now).days >= 6  # roughly 7 days
```

- [ ] **Step 2: Run tests — expect FAIL**

```bash
pytest tests/test_auth_service.py -v
```

- [ ] **Step 3: Implement `backend/services/auth_service.py`**

`hash_password` uses `CryptContext(schemes=["bcrypt"], deprecated="auto")` with bcrypt rounds implicitly set to 12 (passlib default). `create_access_token` and `create_refresh_token` both encode with `jose.jwt.encode(payload | {"exp": ...}, settings.jwt_secret_key, algorithm="HS256")`. `decode_token` uses `jose.jwt.decode`; wraps `JWTError` in `HTTPException(status_code=401)`.

- [ ] **Step 4: Implement `backend/schemas/auth.py`**

```python
class LoginRequest(BaseModel):
    email: EmailStr
    password: str
    model_config = ConfigDict(extra="forbid", strict=True)

class TokenResponse(BaseModel):
    message: str = "Login successful"
```

- [ ] **Step 5: Implement `backend/middleware/csrf.py`**

`CSRFMiddleware(BaseHTTPMiddleware)`: on GET/HEAD/OPTIONS requests, if no `csrf_token` cookie exists, generate `secrets.token_urlsafe(32)` and set it as a non-HTTP-only SameSite=Strict cookie on the response. On POST/PUT/DELETE, compare `request.headers.get("X-CSRF-Token")` to `request.cookies.get("csrf_token")`; if mismatch or missing, return `Response("CSRF validation failed", status_code=403)`. Skip check for `/internal/*` paths.

- [ ] **Step 6: Implement `backend/middleware/rate_limit.py`**

```python
limiter = Limiter(key_func=get_remote_address, default_limits=["200/minute"])

def attach_to_app(app: FastAPI) -> None:
    app.state.limiter = limiter
    app.add_exception_handler(RateLimitExceeded, _rate_limit_handler)

def _rate_limit_handler(request, exc) -> Response:
    # Returns JSONResponse({"detail": "Rate limit exceeded"}, 429)
    # with Retry-After header set to exc.retry_after seconds
```

- [ ] **Step 7: Run auth service tests — expect PASS**

```bash
pytest tests/test_auth_service.py -v
```

- [ ] **Step 8: Write CSRF middleware test (Review Focus #1)**

```python
# tests/test_csrf.py
def test_login_get_sets_csrf_cookie(client):
    response = client.get("/login")
    assert "csrf_token" in response.cookies

def test_post_without_csrf_header_returns_403(client):
    # POST to any state-changing endpoint without X-CSRF-Token header
    response = client.post("/auth/login", json={"email": "a@b.com", "password": "x"})
    assert response.status_code == 403

def test_post_with_valid_csrf_header_proceeds(client):
    # GET login to get csrf_token cookie, then POST with matching header
    get_resp = client.get("/login")
    csrf = get_resp.cookies["csrf_token"]
    response = client.post("/auth/login",
        json={"email": "a@b.com", "password": "WrongPass1!"},
        headers={"X-CSRF-Token": csrf})
    assert response.status_code != 403  # 401 for bad creds is fine
```

- [ ] **Step 9: Commit**

```bash
git add backend/services/auth_service.py backend/schemas/auth.py backend/middleware/ tests/
git commit -m "feat: auth service (JWT/bcrypt) + CSRF middleware + rate limiter"
```

---

### Task 4: FastAPI App Core + Auth Router

**Files:**
- Create: `backend/main.py`
- Create: `backend/dependencies.py`
- Create: `backend/routers/auth.py`
- Create: `backend/templates/login.html`
- Create: `tests/test_auth_router.py`

**Interfaces:**
- Consumes: `SessionLocal` from `backend.database`; `settings` from `backend.config`; `hash_password`, `verify_password`, `create_access_token`, `create_refresh_token`, `decode_token` from `backend.services.auth_service`; `CSRFMiddleware` from `backend.middleware.csrf`; `attach_to_app` from `backend.middleware.rate_limit`
- Produces: `app: FastAPI` from `backend.main`
- Produces: `get_db()` dependency yielding `Session`
- Produces: `get_current_user(request: Request, db: Session) -> User` — reads `access_token` cookie, decodes JWT, fetches User
- Produces: `require_role(roles: list[str])` — dependency factory returning a dependency that raises `HTTPException(403)` if `current_user.role` not in `roles`

- [ ] **Step 1: Write failing tests**

```python
# tests/test_auth_router.py
def test_login_success_sets_cookies(client, seeded_admin):
    csrf = client.get("/login").cookies["csrf_token"]
    resp = client.post("/auth/login",
        data={"email": seeded_admin.email, "password": "AdminPass!123"},
        headers={"X-CSRF-Token": csrf})
    assert resp.status_code == 200
    assert "access_token" in resp.cookies
    assert "refresh_token" in resp.cookies

def test_login_wrong_password_returns_401(client):
    csrf = client.get("/login").cookies["csrf_token"]
    resp = client.post("/auth/login",
        data={"email": "admin@test.com", "password": "wrong"},
        headers={"X-CSRF-Token": csrf})
    assert resp.status_code == 401

def test_logout_clears_cookies(authenticated_client):
    csrf = authenticated_client.get("/").cookies.get("csrf_token", "test")
    resp = authenticated_client.post("/auth/logout",
        headers={"X-CSRF-Token": csrf})
    assert resp.status_code == 200
    # access_token cookie max-age should be 0
    assert resp.cookies.get("access_token") == "" or "access_token" not in resp.cookies

def test_protected_route_without_token_redirects(client):
    resp = client.get("/", follow_redirects=False)
    assert resp.status_code in (302, 307)

def test_rate_limit_on_login(client):  # Review Focus #5
    csrf = client.get("/login").cookies["csrf_token"]
    for _ in range(5):
        client.post("/auth/login",
            data={"email": "x@x.com", "password": "x"},
            headers={"X-CSRF-Token": csrf})
    resp = client.post("/auth/login",
        data={"email": "x@x.com", "password": "x"},
        headers={"X-CSRF-Token": csrf})
    assert resp.status_code == 429
    assert "Retry-After" in resp.headers
```

- [ ] **Step 2: Run tests — expect FAIL**

```bash
pytest tests/test_auth_router.py -v
```

- [ ] **Step 3: Implement `backend/dependencies.py`**

`get_db()`: yields `SessionLocal()`, closes in `finally`. `get_current_user(request, db)`: reads `request.cookies["access_token"]`, calls `decode_token`, looks up `User` by email from payload `sub`; raises `HTTPException(401)` if not found or inactive; redirects to `/login` for browser requests. `require_role(roles)`: returns a dependency that calls `get_current_user` and checks `user.role.value in roles`.

- [ ] **Step 4: Implement `backend/routers/auth.py`**

`POST /auth/login`: accepts `OAuth2PasswordRequestForm` (form data), verifies credentials, issues `access_token` and `refresh_token` as HTTP-only Secure SameSite=Strict cookies, sets `csrf_token` non-HTTP-only cookie; updates `user.last_login_at`. `POST /auth/logout`: deletes all three cookies (set max-age=0). `POST /auth/refresh` with `@limiter.limit("10/minute")`: reads `refresh_token` cookie, decodes it, issues new access + refresh tokens (rotation).

- [ ] **Step 5: Implement `backend/main.py`**

Create `app = FastAPI(title="NextGen Receptionist")`. Add `CSRFMiddleware`. Call `attach_to_app(app)`. Mount `StaticFiles` at `/static`. Add `Jinja2Templates`. Include all routers. Add startup handler that calls `Base.metadata.create_all(engine)`.

- [ ] **Step 6: Create `backend/templates/login.html`**

Dark-themed Jinja2 template. Form POSTs to `/auth/login` with email + password fields. Reads `csrf_token` from cookie via JavaScript and sets `X-CSRF-Token` header on submit (or puts it in a hidden form field via the template context). Show error message from `{{ error }}` context variable.

- [ ] **Step 7: Run tests — expect PASS**

```bash
pytest tests/test_auth_router.py tests/test_csrf.py -v
```

- [ ] **Step 8: Commit**

```bash
git add backend/main.py backend/dependencies.py backend/routers/auth.py backend/templates/login.html tests/
git commit -m "feat: FastAPI app core, auth router (login/logout/refresh), login template"
```

---

### Task 5: Pydantic Schemas + Fernet Encryption

**Files:**
- Create: `backend/schemas/tenant.py`
- Create: `backend/schemas/user.py`
- Create: `backend/schemas/call_log.py`
- Create: `backend/services/call_service.py` (encryption helpers only, rest in Task 7)
- Create: `tests/test_call_service.py` (encryption tests only)

**Interfaces:**
- Consumes: `settings.db_encrypt_key` from `backend.config`
- Produces: `TenantCreate`, `TenantOut`, `TenantUpdate` from `backend.schemas.tenant`
- Produces: `UserCreate`, `UserOut`, `UserUpdate` from `backend.schemas.user`
- Produces: `CallLogCreate`, `CallLogOut`, `TranscriptEntry`, `CallLogIngest` from `backend.schemas.call_log`
- Produces: `encrypt_ami_password(plain: str) -> str`
- Produces: `decrypt_ami_password(encrypted: str) -> str`

- [ ] **Step 1: Write failing tests**

```python
# tests/test_call_service.py
def test_encrypt_decrypt_ami_password():
    plain = "secret-ami-pass"
    enc = encrypt_ami_password(plain)
    assert enc != plain
    assert decrypt_ami_password(enc) == plain

def test_encrypt_produces_different_ciphertexts():
    # Fernet includes timestamp + IV so same input → different output
    enc1 = encrypt_ami_password("same")
    enc2 = encrypt_ami_password("same")
    assert enc1 != enc2  # both decrypt correctly
    assert decrypt_ami_password(enc1) == "same"
```

- [ ] **Step 2: Run tests — expect FAIL**

```bash
pytest tests/test_call_service.py -v
```

- [ ] **Step 3: Implement `backend/schemas/tenant.py`**

```python
class TenantCreate(BaseModel):
    name: str
    subdomain: str
    pbx_host: str
    pbx_port: int = 5038
    ami_username: str
    ami_password: str          # plaintext in request, encrypted before storage
    ai_persona_prompt: str
    ai_fallback_extension: str
    model_config = ConfigDict(extra="forbid", strict=True)

class TenantUpdate(BaseModel):
    name: str | None = None
    pbx_host: str | None = None
    pbx_port: int | None = None
    ami_username: str | None = None
    ami_password: str | None = None
    ai_persona_prompt: str | None = None
    ai_fallback_extension: str | None = None
    is_active: bool | None = None
    model_config = ConfigDict(extra="forbid")

class TenantOut(BaseModel):
    id: int
    name: str
    subdomain: str
    pbx_host: str
    pbx_port: int
    ami_username: str
    ai_persona_prompt: str
    ai_fallback_extension: str
    is_active: bool
    created_at: datetime
    model_config = ConfigDict(from_attributes=True)
    # ami_password_enc is NEVER included in TenantOut
```

- [ ] **Step 4: Implement `backend/schemas/user.py`**

`UserCreate`: email, password (min 12 chars validated), full_name, role, tenant_id (optional). `UserOut`: id, tenant_id, email, full_name, role, is_active, created_at, last_login_at. `UserUpdate`: all optional fields except id. Password field validator: raise ValueError if len < 12 or not (uppercase + digit + special char).

- [ ] **Step 5: Implement `backend/schemas/call_log.py`**

`TranscriptEntry`: speaker (str), text (str), timestamp_ms (int). `CallLogIngest`: caller_id, caller_name, caller_company, reference_number, intent_detected, disposition, duration_seconds, started_at, ended_at, transferred_to_extension, transfer_warm, ai_summary, transcripts (list[TranscriptEntry]). `CallLogOut`: all CallLog fields + transcripts list.

- [ ] **Step 6: Implement Fernet helpers in `backend/services/call_service.py`**

```python
def _get_fernet() -> Fernet:
    return Fernet(settings.db_encrypt_key.encode())

def encrypt_ami_password(plain: str) -> str:
    return _get_fernet().encrypt(plain.encode()).decode()

def decrypt_ami_password(encrypted: str) -> str:
    return _get_fernet().decrypt(encrypted.encode()).decode()
```

- [ ] **Step 7: Run tests — expect PASS**

```bash
pytest tests/test_call_service.py -v
```

- [ ] **Step 8: Commit**

```bash
git add backend/schemas/ backend/services/call_service.py tests/
git commit -m "feat: Pydantic schemas + Fernet AMI password encryption"
```

---

### Task 6: Admin API Routers (Tenants + Users)

**Files:**
- Create: `backend/routers/tenants.py`
- Create: `backend/routers/users.py`
- Create: `tests/test_tenants_router.py`
- Create: `tests/test_users_router.py`

**Interfaces:**
- Consumes: `require_role`, `get_db`, `get_current_user` from `backend.dependencies`; `TenantCreate/Out/Update` from schemas; `encrypt_ami_password` from `backend.services.call_service`
- Produces: `GET/POST /api/tenants`, `GET/PUT/DELETE /api/tenants/{id}` (super_admin only)
- Produces: `GET/POST /api/users`, `GET/PUT/DELETE /api/users/{id}` (admin+ own tenant, super_admin all)

- [ ] **Step 1: Write failing tests**

```python
# tests/test_tenants_router.py
def test_super_admin_can_create_tenant(super_admin_client):
    csrf = super_admin_client.get("/").cookies.get("csrf_token", "x")
    resp = super_admin_client.post("/api/tenants",
        json={"name": "New Corp", "subdomain": "new", "pbx_host": "1.2.3.4",
              "ami_username": "admin", "ami_password": "pass",
              "ai_persona_prompt": "You are...", "ai_fallback_extension": "0"},
        headers={"X-CSRF-Token": csrf})
    assert resp.status_code == 201
    assert resp.json()["name"] == "New Corp"
    assert "ami_password" not in resp.json()  # never returned

def test_admin_cannot_create_tenant(admin_client):
    csrf = admin_client.get("/").cookies.get("csrf_token", "x")
    resp = admin_client.post("/api/tenants",
        json={"name": "X", "subdomain": "x", "pbx_host": "1.1.1.1",
              "ami_username": "u", "ami_password": "p",
              "ai_persona_prompt": ".", "ai_fallback_extension": "0"},
        headers={"X-CSRF-Token": csrf})
    assert resp.status_code == 403

def test_super_admin_sees_all_tenants(super_admin_client):
    resp = super_admin_client.get("/api/tenants")
    assert resp.status_code == 200
    assert isinstance(resp.json(), list)

# tests/test_users_router.py
def test_admin_can_create_user_in_own_tenant(admin_client, tenant):
    csrf = admin_client.get("/").cookies.get("csrf_token", "x")
    resp = admin_client.post("/api/users",
        json={"email": "new@test.com", "password": "NewPass!1234",
              "full_name": "New User", "role": "viewer",
              "tenant_id": tenant.id},
        headers={"X-CSRF-Token": csrf})
    assert resp.status_code == 201

def test_admin_cannot_create_user_in_other_tenant(admin_client):
    csrf = admin_client.get("/").cookies.get("csrf_token", "x")
    resp = admin_client.post("/api/users",
        json={"email": "x@other.com", "password": "OtherPass!9",
              "full_name": "X", "role": "viewer", "tenant_id": 9999},
        headers={"X-CSRF-Token": csrf})
    assert resp.status_code == 403

def test_viewer_cannot_manage_users(viewer_client):
    csrf = viewer_client.get("/call-logs").cookies.get("csrf_token", "x")
    resp = viewer_client.post("/api/users",
        json={"email": "v@v.com", "password": "ViewerPass!1",
              "full_name": "V", "role": "viewer"},
        headers={"X-CSRF-Token": csrf})
    assert resp.status_code == 403
```

- [ ] **Step 2: Run tests — expect FAIL**

```bash
pytest tests/test_tenants_router.py tests/test_users_router.py -v
```

- [ ] **Step 3: Implement `backend/routers/tenants.py`**

All routes gated by `require_role(["super_admin"])`. `POST /api/tenants`: validates `TenantCreate`, encrypts `ami_password` with `encrypt_ami_password`, stores as `ami_password_enc`, returns `TenantOut` (201). `GET /api/tenants`: returns all active tenants as `list[TenantOut]`. `GET /api/tenants/{id}`: returns one or 404. `PUT /api/tenants/{id}`: partial update, re-encrypts password if provided. `DELETE /api/tenants/{id}`: sets `is_active=False` (soft delete).

- [ ] **Step 4: Implement `backend/routers/users.py`**

`POST /api/users`: gated `require_role(["super_admin", "admin"])`. If admin, verify `tenant_id == current_user.tenant_id` (else 403). Hash password before storage. `GET /api/users`: super_admin returns all users; admin returns only users in their tenant. `PUT/DELETE /api/users/{id}`: same tenant check as create.

- [ ] **Step 5: Run tests — expect PASS**

```bash
pytest tests/test_tenants_router.py tests/test_users_router.py -v
```

- [ ] **Step 6: Commit**

```bash
git add backend/routers/tenants.py backend/routers/users.py tests/
git commit -m "feat: tenants + users routers with RBAC enforcement"
```

---

### Task 7: Call Logs API + Internal Endpoints

**Files:**
- Modify: `backend/services/call_service.py` (add ingest + list functions)
- Create: `backend/routers/call_logs.py`
- Create: `backend/routers/internal.py`
- Create: `tests/test_call_logs_router.py`
- Create: `tests/test_internal_router.py`

**Interfaces:**
- Consumes: schemas from Task 5; `Tenant`, `CallLog`, `Transcript` models
- Produces: `ingest_call(db, tenant_id, data: CallLogIngest) -> CallLog`
- Produces: `list_call_logs(db, tenant_id, filters) -> list[CallLog]`
- Produces: `GET /api/call-logs` (paginated, searchable)
- Produces: `GET /api/call-logs/{id}` with transcripts
- Produces: `GET /api/call-logs/export` (CSV, admin+ only)
- Produces: `GET /internal/config/{tenant_id}` (returns decrypted AMI config)
- Produces: `POST /internal/calls/ingest`

- [ ] **Step 1: Write failing tests**

```python
# tests/test_call_logs_router.py
def test_admin_can_list_own_tenant_logs(admin_client, call_log):
    resp = admin_client.get("/api/call-logs")
    assert resp.status_code == 200
    data = resp.json()
    assert "items" in data
    assert "total" in data

def test_viewer_can_list_logs(viewer_client, call_log):
    resp = viewer_client.get("/api/call-logs")
    assert resp.status_code == 200

def test_viewer_cannot_export(viewer_client):  # Review Focus #3
    resp = viewer_client.get("/api/call-logs/export")
    assert resp.status_code == 403

def test_super_admin_sees_all_tenants_logs(super_admin_client):  # Review Focus #4
    resp = super_admin_client.get("/api/call-logs")
    assert resp.status_code == 200
    # All tenant logs returned (test DB has logs from multiple tenants)

def test_search_by_caller_name(admin_client, call_log):
    resp = admin_client.get("/api/call-logs?caller_name=John")
    assert resp.status_code == 200

def test_call_log_detail_includes_transcripts(admin_client, call_log_with_transcript):
    resp = admin_client.get(f"/api/call-logs/{call_log_with_transcript.id}")
    assert resp.status_code == 200
    assert "transcripts" in resp.json()

# tests/test_internal_router.py
def test_internal_config_requires_secret(client):
    resp = client.get("/internal/config/1")
    assert resp.status_code == 403

def test_internal_config_returns_tenant_data(client, tenant):
    resp = client.get(f"/internal/config/{tenant.id}",
        headers={"X-Internal-Secret": settings.internal_api_secret})
    assert resp.status_code == 200
    body = resp.json()
    assert "ami_username" in body
    assert "ami_password" in body     # decrypted plaintext
    assert "ai_persona_prompt" in body

def test_internal_ingest_creates_call_log(client, tenant):
    payload = {"caller_id": "+15550001234", "disposition": "completed",
               "duration_seconds": 60, "started_at": "2026-10-23T10:00:00",
               "transfer_warm": False, "transcripts": []}
    resp = client.post(f"/internal/calls/ingest?tenant_id={tenant.id}",
        json=payload,
        headers={"X-Internal-Secret": settings.internal_api_secret})
    assert resp.status_code == 201
    assert resp.json()["caller_id"] == "+15550001234"
```

- [ ] **Step 2: Run tests — expect FAIL**

```bash
pytest tests/test_call_logs_router.py tests/test_internal_router.py -v
```

- [ ] **Step 3: Implement `ingest_call` and `list_call_logs` in `backend/services/call_service.py`**

`ingest_call(db, tenant_id, data)`: creates `CallLog` + associated `Transcript` rows in a single transaction. `list_call_logs(db, user, page, page_size, caller_id, caller_name, caller_company, reference_number, date_from, date_to)`: builds SQLAlchemy query; if `user.role != "super_admin"`, filters `CallLog.tenant_id == user.tenant_id`; applies text filters with `ilike`; returns `(items, total)` tuple.

- [ ] **Step 4: Implement `backend/routers/call_logs.py`**

`GET /api/call-logs`: `require_role(["super_admin","admin","viewer"])`, paginated (default 25/page), query params for all filter fields. Returns `{"items": [...], "total": N, "page": P}`. `GET /api/call-logs/{id}`: returns full log + transcripts; enforces tenant isolation. `GET /api/call-logs/export`: `require_role(["super_admin","admin"])`, streams CSV response with `StreamingResponse`.

- [ ] **Step 5: Implement `backend/routers/internal.py`**

`_verify_internal_secret(request)`: checks `request.headers.get("X-Internal-Secret") == settings.internal_api_secret`; raises `HTTPException(403)` if not. `GET /internal/config/{tenant_id}`: returns `{ami_username, ami_password (decrypted), pbx_host, pbx_port, ai_persona_prompt, ai_fallback_extension}`. `POST /internal/calls/ingest?tenant_id=`: calls `ingest_call`, returns created log (201).

- [ ] **Step 6: Run tests — expect PASS**

```bash
pytest tests/test_call_logs_router.py tests/test_internal_router.py -v
```

- [ ] **Step 7: Commit**

```bash
git add backend/services/call_service.py backend/routers/call_logs.py backend/routers/internal.py tests/
git commit -m "feat: call logs API + internal config/ingest endpoints"
```

---

### Task 8: Dashboard Templates + Metrics + SSE

**Files:**
- Create: `backend/routers/dashboard.py`
- Create: `backend/templates/base.html`
- Create: `backend/templates/dashboard.html`
- Create: `backend/templates/call_logs.html`
- Create: `backend/templates/partials/nav.html`
- Create: `backend/templates/partials/active_calls.html`
- Create: `static/js/dashboard.js`

**Interfaces:**
- Consumes: `get_current_user`, `require_role`, `get_db`; `list_call_logs` from `call_service`
- Produces: `GET /` → dashboard.html (redirects to /login if unauthenticated)
- Produces: `GET /call-logs` → call_logs.html
- Produces: `GET /api/metrics` → `{calls_today, active_calls, avg_duration_seconds, transfer_rate}`
- Produces: `GET /api/events/calls` → SSE stream of `{type: "call_update", data: {...}}`
- Produces: in-memory `active_calls: dict[str, dict]` store (channel → call state) updated by internal router

- [ ] **Step 1: Write failing test**

```python
# tests/test_dashboard_router.py
def test_dashboard_redirects_unauthenticated(client):
    resp = client.get("/", follow_redirects=False)
    assert resp.status_code in (302, 307)
    assert "/login" in resp.headers["location"]

def test_dashboard_accessible_when_authenticated(admin_client):
    resp = admin_client.get("/")
    assert resp.status_code == 200
    assert "NextGen Receptionist" in resp.text

def test_metrics_endpoint(admin_client):
    resp = admin_client.get("/api/metrics")
    assert resp.status_code == 200
    body = resp.json()
    assert "calls_today" in body
    assert "active_calls" in body
    assert "avg_duration_seconds" in body
    assert "transfer_rate" in body
```

- [ ] **Step 2: Run tests — expect FAIL**

```bash
pytest tests/test_dashboard_router.py -v
```

- [ ] **Step 3: Implement `backend/routers/dashboard.py`**

`active_calls_store: dict[str, dict] = {}` module-level dict. `GET /`: renders `dashboard.html` with metrics and last 20 call logs. `GET /call-logs`: renders `call_logs.html` with paginated results from query params. `GET /api/metrics`: queries DB for today's calls, computes transfer_rate = transferred/total, returns JSON. `GET /api/events/calls`: `EventSourceResponse` (from `sse-starlette`) that streams `active_calls_store` changes; use `asyncio.Queue` per subscriber.

- [ ] **Step 4: Implement `backend/templates/base.html`**

Dark theme (`bg-gray-950 text-gray-100`), Tailwind CSS CDN link, `<title>NextGen Receptionist</title>`, sidebar nav (includes `partials/nav.html`), `{% block content %}{% endblock %}`.

- [ ] **Step 5: Implement `backend/templates/dashboard.html`**

Extends `base.html`. KPI tile row: Calls Today, Active Calls, Avg Duration, Transfer Rate. Active Calls panel with `id="active-calls-container"` (updated by SSE). Recent Calls table: caller_id, caller_name, company, intent, disposition badge, duration, started_at.

Disposition badge colors: `completed` → `bg-green-900 text-green-300`, `transferred` → `bg-blue-900 text-blue-300`, `voicemail` → `bg-amber-900 text-amber-300`, `abandoned` → `bg-red-900 text-red-300`.

- [ ] **Step 6: Implement `backend/templates/call_logs.html`**

Extends `base.html`. Search form (caller_id, caller_name, company, reference_number, date_from, date_to). Paginated table. Row click opens detail drawer (inline `<dialog>` element) with transcript list and AI summary. Export CSV button (hidden if viewer role).

- [ ] **Step 7: Implement `static/js/dashboard.js`**

```javascript
// Connect to SSE endpoint, update #active-calls-container on "call_update" events
const es = new EventSource("/api/events/calls");
es.addEventListener("call_update", (e) => {
  const data = JSON.parse(e.data);
  // Update or create a call card DOM element keyed by data.channel
});
```

- [ ] **Step 8: Run tests — expect PASS**

```bash
pytest tests/test_dashboard_router.py -v
```

- [ ] **Step 9: Commit**

```bash
git add backend/routers/dashboard.py backend/templates/ static/js/ tests/
git commit -m "feat: dashboard templates, metrics endpoint, SSE active call stream"
```

---

### Task 9: Gemini Audio Bridge

**Files:**
- Create: `telephony/gemini_audio_bridge.py`
- Create: `tests/test_gemini_bridge.py`

**Interfaces:**
- Produces: `GeminiLiveBridge` class with:
  - `__init__(api_key, persona_prompt, tools_config)`
  - `async connect() -> None` — opens Gemini Live session
  - `async send_audio(pcm_16k: bytes) -> None`
  - `async recv_audio() -> bytes | None` — returns next PCM 24kHz frame or None
  - `async get_tool_call() -> dict | None` — returns pending tool call or None
  - `async send_tool_result(name: str, result: dict) -> None`
  - `async close() -> None`
  - `collected_info: dict` — populated when `collect_caller_info` tool fires

- [ ] **Step 1: Write failing tests**

```python
# tests/test_gemini_bridge.py
@pytest.mark.asyncio
async def test_bridge_connect_and_close(mock_genai):
    bridge = GeminiLiveBridge(api_key="key", persona_prompt="You are...",
                               tools_config=GEMINI_TOOLS)
    await bridge.connect()
    assert bridge._session is not None
    await bridge.close()

@pytest.mark.asyncio
async def test_send_audio_calls_session(mock_genai):
    bridge = GeminiLiveBridge(api_key="key", persona_prompt=".", tools_config=[])
    await bridge.connect()
    await bridge.send_audio(b"\x00" * 640)  # 20ms at 16kHz
    mock_genai.session.send.assert_called_once()

@pytest.mark.asyncio
async def test_tool_call_collect_info_populates_collected_info(mock_genai_with_tool_call):
    bridge = GeminiLiveBridge(api_key="key", persona_prompt=".", tools_config=GEMINI_TOOLS)
    await bridge.connect()
    tool = await bridge.get_tool_call()
    assert tool["name"] == "collect_caller_info"
    # Simulate sending result
    await bridge.send_tool_result("collect_caller_info", {"success": True})
    assert bridge.collected_info["caller_name"] == "John Doe"
```

- [ ] **Step 2: Run tests — expect FAIL**

```bash
pytest tests/test_gemini_bridge.py -v
```

- [ ] **Step 3: Implement `telephony/gemini_audio_bridge.py`**

```python
GEMINI_TOOLS = [
    {"name": "collect_caller_info", ...},  # from spec §6.5
    {"name": "request_warm_transfer", ...},
    {"name": "leave_voicemail_note", ...},
]

class GeminiLiveBridge:
    def __init__(self, api_key: str, persona_prompt: str, tools_config: list):
        ...
    async def connect(self) -> None:
        # client = genai.Client(api_key=self.api_key)
        # self._session = await client.aio.live.connect(
        #     model="gemini-2.0-flash-live-001",
        #     config=LiveConnectConfig(system_instruction=self.persona_prompt, tools=...)
        # ).__aenter__()
        ...
    async def send_audio(self, pcm_16k: bytes) -> None: ...
    async def recv_audio(self) -> bytes | None: ...
    async def get_tool_call(self) -> dict | None: ...
    async def send_tool_result(self, name: str, result: dict) -> None: ...
    async def close(self) -> None: ...
```

Maintain an internal `asyncio.Queue` for incoming audio frames and tool calls from the Gemini response stream. Background reader task processes `session.receive()` and dispatches to the appropriate queue.

- [ ] **Step 4: Run tests — expect PASS**

```bash
pytest tests/test_gemini_bridge.py -v
```

- [ ] **Step 5: Commit**

```bash
git add telephony/gemini_audio_bridge.py tests/test_gemini_bridge.py
git commit -m "feat: GeminiLiveBridge — bidirectional audio WebSocket wrapper"
```

---

### Task 10: EAGI Bridge + Audio Resampling

**Files:**
- Create: `telephony/eagi_bridge.py`
- Create: `tests/test_eagi_bridge.py`

**Interfaces:**
- Consumes: `GeminiLiveBridge` from `telephony.gemini_audio_bridge`; `execute_warm_transfer` from `telephony.warm_transfer`
- Produces: `resample_8k_to_16k(pcm: bytes) -> bytes` — uses `audioop.ratecv`
- Produces: `resample_24k_to_8k(pcm: bytes) -> bytes` — uses `audioop.ratecv`
- Produces: `parse_agi_env(lines: list[str]) -> dict` — parses EAGI header lines into key/value dict
- Produces: `async run_bridge(agi_env: dict, config: dict) -> CallRecord` — main bridge coroutine

- [ ] **Step 1: Write failing tests**

```python
# tests/test_eagi_bridge.py
def test_resample_8k_to_16k_doubles_length():
    pcm_8k = bytes(320)  # 20ms frame at 8kHz 16-bit
    pcm_16k = resample_8k_to_16k(pcm_8k)
    assert len(pcm_16k) == 640  # doubles for 16kHz

def test_resample_24k_to_8k_reduces_length():
    pcm_24k = bytes(960)  # 20ms frame at 24kHz 16-bit
    pcm_8k = resample_24k_to_8k(pcm_24k)
    assert len(pcm_8k) == 320

def test_parse_agi_env():
    lines = [
        "agi_network: yes",
        "agi_caller_id: +15551234567",
        "agi_arg_1: 42",
        "",
    ]
    env = parse_agi_env(lines)
    assert env["agi_caller_id"] == "+15551234567"
    assert env["agi_arg_1"] == "42"

def test_resample_preserves_silence():
    silence_8k = b"\x00" * 320
    out = resample_8k_to_16k(silence_8k)
    assert all(b == 0 for b in out)
```

- [ ] **Step 2: Run tests — expect FAIL**

```bash
pytest tests/test_eagi_bridge.py -v
```

- [ ] **Step 3: Implement resampling and parsing in `telephony/eagi_bridge.py`**

`resample_8k_to_16k`: `audioop.ratecv(pcm, 2, 1, 8000, 16000, None)[0]`. `resample_24k_to_8k`: `audioop.ratecv(pcm, 2, 1, 24000, 8000, None)[0]`. `parse_agi_env`: read lines until empty line; split on `: ` (first colon only); return dict.

- [ ] **Step 4: Implement `async run_bridge(agi_env, config)`**

```python
async def run_bridge(agi_env: dict, config: dict) -> dict:
    # 1. Create GeminiLiveBridge with config["ai_persona_prompt"]
    # 2. await bridge.connect()
    # 3. gathered_info = {}; transcripts = []; started_at = datetime.utcnow()
    # 4. asyncio.gather(read_from_asterisk, write_to_asterisk, handle_events)
    #    read_from_asterisk: sys.stdin.buffer.read(320) → resample 8k→16k → bridge.send_audio()
    #    write_to_asterisk: bridge.recv_audio() → resample 24k→8k → sys.stdout.buffer.write()
    #    handle_events: bridge.get_tool_call() → dispatch to collect_info / transfer / voicemail
    # 5. On hangup (stdin EOF): await bridge.close()
    # 6. return {caller_id, duration_seconds, transcripts, gathered_info, disposition}
```

- [ ] **Step 5: Implement `__main__` block**

Read AGI headers from stdin, fetch config from `http://127.0.0.1:8000/internal/config/{tenant_id}` (tenant_id from `agi_env["agi_arg_1"]`), call `asyncio.run(run_bridge(...))`, POST result to `/internal/calls/ingest`.

- [ ] **Step 6: Run tests — expect PASS**

```bash
pytest tests/test_eagi_bridge.py -v
```

- [ ] **Step 7: Commit**

```bash
git add telephony/eagi_bridge.py tests/test_eagi_bridge.py
git commit -m "feat: EAGI bridge — audio resampling, AGI env parser, bridge main loop"
```

---

### Task 11: Warm Transfer + AMI Listener

**Files:**
- Create: `telephony/warm_transfer.py`
- Create: `telephony/ami_listener.py`
- Create: `backend/services/ami_service.py`
- Create: `tests/test_warm_transfer.py`

**Interfaces:**
- Consumes: `asterisk_ami` library; `decrypt_ami_password` from `backend.services.call_service`
- Produces: `execute_warm_transfer(host, port, ami_user, ami_pass, caller_channel, target_ext, whisper_text) -> bool`
- Produces: `AmiConnection` async context manager in `backend.services.ami_service`

- [ ] **Step 1: Write failing tests**

```python
# tests/test_warm_transfer.py
@pytest.mark.asyncio
async def test_warm_transfer_sends_originate(mock_ami):
    result = await execute_warm_transfer(
        host="127.0.0.1", port=5038, ami_user="admin", ami_pass="pass",
        caller_channel="SIP/100-00000001",
        target_ext="1001",
        whisper_text="AI Receptionist: John Doe from Acme regarding billing")
    assert result is True
    mock_ami.send_action.assert_any_call(
        {"Action": "Originate", "Channel": "SIP/1001", ...})

@pytest.mark.asyncio
async def test_warm_transfer_returns_false_on_ami_error(mock_ami_error):
    result = await execute_warm_transfer(
        host="127.0.0.1", port=5038, ami_user="u", ami_pass="p",
        caller_channel="SIP/100-00000001", target_ext="1001",
        whisper_text="test")
    assert result is False
```

- [ ] **Step 2: Run tests — expect FAIL**

```bash
pytest tests/test_warm_transfer.py -v
```

- [ ] **Step 3: Implement `telephony/warm_transfer.py`**

`execute_warm_transfer`: connects via `asterisk_ami.AMIClient`, sends `Originate` action with `Channel=SIP/{target_ext}`, `Application=AGI`, `Data=eagi_bridge.py` (or use `Bridge` action after originate answers — implement the whisper by setting `CHANNEL(musicclass)` or a custom AGI that plays TTS). On success, send `Bridge` action joining `caller_channel` and the new channel. Returns `True` on success, `False` on `AMICommandFailure` or connection error (log the error, do not raise).

- [ ] **Step 4: Implement `backend/services/ami_service.py`**

`AmiConnection` async context manager: `__aenter__` connects to AMI using credentials from `Tenant`, `__aexit__` logs off. Used by `ami_listener.py` for persistent event monitoring.

- [ ] **Step 5: Implement `telephony/ami_listener.py`**

Main loop: for each active tenant in DB, connect to its AMI. Listen for `Hangup` and `AgentCalled` events. On `Hangup` for a tracked channel, update `active_calls_store` via `httpx.post("/internal/calls/update-state")` or directly via shared memory (since same process is not guaranteed — use HTTP). Reconnect with exponential backoff on disconnect.

- [ ] **Step 6: Run tests — expect PASS**

```bash
pytest tests/test_warm_transfer.py -v
```

- [ ] **Step 7: Commit**

```bash
git add telephony/warm_transfer.py telephony/ami_listener.py backend/services/ami_service.py tests/
git commit -m "feat: warm transfer via AMI + persistent AMI event listener daemon"
```

---

### Task 12: Asterisk Config Examples + Boot Scripts + README

**Files:**
- Create: `asterisk/extensions.conf.example`
- Create: `asterisk/sip.conf.example`
- Create: `scripts/run.sh`
- Create: `scripts/run.ps1`
- Create: `README.md`

**Interfaces:**
- No code interfaces — documentation and configuration

- [ ] **Step 1: Create `asterisk/extensions.conf.example`**

```ini
; Asterisk Dialplan for NextGen Receptionist
; Copy relevant sections to /etc/asterisk/extensions.conf

[ai-receptionist]
; Tenant ID 1 — map to your inbound DID or trunk
exten => _X.,1,NoOp(Inbound call from ${CALLERID(num)})
 same => n,Answer()
 same => n,Set(TENANT_ID=1)
 same => n,EAGI(eagi_bridge.py,${TENANT_ID})
 same => n,Hangup()
```

Include AGI directory configuration, timeout settings, and DTMF mode (`rfc2833`).

- [ ] **Step 2: Create `asterisk/sip.conf.example`**

Provide peer config for both Grandstream UCM series and Yeastar S100:
- `type=peer`, `host=<pbx_ip>`, `username=`, `secret=`, `context=ai-receptionist`
- `allow=ulaw` (required for slin passthrough without transcoding)
- `qualify=yes`, `nat=force_rport,comedia`

- [ ] **Step 3: Create `scripts/run.sh`**

```bash
#!/bin/bash
set -e
. .venv/bin/activate
python scripts/seed_db.py
uvicorn backend.main:app --host 127.0.0.1 --port 8000 &
UVICORN_PID=$!
python telephony/ami_listener.py &
AMI_PID=$!
echo "NextGen Receptionist started. Uvicorn PID: $UVICORN_PID, AMI Listener PID: $AMI_PID"
wait
```

- [ ] **Step 4: Create `scripts/run.ps1`**

PowerShell equivalent: activate `.venv\Scripts\Activate.ps1`, run seed script, start both processes, display PIDs.

- [ ] **Step 5: Create `README.md`**

Sections:
1. **Overview** — what this project is
2. **Architecture** — copy diagram from spec
3. **Prerequisites** — Python 3.11+, Asterisk 20 LTS, Google Cloud account for Gemini API
4. **Quick Start** — 8 numbered steps: clone → venv → pip install → copy .env → generate keys (include `python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"` for DB_ENCRYPT_KEY) → configure Asterisk → seed DB → run
5. **Asterisk Setup** — link to `asterisk/` examples, explain agidir, codec config
6. **Environment Variables** — table of all vars with descriptions
7. **Roles** — table of super_admin/admin/viewer permissions
8. **Production Checklist** — HTTPS (Nginx), bind to 127.0.0.1, set ENVIRONMENT=production, rotate secrets
9. **Running Tests** — `pytest tests/ -v`

- [ ] **Step 6: Verify full test suite passes**

```bash
pytest tests/ -v --tb=short
```
Expected: all tests PASS

- [ ] **Step 7: Final commit**

```bash
git add asterisk/ scripts/ README.md
git commit -m "feat: Asterisk config examples, boot scripts, README with full setup guide"
```

---

## Summary: Task Execution Order

Tasks 1–5 must run in order (scaffold → models → auth service → app core → schemas).
Tasks 6–8 can run after Task 5 and are largely independent of each other.
Tasks 9–11 (telephony) can run in parallel with Tasks 6–8, requiring only Task 2 (models).
Task 12 runs last.

```
Task 1 → Task 2 → Task 3 → Task 4 → Task 5
                                       ├── Task 6 (Admin API)
                                       ├── Task 7 (Call Logs + Internal)
                                       └── Task 8 (Dashboard)
         Task 2 → Task 9 (Gemini bridge)
                → Task 10 (EAGI bridge)  ← needs Task 9
                → Task 11 (Warm transfer + AMI listener)
All complete → Task 12 (Config + README)
```
