# Transcripts to the staff directory, sent by trusted receptionists — design

## Why

Receptionists handle the calls, and the colleague a call was for is often on the staff directory with no Keevah login.
Today a receptionist can't email a call at all, and nobody (Admins included) can send a transcript to a staff-directory
person. The organisation wants chosen receptionists to send the full call, transcript included, to those people.

## Goals

1. An Owner or Admin can give one person **Email and share calls** (`calls.resend_email`) as Extra access
   (Settings → Members → Edit), the same way the twelve existing per-person permissions work.
2. A new organisation switch, **Staff-directory people can be sent the transcript**, on the **Who calls can be emailed
   to** card (Settings → Staff directory). Off for every organisation, existing ones included.
3. With the switch on, the Call logs share dialog lets the sender tick **Transcript** for staff-directory people too.

## Non-goals

- The built-in Receptionist role doesn't change (built-in roles are the same in every organisation).
- Transfer notes are unchanged: they already include the transcript when "Include the transcript in summary emails" is
  on.
- Staff-directory people still get no link to the call (they can't sign in).
- No typed addresses: who can be picked is still decided by "Who calls can be emailed to".

## Anti-goals

- A transcript reaching someone outside the organisation by default, or without an audit line.
- Someone who can't read transcripts sending one.

## Rules

- **Who can turn the switch on or off:** needs `settings.sharing` (the card's own permission) **and**
  `calls.transcripts`, as webhooks' "Include transcript" already requires. Turning it off needs only `settings.sharing`.
  Audited on its own: "Changed whether staff-directory people can be sent the transcript", on or off.
- **Sending:** the sender needs `calls.resend_email` and `calls.transcripts`, as today. A transcript goes to a
  staff-directory person only while the switch is on. Members still need to be able to read transcripts themselves.
- **Switch off:** the dialog behaves as today ("… isn't a Keevah member, so they can't be sent a transcript.") and the
  server refuses with the same 422.
- **Audit:** the existing `call_logs.shared` line already lists the parts and the staff addresses. It now shows
  "transcript" for staff sends too. Delivery history records the parts per recipient, as it does today.
- **Warning on the card** while on: "Transcripts then leave Keevah by email, word for word, to people with no Keevah
  account."
- **Extra access label:** "Email and share calls", grouped with the other Call logs permissions. The members list shows
  "Emailing calls" (already used for `settings.sharing`), so this one reads **"Sharing calls"**.

## Approaches

- **A. Per-person Extra access (chosen by the user).** Only the receptionists an admin trusts get it; other
  organisations are unaffected.
- **B. Add the permission to the built-in Receptionist role.** Rejected: it changes every organisation's receptionists
  at once.
- **C. Custom role (works today).** Kept as is, but needs a role per variant; the user wanted a per-person switch.

## Left to the builder

- The tenant column (`staff_transcripts`, boolean, default false), its schema, field capability and upgrade line.
- How the share dialog learns the switch (the share-options response or the tenant).
- Tests: grantable list, both permissions to turn the switch on, refusal with the switch off, staff transcript sent with
  it on (no link), audit lines, the dialog's Transcript tick in both states, docs (admin-and-settings.md, the
  permissions table) and CHANGELOG.
