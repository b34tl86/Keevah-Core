import { queryOptions } from "@tanstack/react-query";
import { useEffect, useRef, useState } from "react";
import { toast } from "sonner";
import { withActiveOrg } from "@/auth/active-org";
import { api } from "@/lib/api";
import type { VoiceInfo } from "@/types/api";

/** What a new organisation gets; marked "(Default)" in the picker. */
export const DEFAULT_VOICE = "Aoede";

// Same list as backend/voice_catalog.py; shown until /api/voices answers.
export const VOICE_OPTIONS: VoiceInfo[] = [
  { id: "Aoede", name: "Aoede", gender: "Female", tone: "Breezy", description: "Relaxed and easy-going; a friendly all-rounder." },
  { id: "Kore", name: "Kore", gender: "Female", tone: "Firm", description: "Clear and assured; sounds composed and in control." },
  { id: "Leda", name: "Leda", gender: "Female", tone: "Youthful", description: "Bright and young-sounding; light and energetic." },
  { id: "Sulafat", name: "Sulafat", gender: "Female", tone: "Warm", description: "Warm and reassuring; good for a caring welcome." },
  { id: "Despina", name: "Despina", gender: "Female", tone: "Smooth", description: "Smooth and polished; calm, even delivery." },
  { id: "Charon", name: "Charon", gender: "Male", tone: "Informative", description: "Deep and measured; sounds knowledgeable." },
  { id: "Fenrir", name: "Fenrir", gender: "Male", tone: "Excitable", description: "Lively and animated; plenty of energy." },
  { id: "Puck", name: "Puck", gender: "Male", tone: "Upbeat", description: "Cheerful and positive; quick and friendly." },
  { id: "Achird", name: "Achird", gender: "Male", tone: "Friendly", description: "Approachable and kind; a natural host." },
  { id: "Algieba", name: "Algieba", gender: "Male", tone: "Smooth", description: "Smooth and steady; relaxed and professional." },
  { id: "Daro", name: "Daro", gender: "Male", tone: "Confident", description: "Confident and clear; a steady, low voice." },
  { id: "Hali", name: "Hali", gender: "Female", tone: "Calm", description: "Calm and comforting; a medium-high voice." },
  { id: "Fola", name: "Fola", gender: "Not stated", tone: "Friendly", description: "Clear and friendly; a medium-pitched voice." },
];

export const voiceKeys = {
  all: ["voices"] as const,
  list: () => ["voices", "list"] as const,
};

export const voicesQuery = () =>
  queryOptions({
    queryKey: voiceKeys.list(),
    queryFn: ({ signal }) => api.get<VoiceInfo[]>("/api/voices", undefined, signal),
    initialData: VOICE_OPTIONS,
    staleTime: 5 * 60_000,
  });

export function useVoicePreview() {
  const [playingVoice, setPlayingVoice] = useState<string | null>(null);
  const audioRef = useRef<HTMLAudioElement | null>(null);

  const stop = () => {
    if (audioRef.current) {
      audioRef.current.pause();
      audioRef.current.currentTime = 0;
      audioRef.current = null;
    }
    setPlayingVoice(null);
  };

  const play = (voiceId: string) => {
    if (playingVoice === voiceId) {
      stop();
      return;
    }

    if (audioRef.current) {
      audioRef.current.pause();
      audioRef.current.currentTime = 0;
    }

    try {
      const audio = new Audio(withActiveOrg(`/api/voices/${encodeURIComponent(voiceId)}/preview`));
      audioRef.current = audio;
      setPlayingVoice(voiceId);

      audio.onended = () => {
        setPlayingVoice((current) => (current === voiceId ? null : current));
        audioRef.current = null;
      };

      audio.onerror = () => {
        setPlayingVoice((current) => (current === voiceId ? null : current));
        audioRef.current = null;
        toast.error("Couldn't play that voice sample. Try again in a moment.");
      };

      const playPromise = audio.play();
      if (playPromise !== undefined) {
        playPromise.catch(() => {
          setPlayingVoice((current) => (current === voiceId ? null : current));
          audioRef.current = null;
        });
      }
    } catch {
      setPlayingVoice(null);
      audioRef.current = null;
    }
  };

  useEffect(() => {
    return () => {
      if (audioRef.current) {
        audioRef.current.pause();
        audioRef.current = null;
      }
    };
  }, []);

  return { playingVoice, play, stop };
}

