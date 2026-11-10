import { useCallback, useEffect, useRef, useState } from "react";
import { errorMessage, isStatus } from "@/lib/errors";

/**
 * Plays one preview at a time with Web Audio, as the AI notice's Listen does. Not an <audio> element: the page's
 * Content-Security-Policy has no media-src, so blob: and data: audio are refused. Each preview has an id; starting
 * one stops the one before, and pressing it again stops it.
 */
export function useAudioPlayer() {
  const contextRef = useRef<AudioContext | null>(null);
  const [playing, setPlaying] = useState<string | null>(null);
  const [loading, setLoading] = useState<string | null>(null);
  const [problem, setProblem] = useState<{ id: string; message: string } | null>(null);

  const stop = useCallback(() => {
    const context = contextRef.current;
    contextRef.current = null;
    setPlaying(null);
    setLoading(null);
    if (context && context.state !== "closed") void context.close();
  }, []);

  /** Call from the click itself: Safari only lets sound start from something the person did. */
  const toggle = (id: string, load: () => Promise<ArrayBuffer>) => {
    const again = playing === id || loading === id;
    stop();
    setProblem(null);
    if (again) return;
    if (typeof AudioContext === "undefined") {
      setProblem({ id, message: "This browser can't play audio." });
      return;
    }
    const context = new AudioContext();
    contextRef.current = context;
    if (context.state === "suspended") void context.resume();
    setLoading(id);
    load()
      .then((bytes) => context.decodeAudioData(bytes))
      .then((buffer) => {
        if (contextRef.current !== context) return; // stopped, or another started, meanwhile
        const source = context.createBufferSource();
        source.buffer = buffer;
        source.connect(context.destination);
        source.onended = () => {
          if (contextRef.current === context) stop();
        };
        source.start();
        setLoading(null);
        setPlaying(id);
      })
      .catch((error: unknown) => {
        if (contextRef.current !== context) return;
        stop();
        setProblem({
          id,
          message: isStatus(error, 429) ? "Too many previews. Wait a minute and try again." : errorMessage(error),
        });
      });
  };

  useEffect(() => stop, [stop]);
  return { playing, loading, problem, toggle, stop };
}

export type AudioPlayer = ReturnType<typeof useAudioPlayer>;
