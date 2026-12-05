// Test fixtures for the appointment booking pages, as the API answers them.
import { http, HttpResponse } from "msw";
import { server } from "@/test/msw";
import type { Appointment, AppointmentSettings, Calendar, CalendarApps, Calendars } from "./api";

export function makeCalendar(overrides: Partial<Calendar> = {}): Calendar {
  return {
    id: 3,
    provider: "google",
    owner_kind: "organisation",
    owner_name: null,
    label: "Front desk",
    account: "desk@acme.test",
    status: "connected",
    created_at: "2026-11-01T09:00:00",
    created_by: "Ada Admin",
    ...overrides,
  };
}

export function makeCalendars(overrides: Partial<Calendars> = {}): Calendars {
  return {
    providers: { google: true, microsoft: true },
    owners: { departments: ["Sales", "Support"], people: ["Sara Ali", "Omar Haddad"] },
    calendars: [makeCalendar()],
    ...overrides,
  };
}

export function makeAppointmentSettings(overrides: Partial<AppointmentSettings> = {}): AppointmentSettings {
  return {
    enabled: true,
    ready: true,
    why_not: null,
    time_zone: "Asia/Dubai",
    hours: { mon: [["09:00", "13:00"], ["14:00", "17:00"]], tue: [["09:00", "17:00"]] },
    days_ahead: 30,
    min_notice_minutes: 120,
    slot_step_minutes: 30,
    types: [{ id: "t1", name: "Consultation", minutes: 30, buffer_before: 0, buffer_after: 10, calendar_id: 3 }],
    ...overrides,
  };
}

export function makeCalendarApps(overrides: Partial<CalendarApps> = {}): CalendarApps {
  return {
    redirect_uri: "https://keevah.acme.test/calendar/callback",
    google: { client_id: "123.apps.googleusercontent.com", has_secret: true },
    microsoft: { client_id: null, has_secret: false, tenant: "common" },
    ...overrides,
  };
}

export function makeAppointment(overrides: Partial<Appointment> = {}): Appointment {
  return {
    id: 11,
    type_name: "Consultation",
    start_at: "2026-11-18T06:30:00",
    end_at: "2026-11-18T07:00:00",
    time_zone: "Asia/Dubai",
    caller_name: "Alice Wong",
    caller_number: "+971501234567",
    caller_email: null,
    notes: null,
    status: "booked",
    provider: "google",
    calendar_label: "Front desk",
    call_id: 101,
    call_uuid: "4f3c2a1e-8b7d-4c6e-9f0a-1b2c3d4e5f60",
    created_at: "2026-11-12T08:00:00",
    history: [{ action: "booked", at: "2026-11-12T08:00:00", call_uuid: "4f3c2a1e-8b7d-4c6e-9f0a-1b2c3d4e5f60" }],
    ...overrides,
  };
}

/** GETs for the Appointments settings page and the Integrations page. */
export function mockAppointmentApi({
  calendars = makeCalendars(),
  settings = makeAppointmentSettings(),
  apps = makeCalendarApps(),
}: { calendars?: Calendars; settings?: AppointmentSettings; apps?: CalendarApps } = {}) {
  server.use(
    http.get("/api/tenants/:id/calendars", () => HttpResponse.json(calendars)),
    http.get("/api/tenants/:id/appointment-settings", () => HttpResponse.json(settings)),
    http.get("/api/system/calendar-apps", () => HttpResponse.json(apps)),
    http.get("/api/system/platform-defaults", () => HttpResponse.json({ appointments_enabled: true })),
  );
}
