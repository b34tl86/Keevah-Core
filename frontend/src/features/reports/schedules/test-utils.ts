import { http, HttpResponse } from "msw";
import { server } from "@/test/msw";
import type { RecipientOptions, Schedule, ScheduleRecipient } from "./types";

export const makePerson = (overrides: Partial<ScheduleRecipient> = {}): ScheduleRecipient => ({
  membership_id: 11, name: "Mo Manager", email: "manager@example.com", is_you: true, can_open: true, ...overrides,
});

export const makeSchedule = (overrides: Partial<Schedule> = {}): Schedule => ({
  id: 3, template_id: 12, template_name: "Weekly sales", every: "week", at: "08:00", weekday: 0, monthday: 1, time_zone: "UTC",
  delivery: "link", format: "pdf", recipients: [makePerson()], status: "active", paused_reason: null,
  next_run_at: "2026-11-30T08:00:00", last_run: null, send_now_pending: false, ...overrides,
});

/** GET /api/report-schedules/recipients. */
export function mockRecipients(options: Partial<RecipientOptions> = {}) {
  server.use(http.get("/api/report-schedules/recipients", () =>
    HttpResponse.json({ people: [makePerson()], attachments_allowed: true, organisation: "Acme Corp", time_zone: "UTC", ...options })));
}

/** GET /api/report-schedules. */
export function mockSchedules(list: Schedule[]) {
  server.use(http.get("/api/report-schedules", () => HttpResponse.json(list)));
}

/** POST /api/report-schedules (create). Returns the bodies; `failure` answers with that status and detail. */
export function mockCreate(failure?: { status: number; detail: string }) {
  const bodies: unknown[] = [];
  server.use(http.post("/api/report-schedules", async ({ request }) => {
    bodies.push(await request.json());
    return failure ? HttpResponse.json({ detail: failure.detail }, { status: failure.status }) : HttpResponse.json(makeSchedule(), { status: 201 });
  }));
  return bodies;
}
