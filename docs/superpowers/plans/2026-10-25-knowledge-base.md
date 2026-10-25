# Knowledge Base Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Each organisation can feed its receptionist with documents, URL links and notes; the receptionist answers callers from that material through a `search_knowledge` tool; unanswered questions are collected; admins manage it all on Settings → Knowledge.

**Architecture:** A `backend/services/knowledge/` package: `extract` (PDF/Word → page texts), `crawl` (a URL and the pages beneath it → page texts), `index` (chunk, embed with Gemini, store; cosine search with notes first), `questions` (redact, record, group), `ask` (phrase an answer from passages with the summary model). Four tables under the organisation. An admin router `/api/knowledge`; two internal additions (`has_knowledge` in the telephony config, `GET /internal/knowledge/{tenant_id}/search`); unanswered questions ride in the existing call ingest payload. Telephony gains the tool, gated on `has_knowledge`. The frontend adds a lazy Knowledge page under the Organisation settings group.

**Tech Stack:** FastAPI + SQLAlchemy 2 + SQLite; `pypdf`, `python-docx`, `python-multipart` (new); `httpx` + stdlib `html.parser` for crawling; `google-genai` `embed_content` (model `gemini-embedding-001`) and the existing summary model; numpy cosine; React 19 + TanStack Query; pytest / vitest + MSW.

**Spec:** `docs/superpowers/specs/2026-10-25-knowledge-base-design.md` (mockup https://claude.ai/artifact/YA5ujv1yKqEdLUEMELj7dk).

## Global Constraints

- Scoping in the API: admins act on `user.tenant_id`; super admins pass `tenant_id`; viewers get 403 on every `/api/knowledge` route. Internal routes keep `verify_internal`.
- Limits (spec): documents ≤ 20 MB, `.pdf`/`.docx` only, 50 per organisation; 10 URL links per organisation, 200 pages per link, 20 s and 2 MB per page, same origin and path under the link's path, `robots.txt` honoured, HTML only; notes ≤ 1,000 characters, 100 per organisation; Ask Keevah 10/minute per user.
- Chunk text and note text encrypted at rest (`EncryptedText`); uploaded files encrypted with `backend/services/crypto.encrypt_value`-style Fernet (bytes) under `settings.knowledge_dir` (default `data/knowledge`), never served.
- Caller details never reach `knowledge_questions`: redact runs of 4+ digits, email addresses and phone shapes before storing; the tool description tells the model to omit them.
- No network in tests: the embedder, the page fetcher and the answer generator are injectable and faked.
- Audit actions: `knowledge.document_added`, `document_removed`, `link_added`, `link_updated`, `link_removed`, `note_added`, `note_edited`, `note_removed`, `question_dismissed` — details carry the title or URL only.
- British spelling; `DESIGN.md` for the page; oxlint baseline 12; initial JS < 200 KB (the page is a lazy route); `uvx ruff check` clean on changed files. Never touch `backend/routers/agent_office.py` or the agent_office lines in `backend/main.py`. Commits end with `Co-Authored-By: Claude Fable 5.1 <noreply@anthropic.com>`.

## Review Focus

- **A URL link to `acme.ae/products` must never read `acme.ae/about` or `cdn.acme.ae`**, and a page that redirects off-scope is skipped. Tested in Task 3.
- **A PDF whose pages are all images** indexes nothing, is marked `failed` with "Couldn't read any page (images only)", and never makes the receptionist claim knowledge. Tested in Tasks 1 and 2.
- **A caller's question containing a phone number or order number** is stored redacted ("is order … shipped?"). Tested in Task 5.
- **Two admins of different organisations** can never list, search or delete each other's sources (404, not 403, on another organisation's id). Tested in Task 4.
- **An organisation whose only sources are still `reading`** has `has_knowledge == False` until one is `ready`/`partial`, so the receptionist doesn't offer a lookup that can't answer. Tested in Task 5.

---

### Task 1: Tables, storage and text extraction (backend)

**Files:**
- Create: `backend/models/knowledge.py` (`KnowledgeSource`, `KnowledgePage`, `KnowledgeChunk`, `KnowledgeQuestion`), `backend/services/knowledge/__init__.py`, `backend/services/knowledge/extract.py`, `backend/services/knowledge/storage.py`
- Modify: `backend/models/__init__.py`, `backend/config.py` (`knowledge_dir: str = "data/knowledge"`, `gemini_embedding_model: str = "gemini-embedding-001"`), `requirements.txt` (`pypdf>=5`, `python-docx>=1.1`, `python-multipart>=0.0.12`), `.env.example` (the two settings, commented)
- Test: `tests/test_knowledge_extract.py`

