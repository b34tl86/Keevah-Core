---
target: dashboard
total_score: 22
max_score: 40
na_heuristics: 
p0_count: 0
p1_count: 2
target_identity: "file:/Users/techadmin/Documents/Project/Keevah/frontend/src/features/dashboard/DashboardPage.tsx"
target_fingerprint: "sha256:b3dcfbb63f86ae7a37c6cf2a3257ad915d2e2701f340b38d57a5918d641c5d5d"
target_path: /Users/techadmin/Documents/Project/Keevah/frontend/src/features/dashboard/DashboardPage.tsx
timestamp: 2026-10-23T17-33-09Z
slug: frontend-src-features-dashboard-dashboardpage-tsx
---
## Design Health Score

| # | Heuristic | Score | Key Issue |
|---|---|:---:|---|
| 1 | **Visibility of System Status** | **2 / 4** | Live call completion has no transitional state: active dialogs unmount abruptly and rows vanish immediately, leaving a 5-second dead void before logs appear. No conversational progress indicator or live transcript. |
| 2 | **Match System / Real World** | **2 / 4** | Forcing UTC timestamps contradicts real-world local business reception workflows. App/sidebar branding refers to "NextGen AI Receptionist" rather than Keevah. |
| 3 | **User Control and Freedom** | **1 / 4** | Zero operator agency over live calls: cannot barge in, transfer, whisper, take over, force hangup, or pause the AI receptionist. |
| 4 | **Consistency and Standards** | **3 / 4** | Strong design system and token adherence. Slight inconsistency between modal dialog on live calls vs full-page navigation on recent rows. |
| 5 | **Error Prevention** | **3 / 4** | Read-only interface prevents destructive operator errors. However, lack of PBX trunk health visibility prevents proactive diagnosis before calls fail. |
| 6 | **Recognition Rather Than Recall** | **2 / 4** | Users must recall caller identity when an ended call vanishes during the 5s processing gap. Heavy mental recall needed for UTC time conversions. |
| 7 | **Flexibility and Efficiency** | **2 / 4** | No inline search or disposition filtering on recent calls; no keyboard shortcuts for inspecting calls; no audio chimes or desktop alerts for incoming calls. |
| 8 | **Aesthetic and Minimalist Design** | **3 / 4** | Clean, uncluttered layout and refined token palette. Over-reliance on generic SaaS cards; continuous pulsing badges add visual noise. |
| 9 | **Help Users Recognize / Recover from Errors** | **2 / 4** | Reconnecting SSE state provides no diagnostic feedback or manual reconnect action (locks user into up to 30s exponential backoff). Metrics error has no manual retry button. |
| 10| **Help and Documentation** | **2 / 4** | Empty state directs admins to PBX settings, but there are no metric definition tooltips (e.g. how transfer rate is calculated or what constitutes a warm transfer) or operational onboarding hints. |
| **Total** | | **22 / 40** | **Acceptable (55%)** |

---

## Design Specificity Verdict

**Verdict**: *Category-Interchangeable SaaS Shell with Domain-Specific Live Micro-interactions.*

- **LLM Assessment**: While the dashboard incorporates real-time SSE live updates and telephony-specific metadata (warm transfers, dispositions, caller IDs), the overarching layout, composition, and visual language remain largely interchangeable with a standard generic SaaS administrative dashboard.
  - The product is hardcoded as "NextGen AI Receptionist" rather than **Keevah** in the navigation header and sidebar.
  - The dashboard operates as a passive spectator rather than an active command center for an AI receptionist. Core operational signals—whether the AI is currently online, which prompt/voice is answering, phone line capacity, and real-time conversation transcripts—are absent.
  - Operators have zero control or agency over live calls: the modal is strictly read-only with no barge-in, transfer to human, whisper, or hangup options.
- **Deterministic Scan**: Executed Impeccable detector against `DashboardPage.tsx` and all files in `frontend/src/features/dashboard/`. Result: **0 anti-patterns detected**. Monospace tabular numerals (`font-mono tabular-nums`), semantic `<dl>/<dt>/<dd>` lists, HTML `<table>` elements, and debounced screen reader announcements (`useAnnouncedCount`) are cleanly implemented with no CSS slop or unstyled text.
- **Visual Overlays**: No browser overlay was injected (automated browser automation unavailable in execution container); deterministic AST/regex pattern matching ran across all `.tsx` and `.ts` source files.

---

## Overall Impression

A clean, responsive, and technically sound operational dashboard with excellent code foundations and strict design-token discipline. However, it currently feels like a passive analytics monitor rather than an intuitive mission control for an AI phone receptionist. Eliminating the 5-second "post-hangup void", switching from forced UTC to local business time, and elevating the AI receptionist's operational heartbeat are the highest-leverage opportunities.

---

## What's Working Well

1. **Thoughtful Real-Time Screen Reader Debouncing**: `useAnnouncedCount` debounces active call count announcements (1500ms delay) with polite status reporting (`pluralize(count, "active call")`), preventing assistive technology flooding when incoming calls churn.
2. **Robust Multi-Role UX Adaptation**: Dynamic role awareness tailors the interface—Super Admins automatically see the "Organisation" column in recent calls, Admins get a direct PBX connection setup prompt in empty states, and Viewers get a clean, permission-safe overview.
3. **Solid Foundational Design Tokens & Contrast Discipline**: Explicit design tokens in `index.css` paired with dedicated contrast test coverage (`src/test/contrast.test.ts`), full dark mode token pairs, and strict `prefers-reduced-motion` compliance.

