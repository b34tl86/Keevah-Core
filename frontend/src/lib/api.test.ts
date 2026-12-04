import { http, HttpResponse, delay } from "msw";
import { server, testFile, uploadedFileName } from "@/test/msw";
import { api, fileNameFrom, request, toQueryString } from "./api";
import { ApiError, NetworkError, TimeoutError, parseFieldErrors } from "./errors";
import { setActiveOrgId } from "@/auth/active-org";
import { onScopeChanged, onSessionExpired, sessionFlag } from "./session";

beforeEach(() => {
  document.cookie = "csrf_token=tok-1; path=/";
  sessionFlag.set(true);
});

describe("toQueryString", () => {
  it("drops empty values", () => {
    expect(toQueryString({ q: "acme", disposition: "", page: 2, tenant_id: undefined, x: null })).toBe("?q=acme&page=2");
    expect(toQueryString({})).toBe("");
  });
});

describe("request", () => {
  it("sends the CSRF header on writes only", async () => {
    const seen: Record<string, string | null> = {};
    server.use(
      http.get("/api/thing", ({ request }) => {
        seen.get = request.headers.get("X-CSRF-Token");
        return HttpResponse.json({ ok: true });
      }),
      http.post("/api/thing", async ({ request }) => {
        seen.post = request.headers.get("X-CSRF-Token");
        seen.body = await request.text();
        return HttpResponse.json({ ok: true });
      }),
    );
    await api.get("/api/thing");
    await api.post("/api/thing", { a: 1 });
    expect(seen.get).toBeNull();
    expect(seen.post).toBe("tok-1");
    expect(seen.body).toBe('{"a":1}');
  });

  it("uploads a file as multipart with the CSRF header, the query and no JSON content type", async () => {
    const seen: { type?: string | null; csrf?: string | null; name?: string; tenant?: string | null } = {};
    server.use(
      http.post("/api/upload-here", async ({ request }) => {
        seen.type = request.headers.get("Content-Type");
        seen.csrf = request.headers.get("X-CSRF-Token");
        seen.tenant = new URL(request.url).searchParams.get("tenant_id");
        seen.name = (await uploadedFileName(request, "document")) ?? undefined;
        return HttpResponse.json({ id: 1 }, { status: 201 });
      }),
    );
    const file = testFile(["%PDF"], "Menu.pdf", "application/pdf");
    await expect(api.upload("/api/upload-here", file, "document", { tenant_id: 9 })).resolves.toEqual({ id: 1 });
    expect(seen.type).toMatch(/^multipart\/form-data; boundary=/);
    expect(seen.csrf).toBe("tok-1");
    expect(seen.tenant).toBe("9");
    expect(seen.name).toBe("Menu.pdf");
  });

  it("refreshes and sends an upload again after a 401", async () => {
    let authed = false;
    const names: string[] = [];
    server.use(
      http.post("/auth/refresh", () => {
        authed = true;
        return HttpResponse.json({ message: "Session refreshed" });
      }),
      http.post("/api/upload-here", async ({ request }) => {
        names.push((await uploadedFileName(request)) ?? "");
        return authed ? HttpResponse.json({ ok: true }) : new HttpResponse(null, { status: 401 });
      }),
    );
    await expect(api.upload("/api/upload-here", testFile(["x"], "a.docx"))).resolves.toEqual({ ok: true });
    expect(names).toEqual(["a.docx", "a.docx"]);
  });

  it("refreshes once on 401, shares one refresh across concurrent calls, and retries", async () => {
    let refreshes = 0;
    let authed = false;
    server.use(
      http.post("/auth/refresh", () => {
        refreshes += 1;
        authed = true;
        return HttpResponse.json({ message: "Session refreshed" });
      }),
      http.get("/api/me-ish", () => (authed ? HttpResponse.json({ ok: true }) : new HttpResponse(null, { status: 401 }))),
    );
    const results = await Promise.all([api.get("/api/me-ish"), api.get("/api/me-ish"), api.get("/api/me-ish")]);
    expect(results).toEqual([{ ok: true }, { ok: true }, { ok: true }]);
    expect(refreshes).toBe(1);
  });

  it("signals session expiry when the refresh fails", async () => {
    const expired = vi.fn();
    const off = onSessionExpired(expired);
    server.use(
      http.post("/auth/refresh", () => new HttpResponse(null, { status: 401 })),
      http.get("/api/private", () => HttpResponse.json({ detail: "Not authenticated" }, { status: 401 })),
    );
    await expect(api.get("/api/private")).rejects.toMatchObject({ status: 401 });
    expect(expired).toHaveBeenCalledTimes(1);
    expect(sessionFlag.get()).toBe(false);
    off();
  });

  it("skips the refresh entirely for a browser that never signed in", async () => {
    sessionFlag.set(false);
    let refreshes = 0;
    server.use(
      http.post("/auth/refresh", () => {
        refreshes += 1;
        return new HttpResponse(null, { status: 401 });
      }),
      http.get("/auth/me", () => new HttpResponse(null, { status: 401 })),
    );
    await expect(api.get("/auth/me")).rejects.toBeInstanceOf(ApiError);
    expect(refreshes).toBe(0);
  });

  it("does not refresh-and-retry a failed sign-in", async () => {
    let refreshes = 0;
    server.use(
      http.post("/auth/refresh", () => {
        refreshes += 1;
        return HttpResponse.json({});
      }),
      http.post("/auth/login", () => HttpResponse.json({ detail: "Invalid email or password" }, { status: 401 })),
    );
    await expect(api.post("/auth/login", { email: "a@b.c", password: "x" })).rejects.toMatchObject({
      status: 401,
      message: "Invalid email or password",
    });
    expect(refreshes).toBe(0);
  });

  it("maps 422 validation details to field errors", async () => {
    server.use(
      http.put("/api/tenants/1", () =>
        HttpResponse.json(
          {
            detail: [
              { loc: ["body", "pbx_port"], msg: "Input should be less than or equal to 65535" },
              { loc: ["body", "department_extensions", "billing"], msg: "String should match pattern '^[0-9]{1,15}$'" },
            ],
          },
          { status: 422 },
        ),
      ),
    );
    const err = await api.put("/api/tenants/1", {}).catch((e: unknown) => e);
    expect(err).toBeInstanceOf(ApiError);
    expect((err as ApiError).fieldErrors).toEqual({
      pbx_port: "Input should be less than or equal to 65535",
      "department_extensions.billing": "String should match pattern '^[0-9]{1,15}$'",
    });
    expect((err as ApiError).message).toBe("Please fix the highlighted fields.");
  });

  const refuse = (detail: unknown) =>
    server.use(http.post("/api/check", () => HttpResponse.json({ detail }, { status: 422 })));

  it("shows a 422 about the whole request in the server's words", async () => {
    refuse([{ type: "value_error", loc: ["body"], msg: "Value error, Group by hour works for up to 31 days." }]);
    const err = (await api.post("/api/check", {}).catch((e: unknown) => e)) as ApiError;
    expect(err).toBeInstanceOf(ApiError);
    expect([err.status, err.message, err.fieldErrors]).toEqual([422, "Group by hour works for up to 31 days.", {}]);
  });

  it("keeps the field errors beside a 422 about the whole request", async () => {
    refuse([
      { loc: ["body", "name"], msg: "Value error, Give the template a name." },
      { loc: ["body"], msg: "Value error, This report is too large to save." },
      { loc: ["body"], msg: "Value error, a second one" },
    ]);
    const err = (await api.post("/api/check", {}).catch((e: unknown) => e)) as ApiError;
    expect(err.message).toBe("This report is too large to save.");
    expect(err.fieldErrors).toEqual({ name: "Give the template a name." });
  });

  it("turns a dropped connection into a NetworkError", async () => {
    server.use(http.get("/api/flaky", () => HttpResponse.error()));
    await expect(api.get("/api/flaky")).rejects.toBeInstanceOf(NetworkError);
  });

  it("times out slow requests", async () => {
    server.use(
      http.get("/api/slow", async () => {
        await delay(200);
        return HttpResponse.json({});
      }),
    );
    await expect(request("/api/slow", { timeoutMs: 20 })).rejects.toBeInstanceOf(TimeoutError);
  });

  it("returns undefined for 204 responses", async () => {
    server.use(http.delete("/api/users/3", () => new HttpResponse(null, { status: 204 })));
    await expect(api.delete("/api/users/3")).resolves.toBeUndefined();
  });

  it("posts JSON and hands back the bytes of a recording, with the CSRF header, and the API's error when refused", async () => {
    const seen: { csrf?: string | null; body?: unknown } = {};
    let refuse = false;
    server.use(
      http.post("/api/notice/preview", async ({ request }) => {
        seen.csrf = request.headers.get("X-CSRF-Token");
        seen.body = await request.json();
        if (refuse) return HttpResponse.json({ detail: "The notice must fit on one line." }, { status: 422 });
        return new HttpResponse(new Uint8Array([82, 73, 70, 70]), { headers: { "Content-Type": "audio/wav" } });
      }),
    );
    const bytes = await api.postForBytes("/api/notice/preview", { template: null });
    expect([...new Uint8Array(bytes)]).toEqual([82, 73, 70, 70]);
    expect(seen).toEqual({ csrf: "tok-1", body: { template: null } });

    refuse = true;
    await expect(api.postForBytes("/api/notice/preview", { template: "a\nb" })).rejects.toMatchObject({
      status: 422,
      message: "The notice must fit on one line.",
    });
  });

  it("falls back to a readable message for non-JSON errors", async () => {
    server.use(http.get("/api/boom", () => new HttpResponse("<html>Bad gateway</html>", { status: 502 })));
    await expect(api.get("/api/boom")).rejects.toMatchObject({ status: 502, message: expect.stringMatching(/server/i) });
  });
});

