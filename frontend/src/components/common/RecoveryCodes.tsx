import { CopyIcon, DownloadIcon } from "lucide-react";
import { useEffect, useId, useRef, useState } from "react";
import { toast } from "sonner";
import { Button } from "@/components/ui/button";
import { Checkbox } from "@/components/ui/checkbox";
import { Label } from "@/components/ui/label";
import { APP_NAME } from "@/lib/app";

/**
 * Recovery codes, shown once: copy or download them, and confirm they're saved before carrying on.
 * Shared by setting up two-step sign-in (My account and the sign-in page) and replacing the codes.
 * Focus moves to the codes when they appear, so a screen reader reads them out first.
 */
export function RecoveryCodes({ codes, account, onDone, doneLabel = "Done" }: {
  codes: string[];
  account: string;
  onDone: () => void;
  doneLabel?: string;
}) {
  const [saved, setSaved] = useState(false);
  const checkboxId = useId();
  const listRef = useRef<HTMLOListElement>(null);
  const text = `${APP_NAME} recovery codes for ${account}\nEach code works once.\n\n${codes.join("\n")}\n`;

  // The step before them has gone, taking focus with it.
  useEffect(() => {
    listRef.current?.focus();
  }, []);

  async function copy() {
    try {
      await navigator.clipboard.writeText(text);
      toast.success("Recovery codes copied.");
    } catch {
      toast.error("Couldn't copy. Select the codes and copy them, or download them instead.");
    }
  }

  function download() {
    const url = URL.createObjectURL(new Blob([text], { type: "text/plain" }));
    const link = document.createElement("a");
    link.href = url;
    link.download = `${APP_NAME.toLowerCase()}-recovery-codes.txt`;
    link.click();
    URL.revokeObjectURL(url);
  }

  return (
    <div className="space-y-4">
      <p className="text-sm text-muted-foreground">
        If you lose your phone, each of these codes signs you in once instead of a code from the app. Keep them
        somewhere safe, like a password manager. They won&apos;t be shown again.
      </p>
      <ol
        ref={listRef}
        tabIndex={-1}
        aria-label="Recovery codes"
        className="grid grid-cols-2 gap-x-6 gap-y-1.5 rounded-md border bg-muted/40 p-4 outline-none focus-visible:border-ring focus-visible:ring-3 focus-visible:ring-ring/50"
      >
        {codes.map((code) => (
          <li key={code} className="font-mono text-sm tabular-nums">
            {code}
          </li>
        ))}
      </ol>
      <div className="flex flex-wrap gap-2">
        <Button type="button" variant="outline" size="sm" onClick={() => void copy()}>
          <CopyIcon data-icon="inline-start" aria-hidden="true" />
          Copy
        </Button>
        <Button type="button" variant="outline" size="sm" onClick={download}>
          <DownloadIcon data-icon="inline-start" aria-hidden="true" />
          Download
        </Button>
      </div>
      <div className="flex items-start gap-2">
        <Checkbox id={checkboxId} checked={saved} onCheckedChange={(v) => setSaved(v === true)} />
        <Label htmlFor={checkboxId} className="text-sm font-normal">
          I&apos;ve saved these codes somewhere safe
        </Label>
      </div>
      <Button type="button" disabled={!saved} onClick={onDone}>
        {doneLabel}
      </Button>
    </div>
  );
}
