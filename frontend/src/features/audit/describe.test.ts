import { describe, expect, it } from "vitest";
import { humanize } from "@/lib/format";
import type { AuditEvent } from "./api";
import { eventLabel, eventSummary } from "./describe";

function event(action: string, details: Record<string, unknown>): AuditEvent {
  return {
    id: 1, created_at: "2026-10-23T09:00:00", action, outcome: "success", actor_id: 1, actor_email: "a@b.c",
    tenant_id: 1, subject: null, target_type: "tenant", target_id: "1", ip: null, details,
  };
}

describe("caller reports", () => {
  it("describes the caller report views without a number", () => {
    expect(eventLabel("reports.caller_history_viewed")).toBe("Viewed a caller's history");
    expect(eventLabel("reports.top_callers_viewed")).toBe("Viewed top and repeat callers");
    expect(eventSummary(event("reports.caller_history_viewed", { caller_ref: "abcdef1234567890" }))).toBe("Caller abcdef12");
    expect(eventSummary(event("reports.top_callers_viewed", { rows: 12, filters: {} }))).toBe("12 callers");
    expect(eventSummary(event("reports.top_callers_viewed", { rows: 1, filters: {} }))).toBe("1 caller");
    expect(eventSummary(event("reports.top_callers_viewed", { rows: 1200, filters: {} }))).toBe("1,200 callers");
  });
});

describe("organisation events", () => {
  it("label the owner backfill and a missing owner plainly", () => {
    expect(eventLabel("membership.backfilled")).toBe("People moved to memberships");
    expect(eventLabel("tenant.owner_missing")).toBe("Organisation has no owner");
  });

  it("have plain-language labels", () => {
    expect(eventLabel("tenant.updated")).toBe("Changed organisation settings");
    expect(eventLabel("tenant.pbx_tested")).toBe("Tested the phone system connection");
    expect(eventLabel("return_calls.reconnected")).toBe("Reconnected return calls to the phone system");
    expect(eventLabel("meetings.started")).toBe("Started a meeting");
    expect(eventLabel("meetings.person_added")).toBe("Added someone to a meeting");
    expect(eventLabel("meetings.person_dropped")).toBe("Dropped someone from a meeting");
    expect(eventLabel("meetings.ended")).toBe("Ended a meeting");
    expect(eventLabel("meetings.notes_sent")).toBe("Sent meeting notes");
    expect(eventLabel("recording.played")).toBe("Listened to a call recording");
    expect(eventLabel("recording.downloaded")).toBe("Downloaded a call recording");
    expect(eventLabel("recording.deleted")).toBe("Deleted a call recording");
    expect(eventLabel("recording.settings_changed")).toBe("Changed the call recording settings");
    expect(eventSummary(event("tenant.updated", { changes: { call_recording_enabled: [false, true], call_recording_keep_days: [null, 90] } }))).toBe(
      "Record calls: off → on; Keep recordings for: until deleted → 90 days",
    );
    expect(eventSummary(event("meetings.person_dropped", { left: true }))).toBe("Left the meeting");
    expect(eventSummary(event("tenant.updated", { changes: { meetings_enabled: [false, true], meetings_max_people: [6, 8] } }))).toBe(
      "Meetings: off → on; People per meeting: 6 → 8",
    );
  });

  it("summarise changes with readable field names, edits and new passwords (never values)", () => {
    const summary = eventSummary(
      event("tenant.updated", {
        changes: { pbx_host: ["10.0.0.1", "10.0.0.9"], department_extensions: [{ billing: "1001" }, { billing: "1002", sales: "2001" }] },
        edited: ["ai_persona_prompt"],
        credentials_updated: ["ami_password"],
      }),
    );
    expect(summary).toBe(
      "PBX host: 10.0.0.1 → 10.0.0.9; Departments: billing 1001 → billing 1002, sales 2001; Persona edited; New AMI password",
    );
  });

  it("label the transfer and notes setting for each department", () => {
    const summary = eventSummary(event("tenant.updated", { changes: { department_options: [{}, { sales: { transfer: "cold" } }] } }));
    expect(summary).toMatch(/^Transfer and notes per department: /);
    expect(summary).not.toContain("Department options");
  });

  it("show a connection test's result", () => {
    expect(eventSummary(event("tenant.pbx_tested", { detail: "Login refused" }))).toBe("Login refused");
  });
});

describe("data retention events", () => {
  it("say how many old calls the system deleted", () => {
    expect(eventLabel("call_logs.purged")).toBe("Deleted old calls (data retention)");
    expect(eventSummary(event("call_logs.purged", { deleted: 12, retention_days: 90 }))).toBe("12 calls older than 90 days");
    expect(eventSummary(event("call_logs.purged", { deleted: 1, retention_days: 30 }))).toBe("1 call older than 30 days");
  });

  it("describe a change of period in days, with no period as kept forever", () => {
    expect(eventSummary(event("tenant.updated", { changes: { retention_days: [null, 90] } }))).toBe(
      "Data retention: kept forever → 90 days",
    );
  });
});

