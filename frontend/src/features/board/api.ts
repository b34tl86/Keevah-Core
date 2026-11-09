import { queryOptions } from "@tanstack/react-query";
import { api } from "@/lib/api";

/** GET /api/board: one row per organisation the signed-in user may see. Timestamps are naive UTC. */
export interface BoardRow {
  id: number;
  name: string;
  is_active: boolean;
  receptionist_name: string | null;
  ai_voice: string;
  time_zone: string;
  open: boolean;
  hours_set: boolean;
  /** "tomorrow at 09:00", "Sunday at 09:00"; null while open or when no hours are set. */
  reopens: string | null;
  /** Today's opening periods in local time, e.g. [["09:00", "18:00"]]. */
  hours_today: string[][];
  calls_today: number;
  call_times_today: string[];
  last_call_at: string | null;
  live_calls: number;
  ai_problems_24h: number;
  /** null: hidden from this person (they see only some departments). */
  failed_emails_24h: number | null;
}

export interface Board {
  generated_at: string;
  organisations: BoardRow[];
}

export const boardKey = ["board"] as const;

export const boardQuery = () =>
  queryOptions({
    queryKey: boardKey,
    queryFn: ({ signal }) => api.get<Board>("/api/board", undefined, signal),
    refetchInterval: 30_000,
    refetchIntervalInBackground: false,
  });
