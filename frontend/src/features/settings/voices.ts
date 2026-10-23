import { queryOptions } from "@tanstack/react-query";
import { useEffect, useRef, useState } from "react";
import { api } from "@/lib/api";
import type { VoiceInfo } from "@/types/api";

export const VOICE_OPTIONS: VoiceInfo[] = [
  {
    id: "Aoede",
    name: "Aoede",
    gender: "Female",
    tone: "Warm & Natural",
    description: "Clear, friendly and professional; our recommended default for general reception.",
  },
  {
    id: "Charon",
    name: "Charon",
    gender: "Male",
    tone: "Calm & Authoritative",
    description: "Steady and executive; ideal for corporate, financial, and legal services.",
  },
  {
    id: "Fenrir",
    name: "Fenrir",
    gender: "Male",
    tone: "Deep & Grounded",
    description: "Resonant and confident; well-suited for industrial and enterprise firms.",
  },
  {
    id: "Kore",
    name: "Kore",
    gender: "Female",
    tone: "Approachable & Casual",
    description: "Upbeat and conversational; great for creative, medical, and boutique offices.",
  },
  {
    id: "Puck",
    name: "Puck",
    gender: "Male",
    tone: "Crisp & Energetic",
    description: "Fast-paced and lively; excellent for modern tech and fast-response teams.",
  },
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
      const audio = new Audio(`/api/voices/${encodeURIComponent(voiceId)}/preview`);
      audioRef.current = audio;
      setPlayingVoice(voiceId);

      audio.onended = () => {
        setPlayingVoice((current) => (current === voiceId ? null : current));
        audioRef.current = null;
      };

      audio.onerror = () => {
        setPlayingVoice((current) => (current === voiceId ? null : current));
        audioRef.current = null;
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