describe("message events", () => {
  it("say a message was marked returned, or waiting again", () => {
    expect(eventLabel("call_logs.message_returned")).toBe("Marked a message as returned");
    expect(eventLabel("call_logs.message_unreturned")).toBe("Marked a message as waiting again");
  });
});

describe("email events", () => {
  it("say plainly when a call summary couldn't be emailed, and why", () => {
    expect(eventLabel("call_logs.email_failed")).toBe("Couldn't email a call");
    expect(
      eventSummary(event("call_logs.email_failed", { to: "desk@acme.example.com", reason: "Authentication failed: 535" })),
    ).toBe("To desk@acme.example.com: Authentication failed: 535");
    expect(eventLabel("settings.email_settings_updated")).toBe("Changed the email server");
  });
});

describe("account security events", () => {
  it("have plain-language labels", () => {
    expect(eventLabel("auth.two_step_enabled")).toBe("Turned on two-step sign-in");
    expect(eventLabel("auth.two_step_disabled")).toBe("Turned off two-step sign-in");
    expect(eventLabel("auth.two_step_failed")).toBe("Entered a wrong two-step code");
    expect(eventLabel("auth.two_step_change_failed")).toBe("Two-step change failed");
    expect(eventLabel("auth.recovery_codes_regenerated")).toBe("Created new recovery codes");
    expect(eventLabel("auth.recovery_code_used")).toBe("Signed in with a recovery code");
    expect(eventLabel("auth.password_reset_requested")).toBe("Asked for a password reset code");
    expect(eventLabel("auth.password_reset_completed")).toBe("Reset password by email");
    expect(eventLabel("auth.password_reset_failed")).toBe("Password reset failed");
    expect(eventLabel("auth.email_change_requested")).toBe("Asked to change their email");
    expect(eventLabel("auth.email_changed")).toBe("Changed their email");
    expect(eventLabel("auth.email_change_failed")).toBe("Email change failed");
    expect(eventLabel("auth.profile_updated")).toBe("Changed their profile");
    expect(eventLabel("auth.session_revoked")).toBe("Signed out a device");
    expect(eventLabel("user.two_step_reset")).toBe("Reset two-step sign-in");
  });

  it("summarise a wrong code by how it was entered, and where", () => {
    expect(eventSummary(event("auth.two_step_failed", { method: "totp", device: "Chrome on macOS" }))).toBe(
      "Authenticator app code · Chrome on macOS",
    );
    expect(eventSummary(event("auth.two_step_failed", { method: "recovery_code" }))).toBe("Recovery code");
    expect(eventSummary(event("auth.two_step_change_failed", {}))).toBe("Wrong password");
  });

  it("say why a sign-in was refused, old reasons included", () => {
    expect(eventSummary(event("auth.login_failed", { reason: "no_organisation" }))).toBe(
      "Not a member of any active organisation",
    );
    expect(eventSummary(event("auth.login_failed", { reason: "inactive_organisation" }))).toBe(
      "Organisation is deactivated",
    );
    expect(eventSummary(event("auth.login_failed", { reason: "inactive_account" }))).toBe("Account is deactivated");
  });

  it("say how many recovery codes are left", () => {
    expect(eventSummary(event("auth.recovery_code_used", { codes_left: 3 }))).toBe("3 recovery codes left");
    expect(eventSummary(event("auth.recovery_code_used", { codes_left: 1 }))).toBe("1 recovery code left");
    expect(eventSummary(event("auth.recovery_code_used", { codes_left: 0 }))).toBe("No recovery codes left");
  });

  it("show email changes, refused codes and signed-out devices", () => {
    expect(eventSummary(event("auth.email_change_requested", { to: "new@example.com" }))).toBe("New address: new@example.com");
    expect(eventSummary(event("auth.email_changed", { from: "old@example.com", to: "new@example.com" }))).toBe(
      "old@example.com → new@example.com",
    );
    expect(eventSummary(event("auth.email_change_failed", { reason: "expired" }))).toBe("Code expired");
    expect(eventSummary(event("auth.email_change_failed", {}))).toBe("Wrong password");
    expect(eventSummary(event("auth.password_reset_failed", { reason: "locked" }))).toBe("Too many wrong codes");
    expect(eventSummary(event("auth.session_revoked", { device: "Safari on iOS" }))).toBe("Safari on iOS");
    expect(eventSummary(event("auth.profile_updated", { changes: { phone: [null, "+971501234567"] } }))).toBe(
      "Phone: — → +971501234567",
    );
  });
});

describe("knowledge events", () => {
  it("have plain-language labels", () => {
    expect(eventLabel("knowledge.document_added")).toBe("Added a knowledge document");
    expect(eventLabel("knowledge.note_added")).toBe("Added a knowledge note");
    expect(eventLabel("knowledge.question_dismissed")).toBe("Dismissed an unanswered question");
  });
});

