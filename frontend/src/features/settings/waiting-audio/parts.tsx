import { PlayIcon, SquareIcon, TriangleAlertIcon } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Spinner } from "@/components/ui/spinner";
import type { AudioPlayer } from "./use-audio-player";

/**
 * Play / Stop for one preview. Its name says what it plays ("Play Calm piano"), beginning with the word on the
 * button, so voice control finds it by what it shows.
 */
export function PreviewButton({
  player,
  id,
  name,
  load,
}: {
  player: AudioPlayer;
  id: string;
  name: string;
  load: () => Promise<ArrayBuffer>;
}) {
  const loading = player.loading === id;
  const playing = player.playing === id;
  const word = loading ? "Loading" : playing ? "Stop" : "Play";
  return (
    <Button
      type="button"
      variant="outline"
      size="sm"
      className="shrink-0"
      aria-label={`${word} ${name}`}
      onClick={() => player.toggle(id, load)}
    >
      {loading ? (
        <Spinner data-icon="inline-start" aria-hidden="true" />
      ) : playing ? (
        <SquareIcon data-icon="inline-start" className="fill-current" aria-hidden="true" />
      ) : (
        <PlayIcon data-icon="inline-start" className="fill-current" aria-hidden="true" />
      )}
      {word}
    </Button>
  );
}

/** Why a preview didn't play, said once (a live region), next to the previews. */
export function PlayerProblem({ player }: { player: AudioPlayer }) {
  return (
    <div role="status" className="empty:hidden">
      {player.problem && (
        <p className="flex items-start gap-2 rounded-lg bg-tone-warning-bg px-3 py-2 text-sm text-tone-warning-fg">
          <TriangleAlertIcon className="mt-0.5 size-4 shrink-0" aria-hidden="true" />
          <span className="min-w-0 break-words">{player.problem.message}</span>
        </p>
      )}
    </div>
  );
}