**Interfaces:**
- Produces models: `KnowledgeSource(id, tenant_id FK cascade, kind: str in {"document","link","note"}, title: str, url: str|None, file_name: str|None, bytes: int, status: str in {"ready","reading","failed","partial"}, status_detail: str|None, pages_read: int, pages_skipped: int, note_text: EncryptedText|None, added_by_user_id: int|None, created_at, updated_at, read_at: datetime|None)`; `KnowledgePage(id, source_id FK cascade, tenant_id, locator: str (URL or "page N"), title: str|None, status: str in {"read","skipped","failed"}, reason: str|None)`; `KnowledgeChunk(id, source_id FK cascade, tenant_id index, ordinal: int, text: EncryptedText, locator: str, embedding: bytes|None, embedding_model: str|None)`; `KnowledgeQuestion(id, tenant_id FK cascade, normalised_text, display_text, times_asked: int, first_asked_at, last_asked_at, last_outcome: str|None, dismissed_at, answered_by_source_id FK SET NULL)`, unique `(tenant_id, normalised_text)`.
- `extract.extract_pages(data: bytes, file_name: str) -> list[PageText]` where `PageText = (number: int, text: str)`; text-less pages give `text == ""`; unsupported extension raises `UnsupportedFile`.
- `storage.save(tenant_id: int, source_id: int, file_name: str, data: bytes) -> Path` (Fernet-encrypted), `storage.load(path) -> bytes`, `storage.delete(path) -> None`, root `settings.knowledge_dir`.

- [ ] **Step 1: Write the failing tests** (build fixtures in the test with `pypdf.PdfWriter` — one text page via `add_blank_page` + a text annotation is unreliable, so write a minimal PDF by hand with a content stream `BT /F1 12 Tf (Stainless steel option) Tj ET` — and `python-docx` `Document().add_paragraph("Warranty is two years")`):

```python
def test_pdf_pages_come_out_in_order_with_blank_image_pages_empty(): ...   # pages [(1,"Stainless steel option"), (2,"")]
def test_docx_paragraphs_join_into_one_page(): ...                          # [(1,"Warranty is two years")]
def test_unsupported_extension_is_refused():                                 # .xlsx -> UnsupportedFile
def test_files_are_stored_encrypted_and_round_trip(tmp_path, monkeypatch): # bytes on disk != plaintext; load() == original; delete() removes
def test_models_cascade_from_the_organisation(db):                           # deleting a tenant removes its sources, chunks, pages, questions
```

- [ ] **Step 2: Run** `.venv/bin/python -m pytest tests/test_knowledge_extract.py -q`. Expected: ImportError / failures.
- [ ] **Step 3: Implement** (install the three packages into `.venv` first: `.venv/bin/pip install pypdf python-docx python-multipart`). PDF via `pypdf.PdfReader(BytesIO(data)).pages[i].extract_text()`; DOCX via `docx.Document(BytesIO(data))` paragraphs + table cells joined with newlines.
- [ ] **Step 4: Run** the test file, then the full backend suite; `uvx ruff check` on new files. Expected: green, clean.
- [ ] **Step 5: Commit** `feat: knowledge base tables, encrypted file storage and text extraction`.

---

### Task 2: Chunking, embeddings, indexing and search (backend)

**Files:**
- Create: `backend/services/knowledge/index.py`
- Test: `tests/test_knowledge_index.py`

**Interfaces:**
- Consumes: Task 1 models and `extract`.
- Produces: `Embedder = Callable[[list[str]], Awaitable[list[list[float]]]]`; `gemini_embedder(api_key: str, model: str) -> Embedder` (uses `genai.Client(...).aio.models.embed_content(model=model, contents=texts)` → `[e.values for e in response.embeddings]`); `chunk_text(text: str, *, target_words: int = 400, overlap_words: int = 40) -> list[str]`; `async index_source(db, source_id: int, embedder: Embedder, *, pages: list[PageText] | None = None) -> None` — writes chunks (+ `KnowledgePage` rows for documents), sets `status` to `ready`, `partial` (some pages had no text; `status_detail` "Couldn't read page 7 (an image)" / "Couldn't read pages 3, 7 (images)"), or `failed` ("Couldn't read any page (images only)"), and `read_at`; notes index as one chunk; a failure leaves no half-indexed chunks (delete existing chunks for the source first, write inside one transaction). `async search(db, tenant_id: int, question: str, embedder: Embedder, *, k: int = 5, floor: float = 0.35) -> list[Passage]` where `Passage = (text, source_id, source_title, kind, locator, score)` — notes above the floor first (by score), then others; nothing below the floor; only chunks whose `embedding_model == settings.gemini_embedding_model`. `has_knowledge(db, tenant_id) -> bool` (any source `ready` or `partial`). `run_in_background(coro)` — `asyncio.create_task` with exception logging (used by Task 4).

