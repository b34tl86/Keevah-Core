"use strict";

document.addEventListener("DOMContentLoaded", () => {
  const list = document.getElementById("active-calls");
  const empty = document.getElementById("active-empty");
  const count = document.getElementById("active-count");
  const indicator = document.getElementById("live-indicator");
  const calls = new Map();

  const STATUS_LABELS = {
    answered: "Greeting caller",
    in_progress: "In conversation",
    transferring: "Warm transfer",
    voicemail: "Taking a message",
    ending: "Wrapping up",
  };
  const humanize = (s) => (s ? s.replace(/_/g, " ").replace(/^./, (c) => c.toUpperCase()) : "");

  function formatElapsed(iso) {
    if (!iso) return "";
    const started = Date.parse(iso.endsWith("Z") ? iso : iso + "Z");
    if (Number.isNaN(started)) return "";
    const secs = Math.max(0, Math.floor((Date.now() - started) / 1000));
    const m = Math.floor(secs / 60);
    return `${m}:${String(secs % 60).padStart(2, "0")}`;
  }

  function formatDuration(secs) {
    secs = Math.round(secs || 0);
    const h = Math.floor(secs / 3600), m = Math.floor((secs % 3600) / 60), s = secs % 60;
    if (h) return `${h}h ${String(m).padStart(2, "0")}m`;
    if (m) return `${m}m ${String(s).padStart(2, "0")}s`;
    return `${s}s`;
  }

  function card(call) {
    const { el } = NG;
    return el("li", { class: "px-4 py-3", "data-call-uuid": call.call_uuid },
      el("div", { class: "flex items-start justify-between gap-3" },
        el("div", { class: "min-w-0" },
          el("p", { class: "truncate text-sm font-medium", text: call.caller_name || call.caller_id || "Unknown caller" }),
          el("p", { class: "truncate text-xs text-slate-500", text: [call.caller_company, call.caller_name ? call.caller_id : null].filter(Boolean).join(" · ") }),
        ),
        el("span", { class: "shrink-0 text-xs tabular-nums text-slate-400", "data-started-at": call.started_at || "", text: formatElapsed(call.started_at) }),
      ),
      el("div", { class: "mt-2 flex flex-wrap items-center gap-2 text-xs" },
        el("span", { class: "inline-flex items-center gap-1.5 rounded-md bg-indigo-500/10 px-2 py-0.5 font-medium text-indigo-300 ring-1 ring-inset ring-indigo-500/30" },
          el("span", { class: "h-1.5 w-1.5 animate-pulse rounded-full bg-indigo-400" }),
          STATUS_LABELS[call.status] || "In conversation",
        ),
        call.intent ? el("span", { class: "text-slate-400", text: humanize(call.intent) }) : null,
        call.department ? el("span", { class: "text-slate-500", text: "→ " + humanize(call.department) }) : null,
      ),
    );
  }

  function render() {
    list.replaceChildren(...[...calls.values()].map(card));
    count.textContent = String(calls.size);
    empty.classList.toggle("hidden", calls.size > 0);
    const tile = document.querySelector('[data-metric="active_calls"]');
    if (tile) tile.textContent = String(calls.size);
  }

  function setIndicator(state) {
    const dot = indicator.querySelector("span");
    const label = indicator.querySelector("span:last-child");
    const styles = { live: ["bg-emerald-400", "Live"], retry: ["bg-amber-400", "Reconnecting…"], connecting: ["bg-slate-600", "Connecting…"] };
    const [color, text] = styles[state];
    dot.className = `h-2 w-2 rounded-full ${color}`;
    label.textContent = text;
  }

  let source = null;
  let retryDelay = 2000;

  function connect() {
    source = new EventSource("/api/events/calls");
    source.addEventListener("open", () => { setIndicator("live"); retryDelay = 2000; });
    source.addEventListener("snapshot", (e) => {
      calls.clear();
      for (const call of JSON.parse(e.data).calls) calls.set(call.call_uuid, call);
      render();
    });
    source.addEventListener("call_update", (e) => {
      const { call } = JSON.parse(e.data);
      calls.set(call.call_uuid, call);
      render();
    });
    source.addEventListener("call_ended", (e) => {
      calls.delete(JSON.parse(e.data).call_uuid);
      render();
      refreshMetrics();
    });
    source.addEventListener("error", async () => {
      // EventSource can't see the 401 behind an expired session: refresh, then reconnect ourselves.
      source.close();
      setIndicator("retry");
      await NG.refreshSession().catch(() => false);
      setTimeout(connect, retryDelay);
      retryDelay = Math.min(retryDelay * 2, 30000);
    });
  }

  async function refreshMetrics() {
    const resp = await NG.api("/api/metrics");
    if (!resp.ok) return;
    const m = await resp.json();
    const set = (key, value) => { const node = document.querySelector(`[data-metric="${key}"]`); if (node) node.textContent = value; };
    set("calls_today", String(m.calls_today));
    set("active_calls", String(m.active_calls));
    set("avg_duration_seconds", formatDuration(m.avg_duration_seconds));
    set("transfer_rate", `${Math.round(m.transfer_rate * 100)}%`);
  }

  setInterval(() => {
    for (const node of list.querySelectorAll("[data-started-at]")) node.textContent = formatElapsed(node.dataset.startedAt);
  }, 1000);
  setInterval(refreshMetrics, 30000);
  connect();
});
