import { queryOptions } from "@tanstack/react-query";
import { api, type Query } from "@/lib/api";
import type { AskAnswer, Knowledge, KnowledgeNote, KnowledgePage, KnowledgePageText, KnowledgeSource } from "@/types/api";

/**
 * Whose knowledge: an admin's own organisation ({}), or the one a super admin chose ({ tenant_id }). The API
 * answers a super admin's call without tenant_id with a 422, so every call passes the scope on.
 */
export interface KnowledgeScope {
  tenant_id?: number;
}

const q = (scope: KnowledgeScope): Query => ({ tenant_id: scope.tenant_id });

/** Every source's pages for one organisation: the prefix of each source's key. */
const pagesPrefix = (scope: KnowledgeScope) => ["knowledge", "pages", scope.tenant_id ?? "own"] as const;

export const knowledgeKeys = {
  all: ["knowledge"] as const,
  overview: (scope: KnowledgeScope) => ["knowledge", "overview", scope.tenant_id ?? "own"] as const,
  pages: (scope: KnowledgeScope, sourceId: number) => [...pagesPrefix(scope), sourceId] as const,
  pageText: (scope: KnowledgeScope, sourceId: number, pageId: number) =>
    [...pagesPrefix(scope), sourceId, "text", pageId] as const,
  pagesPrefix,
};

const READING_POLL_MS = 3_000;
const IDLE_POLL_MS = 60_000;

export const isReading = (source: Pick<KnowledgeSource, "status" | "is_reading">) =>
  source.is_reading || source.status === "reading";

/** Every 3 s while a document or link is being read, so its row moves on by itself; otherwise every minute. */
export function pollInterval(data: Knowledge | undefined): number {
  return data?.sources.some(isReading) || data?.notes.some((n) => n.status === "reading") ? READING_POLL_MS : IDLE_POLL_MS;
}

export const knowledgeQuery = (scope: KnowledgeScope) =>
  queryOptions({
    queryKey: knowledgeKeys.overview(scope),
    queryFn: ({ signal }) => api.get<Knowledge>("/api/knowledge", q(scope), signal),
    refetchInterval: (query) => pollInterval(query.state.data),
    refetchIntervalInBackground: false,
  });

export const sourcePagesQuery = (scope: KnowledgeScope, sourceId: number) =>
  queryOptions({
    queryKey: knowledgeKeys.pages(scope, sourceId),
    queryFn: ({ signal }) => api.get<KnowledgePage[]>(`/api/knowledge/sources/${sourceId}/pages`, q(scope), signal),
    staleTime: 0,
  });

/** View text: what was read from one page of a link or document. */
export const pageTextQuery = (scope: KnowledgeScope, sourceId: number, pageId: number) =>
  queryOptions({
    queryKey: knowledgeKeys.pageText(scope, sourceId, pageId),
    queryFn: ({ signal }) =>
      api.get<KnowledgePageText>(`/api/knowledge/sources/${sourceId}/pages/${pageId}/text`, q(scope), signal),
    staleTime: 0,
  });

export const knowledgeApi = {
  upload: (scope: KnowledgeScope, file: File) =>
    api.upload<KnowledgeSource>("/api/knowledge/documents", file, "file", q(scope)),
  removeSource: (scope: KnowledgeScope, id: number) => api.delete(`/api/knowledge/sources/${id}`, q(scope)),
  addLink: (scope: KnowledgeScope, url: string) => api.post<KnowledgeSource>("/api/knowledge/links", { url }, q(scope)),
  updateLink: (scope: KnowledgeScope, id: number) => api.post<void>(`/api/knowledge/links/${id}/update`, undefined, q(scope)),
  addNote: (scope: KnowledgeScope, text: string, questionId?: number) =>
    api.post<KnowledgeNote>(
      "/api/knowledge/notes",
      questionId === undefined ? { text } : { text, question_id: questionId },
      q(scope),
    ),
  editNote: (scope: KnowledgeScope, id: number, text: string) =>
    api.put<KnowledgeNote>(`/api/knowledge/notes/${id}`, { text }, q(scope)),
  removeNote: (scope: KnowledgeScope, id: number) => api.delete(`/api/knowledge/notes/${id}`, q(scope)),
  dismissQuestion: (scope: KnowledgeScope, id: number) =>
    api.post<void>(`/api/knowledge/questions/${id}/dismiss`, undefined, q(scope)),
  ask: (scope: KnowledgeScope, question: string) => api.post<AskAnswer>("/api/knowledge/ask", { question }, q(scope)),
};
