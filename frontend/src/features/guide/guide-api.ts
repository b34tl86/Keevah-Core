// The guide's links into the manuals. About Keevah itself asks the server for nothing: its steps, cards and what's
// new ship inside the dashboard (content.ts, whats-new.json). The manuals' reading view reads its sections from
// /api/guide/sections.

import { queryOptions } from "@tanstack/react-query";
import { api } from "@/lib/api";

/** The manuals' index, in the reading view. */
export const MANUALS_PATH = "/about/guide";


export type Manual = "admin" | "using";

/** One piece of a line: its words, and how they are set. `href` is a dashboard page or an https:// address. */
export interface Inline {
  text: string;
  bold?: boolean;
  code?: boolean;
  href?: string;
}

export type Block =
  | { type: "heading"; level: number; text: string }
  | { type: "paragraph"; inlines: Inline[] }
  | { type: "list"; ordered: boolean; depth: number; items: Inline[][]; start?: number | null }
  | { type: "table"; header: Inline[][]; rows: Inline[][][] }
  | { type: "code"; text: string };

export interface SectionSummary {
  anchor: string;
  title: string;
  manual: Manual;
  path: string[];
}

export interface Section extends SectionSummary {
  blocks: Block[];
}

export const guideKeys = {
  all: ["guide"] as const,
  sections: ["guide", "sections"] as const,
  section: (anchor: string) => ["guide", "sections", anchor] as const,
};

export const sectionsQuery = () =>
  queryOptions({
    queryKey: guideKeys.sections,
    queryFn: ({ signal }) => api.get<SectionSummary[]>("/api/guide/sections", undefined, signal),
    select: inReadingOrder,
  });

export const sectionQuery = (anchor: string) =>
  queryOptions({
    queryKey: guideKeys.section(anchor),
    queryFn: ({ signal }) => api.get<Section>(`/api/guide/sections/${encodeURIComponent(anchor)}`, undefined, signal),
  });

/** The manuals, in the order the index shows them, with the titles of their files. */
export const MANUALS: { id: Manual; title: string }[] = [
  { id: "using", title: "Using Keevah day to day" },
  { id: "admin", title: "Administration and settings" },
];

/** A section's page. */
export const sectionPath = (anchor: string) => `${MANUALS_PATH}/${encodeURIComponent(anchor)}`;

/** The sections as the index shows them: manual by manual in MANUALS order, each manual in the server's order. The
 * server lists the administration manual first, so previous and next would cross the wrong boundary without this. */
export function inReadingOrder(sections: SectionSummary[]): SectionSummary[] {
  return MANUALS.flatMap((m) => sections.filter((s) => s.manual === m.id));
}