- [ ] **Step 1: Write the failing tests** with a fake embedder (`async def fake(texts): return [bag_of_words_vector(t) for t in texts]`, a fixed 64-dim hashing of words so similar texts score higher):

```python
def test_chunks_respect_target_and_overlap():                 # 1,000 words -> 3 chunks, consecutive ones share ~40 words
async def test_indexing_a_document_writes_chunks_and_pages(db): # status ready, pages_read 2, chunks have locator "page 1"
async def test_image_only_pages_are_reported(db):             # [(1,"text"),(2,"")] -> partial, detail "Couldn't read page 2 (an image)"
async def test_all_images_is_failed_with_no_chunks(db):       # -> failed, "Couldn't read any page (images only)", 0 chunks
async def test_search_returns_notes_first_then_best_matches(db): # a note + two doc chunks about "stainless"; results[0].kind == "note"
async def test_search_returns_nothing_below_the_floor(db):    # question about "parking" against chunks about steel -> []
async def test_search_never_crosses_organisations(db):        # other tenant's chunks never returned
async def test_has_knowledge_needs_a_ready_source(db):        # only "reading" -> False; one "partial" -> True
async def test_a_failed_reindex_keeps_no_chunks(db):          # embedder raises -> status failed, 0 chunks, old chunks gone
```

- [ ] **Step 2: Run** the file. Expected: ImportError.
- [ ] **Step 3: Implement.** Cosine with numpy over the organisation's chunk embeddings (`np.frombuffer(emb, dtype=np.float32)`), embeddings stored as float32 bytes with `embedding_model` set.
- [ ] **Step 4: Run** the file, the full suite, ruff. Expected: green, clean.
- [ ] **Step 5: Commit** `feat: knowledge indexing and search`.

---

### Task 3: Reading a URL link (backend)

**Files:**
- Create: `backend/services/knowledge/crawl.py`
- Test: `tests/test_knowledge_crawl.py` (fixture HTML pages served by a fake fetcher dict `{url: (status, content_type, body)}`)

