"use strict";

document.addEventListener("DOMContentLoaded", () => {
  const drawer = document.getElementById("call-drawer");
  const body = document.getElementById("drawer-body");
  const { el } = NG;

  const BADGE = {
    completed: "bg-emerald-500/10 text-emerald-300 ring-emerald-500/30",
    transferred: "bg-sky-500/10 text-sky-300 ring-sky-500/30",
    voicemail: "bg-amber-500/10 text-amber-300 ring-amber-500/30",
    abandoned: "bg-rose-500/10 text-rose-300 ring-rose-500/30",
  };
  const humanize = (s) => (s ? s.replace(/_/g, " ").replace(/^./, (c) => c.toUpperCase()) : "—");
  const fmtTime = (ms) => { const s = Math.floor(ms / 1000); return `${Math.floor(s / 60)}:${String(s % 60).padStart(2, "0")}`; };
  const fmtDate = (iso) => (iso ? iso.replace("T", " ").slice(0, 16) + " UTC" : "—");

  function section(title, ...content) {
    return el("section", { class: "mt-5" },
      el("h3", { class: "text-xs font-medium uppercase tracking-wide text-slate-400", text: title }),
      el("div", { class: "mt-2" }, ...content));
  }

  function meta(label, value) {
    return el("div", {},
      el("dt", { class: "text-xs text-slate-500", text: label }),
      el("dd", { class: "mt-0.5 text-sm text-slate-200", text: value || "—" }));
  }

  function renderDetail(log) {
    const nodes = [
      el("div", { class: "flex items-start justify-between gap-4" },
        el("div", {},
          el("p", { class: "text-lg font-semibold", text: log.caller_name || "Unknown caller" }),
          el("p", { class: "text-sm text-slate-400", text: [log.caller_company, log.caller_id].filter(Boolean).join(" · ") })),
        el("span", { class: `inline-flex items-center rounded-md px-2 py-0.5 text-xs font-medium ring-1 ring-inset ${BADGE[log.disposition] || ""}`, text: humanize(log.disposition) })),
      el("dl", { class: "mt-4 grid grid-cols-2 gap-3 rounded-lg border border-slate-800 bg-slate-900/60 p-3 sm:grid-cols-3" },
        meta("Started", fmtDate(log.started_at)),
        meta("Duration", `${Math.floor(log.duration_seconds / 60)}m ${log.duration_seconds % 60}s`),
        meta("Intent", humanize(log.intent_detected)),
        meta("Reference", log.reference_number),
        meta("Transferred to", log.transferred_to_extension ? `${log.transferred_to_extension}${log.transfer_warm ? " (warm)" : ""}` : null),
        meta("Callback number", log.callback_number)),
    ];

    nodes.push(section("AI summary",
      el("p", { class: "leading-relaxed text-slate-200", text: log.ai_summary || "No summary was generated for this call." })));

    if (log.action_items && log.action_items.length) {
      nodes.push(section("Action items",
        el("ul", { class: "list-disc space-y-1 pl-5 text-slate-200" }, ...log.action_items.map((item) => el("li", { text: item })))));
    }
    if (log.voicemail_message) {
      nodes.push(section("Message left",
        el("blockquote", { class: "rounded-lg border-l-2 border-amber-400/60 bg-amber-500/5 px-3 py-2 text-slate-200", text: log.voicemail_message })));
    }

    const transcript = log.transcripts.length
      ? el("ol", { class: "space-y-3" }, ...log.transcripts.map((t) => {
          const ai = t.speaker === "ai";
          return el("li", { class: `flex ${ai ? "" : "justify-end"}` },
            el("div", { class: `max-w-[85%] rounded-lg px-3 py-2 ${ai ? "bg-slate-800/80" : "bg-indigo-500/15 ring-1 ring-indigo-500/20"}` },
              el("p", { class: "mb-0.5 text-[11px] font-medium uppercase tracking-wide text-slate-400", text: `${ai ? "AI receptionist" : "Caller"} · ${fmtTime(t.timestamp_ms)}` }),
              el("p", { class: "whitespace-pre-wrap leading-relaxed text-slate-100", text: t.text })));
        }))
      : el("p", { class: "text-slate-500", text: "No transcript was recorded." });
    nodes.push(section("Transcript", transcript));

    body.replaceChildren(...nodes);
  }

  async function open(callId) {
    body.replaceChildren(el("p", { class: "text-slate-500", text: "Loading…" }));
    drawer.showModal();
    const resp = await NG.api(`/api/call-logs/${encodeURIComponent(callId)}`);
    if (!resp.ok) {
      body.replaceChildren(el("p", { class: "text-rose-300", text: await NG.errorMessage(resp) }));
      return;
    }
    renderDetail(await resp.json());
  }

  document.querySelectorAll("tr[data-call-id]").forEach((row) => {
    row.addEventListener("click", () => open(row.dataset.callId));
  });
  drawer.querySelector("[data-close-drawer]").addEventListener("click", () => drawer.close());
  drawer.addEventListener("click", (e) => { if (e.target === drawer) drawer.close(); });
});
