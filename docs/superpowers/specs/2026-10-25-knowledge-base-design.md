# Knowledge base: what each organisation's receptionist knows

**Status:** design agreed with the user on 2026-10-25 from the mockup at https://claude.ai/artifact/YA5ujv1yKqEdLUEMELj7dk (two boards: the Settings → Knowledge page, and sample conversations). This document records the decisions so a builder can plan from it without the conversation.

## Intent

Today the receptionist knows an organisation's name, persona, departments, opening hours and little else. A caller who asks "does the X-200 come in stainless steel?" is put through or has a message taken. The organisation already has the answer in a catalogue, on its website, or in someone's head. The knowledge base lets each organisation give that material to its receptionist, so callers get a short, correct answer from the organisation's own information, and the questions nobody has answered yet are collected so someone can.

## Goals

- An organisation's admins (and the super admin, for any organisation) can feed the receptionist with: **documents** (PDF, Word), **URL links** (a page and the pages beneath it), and **notes** (typed facts).
- On a call, the receptionist answers questions from that organisation's material only, in a sentence or two, after saying it is checking.
- Sales questions it cannot answer go to Sales as a transfer (a message outside opening hours), exactly as transfers work today. *(My call.)* "Sales" means the organisation's department whose name contains "sales" (case-insensitive); an organisation without one is offered "a colleague" through its fallback extension during opening hours, and a message outside them.
- Questions it could not answer are kept (question and date only) and shown to admins, who can answer each with a note or a document, or dismiss it.
- Admins can try a question on the Knowledge page and see the answer and where it came from.

## Non-goals (this round)

Scheduled re-reading of URL links; syncing from Google Drive, SharePoint or email; CRM or order-system lookups; reading images or scanned PDFs (OCR); languages other than the one the persona already speaks; a knowledge base shared across organisations.

## Anti-goals

- The receptionist must never answer from general knowledge or from another organisation's material. "I don't have that information" beats a plausible guess.
- Never read a spec sheet aloud. Short answers; offer Sales.
- Never leak caller details into the "Couldn't answer" list.
- Never follow a link off the given URL's scope, and never crawl a site that forbids it (`robots.txt`).

## Who sees what

| | Super admin | Admin (own organisation) | Viewer |
|---|:-:|:-:|:-:|
| Knowledge page: see sources, notes, couldn't-answer list, Ask Keevah | any organisation | ✓ | no access |
| Add, update, remove documents, URL links, notes; dismiss questions | any | ✓ | |

Every change is audited (`knowledge.document_added`, `document_removed`, `link_added`, `link_updated`, `link_removed`, `note_added`, `note_edited`, `note_removed`, `question_dismissed`), with the source title or URL in the details, never file contents.

## The Knowledge page (Settings → Organisation → Knowledge, `/settings/knowledge`)

Top to bottom, as in the mockup:

1. **Header.** "Knowledge" and one sentence: "What Sarah knows about Acme Corp and answers callers from: 3 documents, 42 pages from 3 URL links and 6 notes. Last change 2 hours ago."
2. **Ask Keevah.** A question box. The answer appears beneath with its source ("From X-Series catalogue 2026.pdf, page 14") and the time it took. When nothing matches: "I couldn't find that in Acme Corp's knowledge. A caller asking this would be offered Sales." Rate-limited (10 a minute per user).
3. **Documents.** Table: document (name, size), status (Ready · Reading… · Couldn't read page N (an image) · Couldn't read), pages, added (date · who), Remove. "Upload a document": PDF or Word (`.pdf`, `.docx`), up to 20 MB each, 50 documents per organisation. Indexing runs in the background; the row shows "Reading…" until done. Replacing a document is remove + upload.
4. **URL links.** List: the link (shown without `https://`), its status line ("Read 31 pages on 24 Oct at 10:15 · 2 skipped (PDF links) · See the pages", or "Reading… 3 of about 6 pages", or "Couldn't reach it"), Update, Remove. "Add a URL link". Up to 10 links per organisation, 200 pages per link. "See the pages" lists the pages read, each with its title and a "Not read" reason where there is one.
5. **Notes.** Short facts, newest first, with who wrote it and when, Edit, Remove, "Add a note" (up to 1,000 characters; up to 100 notes). The section note says a note wins over documents and URL links.
6. **Couldn't answer.** Questions callers asked that Keevah could not find in the knowledge base, over the last 30 days: the question in quotes, "Asked N times · last on Thursday · put through to Sales / message taken", "Answer with a note" (opens Add a note with the question above the box) and "Dismiss". Identical questions are grouped (case- and punctuation-insensitive). *(My call.)* One row per organisation and normalised question; each repeat adds to "Asked N times" and moves "last on". "Answer with a note" saves the note with the question's id, which marks the question answered by that note and hides it; Dismiss hides it. If a hidden question is asked again it reappears, count continued, so an answer that didn't land is visible.
7. **How Sarah uses this.** The four rules, in the receptionist's name.

Copy is British English, in the house voice (`DESIGN.md`). Viewers never see the page or its menu entry; admins see it under the Organisation group next to Reception settings.

## On a call