describe("commercial launch pack events", () => {
  // Every action the launch pack and the organisation clean-up added (global-constraints.md, add-on A).
  const NEW_ACTIONS = [
    "usage.exported",
    "ai_cost_rates.changed",
    "tenant.ai_notice_changed",
    "tenant.email_transcript_changed",
    "tenant.wiring_changed",
    "test_call.requested",
    "test_call.finished",
    "backup.run_requested",
    "backup.failed",
    "alert.test_sent",
    "user.invited",
    "user.invite_resent",
    "user.invite_accepted",
    "user.invite_failed",
    "tenant.history_cleared",
    "tenant.removed",
  ];

  it.each(NEW_ACTIONS)("%s has its own plain-language label", (action) => {
    const fallback = humanize(action.replace(".", " "));
    expect(eventLabel(action)).not.toBe(fallback);
    expect(eventLabel(action)).not.toMatch(/[._]/);
  });

  it("read as the rest of the log does", () => {
    expect(eventLabel("user.invited")).toBe("Invited a user");
    expect(eventLabel("user.invite_accepted")).toBe("Set their password from an invite");
    expect(eventLabel("tenant.wiring_changed")).toBe("Changed the phone system wiring");
    expect(eventLabel("tenant.removed")).toBe("Removed an organisation");
  });

  it("summarise a notice wording change in words, never character by character", () => {
    expect(eventSummary(event("tenant.ai_notice_changed", { before: "Old AI words. Recorded.", after: "New AI words. Recorded." }))).toBe(
      "“New AI words. Recorded.”",
    );
    expect(eventSummary(event("tenant.ai_notice_changed", { before: "Old AI words. Recorded.", after: null }))).toBe(
      "Back to the standard wording",
    );
  });

  it("say whether staff-directory people can be sent the transcript, and who was given Email and share calls", () => {
    expect(eventLabel("tenant.staff_transcripts_changed")).toBe(
      "Changed whether staff-directory people can be sent the transcript",
    );
    expect(eventSummary(event("tenant.staff_transcripts_changed", { include: true }))).toBe("On");
    expect(eventSummary(event("tenant.staff_transcripts_changed", { include: false }))).toBe("Off");
    expect(eventSummary(event("user.access_changed", { changes: { extra_caps: [[], ["calls.resend_email"]] } }))).toBe(
      "Extra access: none → Email and share calls",
    );
  });

  it("say who calls can be emailed to now, and before", () => {
    expect(eventLabel("tenant.staff_share_mode_changed")).toBe("Changed who calls can be emailed to");
    const change = (from: string, to: string) =>
      eventSummary(event("tenant.staff_share_mode_changed", { field: "staff_share_mode", from, to }));
    expect(change("domains", "anyone")).toBe("Everyone on the staff directory · before: Staff at your own domains");
    expect(change("anyone", "off")).toBe("Nobody on the staff directory · before: Everyone on the staff directory");
    expect(change("off", "domains")).toBe("Staff at your own domains · before: Nobody on the staff directory");
    expect(change("domains", "later")).toBe("Later · before: Staff at your own domains"); // a mode added later
    expect(eventSummary(event("user.access_changed", { changes: { extra_caps: [[], ["settings.sharing"]] } }))).toBe(
      "Extra access: none → Manage who calls can be emailed to",
    );
  });

  it("summarise the transcript setting, the wiring and a test call", () => {
    expect(eventSummary(event("tenant.email_transcript_changed", { include: true }))).toBe("Transcript included");
    expect(eventSummary(event("tenant.email_transcript_changed", { include: false }))).toBe("Transcript left out");
    expect(eventSummary(event("tenant.wiring_changed", { changes: { asterisk_trunk: [null, "acme-pbx"] } }))).toBe(
      "Trunk: — → acme-pbx",
    );
    expect(eventSummary(event("test_call.requested", { target: "+97142345678" }))).toBe("To +97142345678");
    expect(eventSummary(event("backup.failed", { detail: "The backup folder is full.", trigger: "nightly" }))).toBe(
      "The backup folder is full.",
    );
    expect(eventSummary(event("tenant.removed", { name: "Globex", id: 9, erased: { calls: 3 } }))).toBe("Globex");
  });

  it("say how a test call ended, with the reason when there is one", () => {
    // Every ending is audited the same way, so the label can't say "finished" of one nobody answered.
    expect(eventLabel("test_call.finished")).toBe("A test call ended");
    const ended = (details: Record<string, unknown>) => eventSummary(event("test_call.finished", { target: "201", ...details }));
    expect(ended({ outcome: "finished", call_log_id: 555 })).toBe("To 201 · Finished");
    expect(ended({ outcome: "no_answer", detail: "Nobody answered within 25 seconds." })).toBe(
      "To 201 · No answer · Nobody answered within 25 seconds.",
    );
    expect(ended({ outcome: "failed", detail: "Keevah's Asterisk refused to place the call." })).toBe(
      "To 201 · Couldn't place the call · Keevah's Asterisk refused to place the call.",
    );
    // Recorded before the outcome was: the number alone.
    expect(ended({ call_log_id: 555 })).toBe("To 201");
  });
});

describe("the staff list", () => {
  it("is said to be edited, never who is on it", () => {
    expect(eventSummary(event("tenant.updated", { edited: ["staff_directory"] }))).toBe("Staff edited");
  });
});

