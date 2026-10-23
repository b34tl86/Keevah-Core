"use strict";

window.NG = (() => {
  function getCookie(name) {
    const match = document.cookie.split("; ").find((c) => c.startsWith(name + "="));
    return match ? decodeURIComponent(match.slice(name.length + 1)) : null;
  }

  function safeNext(raw) {
    // Only same-origin paths: blocks //evil.com and /\evil.com open redirects.
    if (!raw || !raw.startsWith("/") || /^\/[\/\\]/.test(raw)) return "/";
    return raw;
  }

  // Single-flight: the SSE reconnect, a 401 retry and the keep-alive timer often fire together
  // (e.g. after the laptop wakes); they share one /auth/refresh instead of racing each other.
  let refreshing = null;
  function refreshSession() {
    if (!refreshing) {
      refreshing = fetch("/auth/refresh", {
        method: "POST",
        credentials: "same-origin",
        headers: { "X-CSRF-Token": getCookie("csrf_token") || "" },
      })
        .then((resp) => resp.ok)
        .catch(() => false)
        .finally(() => { refreshing = null; });
    }
    return refreshing;
  }

  // fetch() wrapper: adds the CSRF header and transparently refreshes an expired session once.
  async function api(url, options = {}, retried = false) {
    const opts = { credentials: "same-origin", ...options };
    opts.headers = { Accept: "application/json", ...(options.headers || {}) };
    if (opts.body && typeof opts.body !== "string") {
      opts.body = JSON.stringify(opts.body);
      opts.headers["Content-Type"] = "application/json";
    }
    if ((opts.method || "GET").toUpperCase() !== "GET") {
      opts.headers["X-CSRF-Token"] = getCookie("csrf_token") || "";
    }
    const resp = await fetch(url, opts);
    if (resp.status === 401 && !retried) {
      if (await refreshSession()) return api(url, options, true);
      window.location.assign("/login?next=" + encodeURIComponent(window.location.pathname));
    }
    return resp;
  }

  async function errorMessage(resp) {
    try {
      const body = await resp.json();
      if (typeof body.detail === "string") return body.detail;
      if (Array.isArray(body.detail)) return body.detail.map((d) => d.msg).join("; ");
    } catch (_) { /* non-JSON body */ }
    return `Request failed (${resp.status})`;
  }

  function el(tag, attrs = {}, ...children) {
    const node = document.createElement(tag);
    for (const [k, v] of Object.entries(attrs)) {
      if (k === "class") node.className = v;
      else if (k === "text") node.textContent = v;
      else if (k.startsWith("on")) node.addEventListener(k.slice(2), v);
      else if (v !== null && v !== undefined && v !== false) node.setAttribute(k, v);
    }
    for (const child of children) {
      if (child === null || child === undefined) continue;
      node.append(child instanceof Node ? child : document.createTextNode(String(child)));
    }
    return node;
  }

  return { getCookie, safeNext, refreshSession, api, errorMessage, el };
})();
