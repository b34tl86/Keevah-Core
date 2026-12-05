// Appointment booking (issue #39): the platform's Google and Microsoft 365 apps (super admins), each organisation's
// connected calendars and booking settings (appointments.manage), the OAuth return, and the appointments Keevah
// booked on calls (appointments.view). Datetimes from the API are naive UTC, as everywhere else.
import { keepPreviousData, queryOptions } from "@tanstack/react-query";
import { api } from "@/lib/api";

export type CalendarProvider = "google" | "microsoft";
export type CalendarOwnerKind = "organisation" | "department" | "person";

export const PROVIDER_LABELS: Record<CalendarProvider, string> = {
  google: "Google",
  microsoft: "Microsoft 365",
};

// ---- Platform: the calendar apps (super admins)

export interface CalendarApps {
  redirect_uri: string;
  google: { client_id: string | null; has_secret: boolean };
  microsoft: { client_id: string | null; has_secret: boolean; tenant: string };
}

/** A secret left out (or null) keeps the saved one; client_id "" removes that provider. */
export interface CalendarAppsUpdate {
  google?: { client_id: string; client_secret?: string | null };
  microsoft?: { client_id: string; client_secret?: string | null; tenant?: string };
}

/** What new organisations start with (GET and PUT /api/system/platform-defaults, operators). */
export interface PlatformDefaults {
  appointments_enabled: boolean;
}

// ---- Organisation: calendars and booking settings (appointments.manage)

export interface Calendar {
  id: number;
  provider: CalendarProvider;
  owner_kind: CalendarOwnerKind;
  owner_name: string | null;
  label: string;
  account: string | null;
  status: "connected" | "reconnect";
  created_at: string;
  created_by: string | null;
}

export interface Calendars {
  providers: Record<CalendarProvider, boolean>;
  owners: { departments: string[]; people: string[] };
  calendars: Calendar[];
}

export interface ConnectCalendar {
  provider: CalendarProvider;
  owner_kind: CalendarOwnerKind;
  owner_name?: string | null;
  reconnect_id?: number | null;
}

export type Weekday = "mon" | "tue" | "wed" | "thu" | "fri" | "sat" | "sun";
export type BookableHours = Partial<Record<Weekday, Array<[string, string]>>>;

export interface AppointmentType {
  /** null for a new one. */
  id: string | null;
  name: string;
  minutes: number;
  buffer_before: number;
  buffer_after: number;
  calendar_id: number | null;
}

export interface AppointmentSettingsUpdate {
  enabled: boolean;
  hours: BookableHours;
  days_ahead: number;
  min_notice_minutes: number;
  slot_step_minutes: 15 | 30 | 60;
  types: AppointmentType[];
}

export interface AppointmentSettings extends AppointmentSettingsUpdate {
  /** Whether booking can run: a calendar is connected and a type books into it. */
  ready: boolean;
  why_not: string | null;
  time_zone: string;
}

// ---- Appointments (appointments.view)

export type AppointmentWhen = "upcoming" | "past" | "all";

export interface AppointmentHistory {
  action: "booked" | "rescheduled" | "cancelled";
  at: string;
  call_uuid: string | null;
  from?: string | null;
}

export interface Appointment {
  id: number;
  type_name: string;
  start_at: string;
  end_at: string;
  time_zone: string;
  caller_name: string | null;
  caller_number: string | null;
  caller_email: string | null;
  notes: string | null;
  status: "booked" | "cancelled";
  provider: string;
  calendar_label: string | null;
  call_id: number | null;
  call_uuid: string | null;
  created_at: string;
  history: AppointmentHistory[];
}

export interface AppointmentPage {
  items: Appointment[];
  total: number;
  page: number;
  page_size: number;
}

export interface AppointmentFilters {
  tenant_id?: number;
  when: AppointmentWhen;
  call_id?: number;
}

export const APPOINTMENTS_PAGE_SIZE = 25;

export const appointmentKeys = {
  calendarApps: ["calendar-apps"] as const,
  platformDefaults: ["platform-defaults"] as const,
  calendars: (tenantId: number) => ["calendars", tenantId] as const,
  settings: (tenantId: number) => ["appointment-settings", tenantId] as const,
  list: (filters: AppointmentFilters, page: number) => ["appointments", filters, page] as const,
  all: ["appointments"] as const,
};

export const calendarAppsQuery = () =>
  queryOptions({
    queryKey: appointmentKeys.calendarApps,
    queryFn: ({ signal }) => api.get<CalendarApps>("/api/system/calendar-apps", undefined, signal),
  });

export const platformDefaultsQuery = () =>
  queryOptions({
    queryKey: appointmentKeys.platformDefaults,
    queryFn: ({ signal }) => api.get<PlatformDefaults>("/api/system/platform-defaults", undefined, signal),
  });

export const calendarsQuery = (tenantId: number) =>
  queryOptions({
    queryKey: appointmentKeys.calendars(tenantId),
    queryFn: ({ signal }) => api.get<Calendars>(`/api/tenants/${tenantId}/calendars`, undefined, signal),
  });

export const appointmentSettingsQuery = (tenantId: number) =>
  queryOptions({
    queryKey: appointmentKeys.settings(tenantId),
    queryFn: ({ signal }) => api.get<AppointmentSettings>(`/api/tenants/${tenantId}/appointment-settings`, undefined, signal),
  });

export const appointmentsQuery = (filters: AppointmentFilters, page = 1) =>
  queryOptions({
    queryKey: appointmentKeys.list(filters, page),
    queryFn: ({ signal }) =>
      api.get<AppointmentPage>("/api/appointments", { ...filters, page, page_size: APPOINTMENTS_PAGE_SIZE }, signal),
    placeholderData: keepPreviousData,
  });

export const appointmentApi = {
  savePlatformDefaults: (body: PlatformDefaults) => api.put<PlatformDefaults>("/api/system/platform-defaults", body),
  saveCalendarApps: (body: CalendarAppsUpdate) => api.put<CalendarApps>("/api/system/calendar-apps", body),
  /** The address to send the browser to, at Google or Microsoft. */
  connect: (tenantId: number, body: ConnectCalendar) =>
    api.post<{ authorize_url: string }>(`/api/tenants/${tenantId}/calendars/connect`, body),
  disconnect: (tenantId: number, calendarId: number) => api.delete(`/api/tenants/${tenantId}/calendars/${calendarId}`),
  saveSettings: (tenantId: number, body: AppointmentSettingsUpdate) =>
    api.put<AppointmentSettings>(`/api/tenants/${tenantId}/appointment-settings`, body),
  /** 400 with the reason when the provider refused or the state is stale. */
  finish: (body: { state: string; code: string | null; error: string | null }) =>
    api.post<{ tenant_id: number; calendar: Calendar }>("/api/calendars/oauth/finish", body),
};

/** Whose calendar it is, in words: "The organisation", "Sales (department)", "Sara Ali". */
export function ownerLine(calendar: Pick<Calendar, "owner_kind" | "owner_name">): string {
  if (calendar.owner_kind === "organisation" || !calendar.owner_name) return "The organisation";
  return calendar.owner_kind === "department" ? `${calendar.owner_name} (department)` : calendar.owner_name;
}