describe("updates", () => {
  it("say which versions, and why one failed", () => {
    expect(eventLabel("system.update_rolled_back")).toBe("An update failed; the previous version was put back");
    expect(eventSummary(event("system.update_succeeded", { from: "1.4.0", to: "1.5.0", detail: "Updated to 1.5.0." }))).toBe(
      "1.4.0 → 1.5.0",
    );
    expect(eventSummary(event("system.update_failed", { from: "1.4.0", to: "1.5.0", detail: "Couldn't get the release from GitHub." }))).toBe(
      "1.4.0 → 1.5.0 · Couldn't get the release from GitHub.",
    );
    expect(eventSummary(event("system.update_scheduled", { from: "1.4.0", to: "1.5.0", at: "2026-11-06T02:00:00" }))).toBe(
      "1.4.0 → 1.5.0 · for 06 Nov 2026, 02:00 UTC",
    );
  });
});

describe("dial-out, PIN and contact events", () => {
  it.each([
    ["call.dialled_out", "Dialled an outside number"],
    ["staff.pin_set", "Set a dial-out PIN"],
    ["staff.pin_removed", "Removed a dial-out PIN"],
    ["staff.pin_failed", "Wrong dial-out PIN"],
    ["staff.pin_locked", "Dial-out locked (too many wrong PINs)"],
    ["contact.created", "Added a contact"],
    ["contact.updated", "Changed a contact"],
    ["contact.deleted", "Deleted a contact"],
    ["contact.merged", "Merged two contacts"],
    ["contacts.purged", "Deleted callers' contacts (data retention)"],
    ["contacts.caller_settings_changed", "Changed returning caller settings"],
  ])("%s reads %s", (action, label) => {
    expect(eventLabel(action)).toBe(label);
  });

  it("say who dialled which number, with the contact's name when there is one", () => {
    expect(
      eventSummary(event("call.dialled_out", { person: "John Smith", number: "+971501234567", contact: "Ahmed at Emaar" })),
    ).toBe("John Smith dialled Ahmed at Emaar (050 123 4567)");
    expect(eventSummary(event("call.dialled_out", { person: "John Smith", number: "+97142345678", contact: null }))).toBe(
      "John Smith dialled 04 234 5678",
    );
  });

  it("name the person on a PIN event and never show a PIN", () => {
    // Even if a PIN somehow reached the details, it isn't shown.
    const summary = eventSummary(event("staff.pin_failed", { person: "John Smith", pin: "4821" }));
    expect(summary).toBe("John Smith");
    expect(summary).not.toContain("4821");
    expect(eventSummary(event("staff.pin_set", { person: "John Smith" }))).toBe("John Smith");
    expect(eventSummary(event("staff.pin_locked", { person: "John Smith" }))).toBe("John Smith can't dial out for an hour");
  });

  it("say which contact, and its number", () => {
    expect(eventSummary(event("contact.deleted", { name: "Ahmed at Emaar", number: "+971501234567" }))).toBe(
      "Ahmed at Emaar · 050 123 4567",
    );
  });

  it("say which contacts were merged, and how many callers retention removed", () => {
    expect(
      eventSummary(event("contact.merged", { name: "Ahmed Ali", number: "+971501234567", merged: "Ahmed mobile" })),
    ).toBe("Ahmed mobile merged into Ahmed Ali");
    expect(eventSummary(event("contacts.purged", { deleted: 2, retention_days: 30 }))).toBe(
      "2 callers who hadn't called in 30 days",
    );
    expect(
      eventSummary(event("contacts.caller_settings_changed", { changes: { recognise_days: [30, 90] } })),
    ).toBe("Days to look back in calls: 30 → 90");
  });

  it("label the dial-out settings in an organisation change", () => {
    expect(
      eventSummary(event("tenant.updated", { changes: { dial_out_enabled: [false, true], outside_line_prefix: ["", "9"] } })),
    ).toBe("Staff dial-out: off → on; Outside line prefix: none → 9");
  });
});

describe("waiting audio events", () => {
  it("say what was chosen, uploaded or deleted", () => {
    expect(eventLabel("tenant.waiting_audio_changed")).toBe("Changed the waiting audio");
    expect(
      eventSummary(event("tenant.waiting_audio_changed", {
        before: { default: "tone", messages: 0, message_every: null, departments: {} },
        after: { default: "music:calm-piano", messages: 2, message_every: 30, departments: { sales: "silence" } },
      })),
    ).toBe("Now: Calm piano · 2 messages · 1 department has their own");
    expect(eventSummary(event("waiting_audio.uploaded", { name: "Jingle.mp3", kind: "music", seconds: 65 }))).toBe(
      "Jingle.mp3 · music",
    );
    expect(eventLabel("waiting_audio.deleted")).toBe("Deleted waiting audio");
    expect(eventSummary(event("test_call.requested", { target: "201", plays: "waiting_audio" }))).toBe(
      "To 201 · the waiting audio",
    );
  });
});

