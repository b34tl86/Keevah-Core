import { useMutation, useQueryClient } from "@tanstack/react-query";
import { DownloadIcon, Trash2Icon } from "lucide-react";
import { useState, type RefObject } from "react";
import { toast } from "sonner";
import {
  AlertDialog,
  AlertDialogAction,
  AlertDialogCancel,
  AlertDialogContent,
  AlertDialogDescription,
  AlertDialogFooter,
  AlertDialogHeader,
  AlertDialogTitle,
} from "@/components/ui/alert-dialog";
import { Button } from "@/components/ui/button";
import { errorMessage } from "@/lib/errors";
import { formatClock } from "@/lib/format";
import { callLogKeys, deleteRecording, recordingUrl } from "./api";

/** After a delete the player is gone: put keyboard focus on the recording's heading, else the sheet's title. */
function focusAfterDelete() {
  const target = document.getElementById("recording-heading") ?? document.querySelector<HTMLElement>("[data-slot=sheet-title]");
  if (!target) return;
  target.tabIndex = -1;
  target.focus();
}

/** Download and Delete for those who may, with the question before a delete. */
export function RecordingActions({ callId, can, seconds }: { callId: number; can: { download: boolean; delete: boolean }; seconds?: number }) {
  const queryClient = useQueryClient();
  const [confirming, setConfirming] = useState(false);
  const remove = useMutation({
    mutationFn: () => deleteRecording(callId),
    onSuccess: async () => {
      toast.success("Recording deleted.");
      await queryClient.invalidateQueries({ queryKey: callLogKeys.detail(callId) });
      focusAfterDelete();
    },
    onError: (error) => toast.error(errorMessage(error)),
  });
  return (
    <div className="space-y-2">
      <div className="flex flex-wrap items-center gap-x-4 gap-y-2 text-sm">
        {seconds !== undefined && <span className="text-muted-foreground tabular-nums">{formatClock(seconds)} long</span>}
        {can.download && (
          <Button asChild variant="link" size="sm" className="h-auto p-0">
            <a href={recordingUrl(callId, true)} download>
              <DownloadIcon aria-hidden="true" /> Download
            </a>
          </Button>
        )}
        {can.delete && (
          <Button type="button" variant="link" size="sm" className="h-auto p-0 text-destructive" onClick={() => setConfirming(true)}>
            <Trash2Icon aria-hidden="true" /> Delete recording
          </Button>
        )}
      </div>
      <AlertDialog open={confirming} onOpenChange={setConfirming}>
        <AlertDialogContent>
          <AlertDialogHeader>
            <AlertDialogTitle>Delete this recording?</AlertDialogTitle>
            <AlertDialogDescription>
              The recording is removed for good and can't be restored. The call's summary and transcript stay.
            </AlertDialogDescription>
          </AlertDialogHeader>
          <AlertDialogFooter>
            <AlertDialogCancel>Keep it</AlertDialogCancel>
            <AlertDialogAction onClick={() => remove.mutate()}>Delete recording</AlertDialogAction>
          </AlertDialogFooter>
        </AlertDialogContent>
      </AlertDialog>
    </div>
  );
}

/** A call's recording (#32): a native player that loads nothing until it is played, then Download and Delete for
 * those who may. `audioRef` lets the transcript seek it. */
export function RecordingPlayer({
  callId,
  seconds,
  can,
  audioRef,
}: {
  callId: number;
  seconds: number;
  can: { download: boolean; delete: boolean };
  audioRef?: RefObject<HTMLAudioElement | null>;
}) {
  const [failed, setFailed] = useState(false);
  return (
    <div className="space-y-2">
      <audio
        ref={audioRef}
        controls
        preload="none"
        src={recordingUrl(callId)}
        aria-label="Call recording"
        className="w-full"
        onError={() => setFailed(true)}
        // Playing again is a retry: the message goes until it fails again.
        onLoadStart={() => setFailed(false)}
        onPlay={() => setFailed(false)}
      />
      {failed && <p className="text-sm text-destructive">This recording can't be played.</p>}
      <RecordingActions callId={callId} can={can} seconds={seconds} />
    </div>
  );
}
