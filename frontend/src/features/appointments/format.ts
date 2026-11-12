import { parseUtc } from "@/lib/format";
import type { Appointment, AppointmentHistory } from "./api";

const formatters = new Map<string, Intl.DateTimeFormat>();
function formatterFor(zone: string): Intl.DateTimeFormat {
  let f = formatters.get(zone);
  if (!f) {
    const options = {
      weekday: "short",
      day: "numeric",
      month: "short",
      year: "numeric",
      hour: "2-digit",
      minute: "2-digit",
      hourCycle: "h23",
    } as const;
    try {
      f = new Intl.DateTimeFormat("en-GB", { ...options, timeZone: zone });
    } catch {
      f = new Intl.DateTimeFormat("en-GB", { ...options, timeZone: "UTC" });
    }
    formatters.set(zone, f);
  }
  return f;
}

/**
 * "Tue 18 Nov, 10:30" in the appointment's own time zone (the organisation's when it was booked), with the year
 * when it isn't this year's: "Tue 18 Nov 2025, 10:30".
 */
export function formatWhen(value: string | null | undefined, zone: string, now: Date = new Date()): string {
  const date = parseUtc(value);
  if (!date) return "—";
  const f = formatterFor(zone);
  const get = (at: Date, type: string) => f.formatToParts(at).find((p) => p.type === type)?.value ?? "";
  const year = get(date, "year");
  const day = `${get(date, "weekday")} ${get(date, "day")} ${get(date, "month")}${year === get(now, "year") ? "" : ` ${year}`}`;
  return `${day}, ${get(date, "hour")}:${get(date, "minute")}`;
}

export const STATUS_LABELS: Record<Appointment["status"], string> = { booked: "Booked", cancelled: "Cancelled" };

const ACTION_WORDS: Record<AppointmentHistory["action"], string> = {
  booked: "booked",
  rescheduled: "rescheduled",
  cancelled: "cancelled",
};

/** What happened to the appointment on this call, in order: "booked", "rescheduled from Mon 17 Nov, 09:00", "cancelled". */
export function onThisCall(appointment: Appointment, callUuid: string | null): string[] {
  if (!callUuid) return [];
  return appointment.history
    .filter((h) => h.call_uuid === callUuid)
    .map((h) =>
      h.action === "rescheduled" && h.from
        ? `rescheduled from ${formatWhen(h.from, appointment.time_zone)}`
        : (ACTION_WORDS[h.action] ?? h.action),
    );
}