describe("calendar and appointment events", () => {
  it.each([
    ["calendar.apps_updated", "Changed the calendar app settings"],
    ["calendar.connected", "Connected a calendar"],
    ["calendar.disconnected", "Disconnected a calendar"],
    ["calendar.needs_reconnect", "A calendar stopped working and needs reconnecting"],
    ["calendar.connect_failed", "Couldn't connect a calendar"],
    ["appointments.settings_updated", "Changed the appointment settings"],
    ["appointment.booked", "Booked an appointment"],
    ["appointment.rescheduled", "Rescheduled an appointment"],
    ["appointment.cancelled", "Cancelled an appointment"],
  ])("%s reads %s", (action, label) => {
    expect(eventLabel(action)).toBe(label);
  });

  it("say which calendar, from which service and account", () => {
    expect(
      eventSummary(event("calendar.connected", { provider: "google", label: "Front desk", account: "desk@acme.test" })),
    ).toBe("Front desk · Google · desk@acme.test");
    expect(eventSummary(event("calendar.needs_reconnect", { provider: "microsoft", label: "Sales" }))).toBe(
      "Sales · Microsoft 365",
    );
    expect(eventSummary(event("calendar.connect_failed", { provider: "google", detail: "Access was refused." }))).toBe(
      "Google: Access was refused.",
    );
  });

  it("say what was booked, when and for whom", () => {
    expect(
      eventSummary(
        event("appointment.booked", {
          type: "Consultation",
          start: "2026-11-18T06:30:00",
          caller_name: "Alice Wong",
          appointment_id: 4,
          call_uuid: "abc",
        }),
      ),
    ).toBe("Consultation · 18 Nov 2026, 06:30 UTC · for Alice Wong");
    expect(eventSummary(event("appointment.cancelled", { type: "Consultation" }))).toBe("Consultation");
  });
});

describe("webhook and API token events (#40)", () => {
  it.each([
    ["webhook.created", "Added a webhook"],
    ["webhook.updated", "Changed a webhook"],
    ["webhook.deleted", "Deleted a webhook"],
    ["webhook.secret_rotated", "Made a new webhook signing secret"],
    ["webhook.disabled", "Webhook switched off after failing for a day"],
    ["api_token.created", "Created an API token"],
    ["api_token.revoked", "Revoked an API token"],
  ])("%s reads %s", (action, label) => {
    expect(eventLabel(action)).toBe(label);
  });

  it("say which webhook, what changed, and why Keevah switched one off", () => {
    expect(eventSummary(event("webhook.created", { webhook: "CRM", site: "https://crm.example.com" }))).toBe("CRM");
    expect(
      eventSummary(event("webhook.updated", { webhook: "CRM", changes: { events: [[], []], on: [true, false] } })),
    ).toBe("CRM · changed events, on or off");
    expect(eventSummary(event("webhook.disabled", { webhook: "CRM", reason: "Its receiver failed" }))).toBe(
      "CRM · Its receiver failed",
    );
  });

  it("name a token by its name and prefix", () => {
    expect(eventSummary(event("api_token.revoked", { name: "CRM", prefix: "kv_0123456789ab" }))).toBe(
      "CRM (kv_0123456789ab…)",
    );
  });
});

describe("caller data request events (#37)", () => {
  it.each([
    ["caller_data.searched", "Searched for a caller's data"],
    ["caller_data.exported", "Exported a caller's data"],
    ["caller_data.erased", "Erased a caller's data"],
    ["caller_data.opt_out_added", "Stopped recording and transcribing a number"],
    ["caller_data.opt_out_removed", "Started recording and transcribing a number again"],
  ])("%s reads %s", (action, label) => {
    expect(eventLabel(action)).toBe(label);
  });

  it("name the caller by a reference and say how much, never the number", () => {
    const ref = "0123456789abcdef";
    expect(
      eventSummary(event("caller_data.erased", { caller_ref: ref, erased: { calls: 4, contacts: 1, unsaved_calls: 0 } })),
    ).toBe("Caller 01234567 · erased 4 calls, 1 contact");
    expect(eventSummary(event("caller_data.exported", { caller_ref: ref, exported: { calls: 1 } }))).toBe("Caller 01234567 · 1 call");
    expect(eventSummary(event("caller_data.searched", { by: "name", found: { numbers: 2 } }))).toBe("By name · 2 numbers found");
    expect(eventSummary(event("caller_data.opt_out_added", { caller_ref: ref }))).toBe("Caller 01234567");
  });
});

