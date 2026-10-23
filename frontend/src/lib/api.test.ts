import { http, HttpResponse, delay } from "msw";
import { server } from "@/test/msw";
import { api, request, toQueryString } from "./api";
import { ApiError, NetworkError, TimeoutError, parseFieldErrors } from "./errors";
import { onSessionExpired, sessionFlag } from "./session";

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