**Interfaces:**
- Produces: `Fetcher = Callable[[str], Awaitable[FetchResult]]` with `FetchResult(status: int, content_type: str, body: bytes, final_url: str)`; `httpx_fetcher(timeout=20.0, max_bytes=2_000_000) -> Fetcher`; `async crawl(start_url: str, fetcher: Fetcher, *, max_pages: int = 200, on_progress: Callable[[int, int], None] | None = None) -> CrawlResult` where `CrawlResult(pages: list[CrawledPage], skipped: list[(url, reason)])` and `CrawledPage(url, title, text)`; `in_scope(start_url, candidate) -> bool` (same scheme+host, path starts with the start path's directory: `acme.ae/products` covers `/products` and `/products/...`); `robots_allows(robots_txt: str, url: str) -> bool` (stdlib `urllib.robotparser`); `html_to_text(html: str) -> (title, text)` dropping `script`, `style`, `nav`, `header`, `footer`, `aside`, `form`, elements with `aria-hidden="true"`, and `cookie`/`consent` ids/classes; `a[rel~=nofollow]` links not followed.

- [ ] **Step 1: Write the failing tests**:

```python
async def test_reads_the_start_page_and_pages_beneath_it():         # /products, /products/x200 read; /about, cdn.acme.ae skipped with reason "outside the link"
async def test_respects_robots_txt():                                 # Disallow: /products/private -> skipped "robots.txt"
async def test_stops_at_the_page_cap_breadth_first():                 # max_pages=3 with 10 linked pages -> 3 read
async def test_pdf_links_are_counted_as_skipped():                    # content-type application/pdf -> skipped "PDF link"
async def test_redirect_off_scope_is_skipped():                       # final_url on another host -> skipped
async def test_boilerplate_is_dropped():                              # nav/footer/cookie banner text absent; main text present; title taken from <title>
async def test_unreachable_start_page_raises_a_plain_error():        # status 503 -> CrawlError("Couldn't reach it")
```

- [ ] **Step 2: Run.** Expected: ImportError.
- [ ] **Step 3: Implement** (breadth-first queue, visited set on normalised URLs without fragments, `on_progress(read, discovered)` after each page).
- [ ] **Step 4: Run** the file, the full suite, ruff. Expected: green.
- [ ] **Step 5: Commit** `feat: read a URL link and the pages beneath it`.

---

### Task 4: The Knowledge API (backend)

**Files:**
- Create: `backend/routers/knowledge.py`, `backend/schemas/knowledge.py`, `backend/services/knowledge/questions.py`, `backend/services/knowledge/ask.py`
- Modify: `backend/main.py` (include the router — add the single line only; do not touch the agent_office lines), `frontend/src/features/audit/describe.ts` (nine labels, e.g. `"knowledge.note_added": "Added a knowledge note"`)
- Test: `tests/test_knowledge_api.py`

**Interfaces:**
- Consumes: Tasks 1–3.
- `questions.redact(text: str) -> str` (4+ digit runs, emails, phone shapes → "…"); `questions.normalise(text) -> str` (lower-case, punctuation stripped, whitespace collapsed); `questions.record(db, tenant_id, text, outcome) -> KnowledgeQuestion` (upsert on normalised text: `times_asked += 1`, `last_asked_at`, `last_outcome`, clears `dismissed_at` and `answered_by_source_id`); `questions.open_questions(db, tenant_id, days=30) -> list[KnowledgeQuestion]`.
- `ask.Answerer = Callable[[str, list[Passage]], Awaitable[str]]`; `ask.gemini_answerer(api_key, model) -> Answerer` (summary model via `generate_content`, instruction: answer in one or two sentences from the passages only, else say you couldn't find it); `async ask.answer(db, tenant_id, question, embedder, answerer) -> AskResult(answer: str, sources: list[Passage], found: bool, ms: int)`.
- Routes (all `require_role(ADMIN_ROLES)`, `tenant_id` query for super admins, 404 for another organisation's ids):
  - `GET /api/knowledge` → `KnowledgeOut{ summary: {documents, pages, links, notes, last_change_at}, sources: [SourceOut], notes: [NoteOut], questions: [QuestionOut], has_knowledge }`.
  - `POST /api/knowledge/documents` (multipart `file`) → 201 `SourceOut` with status `reading`; indexing via `run_in_background`; 413 over 20 MB; 415 wrong type; 409 "This organisation already has 50 documents".
  - `DELETE /api/knowledge/sources/{id}` → 204 (file deleted too).
  - `GET /api/knowledge/sources/{id}/pages` → `[PageOut]`.
  - `POST /api/knowledge/links` `{url}` → 201 `SourceOut` (`reading`), crawl + index in the background with `on_progress` updating `pages_read`/`status_detail` "Reading… 3 of about 6 pages"; 409 at 10 links; 422 for a non-http(s) URL.
  - `POST /api/knowledge/links/{id}/update` → 202 (re-reads; replaces chunks and pages when done).
  - `POST /api/knowledge/notes` `{text, question_id?}` → 201 `NoteOut`; indexes synchronously (one chunk); with `question_id`, sets `answered_by_source_id`. `PUT /api/knowledge/notes/{id}` `{text}`; `DELETE` → 204. 409 at 100 notes; 422 over 1,000 characters.
  - `POST /api/knowledge/questions/{id}/dismiss` → 204.
  - `POST /api/knowledge/ask` `{question}` → `AskOut{answer, sources: [{title, locator, kind}], found, ms}`, `@limiter.limit("10/minute")`.
- The router takes its embedder/answerer from a small module-level provider (`knowledge.providers.embedder()` / `.answerer()`) that tests override with `monkeypatch`.

- [ ] **Step 1: Write the failing tests** (fake embedder/answerer/fetcher via monkeypatch; multipart upload with `files={"file": ("cat.pdf", data, "application/pdf")}`; `H = {"X-CSRF-Token": "test-csrf-token"}`):

```python
def test_admin_uploads_a_document_and_sees_it_ready(admin_client, db, tenant): ...     # 201 reading -> after draining background tasks: ready, pages 1
def test_too_large_wrong_type_and_too_many_documents_are_refused(admin_client, ...): # 413 / 415 / 409
def test_viewers_are_refused(viewer_client): ...                                    # 403 on GET
def test_another_organisations_source_is_not_found(admin_client, db): ...          # DELETE other's id -> 404, source remains
def test_super_admin_scopes_with_tenant_id(super_admin_client, db, tenant, other): ...
def test_adding_a_link_reads_it_in_the_background(admin_client, ...): ...           # fake fetcher; pages_read 2; status ready
def test_notes_are_indexed_at_once_and_can_answer_a_question(admin_client, ...):   # POST note with question_id -> question hidden; GET shows note; ask finds it
def test_dismiss_hides_a_question_until_it_is_asked_again(admin_client, db, tenant): ...
def test_ask_says_when_nothing_matches(admin_client, ...):                          # found False
def test_every_change_is_audited(admin_client, db, tenant): ...                     # the nine actions appear with title/url only
```

- [ ] **Step 2: Run.** Expected: 404s / ImportError.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** the file, the full suite, ruff; `cd frontend && npx vitest run src/features/audit`. Expected: green.
- [ ] **Step 5: Commit** `feat: knowledge API: documents, URL links, notes, questions, ask`.

---

### Task 5: The receptionist's `search_knowledge` tool (backend + telephony)

**Files:**
- Modify: `backend/schemas/internal.py` (`TelephonyConfig.has_knowledge: bool = False`), `backend/routers/internal.py` (set it; add `GET /internal/knowledge/{tenant_id}/search?q=` → `{passages: [{text, source, locator, kind}]}`), `backend/schemas/call_log.py` (`CallLogIngest.unanswered_questions: list[ShortText] = []`, max 20), `backend/services/call_service.py` (`ingest_call` records each via `questions.record(db, tenant_id, q, outcome=disposition)` before commit; redaction inside `record`), `telephony/backend_client.py` (`search_knowledge(tenant_id, question) -> list[dict]`, 3 s timeout, `[]` on error), `telephony/gemini_audio_bridge.py` (`build_tools(departments, *, knowledge: bool = False)` adds the tool; `build_system_instruction(..., knowledge: bool = False, sales_department: str | None = None)` adds the paragraph), `telephony/server.py` (pass the flag; `sales_department = next((d for d in departments if "sales" in d.lower()), None)`), `telephony/call_session.py` (handler `_on_search_knowledge`; keeps `self.unanswered: list[str]`; adds `unanswered_questions` to the ingest payload)
- Test: `tests/test_knowledge_tool.py`, additions to `tests/test_internal_router.py`, `tests/test_gemini_bridge.py`, `tests/test_call_session.py`

**Interfaces:**
- Consumes: Task 2 `search`, `has_knowledge`; Task 4 `questions.record`.
- Tool declaration: `search_knowledge(question: string)` — description: "Look up the organisation's own information (products, services, prices, policies, hours). Tell the caller you're checking first. Pass the question only, without the caller's name, numbers or references." Result: `{"passages": [...], "guidance": "Answer in one or two sentences from these passages only."}` or `{"passages": [], "guidance": "You don't have this information. Say so plainly. If it concerns sales, offer to put the caller through to Sales (or take a message outside opening hours)."}`.
- Instruction paragraph (only when `knowledge`): "- When a caller asks about {tenant_name}'s products, services, prices, policies or opening times, say you'll check and call `search_knowledge` with the question. Answer only from what it returns, in one or two sentences; never read a whole document aloud. If it returns nothing useful, say you don't have that information; for anything to do with sales, offer to put them through to {sales_department or 'a colleague'}" (+ "— outside opening hours, offer to take a message" is already covered by the existing rules). When there is no sales department and no fallback extension: "offer to take a message".

- [ ] **Step 1: Write the failing tests**:

```python
# tests/test_gemini_bridge.py
def test_search_tool_is_declared_only_with_knowledge(): ...        # build_tools({}, knowledge=False) lacks it; True has it with the exact description
def test_instruction_mentions_sales_department_or_a_colleague(): ...
# tests/test_call_session.py (FakeBridge/FakeBackend harness)
async def test_search_tool_returns_passages_and_guidance(): ...     # FakeBackend.search returns one passage -> tool result has it
async def test_unanswered_questions_ride_in_the_ingest_payload(): ...# empty search -> payload["unanswered_questions"] == ["does the x-200 ship to oman"]
# tests/test_internal_router.py
def test_config_reports_has_knowledge(client, db, tenant): ...      # False; add a ready source -> True; only "reading" -> False
def test_internal_search_is_scoped_and_guarded(client, db, tenant, other): ... # secret required; other's chunks never returned
# tests/test_knowledge_tool.py
def test_ingest_records_unanswered_questions_redacted(client, db, tenant): ... # "is order 4471 shipped for +971 50 412 8890" -> display "is order … shipped for …", times_asked 1, last_outcome "transferred"
def test_asking_again_increments_and_reopens(client, db, tenant): ...
```

- [ ] **Step 2: Run** the four files. Expected: failures on missing args/fields/routes.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** the four files, the full suite, ruff. Expected: green.
- [ ] **Step 5: Commit** `feat: the receptionist looks things up in the knowledge base`.

---

### Task 6: Settings → Knowledge page (frontend UI)

**Files:**
- Create: `frontend/src/features/knowledge/api.ts`, `KnowledgePage.tsx`, `AskKeevah.tsx`, `Documents.tsx`, `UrlLinks.tsx`, `Notes.tsx`, `CouldntAnswer.tsx`, `KnowledgePage.test.tsx`
- Modify: `frontend/src/lib/api.ts` (`api.upload<T>(path, file: File, field = "file")` — FormData, no JSON content type, CSRF header), `frontend/src/router.tsx` (`settings/knowledge` lazy route under `ADMIN_ROLES`), `frontend/src/features/settings/SettingsLayout.tsx` (Organisation group: `{ path: "/settings/knowledge", label: "Knowledge", scoped: true }` between Reception settings and Users), `frontend/src/types/api.ts` (types mirroring Task 4's `*Out` schemas)

**Interfaces:**
- Consumes: Task 4 routes. The page reads `tenant_id` from the URL like `UsersPage` (`parseTenantId(params.get("tenant_id"))` for super admins) and passes it on every call.
- Produces the page per the spec's "The Knowledge page" section and the mockup: header sentence; Ask Keevah (form, answer card with source and "answered in 1.4 s"; "I couldn't find that in {org}'s knowledge. A caller asking this would be offered Sales."); Documents table (board head; status dot + word; "Upload a document" `<input type="file" accept=".pdf,.docx">`; Remove with the confirm dialog); URL links list (Add a URL link, Update, Remove, "See the pages" opens a sheet listing pages with reasons); Notes (Add/Edit/Remove in place; counter "1,000 characters"); Couldn't answer (Answer with a note → opens the note form prefilled with `question_id` and the question shown above; Dismiss); "How {receptionist} uses this". Polls `GET /api/knowledge` every 3 s while any source is `reading`, else every 60 s.

- [ ] **Step 1: Write the failing tests** (MSW): `an admin sees the summary, documents, links, notes and questions`; `uploading a document posts multipart and shows Reading… then Ready` (handler flips status on the second GET); `a bad file type shows the API's message`; `adding a URL link and updating it`; `answering a question with a note hides it and posts question_id`; `asking Keevah shows the answer and its source`; `a viewer never sees Knowledge in the settings menu`; `a super admin's calls carry tenant_id`.
- [ ] **Step 2: Run.** Expected: failures.
- [ ] **Step 3: Implement** within `DESIGN.md` (plain words; dot + word; board heads; hairline cards; British spelling).
- [ ] **Step 4: Run** `npx vitest run`, `npx tsc -b --noEmit`, `npm run lint` (12), `npm run build` (< 200 KB; the page is its own chunk). Expected: green.
- [ ] **Step 5: Commit** `feat: Settings → Knowledge page`.

---

### Task 7: Docs, deployment notes and a rebuild

**Files:**
- Modify: `README.md` (a "Knowledge base" section under the dashboard one; Roles table rows; Configuration table rows for `KNOWLEDGE_DIR`, `GEMINI_EMBEDDING_MODEL`; the systemd note that `data/knowledge` must be writable and backed up), `CHANGELOG.md`, `docs/admin-and-settings.md` (inventory rows, permission rows, a "Fourth round" note listing the files), `DESIGN.md` (Knowledge page: status words for sources, the pages sheet), `.env.example`
- Verify: full backend and frontend suites; `npm run build` (dist rebuilt).

- [ ] **Step 1: Write** the docs.
- [ ] **Step 2: Run** `.venv/bin/python -m pytest -q`; `cd frontend && npx vitest run && npx tsc -b --noEmit && npm run lint && npm run build`. Expected: all green; dist rebuilt.
- [ ] **Step 3: Commit** `docs: the knowledge base`.