describe("report downloads", () => {
  it("summarise the report, format and rows", () => {
    expect(eventLabel("reports.exported")).toBe("Downloaded a report");
    expect(eventSummary(event("reports.exported", { report: "department_summary", format: "xlsx", rows: 12, filters: {} })))
      .toBe("Department summary as Excel, 12 rows");
    expect(eventSummary(event("reports.exported", { report: "call_detail", format: "pdf", rows: 1, filters: {} })))
      .toBe("Call detail as PDF, 1 row");
  });
  it("names a custom report's download, and its template", () => {
    expect(eventSummary(event("reports.exported", { report: "custom", format: "pdf", rows: 12 }))).toBe("Custom report as PDF, 12 rows");
    expect(eventSummary(event("reports.template_saved", { report: "custom" }))).toBe("Custom report");
  });
  it("name the background download's steps", () => {
    expect(["requested", "ready", "downloaded", "failed", "expired"].map((s) => eventLabel(`reports.export_${s}`))).toEqual([
      "Asked for a report download", "Report download ready", "Downloaded a prepared report",
      "Couldn't prepare a report download", "A report download expired"]);
    expect(eventSummary(event("reports.export_ready", { report: "call_detail", format: "xlsx", rows: 12345 })))
      .toBe("Call detail as Excel, 12,345 rows");
  });
  it("give a plain reason for a failed or expired download, and never a caller or a template name", () => {
    expect(eventSummary(event("reports.export_failed", { report: "call_detail", format: "pdf", rows: 9000, reason: "storage", template: 5, filters: { caller: "0501234567" } })))
      .toBe("Call detail as PDF, 9,000 rows. The file could not be stored.");
    expect(eventSummary(event("reports.export_expired", { report: "call_detail", format: "csv", rows: 1, reason: "time" })))
      .toBe("Call detail as CSV, 1 row. Kept for a day.");
    expect(eventSummary(event("reports.export_failed", { report: "call_detail", format: "csv", reason: "something_new" })))
      .toBe("Call detail as CSV");
  });
  it("word every reason the backend writes; only a caller erase expires with reason erased", () => {
    const why = (action: string, reason: string) =>
      eventSummary(event(`reports.export_${action}`, { report: "call_detail", format: "csv", reason }));
    expect(why("expired", "erased")).toBe("Call detail as CSV. A caller's data was erased.");
    expect(why("failed", "template_refused")).toBe("Call detail as CSV. The template no longer allowed it.");
    expect(why("failed", "timeout")).toBe("Call detail as CSV. It took too long to build.");
    expect(why("failed", "crashed")).toBe("Call detail as CSV. The build stopped unexpectedly.");
    for (const [action, reason] of [["failed", "error"], ["failed", "storage"], ["failed", "access_changed"],
      ["failed", "interrupted"], ["failed", "template_deleted"], ["expired", "time"], ["expired", "retention"],
      ["expired", "missing"]] as const) {
      expect(why(action, reason)).toMatch(/^Call detail as CSV\. \S/);
    }
    expect(why("failed", "access")).toBe("Call detail as CSV"); // never written: no wording kept for it
  });
});

describe("report template events", () => {
  it("have plain labels", () => {
    expect(eventLabel("reports.template_saved")).toBe("Saved a report template");
    expect(eventLabel("reports.template_changed")).toBe("Changed a report template");
    expect(eventLabel("reports.template_shared")).toBe("Shared a report template");
    expect(eventLabel("reports.template_cloned")).toBe("Cloned a report template");
    expect(eventLabel("reports.template_deleted")).toBe("Deleted a report template");
    expect(eventLabel("reports.template_shares_removed")).toBe("Took a removed department off report templates");
    expect(eventLabel("user.deleted")).toBe("Deleted an account");
  });
  it("name the report, who the template is shared with, and why it went", () => {
    expect(eventSummary(event("reports.template_saved", { report: "call_detail", filters: {}, shares: { roles: 0, departments: 0 } }))).toBe("Call detail");
    expect(eventSummary(event("reports.template_changed", { report: "put_through", changed: ["name"] }))).toBe("Put through");
    expect(eventSummary(event("reports.template_cloned", { report: "call_detail", from_template: 3 }))).toBe("Call detail");
    expect(eventSummary(event("reports.template_shared", { roles: [3, 4], departments: ["billing"] }))).toBe("With 2 roles and 1 department");
    expect(eventSummary(event("reports.template_shared", { roles: [3], departments: [] }))).toBe("With 1 role");
    expect(eventSummary(event("reports.template_shared", { roles: [], departments: [] }))).toBe("Private");
    expect(eventSummary(event("reports.template_deleted", { report: "put_through", shares: 0 }))).toBe("Put through");
    expect(eventSummary(event("reports.template_deleted", { report: "put_through", shares: 0, why: "owner_removed" }))).toBe("Put through, with its owner");
    expect(eventSummary(event("reports.template_deleted", { report: "put_through", shares: 0, why: "owner_deleted" }))).toBe("Put through, with its owner");
    expect(eventSummary(event("reports.template_shares_removed", { departments: ["billing"], shares: 2 }))).toBe("Billing, 2 shares");
  });
  it("count templates in an erased caller data summary", () => {
    expect(eventSummary(event("caller_data.erased", { erased: { calls: 1, report_templates: 2 } }))).toBe("erased 1 call, 2 report templates");
    expect(eventSummary(event("caller_data.erased", { erased: { calls: 1, report_downloads: 1 } }))).toBe("erased 1 call, 1 report download");
  });
});

