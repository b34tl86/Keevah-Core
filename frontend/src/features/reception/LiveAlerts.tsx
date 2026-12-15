// Tells a receptionist about a call when the page isn't in front of them: a chime, a browser notification, the live call
// count in the tab title and a dot on the tab icon. Mounted once in the app shell (and loaded after the first screen,
// so it costs the first download nothing); it renders nothing.
import { useEffect, useRef } from "react";
import { useNavigate } from "react-router";
import { useUser } from "@/auth/auth";
import { useLiveCallsContext } from "@/features/live/LiveCallsProvider";
import { formatPhone } from "@/lib/phone";
import type { LiveCall } from "@/types/api";
import { inQuietHours, useAlertPrefs } from "./alert-prefs";
import { playChime } from "./chime";

const callerOf = (c: LiveCall) => c.caller_name || formatPhone(c.caller_id) || "Unknown caller";

function useTabTitle(count: number, on: boolean) {
  useEffect(() => {
    const want = (base: string) => (on && count > 0 ? `(${count}) ${base}` : base);
    const apply = () => {
      const base = document.title.replace(/^\(\d+\) /, "");
      if (document.title !== want(base)) document.title = want(base);
    };
    apply();
    // Each page sets its own title: keep the count in front of whatever it is.
    const el = document.querySelector("title");
    const observer = el ? new MutationObserver(apply) : null;
    if (el) observer?.observe(el, { childList: true, characterData: true, subtree: true });
    return () => {
      observer?.disconnect();
      document.title = document.title.replace(/^\(\d+\) /, "");
    };
  }, [count, on]);
}

function useFaviconDot(show: boolean) {
  useEffect(() => {
    const link = document.querySelector<HTMLLinkElement>('link[rel="icon"]');
    if (!link || !show) return;
    const original = link.href;
    const canvas = document.createElement("canvas");
    canvas.width = canvas.height = 32;
    const ctx = canvas.getContext?.("2d");
    if (!ctx) return;
    let cancelled = false;
    const img = new Image();
    img.onload = () => {
      if (cancelled) return;
      ctx.drawImage(img, 0, 0, 32, 32);
      ctx.fillStyle = "#e5484d";
      ctx.strokeStyle = "#ffffff";
      ctx.lineWidth = 2;
      ctx.beginPath();
      ctx.arc(24, 8, 7, 0, Math.PI * 2);
      ctx.fill();
      ctx.stroke();
      link.href = canvas.toDataURL("image/png");
    };
    img.src = original;
    return () => {
      cancelled = true;
      link.href = original;
    };
  }, [show]);
}

export default function LiveAlerts() {
  const me = useUser();
  const navigate = useNavigate();
  const { enabled, status, calls } = useLiveCallsContext();
  const [prefs] = useAlertPrefs(me);
  const seen = useRef<Set<string> | null>(null);
  const flagged = useRef<Set<string>>(new Set());

  useTabTitle(calls.length, enabled && prefs.title);
  useFaviconDot(enabled && prefs.title && calls.length > 0);

  useEffect(() => {
    if (!enabled || status !== "live") return;
    // The calls already on the line when the page opened are not news.
    if (seen.current === null) {
      seen.current = new Set(calls.map((c) => c.call_uuid));
      flagged.current = new Set(calls.filter((c) => c.needs_attention).map((c) => c.call_uuid));
      return;
    }
    const fresh = calls.filter((c) => !seen.current!.has(c.call_uuid));
    const urgent = calls.filter((c) => c.needs_attention && !flagged.current.has(c.call_uuid));
    fresh.forEach((c) => seen.current!.add(c.call_uuid));
    urgent.forEach((c) => flagged.current.add(c.call_uuid));
    if (!fresh.length && !urgent.length) return;

    // Not while the person is already talking to a caller they took, nor in their quiet hours.
    const onACall = calls.some((c) => c.taken_by && c.taken_by === me.full_name);
    const quiet = inQuietHours(prefs, me.time_zone || "UTC", Date.now());
    if (prefs.chime && !onACall && !quiet) playChime(urgent.length ? "attention" : "new");

    if (prefs.notify && document.hidden && typeof Notification !== "undefined" && Notification.permission === "granted") {
      for (const c of urgent.length ? urgent : fresh) {
        const isUrgent = urgent.includes(c);
        const n = new Notification(isUrgent ? `Needs attention: ${callerOf(c)}` : `New call: ${callerOf(c)}`, {
          body: (isUrgent && c.attention_reason) || c.intent || "Click to open the call.",
          tag: c.call_uuid,
        });
        n.onclick = () => {
          window.focus();
          void navigate(`/reception?call=${encodeURIComponent(c.call_uuid)}`);
          n.close();
        };
      }
    }
  }, [calls, enabled, status, prefs, me.full_name, me.time_zone, navigate]);

  return null;
}
