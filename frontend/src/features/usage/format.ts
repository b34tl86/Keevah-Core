// Months and figures on the usage pages.

const monthName = new Intl.DateTimeFormat("en-GB", { month: "long", year: "numeric", timeZone: "UTC" });
const counts = new Intl.NumberFormat("en-GB");
const money = new Intl.NumberFormat("en-GB", { minimumFractionDigits: 2, maximumFractionDigits: 2 });
// Rates are small (0.015 a minute): keep their digits, at least two.
const rates = new Intl.NumberFormat("en-GB", { minimumFractionDigits: 2, maximumFractionDigits: 6 });

const MONTH = /^(\d{4})-(0[1-9]|1[0-2])$/;

/** "2026-10" (as the API sends months) or null for anything else. */
export function parseMonth(value: string | null | undefined): string | null {
  return value && MONTH.test(value) ? value : null;
}

/** "2026-10" -> "October 2026". */
export function formatMonth(month: string): string {
  const m = MONTH.exec(month);
  return m ? monthName.format(Date.UTC(Number(m[1]), Number(m[2]) - 1, 1)) : month;
}

/** UTC+14, the latest time zone: where each month starts first. */
const LATEST_ZONE_MS = 14 * 60 * 60 * 1000;

/**
 * This month and the `count - 1` before it, newest first, on the calendar of the latest time zone (UTC+14), as the
 * API's "this month" is: a month counts as begun once it has begun anywhere.
 */
export function recentMonths(count: number, now: Date = new Date()): string[] {
  const out: string[] = [];
  const latest = new Date(now.getTime() + LATEST_ZONE_MS);
  let year = latest.getUTCFullYear();
  let month = latest.getUTCMonth() + 1;
  for (let i = 0; i < count; i++) {
    out.push(`${year}-${String(month).padStart(2, "0")}`);
    month -= 1;
    if (month === 0) {
      year -= 1;
      month = 12;
    }
  }
  return out;
}

/** 1234 -> "1,234". */
export const formatCount = (n: number) => counts.format(n);

/** 1234.5 -> "1,234.50". */
export const formatMoney = (n: number) => money.format(n);

/** 0.015 -> "0.015"; 1 -> "1.00". */
export const formatRate = (n: number) => rates.format(n);
