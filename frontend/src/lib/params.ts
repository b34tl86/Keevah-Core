/** ?tenant_id= from a URL: a positive whole number, or null for anything else. */
export function parseTenantId(raw: string | null): number | null {
  if (!raw || !/^[1-9]\d{0,15}$/.test(raw)) return null;
  const id = Number(raw);
  return Number.isSafeInteger(id) ? id : null;
}