- The receptionist gains a tool, `search_knowledge(question)`, alongside `collect_caller_info`, `request_warm_transfer`, `leave_voicemail_note` and `end_call`. Its system instruction tells it: when a caller asks about the organisation's products, services, prices, policies, hours or similar, say "let me check that for you" and call the tool; answer only from what the tool returns, in one or two sentences; if the tool returns nothing useful, say you don't have that information and, for anything to do with sales, offer to put the caller through to Sales (outside hours: offer to take a message), using the existing tools.
- The tool returns up to 5 passages with their source labels, notes first. Notes are marked as the organisation's own corrections and take precedence when they disagree with a document or page.
- Each lookup is one request from the telephony service to the backend (`GET /internal/knowledge/{tenant_id}/search?q=`), answered in under a second from the index; the model's speaking adds the rest. Latency target: the caller hears the answer within about three seconds of finishing the question.
- When the tool returns nothing useful, the telephony service keeps the question in the call's memory and, when the call ends, posts the list once (`POST /internal/knowledge/{tenant_id}/unanswered`: the questions and the call's outcome — the disposition that is about to be ingested: transferred, voicemail, completed or abandoned). The list shows the outcome as "put through to Sales", "message taken", "call continued" or "caller hung up". A call that drops mid-way still posts (the same path that ingests the record). No caller fields are sent. *(My call: one post per call, after the outcome is known.)*
- *(My call.)* Caller details are kept out two ways: the tool's description tells the model to pass the question without names, numbers or references ("does the X-200 come in stainless steel?", not "is Mr Khalid's order 4471 shipped?"), and the backend redacts anything that slips through before storing — runs of four or more digits, email addresses and phone-number shapes become "…". Only the redacted text is ever shown.
- An organisation with an empty knowledge base behaves exactly as today: no tool, no lookups, nothing recorded.

## Data

- `knowledge_sources`: id, tenant_id (cascade), kind (`document` | `link` | `note`), title, url, file_name, bytes, status (`ready` | `reading` | `failed` | `partial`), status_detail (e.g. "Couldn't read page 7 (an image)"), pages_read, pages_skipped, note_text (notes only; encrypted), added_by_user_id, created_at, updated_at, read_at.
- `knowledge_pages`: id, source_id (cascade), tenant_id, url or page_number, title, status, reason — one row per web page or document page, for "See the pages" and status detail.
- `knowledge_chunks`: id, source_id (cascade), tenant_id, ordinal, text (encrypted at rest, like transcripts), locator (page number or URL), embedding (float32 bytes), embedding_model.
- `knowledge_questions`: id, tenant_id (cascade), normalised_text, display_text (redacted), times_asked, first_asked_at, last_asked_at, last_outcome, dismissed_at, answered_by_source_id. Unique on (tenant_id, normalised_text).
- Uploaded files are kept on disk under a configurable `knowledge_dir` (default `data/knowledge/<tenant_id>/<source_id>.<ext>`), outside anything served, so a document can be re-indexed after a parser fix. They are deleted with the source and with the organisation.
- Data retention (call records) never touches the knowledge base.

## How it works

- **Text extraction.** PDF via `pypdf`; Word via `python-docx`. Pages with no extractable text are recorded as "Couldn't read page N (an image)" and the source marked `partial`. Web pages: fetched with `httpx` (20 s each, 2 MB cap, same origin, path under the link's path, `robots.txt` honoured, `nofollow` respected, HTML only — PDF links counted as skipped), text taken from the main content with boilerplate (navigation, footers, cookie banners) dropped, up to 200 pages breadth-first.
- **Chunking and embedding.** Text is split into passages of roughly 300–500 words with a little overlap, keeping page or URL locators. Each passage gets an embedding from Gemini (`gemini-embedding-001`). *(My call.)* The model is a deployment setting (`GEMINI_EMBEDDING_MODEL` in `.env`, not in Settings → AI models this round), and each chunk records the model that embedded it; search uses only chunks embedded with the current model, so a future model change means re-indexing, never comparing vectors from two models. Notes are one chunk each.
- **Search.** The question is embedded the same way; cosine similarity over the organisation's chunks (numpy; a few thousand vectors per organisation is well within a few milliseconds), notes always considered first and returned first when they score above a floor; top 5 above a relevance floor; nothing below it.
- **Indexing** runs in the backend as a background task per source, so uploads return at once with status `reading`; the page polls every few seconds while anything is reading. A failure leaves the source `failed` with a plain reason and keeps nothing half-indexed.
- **Ask Keevah** uses the same search, then the summary model (not the live model) to phrase an answer from the passages, so it shows what a caller would hear.
- **Telephony** fetches nothing at call start beyond a flag `has_knowledge` in `TelephonyConfig`, so calls stay fast. *(My call.)* The `search_knowledge` tool and its instruction paragraph are added only when the flag is true. An organisation with an empty knowledge base gets today's receptionist unchanged, and records no unanswered questions.

## Constraints

- Scoping enforced in the API (`tenant_id` from the user for admins; chosen by the super admin), never only hidden in the page. Internal endpoints keep the loopback + shared-secret guard.
- Design system (`DESIGN.md`): plain words, dot + word for states, hairline cards, board table heads, tabular figures, British spelling, no motion.
- Frontend budget: initial JS under 200 KB (the Knowledge page is a lazy route like the others). Tests: pytest (backend), vitest + MSW (frontend); the crawler and parsers tested with local fixtures, never the network.
- New Python dependencies: `pypdf`, `python-docx`. No new frontend dependencies.
- Nothing is pushed or merged without the user's say-so.

## Left to the builder

Exact chunk size and overlap; the relevance floor (tune on the fixture set); the boilerplate-stripping heuristic; how "about 6 pages" is estimated during a crawl (links discovered so far); empty-state copy; whether the Knowledge page shows a per-source "Re-index" after a parser upgrade (not required).
