# Transfer options: cold or warm per department, with notes emailed to the colleague

**Status:** agreed with the user on 2026-10-26. It came out of a live test through the office Yeastar S100 (extension 999 → Keevah), where a transfer felt blind. This document records the decisions so a builder can plan without the conversation.

## Intent

Today a transfer works like this. Keeva prepares a recorded "whisper", rings the department's extension, and when someone answers plays them the whisper and connects the caller (`telephony/call_session.py` `_transfer`, `telephony/warm_transfer.py`, `asterisk/extensions.conf.example` `[ai-agent-leg]`). The colleague can't say no. Some departments just want the caller put straight through. Others want Keeva to check with them first, and to send them the call notes afterwards. Each department should be able to choose.

## Goals

1. **A transfer style per department.**
   - **Cold:** Keeva tells the caller she's putting them through, and the call goes straight to the department's extension with no announcement.
   - **Warm:** Keeva first calls the colleague herself, says who's calling and why, and asks out loud whether they can take the call. The caller is connected only if the colleague says yes.
2. **Notes by email per department.** Each department has an optional notes email address, plus a "send notes" choice:
   - **always:** for cold and warm transfers alike *(my call: the user said "proceed" without choosing, and "always" means always)*;
   - **ask the colleague:** warm transfers only;
   - **never.**
3. **Asking about notes.** On a warm transfer where the department's choice is "ask the colleague", Keeva also asks: "Would you like the call notes emailed to you?"
4. **After the call ends,** when notes are due, Keeva emails that department's notes address. The email contains the call summary, the reason, any action items and the message, the same content as the organisation's summary email. It includes the transcript only if the organisation has "Include the transcript" on (launch pack §3).

## Non-goals

- Three-way calls, where the caller, colleague and Keeva all talk together.
- Routing to a named person rather than a department.
- Colleague replies by keypad (the user chose spoken yes or no).
- SMS or WhatsApp notes (WhatsApp is a later project).
- Transfers outside opening hours: still none, as today.
- Changing "press 0 for a colleague", which still goes straight to the fallback extension.

## Anti-goals

- On a warm transfer the caller is **never** connected without the colleague's yes.
- The caller is never left in silence. While Keeva checks with the colleague, the caller hears that she's checking, then hold music. If the colleague declines or doesn't answer, Keeva comes back to the caller within the ring time plus about 30 seconds.
- Notes are never emailed to an address other than the department's own notes address. The colleague can't dictate an address on the call.
- The AI notice (launch pack §2) is never played to the colleague; it's for callers.
- No department setting can expose another organisation's data, and notes go only through the platform email server.

## Who sees what

Admins (their own organisation) and super admins (any organisation) edit the departments in Settings → Reception settings → Departments, as today. Viewers can't. Changes are audited like the other reception settings, with the department name and fields in the details, never email bodies.

## Settings: the Departments section

Each department row keeps its **name** and **extension**, and gains:

- **Transfer:** Cold · Warm. New departments default to **Warm**. Existing departments become **Warm** on upgrade, which is the closest to today's announced transfer *(my call)*.
- **Notes email:** optional, one address, validated as an email.
- **Send notes:** Always · Ask the colleague · Never.
  - It defaults to **Never** when there's no notes email, and to **Ask the colleague** when an email is entered on a warm row.
  - "Ask the colleague" can't be chosen on a cold row: the page offers Always or Never.
  - It can't be anything but Never without a notes email.

Copy is British English and plain words (DESIGN.md). The section's help line explains cold and warm in one sentence each, and adds: "Use Cold for ring groups, queues or menus."

## On a call

### Cold transfer

1. Keeva tells the caller in one short sentence that she's putting them through, then stops speaking.
2. The caller's channel goes to the department's extension through the organisation's trunk and leaves Keeva. This uses a new context without `[ai-transfer]`'s 30-second limit, so the PBX's own no-answer handling (for example voicemail) can answer. Press 0 keeps using `[ai-transfer]`.
3. **If nobody answers,** whatever the PBX does for that extension applies, for example its voicemail *(my call: that's what a cold transfer means on every PBX)*.
4. **Notes:** when the department's choice is "always", the notes email goes out after the call record arrives.

### Warm transfer

1. Keeva tells the caller in one sentence that she'll check whether the colleague is free. The caller then hears hold music: a short royalty-free loop played by Keeva's side, or Asterisk music on hold, the builder's call.
2. Keevah rings the department's extension, as today (`connect_agent`, ring time from the organisation's call-handling settings). The answered colleague's leg goes to a **second, short live AI conversation** with Keeva instead of today's recorded whisper.
3. **She waits for a person first** *(my call)*. Keeva doesn't speak until a person greets her ("Hello?", "Support, Ahmed speaking"). If what answers is hold music, a menu, a queue announcement, a voicemail greeting or about 6 seconds of nothing, she ends that leg without leaving anything. That counts as no answer (step 6). Many PBX extensions are ring groups, queues or menus that "answer" at once, and the caller's name and reason must never be left in a mailbox.
4. On that leg, Keeva says who's calling, from where and why, using the details she has collected. Then she asks: "Can you take the call?" For a department set to "ask the colleague", she asks "Would you like the call notes emailed to you?" only **after** a yes *(my call)*.
5. She ends that conversation by reporting a result: accepted (yes or no) and wants notes (yes or no).
   - "Yes", "sure" and "put them through" count as yes.
   - "No", "I'm busy" and "not now" count as no.
   - If the reply is unclear, she asks once more.
   - About 8 seconds of silence, or the colleague hanging up, counts as no.
