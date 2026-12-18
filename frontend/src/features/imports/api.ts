// Uploading a list from a file (backend/routers/imports.py): the preview, the apply and the template and current-list downloads.
import { api, request } from "@/lib/api";
import { saveBlob } from "@/features/reports/api";

export type ImportList = "departments" | "staff" | "members";
export type ImportMode = "add" | "add_update";
export type RowStatus = "new" | "update" | "same" | "error";

export interface PreviewRow {
  line: number;
  status: RowStatus;
  reason: string | null;
  values: Record<string, string>;
}
export interface PreviewResult {
  rows: PreviewRow[];
  counts: Record<RowStatus, number>;
  over_limit: number;
  /** Something about the file as a whole, e.g. an older departments file's Notes email column that's ignored now. */
  notice?: string | null;
}
export interface ApplyResult {
  added: number;
  updated: number;
  skipped: number;
  errors: Array<{ line: number; reason: string }>;
  notice?: string | null;
}

const UPLOAD_TIMEOUT_MS = 120_000;
const base = (tenantId: number, list: ImportList) => `/api/tenants/${tenantId}/imports/${list}`;

export const importsApi = {
  preview: (tenantId: number, list: ImportList, file: File) => {
    const form = new FormData();
    form.append("file", file);
    return request<PreviewResult>(`${base(tenantId, list)}/preview`, { method: "POST", body: form, timeoutMs: UPLOAD_TIMEOUT_MS });
  },
  apply: (tenantId: number, list: ImportList, file: File, mode: ImportMode) => {
    const form = new FormData();
    form.append("file", file);
    form.append("mode", mode);
    return request<ApplyResult>(`${base(tenantId, list)}/apply`, { method: "POST", body: form, timeoutMs: UPLOAD_TIMEOUT_MS });
  },
  /** Saves the file as `{list}-{kind}.{format}`. */
  download: async (tenantId: number, list: ImportList, kind: "template" | "current", format: "csv" | "xlsx") => {
    const { blob } = await api.getFile(`${base(tenantId, list)}/${kind}`, { query: { format } });
    saveBlob(blob, `${list}-${kind}.${format}`);
  },
};