describe("parseFieldErrors", () => {
  it("ignores non-list details and keeps the first message per field", () => {
    expect(parseFieldErrors("nope")).toEqual({});
    expect(
      parseFieldErrors([
        { loc: ["body", "email"], msg: "Value error, bad email" },
        { loc: ["body", "email"], msg: "second" },
      ]),
    ).toEqual({ email: "bad email" });
  });
});

describe("the active organisation", () => {
  const seen: Array<string | null> = [];
  beforeEach(() => {
    seen.length = 0;
    const record = ({ request }: { request: Request }) => {
      seen.push(new URL(request.url).searchParams.get("tenant_id"));
      return HttpResponse.json({});
    };
    server.use(http.get("/api/metrics", record), http.put("/auth/profile", record), http.get("/api/usage", record));
  });

  it("adds the active organisation to /api and /auth requests", async () => {
    setActiveOrgId(7);
    await api.get("/api/metrics");
    await api.put("/auth/profile", {});
    expect(seen).toEqual(["7", "7"]);
  });

  it("leaves a request that names its organisation alone", async () => {
    setActiveOrgId(7);
    await api.get("/api/usage", { tenant_id: 3 });
    expect(seen).toEqual(["3"]);
  });

  it("adds nothing when no organisation is stored", async () => {
    await api.get("/api/metrics");
    expect(seen).toEqual([null]);
  });

  it("signals a scope change on 403 and on 404 Organisation not found", async () => {
    let signals = 0;
    const stop = onScopeChanged(() => (signals += 1));
    server.use(
      http.get("/api/a", () => HttpResponse.json({ detail: "Insufficient permissions" }, { status: 403 })),
      http.get("/api/b", () => HttpResponse.json({ detail: "Organisation not found" }, { status: 404 })),
      http.get("/api/c", () => HttpResponse.json({ detail: "Call log not found" }, { status: 404 })),
    );
    await Promise.allSettled([api.get("/api/a"), api.get("/api/b"), api.get("/api/c")]);
    stop();
    expect(signals).toBe(2);
  });
});

