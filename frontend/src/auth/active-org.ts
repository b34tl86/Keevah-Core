// The organisation this browser tab is using. Each request names it with ?tenant_id=, so two tabs can show two
// organisations at once, and the server never keeps it. sessionStorage holds this tab's choice; localStorage the
// last one used, which a new tab starts from. Members only: operators choose an organisation on each page.

export const ACTIVE_ORG_KEY = "keevah:active-org";

function read(storage: () => Storage): number | null {
  try {
    const raw = storage().getItem(ACTIVE_ORG_KEY);
    const id = raw === null ? NaN : Number(raw);
    return Number.isInteger(id) && id > 0 ? id : null;
  } catch {
    return null; // storage blocked
  }
}

function write(storage: () => Storage, id: number | null): void {
  try {
    if (id === null) storage().removeItem(ACTIVE_ORG_KEY);
    else storage().setItem(ACTIVE_ORG_KEY, String(id));
  } catch {
    /* storage blocked: the server falls back to the person's first organisation */
  }
}

export function getActiveOrgId(): number | null {
  const own = read(() => window.sessionStorage);
  if (own !== null) return own;
  const last = read(() => window.localStorage);
  if (last !== null) write(() => window.sessionStorage, last); // this tab now keeps it, whatever other tabs choose
  return last;
}

/** Writes this tab's and the last-used organisation. null clears both (sign-out). */
export function setActiveOrgId(id: number | null): void {
  write(() => window.sessionStorage, id);
  write(() => window.localStorage, id);
}

/** Adds tenant_id to a URL that names none, when an organisation is stored. For links fetch() doesn't send:
 * EventSource, downloads and audio. */
export function withActiveOrg(url: string): string {
  const id = getActiveOrgId();
  if (id === null) return url;
  const [path, query = ""] = url.split("?", 2) as [string, string?];
  const params = new URLSearchParams(query);
  if (params.has("tenant_id")) return url;
  params.set("tenant_id", String(id));
  return `${path}?${params.toString()}`;
}
