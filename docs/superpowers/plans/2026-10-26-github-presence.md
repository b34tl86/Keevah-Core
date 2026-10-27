# GitHub Presence Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development. Steps use checkbox (`- [ ]`) syntax.

**Goal:** Make Keevah look professional on GitHub, for marketing: a public showcase repository with brand visuals, screenshots, a roadmap, release notes and packages for each operating system, while the source stays private. Polish the private repository for the team, with checks, templates and releases.

**Architecture:**
- **Two repositories:**
  - `b34tl86/Keevah-Core` (private, source);
  - `b34tl86/Keevah` (public showcase, no source), built in a local folder `/Users/techadmin/Documents/Project/Keevah-AI`.
- **Visuals** derive from Keevah's own design rules (`DESIGN.md`).
- **Releases:** tags `vX.Y.Z` in the private repo build the packages and create the release, which is mirrored to the showcase.

**Spec (agreed in chat, 2026-10-26):**
- public showcase, code private;
- proprietary licence;
- v0.9.0 = master today (`7730a4c`), v1.0.0 = knowledge base + commercial launch pack;
- a tag and release notes on every push;
- packages for Windows, macOS and Linux;
- a designed front page;
- a roadmap from today to the future (transfer options, built-in Asterisk with installers, the techtrust.ae website, daily-use dashboard, WhatsApp, booking and integrations, Android app);
- full use of GitHub features;
- the owner is the personal account `b34tl86`.

## Global Constraints

- **Nothing from the private code goes into the showcase:** no source files, no internal docs, no `.env` values, and no real organisation names or data.
  - Screenshots use a demo database with fictional organisations, run on a separate port (not :8000). Never use the live `nextgen.db`.
  - Never touch the running trial (the Asterisk container, the telephony process, the backend on :8000) or `frontend/dist`.
- **Copy:** British English, plain words, the house voice from `DESIGN.md`. TechTrust is the maker; links go to `https://techtrust.ae`.
- **Visuals:** SVG where possible. Each one has light and dark variants, or a transparent background that works on both GitHub themes. Text sits in real `<text>` with system font stacks, or is converted to paths for the logo. PNG only where GitHub requires it (the social preview, 1280×640).
- **Licence:** proprietary, all rights reserved, TechTrust. Flag that it needs legal review.
- **Packages:** compiled with PyInstaller, one-folder bundles (my call; Nuitka is considered in the installer project). Labelled "Preview": dashboard and backend on all three systems; live calls need Linux with Asterisk until the built-in Asterisk project.
- **Pushes, public repository creation, tags and releases** are done by the lead, with the user's approval already given for this project. Implementers never push.
- Commit messages end with `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`.

## Tasks

### G1: Brand kit (Ava)
In `/Users/techadmin/Documents/Project/Keevah-AI/brand/`:
- `keevah-logo.svg` and `keevah-logo-dark.svg` (mark plus wordmark);
- `keevah-mark.svg` (mark only; also a favicon size);
- `hero-light.svg` and `hero-dark.svg` (1280×420; tagline "The AI receptionist that answers like your best colleague." or better);
- `how-it-works-light.svg` and `-dark.svg` (caller → PBX → Keevah → Keeva answers / transfers / takes a message → dashboard and email);
- `roadmap-light.svg` and `-dark.svg` (a timeline from v0.9 to the Android app);
- `social-preview.png` (1280×640) and its SVG source;
- feature icons in one consistent style.

Render previews to PNG to check them by eye. Write a short `brand/README.md` covering colours, type and usage.

### G2: Screenshots from demo data (Ava)
1. Seed a scratch database with fictional organisations and calls (for example "Northwind Logistics", "Bluebay Clinic").
2. Run a separate backend on port 8002 that serves a dashboard built into a scratch folder.
3. Capture desktop screenshots at 1440 wide and one at phone width:
   - the dashboard;
   - Call logs with a transcript;
   - Knowledge;
   - Setup with the test-call card;
   - Usage & AI cost;
   - the System page.

   Light theme, plus dark where the app supports it.
4. Save them in `screenshots/`, optimised.
5. Stop the server and delete the scratch data afterwards.

### G3: Showcase copy and community files (Archie)
In `Keevah-AI/`:
- `README.md`: the marketing front page, using G1 and G2:
  - hero;
  - badges (release, platforms, licence);
  - what it does;
  - key features with icons;
  - how it works;
  - screenshots;
  - editions and download (links to the latest release);
  - the roadmap graphic plus a table;
  - FAQ;
  - "Built by TechTrust".
- `CHANGELOG.md`: public-facing; written from the private CHANGELOG without internal details.
- `LICENSE` (proprietary).
- `SECURITY.md`, `SUPPORT.md`.
- `.github/ISSUE_TEMPLATE/` (bug report, feature request, config pointing to Discussions and techtrust.ae).
- `.github/DISCUSSION_TEMPLATE/` if useful.
- `ROADMAP.md`.
- `docs/getting-started.md`: the per-OS install guide for the preview packages, honest about live calls.

### G4: Private repository: checks, templates, release pipeline (Felix)
In `b34tl86/Keevah-Core`, after the launch pack is merged to master:
- `.github/workflows/ci.yml`: backend pytest; frontend vitest, tsc, lint and build; on pull requests and pushes.
- `.github/workflows/release.yml`: on a `v*` tag:
  1. build the PyInstaller packages on ubuntu-latest, macos-latest and windows-latest;
  2. zip each (`keevah-<version>-<os>.zip`, plus checksums);
  3. create the GitHub release with notes from CHANGELOG's matching section;
  4. mirror the release and assets to `b34tl86/Keevah` using a `SHOWCASE_TOKEN` secret (the user creates a fine-grained token). Until then the lead mirrors with the `gh` CLI.
- `packaging/` holds the PyInstaller spec and a small launcher (`keevah` / `keevah.exe`) that starts the backend (and telephony on Linux) and opens the dashboard.
- PR and issue templates, `CODEOWNERS`, and `CONTRIBUTING.md` (internal).

### G5: GitHub settings and releases (lead)
- **Create** `b34tl86/Keevah` (public) with:
  - description, homepage `https://techtrust.ae`, topics;
  - Issues and Discussions on, Wiki off;
  - labels and milestones (v1.0.0, v1.1 Transfer options, v1.2 Built-in Asterisk, …);
  - a public Project "Keevah Roadmap" with the roadmap items.
- **Private repo:** description, topics, labels and milestones.
- **Releases:**
  - tag `v0.9.0` on `7730a4c` with release notes, mirrored;
  - `v1.0.0` after the user approves merging the knowledge base and launch pack to master.
- **Ask the user to:**
  - upload `social-preview.png` (Settings → Social preview);
  - create `SHOWCASE_TOKEN`.