describe("file downloads", () => {
  it("fileNameFrom prefers filename*, decodes it and strips any path", () => {
    expect(fileNameFrom('attachment; filename="department-summary-20261124-100500.pdf"')).toBe("department-summary-20261124-100500.pdf");
    expect(fileNameFrom("attachment; filename*=UTF-8''Acme%20report.csv; filename=\"x.csv\"")).toBe("Acme report.csv");
    expect(fileNameFrom('attachment; filename="../../x.pdf"')).toBe("x.pdf");
    expect(fileNameFrom(null)).toBeNull();
    expect(fileNameFrom("inline")).toBeNull();
  });
  it("postForFile sends the CSRF header and returns the bytes, the name and the status, or the API's error", async () => {
    const seen: { csrf?: string | null; body?: unknown } = {};
    let refuse = false;
    server.use(http.post("/api/r", async ({ request }) => {
      seen.csrf = request.headers.get("X-CSRF-Token");
      seen.body = await request.json();
      if (refuse) return HttpResponse.json({ detail: "Too many downloads." }, { status: 429 });
      return new HttpResponse("a,b\n", { headers: { "Content-Disposition": 'attachment; filename="r.csv"' } });
    }));
    const { blob, fileName } = await api.postForFile("/api/r", { x: 1 });
    expect([fileName, await blob.text(), seen.csrf, seen.body]).toEqual(["r.csv", "a,b\n", "tok-1", { x: 1 }]);
    refuse = true;
    await expect(api.postForFile("/api/r", { x: 1 })).rejects.toMatchObject({ status: 429, message: "Too many downloads." });
  });
});
