// Settings → Waiting audio: the uploads, previews and the test call (backend/routers/waiting_audio.py). The choice
// itself is saved with the organisation's other settings.
import { queryOptions } from "@tanstack/react-query";
import { api, request } from "@/lib/api";
import type { TestCall, WaitingAudio, WaitingFile } from "@/types/api";

export const waitingKeys = {
  all: (tenantId: number) => ["tenants", "waiting-audio", tenantId] as const,
  test: (tenantId: number, testId: number) => ["tenants", "waiting-audio", tenantId, "test", testId] as const,
};

// Converting a long file can take a while on a small server.
const UPLOAD_TIMEOUT_MS = 180_000;
// Recording a typed message can take Gemini up to 20 seconds.
const PREVIEW_TIMEOUT_MS = 45_000;

export const waitingAudioQuery = (tenantId: number) =>
  queryOptions({
    queryKey: waitingKeys.all(tenantId),
    queryFn: ({ signal }) => api.get<WaitingAudio>(`/api/tenants/${tenantId}/waiting-audio`, undefined, signal),
  });

export const waitingTestQuery = (tenantId: number, testId: number) =>
  queryOptions({
    queryKey: waitingKeys.test(tenantId, testId),
    queryFn: ({ signal }) =>
      api.get<TestCall>(`/api/tenants/${tenantId}/waiting-audio/test-call/${testId}`, undefined, signal),
  });

const bytes = (path: string) => request<ArrayBuffer>(path, { responseType: "bytes" });

export const waitingApi = {
  upload: (tenantId: number, file: File, kind: "music" | "message") => {
    const form = new FormData();
    form.append("file", file);
    form.append("kind", kind);
    form.append("rights_confirmed", "true");
    return request<WaitingFile>(`/api/tenants/${tenantId}/waiting-audio/files`, {
      method: "POST",
      body: form,
      timeoutMs: UPLOAD_TIMEOUT_MS,
    });
  },
  remove: (tenantId: number, fileId: number) => api.delete(`/api/tenants/${tenantId}/waiting-audio/files/${fileId}`),
  /** An upload as callers hear it, as WAV bytes. */
  fileAudio: (tenantId: number, fileId: number) => bytes(`/api/tenants/${tenantId}/waiting-audio/files/${fileId}/audio`),
  /** A built-in track, or the hold tone ("tone"), as WAV bytes. */
  trackAudio: (tenantId: number, track: string) =>
    bytes(`/api/tenants/${tenantId}/waiting-audio/tracks/${encodeURIComponent(track)}/audio`),
  /** A typed message spoken in the receptionist's voice, as WAV bytes. Nothing is saved. */
  previewMessage: (tenantId: number, text: string) =>
    api.postForBytes(`/api/tenants/${tenantId}/waiting-audio/message-preview`, { text }, PREVIEW_TIMEOUT_MS),
  testCall: (tenantId: number, target: string, department: string | null) =>
    api.post<TestCall>(`/api/tenants/${tenantId}/waiting-audio/test-call`, { target, department }),
};

/** "1:05", "0:12": how long an upload plays. */
export function lengthOf(file: Pick<WaitingFile, "duration_ms">): string {
  const seconds = Math.max(1, Math.round(file.duration_ms / 1000));
  return `${Math.floor(seconds / 60)}:${String(seconds % 60).padStart(2, "0")}`;
}