describe("scheduled report email events", () => {
  const ACTIONS = ["created", "changed", "paused", "resumed", "deleted", "sent", "skipped", "failed", "unsubscribed", "send_requested"];

  it("label every action the backend writes", () => {
    for (const name of ACTIONS) {
      const action = `reports.schedule_${name}`;
      expect(eventLabel(action), action).not.toBe(humanize(action.replace(".", " ")));
    }
    expect(eventLabel("reports.schedule_created")).toBe("Scheduled a report email");
    expect(eventLabel("reports.schedule_sent")).toBe("Emailed a scheduled report");
    expect(eventLabel("reports.schedule_unsubscribed")).toBe("Stopped getting a report email");
    expect(eventLabel("tenant.report_attachment_domains_changed")).toBe("Changed the allowed email domains for report attachments");
  });

  it("read a downgraded send by ids only, never an address", () => {
    const sent = event("reports.schedule_sent", {
      recipient: 5, delivery: "link", rows: 12, downgraded: "domain", filters: { callers: "all" }, report: "call_detail",
    });
    expect(eventSummary(sent)).toBe("To a member (#5) as a link, 12 rows, a link instead (address not at an allowed domain)");
    expect(eventSummary(event("reports.schedule_sent", { recipient: 5, delivery: "attachment", format: "xlsx", rows: 1, downgraded: null })))
      .toBe("To a member (#5) as Excel, 1 row");
    expect(eventSummary(event("reports.schedule_sent", { recipient: 5, delivery: "link", rows: 3, downgraded: "no_export" })))
      .toContain("(no Download reports)");
    expect(eventSummary(event("reports.schedule_sent", { recipient: 5, delivery: "link", rows: 3, downgraded: "too_large" })))
      .toContain("(file over 10 MB)");
  });

  it("read every skip and failure reason in words", () => {
    const reasons: Record<string, string> = {
      inactive: "The person is no longer an active member",
      no_access: "The person can't use this organisation any more",
      no_reports_view: "The person can't see reports",
      template_not_shared: "The person can't open the template",
      erased_during_build: "Caller data was erased while the report was being made",
      send_failed: "The email couldn't be sent",
      organisation_off: "The organisation is switched off",
      no_server: "No email server is set up",
      no_tls: "The email server doesn't use TLS",
      interrupted: "Keevah restarted while it was sending",
      no_calls_view: "Can't view call logs",
      preparing: "Caller numbers were still being prepared",
    };
    for (const [reason, words] of Object.entries(reasons)) {
      expect(eventSummary(event("reports.schedule_failed", { reason }))).toBe(words);
      expect(eventSummary(event("reports.schedule_skipped", { reason }))).toBe(words);
    }
  });

  it("read a pause about the owner, never as you", () => {
    expect(eventSummary(event("reports.schedule_paused", { reason: "owner_access" })))
      .toBe("Paused: the owner can't schedule this report any more");
    expect(eventSummary(event("reports.schedule_skipped", { reason: "template_hidden" })))
      .toBe("Paused: the owner can no longer open the template");
    expect(eventSummary(event("reports.schedule_paused", { reason: "template_changed" })))
      .toBe("Paused: someone other than the owner changed the template");
    expect(eventSummary(event("reports.schedule_paused", { reason: "failures" }))).toBe("Paused after 3 failed sends in a row");
    // a run ended by a pause keeps the pause code as its reason
    expect(eventSummary(event("reports.schedule_skipped", { reason: "unreadable" }))).toContain("can no longer be read");
  });

  it("read the allowed domains from and to", () => {
    const changed = (before: string[], after: string[]) => eventSummary(event("tenant.report_attachment_domains_changed", { before, after }));
    expect(changed([], ["acme.test"])).toBe("From none to acme.test");
    expect(changed(["a.test", "b.test"], [])).toBe("From a.test, b.test to none");
  });
});