---

## Priority Issues (P0–P3)

### [P1] The "Post-Hangup Void" & Abrupt Live Dialog Dismissal
- **What**: When a call ends, it is instantly deleted from `LiveCallsCard`. If `LiveCallDialog` is open, it slams shut immediately. Because call summaries take ~5 seconds to generate, the call is completely absent from both Live and Recent cards for 5 seconds.
- **Why it matters**: Severe emotional valley. Users think the call dropped or failed to record, inducing panic and distrust in the AI receptionist.
- **Fix**: Introduce an optimistic "Call completed · Summarizing..." transition state in the live call list and dialog. Keep the dialog open with a completion status and a direct "View Call Log" action once processed, then smoothly transition into Recent Calls.
- **Suggested command**: `$impeccable polish`

### [P1] Forcing UTC Timestamps on Local Business Operations
- **What**: All timestamps, hints, and metrics are displayed strictly in UTC ("Times are in UTC", "Since 00:00 UTC", "HH:MM UTC").
- **Why it matters**: Severe cognitive friction. Office staff operate in their local business timezone (e.g., EST, PST, GMT). Forcing mental arithmetic leads to misdiagnosed after-hours calls and missed callback deadlines.
- **Fix**: Format all times in the user's browser/tenant local timezone by default with an explicit timezone abbreviation (e.g. `9:14 AM EDT`), and offer a local/UTC toggle in user preferences.
- **Suggested command**: `$impeccable clarify`

### [P2] Brand Identity Mismatch & Generic SaaS Shell
- **What**: Sidebar and app titles are hardcoded to "NextGen AI Receptionist" rather than Keevah, and the dashboard layout follows a standard generic SaaS template without surfacing core AI receptionist health metrics.
- **Why it matters**: Undermines brand trust and fails to communicate the real-time health, active persona prompt, and phone line capacity of the AI receptionist.
- **Fix**: Update brand tokens and sidebar to Keevah. Add an AI Receptionist status banner/hero bar (e.g., "AI Receptionist is Active · Answering on +1 (555) 019-2831 · Voice: Rachel"), and visually elevate "Active now" into an operational heartbeat card.
- **Suggested command**: `$impeccable bolder`

### [P2] Screen Reader Gaps & Unannounced Dialog Dismissal
- **What**: Live call duration has `aria-hidden="true"`, table links lack descriptive accessible labels, and sudden modal unmounting drops screen reader focus.
- **Why it matters**: WCAG accessibility failure for vision-impaired operators who rely on keyboard and screen reader navigation to monitor office calls.
- **Fix**: Add an accessible duration label (`aria-label="Active for 2 minutes 15 seconds"`), enrich table row links with outcome context, and cleanly handle dialog dismissal focus with an accessible status announcement.
- **Suggested command**: `$impeccable harden`

---

## Persona Red Flags

- **Alex (Impatient Power User / Reception Supervisor)**: Alex sees an urgent active caller on the line, clicks to inspect, but cannot intervene, barge in, or redirect the call to a human extension. Alex also cannot use keyboard shortcuts to search, filter, or dismiss modals.
- **Jordan (Confused First-Timer / Small Business Owner)**: Jordan sees a call logged at `14:22 UTC` when local office time is 9:22 AM, assuming the system clock is malfunctioning. When a test call hangs up, the dialog instantly disappears and the call vanishes for 5 seconds, causing panic that the recording was lost. Furthermore, the sidebar reads "NextGen" instead of "Keevah".
- **Sam (Accessibility-Dependent / Screen Reader & Keyboard User)**: Live call duration is hidden from screen readers via `aria-hidden="true"`, table links announce only the caller name without outcome/duration context, and sudden dialog unmounting upon call termination strands virtual focus at the document root without an `aria-live` announcement.

---

## Minor Observations

- **Visual Noise from Pulsing Dots**: Every live status badge has `pulse={true}` hardcoded, creating jittery visual distraction when multiple calls are active.
- **Metric Fallback Jitter**: In `KpiRow`, `liveCount` falls back to `metrics.active_calls` when SSE is reconnecting, causing numbers to jump between real-time socket counts and stale 30s polled REST counts.
- **Missing Manual Reconnect**: When SSE enters `reconnecting`, the user has no "Retry now" button and must wait up to 30s.
- **No Quick Copy**: Caller numbers in `LiveCallDialog` cannot be clicked to copy or dial back.

---

## Questions to Consider

1. *What if the dashboard didn't just report phone calls, but felt like sitting next to a human receptionist—showing the AI's current status, live conversational sentiment, and what it's saying in real time?*
2. *Why should an office manager ever have to convert UTC to understand if a customer called during their business hours?*
3. *What if an operator could actively intervene in a live call—such as clicking 'Transfer to my phone' or 'Take over' before a frustrated caller hangs up?*
