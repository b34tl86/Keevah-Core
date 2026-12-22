import { useMutation } from "@tanstack/react-query";
import { PlayIcon } from "lucide-react";
import { useEffect, useRef } from "react";
import { toast } from "sonner";
import { Button } from "@/components/ui/button";
import { Spinner } from "@/components/ui/spinner";
import { api } from "@/lib/api";
import { errorMessage } from "@/lib/errors";

const SAY_TIMEOUT_MS = 45_000; // a voice preview can take a while, as the notice and waiting-audio previews do

/** The server's rule for how a name is said, in its words: letters of any script, spaces, ' and -, 1 to 60. */
export const SAY_AS_RULE = "Use letters only, as it should sound, for example Yohann";
// The server needs a letter first, then letters, marks, spaces, ' and - (say_as_problem).
const SAY_AS_PATTERN = /^\p{L}[\p{L}\p{M}' -]*$/u;

/** The problem with `text` as a respelling, or null. Blank is fine where it's optional: callers check that. */
export function sayAsProblem(text: string): string | null {
  const value = text.trim();
  if (!value) return null;
  return SAY_AS_PATTERN.test(value) && Array.from(value).length <= 60 ? null : SAY_AS_RULE;
}

/** Plays Keeva saying `text` in the organisation's voice, so a respelling can be heard before it's kept. */
export function SayItButton({ tenantId, text, label = "Play" }: { tenantId: number; text: string; label?: string }) {
  const audio = useRef<HTMLAudioElement | null>(null);
  useEffect(() => () => audio.current?.pause(), []);

  const say = useMutation({
    mutationFn: (sayAs: string) => api.postForBytes(`/api/tenants/${tenantId}/contacts/say`, { say_as: sayAs }, SAY_TIMEOUT_MS),
    meta: { handlesErrors: true },
    onSuccess: (bytes) => {
      const url = URL.createObjectURL(new Blob([bytes], { type: "audio/wav" }));
      const player = new Audio(url);
      const release = () => URL.revokeObjectURL(url);
      player.addEventListener("ended", release);
      player.addEventListener("error", release);
      audio.current = player;
      player.play().catch(() => {
        release();
        toast.error("Couldn't play it. Try again.");
      });
    },
    onError: (error) => toast.error(errorMessage(error)),
  });

  const value = text.trim();
  return (
    <Button
      type="button"
      variant="outline"
      size="sm"
      disabled={!value || sayAsProblem(value) !== null || say.isPending}
      onClick={() => say.mutate(value)}
    >
      {say.isPending ? <Spinner data-icon="inline-start" aria-hidden="true" /> : <PlayIcon data-icon="inline-start" className="fill-current" aria-hidden="true" />}
      {label}
    </Button>
  );
}