describe("per-person access and platform defaults", () => {
  it("label the new events", () => {
    expect(eventLabel("user.access_changed")).toBe("Changed what someone can see or do");
    expect(eventLabel("platform.defaults_updated")).toBe("Changed what new organisations start with");
  });

  it("word an extra access change and the Appointments switch plainly", () => {
    expect(eventSummary(event("user.access_changed", { changes: { extra_caps: [[], ["contacts.edit", "contacts.view"]] } }))).toBe(
      "Extra access: none → Add and edit contacts, View contacts",
    );
    expect(eventSummary(event("user.access_changed", { changes: { extra_caps: [[], ["guide.ask", "guide.view"]] } }))).toBe(
      "Extra access: none → Ask for help, About Keevah",
    );
    expect(eventSummary(event("tenant.updated", { changes: { appointments_enabled: [true, false] } }))).toBe("Appointments: on → off");
    expect(eventSummary(event("platform.defaults_updated", { changes: { appointments_enabled: [true, false] } }))).toBe(
      "Appointments: on → off",
    );
  });

  it("words the branding events", () => {
    expect(eventLabel("tenant.branding_allowed")).toBe("Changed whether branding is allowed");
    expect(eventSummary(event("tenant.branding_allowed", { changes: { branding_allowed: [false, true] } }))).toBe("Allow branding: off → on");
    expect(eventLabel("tenant.branding_updated")).toBe("Changed the organisation's branding");
    expect(eventSummary(event("tenant.branding_updated", { changes: { brand_color: [null, "#336699"], logo_light: "changed", logo_dark: "removed" } }))).toBe(
      "Brand colour: none → #336699 · Light logo changed · Dark logo removed",
    );
  });

  it("names a theme and a typeface as the Branding page does", () => {
    expect(
      eventSummary(event("branding.theme_changed", {
        changes: { theme: ["keevah", "high_contrast"], accent_color: [null, "#1a3d7c"], font: ["fira_sans", "uploaded"] },
      })),
    ).toBe("Theme: Keevah → High Contrast · Accent colour: none → #1a3d7c · Typeface: Fira Sans → Uploaded font");
    expect(eventSummary(event("branding.theme_changed", { changes: { font: ["ibm_plex_sans_arabic", "inter"] } }))).toBe(
      "Typeface: IBM Plex Sans Arabic → Inter",
    );
    // A key this build doesn't know is shown as it is.
    expect(eventSummary(event("branding.theme_changed", { changes: { theme: ["keevah", "ocean"] } }))).toBe("Theme: Keevah → ocean");
  });

  it("says which font file was uploaded or removed, and when the typeface went back to Fira Sans", () => {
    const upload = { slot: "700", bytes: 41000, sha256: "ab".repeat(32), filename: "acme-bold.woff2", licence_confirmed: true, replaced: [] };
    expect(eventLabel("branding.font_uploaded")).toBe("Uploaded a font");
    expect(eventSummary(event("branding.font_uploaded", upload))).toBe("Bold (700) · acme-bold.woff2");
    expect(eventSummary(event("branding.font_uploaded", { ...upload, slot: "variable", filename: "acme-vf.woff2", replaced: ["400", "700"] }))).toBe(
      "Variable (all weights) · acme-vf.woff2 · replaced Regular (400), Bold (700)",
    );
    expect(eventLabel("branding.font_removed")).toBe("Removed a font");
    expect(eventSummary(event("branding.font_removed", { slot: "500" }))).toBe("Medium (500)");
    expect(eventSummary(event("branding.font_removed", { slot: "400", font: ["uploaded", "fira_sans"] }))).toBe(
      "Regular (400) · Typeface: Uploaded font → Fira Sans",
    );
  });
});

describe("the sign-in page event", () => {
  it("words a welcome line change", () => {
    expect(eventLabel("branding.signin_changed")).toBe("Changed the organisation's sign-in page");
    expect(eventSummary(event("branding.signin_changed", { changes: { signin_welcome: [null, "Welcome to Acme"] } }))).toBe(
      "Welcome line: none → Welcome to Acme",
    );
  });
});

describe("delivery lines (#71)", () => {
  const line = (action: string, details: Record<string, unknown>) => event(action, details);

  it("words the new actions", () => {
    expect(eventLabel("call_logs.email_sent")).toBe("Emailed a call");
    expect(eventLabel("call_logs.email_failed")).toBe("Couldn't email a call");
    expect(eventLabel("call_logs.email_not_sent")).toBe("Didn't email a call");
    expect(eventLabel("call_logs.viewed")).toBe("Opened a call");
    expect(eventLabel("call_logs.transcript_viewed")).toBe("Read a call's transcript");
    expect(eventLabel("audit.exported")).toBe("Exported the audit log");
  });

  it("says what was sent and to whom", () => {
    expect(eventSummary(line("call_logs.email_sent", { kind: "transfer_notes", intended: { type: "department", name: "Sales" } }))).toBe("Call notes to Sales department");
    expect(eventSummary(line("call_logs.email_sent", { kind: "transfer_notes", intended: { type: "department", name: "billing" } }))).toBe("Call notes to Billing department");
    expect(eventSummary(line("call_logs.email_sent", { kind: "share", intended: { type: "member", name: "Sara Ali" } }))).toBe("Shared with Sara Ali");
    expect(eventSummary(line("call_logs.email_sent", { kind: "summary", intended: { type: "org" } }))).toBe("Summary to your organisation's address");
    expect(eventSummary(line("call_logs.email_sent", { kind: "resend", intended: { type: "staff", name: "Omar" } }))).toBe("Summary sent again to Omar");
    expect(eventSummary(line("call_logs.email_sent", { kind: "return_call", intended: { type: "member", name: "Omar" } }))).toBe("Return-call message to Omar");
    expect(eventSummary(line("call_logs.email_sent", { kind: "meeting_notes", intended: { type: "member", name: "Omar" } }))).toBe("Meeting notes to Omar");
  });

  it("copes with a missing recipient and adds the reason", () => {
    expect(eventSummary(line("call_logs.email_failed", { kind: "summary", result: "failed", reason: "Mailbox full" }))).toBe("Summary to Unknown recipient. Mailbox full");
  });

  it("puts the reason codes in words and leaves a server's own message alone", () => {
    const why = (reason: string) => eventSummary(line("call_logs.email_not_sent", { kind: "meeting_notes", intended: { type: "member", name: "Omar" }, reason }));
    expect(why("no_tls")).toBe("Meeting notes to Omar. The email server isn't encrypted");
    expect(why("no_address")).toBe("Meeting notes to Omar. No address on file");
    expect(why("not_allowed")).toBe("Meeting notes to Omar. This address can't receive notes");
    expect(why("550 Mailbox unavailable")).toBe("Meeting notes to Omar. 550 Mailbox unavailable");
  });
});
