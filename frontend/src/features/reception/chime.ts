// The two sounds, made in the browser so there is nothing to download: a soft rising pair for a new call, and three
// lower, firmer notes for a call that needs attention.
let context: AudioContext | null = null;

function note(ctx: AudioContext, at: number, hz: number, seconds: number, type: OscillatorType, volume: number) {
  const osc = ctx.createOscillator();
  const gain = ctx.createGain();
  osc.type = type;
  osc.frequency.value = hz;
  gain.gain.setValueAtTime(0.0001, at);
  gain.gain.exponentialRampToValueAtTime(volume, at + 0.02);
  gain.gain.exponentialRampToValueAtTime(0.0001, at + seconds);
  osc.connect(gain).connect(ctx.destination);
  osc.start(at);
  osc.stop(at + seconds + 0.05);
}

export function playChime(kind: "new" | "attention"): void {
  try {
    const Ctx = window.AudioContext ?? (window as unknown as { webkitAudioContext?: typeof AudioContext }).webkitAudioContext;
    if (!Ctx) return;
    context ??= new Ctx();
    const ctx = context;
    if (ctx.state === "suspended") void ctx.resume(); // allowed once the person has used the page
    const t = ctx.currentTime + 0.01;
    if (kind === "new") {
      note(ctx, t, 660, 0.22, "sine", 0.18);
      note(ctx, t + 0.16, 880, 0.3, "sine", 0.18);
    } else {
      note(ctx, t, 440, 0.18, "triangle", 0.22);
      note(ctx, t + 0.22, 440, 0.18, "triangle", 0.22);
      note(ctx, t + 0.44, 392, 0.34, "triangle", 0.22);
    }
  } catch {
    // no audio here: the page and the notification still say it
  }
}
