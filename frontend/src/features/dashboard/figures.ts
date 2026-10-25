// How the dashboard writes its numbers: whole minutes, "11 h 33 min", "3:16".

export const count = (n: number) => n.toLocaleString("en-GB");

export const wholeMinutes = (seconds: number) => Math.round(seconds / 60);

export function hoursAndMinutes(minutes: number): string {
  return `${Math.floor(minutes / 60)} h ${minutes % 60} min`;
}

/** 196 -> "3:16" */
export function minutesSeconds(seconds: number): string {
  return `${Math.floor(seconds / 60)}:${String(seconds % 60).padStart(2, "0")}`;
}