6. **Accepted:** the caller is connected to the colleague, and Keeva leaves both legs.
7. **Declined, no answer, or no decision within about 30 seconds:** the colleague's leg ends. Keeva comes back to the caller, says the person can't take the call right now, and offers to take a message, as today when nobody answers.
8. **Notes after the call** *(my call)*:
   - **"Always":** the department's notes address gets the notes for **every** call routed to that department, whether the colleague accepted, declined or didn't answer. When a message was taken instead, the notes carry it.
   - **"Ask the colleague":** notes go only when the colleague said yes to the call and yes to the notes.
   - **"Never":** no notes.

### Several transfers in one call *(my call)*

- A caller may be offered more than one department in one call, for example Sales declines and Keeva offers Support.
- Keeva won't ring the **same** department again in the same call after it declined or didn't answer. She offers to take a message for it instead.
- Every attempt is recorded in order: the department, the style, and the outcome (put through, accepted, declined, no answer).
- Each department whose notes are due gets its own notes email after the call.

### Recorded on the call

The call record gains a list of transfer attempts, without new caller data. Each attempt records:
- the department;
- the style;
- the outcome;
- whether notes were sent.

Call logs can then show "Put through to Support · warm · accepted" or "Sales declined · Support no answer · message taken". The colleague's words aren't stored. A failed notes email is recorded in the organisation's audit log, like a failed summary email.

## Cost and timing

A warm transfer adds a short second AI conversation, about 15 to 40 seconds of live AI time, and a second or two before the colleague hears Keeva. A cold transfer costs nothing extra. Usage (launch pack §1) keeps counting the caller's call minutes; the colleague leg is part of the same call.

## Constraints

- Departments keep working for existing organisations without anyone opening Settings. Telephony keeps reading the department name → extension mapping it reads today, and the new fields are additive.
- The colleague leg's AI conversation uses the organisation's voice and the live model from Settings → AI models. Its instruction is narrow: pass on the caller, ask, report. It has no knowledge lookup and no tools other than reporting the result.
- Injection safety: extensions stay digits only, and emails are validated server-side. Nothing the colleague says becomes a dial target, address or command.
- Tests: pytest (backend, telephony) with fake AMI, fake Gemini sessions and fake SMTP; vitest + MSW for the Departments section. No network in tests.
- House rules from DESIGN.md. No new frontend dependencies. Nothing is pushed or merged without the user's say-so.
- **Order:** this touches `telephony/call_session.py`, which the launch pack's AI-notice task (Task 9) is changing now. The build starts after Task 9 is committed and reviewed.
- **Testing on this Mac:** the throwaway Asterisk trial (Colima container registered to the Yeastar S100 as 999) can be used to try both styles with real desk phones. Its dialplan comes from `asterisk/extensions.conf.example`, so any dialplan change here must land in that example and be copied into the trial.

## Decided with the builder check

- **The colleague leg uses a new dialplan context name,** so an Asterisk still running the old dialplan fails safe and never connects a caller on a beep.
- **If the colleague-side AI conversation can't start,** it counts as a decline.
- **Order of work:** the Departments section in the dashboard waits for the launch pack's Task 10, which edits the same settings form and types.

## Left to the builder

- Hold music source (a royalty-free loop played over AudioSocket, or Asterisk music on hold).
- How the colleague leg reaches the second AI conversation: a second AudioSocket session from `[ai-agent-leg]`, then Bridge on accept or Hangup on decline, with the decision passed back through AMI or the AGI.
- How the call session waits for the result.
- How the department fields are stored. The existing mapping must stay readable by telephony.
- The exact wording of Keeva's lines to the caller and the colleague, and of the notes email subject, in the house voice.
- Layout of the extra fields in the Departments rows.
