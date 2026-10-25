import { ArrowRightIcon } from "lucide-react";
import { Link } from "react-router";
import type { StatusPanel } from "./api";
import { failingTelephony } from "./issues";

/** "Not reachable on …" -> "Not reachable on ….", leaving a sentence that already ends alone. */
const sentence = (text: string) => (/[.!?]$/.test(text) ? text : `${text}.`);

/**
 * A strip across the top of the page while the telephony service is down. The super admin (`detailed`) reads
 * the check's detail and gets a way to System health; client staff read the plain state ("Not working"),
 * never an address or a port.
 */
export function AlertStrip({ panel, detailed }: { panel: StatusPanel; detailed: boolean }) {
  const telephony = failingTelephony(panel.items);
  if (!telephony) return null;
  // "Not working" is the server status panel's word for a failing check.
  const state = (detailed && telephony.detail) || "Not working";
  // The super admin's detail may already say where callers go ("…; calls go to the fallback"); say it once.
  const whereCallersGo = /fallback/i.test(state)
    ? null
    : detailed
      ? "Callers are going to each organisation's fallback extension."
      : "Callers are going to your fallback extension.";
  return (
    <div
      role="alert"
      className="flex flex-wrap items-baseline gap-x-4 gap-y-2 rounded-md border border-tone-danger-fg/30 bg-tone-danger-bg px-4 py-3 text-sm text-tone-danger-fg"
    >
      {/* At least 20rem of words before the link: on phones the link drops below rather than squeezing them. */}
      <p className="flex min-w-0 grow basis-80 gap-2.5">
        <span aria-hidden="true" className="mt-1.5 size-2 shrink-0 rounded-full bg-tone-danger-fg" />
        <span>
          <strong className="font-semibold">Calls aren't being answered.</strong> {telephony.label}: {sentence(state)}
          {whereCallersGo && ` ${whereCallersGo}`}
        </span>
      </p>
      {detailed && (
        <Link to="/system" className="inline-flex items-center gap-1 font-medium underline">
          Open System health
          <ArrowRightIcon className="size-3.5" aria-hidden="true" />
        </Link>
      )}
    </div>
  );
}
