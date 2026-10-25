// How the dashboard writes its numbers: whole minutes, "11 h 33 min", "3:16".

export const count = (n: number) => n.toLocaleString("en-GB");

/** 2.5 -> "2.5", 3 -> "3.0": an average, always to one decimal so a column of them lines up. */
export const oneDecimal = (n: number) => n.toLocaleString("en-GB", { minimumFractionDigits: 1, maximumFractionDigits: 1 });

export const wholeMinutes = (seconds: number) => Math.round(seconds / 60);

export function hoursAndMinutes(minutes: number): string {
  return `${Math.floor(minutes / 60)} h ${minutes % 60} min`;
}

/** 12 -> "12 s ago", 185 -> "3 min ago": how long since the numbers or the checks were fetched. */
export function ago(seconds: number): string {
  return seconds < 60 ? `${seconds} s ago` : `${Math.floor(seconds / 60)} min ago`;
}

/** 196 -> "3:16" */
export function minutesSeconds(seconds: number): string {
  return `${Math.floor(seconds / 60)}:${String(seconds % 60).padStart(2, "0")}`;
}
