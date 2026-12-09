// Settings → Branding → Typeface (#22): the built-in fonts and the organisation's own, each name drawn in its face,
// and the font files. A file is stored the moment it's uploaded, like a logo; the typeface itself changes only on
// Save. Every typeface keeps Fira Sans behind it, so text never disappears while a font loads or if it fails.
import { useMutation } from "@tanstack/react-query";
import { UploadIcon } from "lucide-react";
import { useEffect, useId, useRef, useState } from "react";
import { toast } from "sonner";
import { cn } from "cn";
import { Button } from "@/components/ui/button";
import { Checkbox } from "@/components/ui/checkbox";
import { Field, FieldDescription, FieldError, FieldLabel } from "@/components/ui/field";
import { NativeSelect } from "@/components/ui/native-select";
import { Spinner } from "@/components/ui/spinner";
import { errorMessage } from "@/lib/errors";
import { FACE_URL, FACE_WEIGHT } from "@/theme/branding";
import { FONT_SHEETS, loadFontSheets, type FontKey } from "@/theme/fonts";
import { brandingApi, type BrandingSettings, type FontSlot } from "./api";
import { fontStack, PREVIEW_FAMILY, typefaceLabel } from "./typefaces";

const BUNDLED = Object.keys(FONT_SHEETS) as (keyof typeof FONT_SHEETS)[];
const TYPEFACES: FontKey[] = ["fira_sans", "inter", "ibm_plex_sans", "noto_sans", "ibm_plex_sans_arabic", "uploaded"];
const NOTES: Partial<Record<FontKey, string>> = { fira_sans: "Keevah's own", ibm_plex_sans_arabic: "Latin and Arabic" };
const NO_FILE = "Upload a font file first.";
const FONT_LIMITS = ".woff2 or .woff, up to 500 KB per file and 1.5 MB in all. One variable font, or up to four weights.";
const ALL_FONTS_MB = 1.5;

const SLOTS: { slot: FontSlot; label: string }[] = [
  { slot: "400", label: "Regular (400)" },
  { slot: "500", label: "Medium (500)" },
  { slot: "600", label: "Semibold (600)" },
  { slot: "700", label: "Bold (700)" },
  { slot: "variable", label: "Variable (all weights)" },
];
const slotLabel = (slot: string) => SLOTS.find((s) => s.slot === slot)?.label ?? slot;

/** "40 KB", "1.2 MB". */
function size(bytes: number): string {
  return bytes >= 1024 * 1024 ? `${(bytes / (1024 * 1024)).toFixed(1)} MB` : `${Math.max(1, Math.round(bytes / 1024))} KB`;
}

/**
 * The fonts this page shows: each bundled font's regular sheet for its name in the list, every weight of the chosen
 * one for the preview, and the uploaded files under a preview family. The sheets are marked as previews, which
 * applying the organisation's own look never removes.
 */
function useTypefacePreviews(chosen: string, files: BrandingSettings["fonts"]) {
  useEffect(() => {
    for (const key of BUNDLED) loadFontSheets(key, [400]);
  }, []);
  useEffect(() => loadFontSheets(chosen as FontKey), [chosen]);
  const faces = files
    .filter((f) => FACE_URL.test(f.url) && FACE_WEIGHT.test(f.weight))
    .map((f) => `${f.weight}|${f.url}`)
    .join("\n");
  useEffect(() => {
    // jsdom and very old browsers have no FontFace; the names then show in Fira Sans.
    if (!faces || typeof FontFace === "undefined" || !document.fonts) return;
    const added = faces.split("\n").map((line) => {
      const [weight, url] = line.split("|");
      return new FontFace(PREVIEW_FAMILY, `url(${url}) format("woff2")`, { weight, display: "swap" });
    });
    for (const face of added) document.fonts.add(face);
    return () => {
      for (const face of added) document.fonts.delete(face);
    };
  }, [faces]);
}

export function TypefaceSection({
  tenantId,
  saved,
  value,
  onChange,
  onStored,
}: {
  tenantId: number;
  saved: BrandingSettings;
  value: string;
  onChange: (font: FontKey) => void;
  onStored: (updated: BrandingSettings) => void;
}) {
  const id = useId();
  const hasFiles = saved.fonts.length > 0;
  useTypefacePreviews(value, saved.fonts);

  return (
    <div className="space-y-6">
      <fieldset role="radiogroup" aria-labelledby={`${id}-legend`} className="min-w-0">
        <legend id={`${id}-legend`} className="sr-only">
          Typeface
        </legend>
        <div className="grid gap-2 @min-[30rem]:grid-cols-2">
          {TYPEFACES.map((key) => {
            const off = key === "uploaded" && !hasFiles;
            const note = key === "uploaded" ? (hasFiles ? "Your font files, below" : NO_FILE) : NOTES[key];
            const nameId = `${id}-${key}`;
            return (
              <label
                key={key}
                className={cn(
                  "flex min-h-11 min-w-0 items-center gap-3 rounded-lg border bg-card px-3 py-2 transition-colors",
                  off ? "cursor-not-allowed" : "cursor-pointer hover:bg-muted",
                  "has-checked:border-primary has-checked:ring-1 has-checked:ring-primary",
                  "has-focus-visible:border-ring has-focus-visible:ring-3 has-focus-visible:ring-ring/50",
                )}
              >
                <input
                  type="radio"
                  name={`${id}-font`}
                  value={key}
                  checked={value === key}
                  disabled={off}
                  onChange={() => onChange(key)}
                  className="size-4 shrink-0 accent-primary focus-visible:outline-none"
                  aria-labelledby={nameId}
                  aria-describedby={note ? `${nameId}-note` : undefined}
                />
                <span className={cn("min-w-0", off && "opacity-60")}>
                  <span id={nameId} className="block truncate text-base leading-snug" style={{ fontFamily: fontStack(key) }}>
                    {typefaceLabel(key)}
                  </span>
                  {note && (
                    <span id={`${nameId}-note`} className="block text-xs text-muted-foreground">
                      {note}
                    </span>
                  )}
                </span>
              </label>
            );
          })}
        </div>
      </fieldset>
      <FontFiles tenantId={tenantId} saved={saved} onStored={onStored} onFirstFile={() => onChange("uploaded")} />
    </div>
  );
}

/** The organisation's own font: its files (each removed at once), and the upload, which needs the licence ticked. */
function FontFiles({
  tenantId,
  saved,
  onStored,
  onFirstFile,
}: {
  tenantId: number;
  saved: BrandingSettings;
  onStored: (updated: BrandingSettings) => void;
  onFirstFile: () => void;
}) {
  const id = useId();
  const fileRef = useRef<HTMLInputElement>(null);
  const [slot, setSlot] = useState<FontSlot>("400");
  const [file, setFile] = useState<File | null>(null);
  const [licence, setLicence] = useState(false);
  const [fileError, setFileError] = useState<string | null>(null);
  const [problem, setProblem] = useState<string | null>(null);

  const upload = useMutation({
    mutationFn: () => brandingApi.uploadFont(tenantId, slot, file!),
    meta: { handlesErrors: true },
    onSuccess: (updated) => {
      const first = saved.fonts.length === 0;
      onStored(updated);
      toast.success(`${slotLabel(slot)} uploaded`);
      // The first file: that's the font to use, once saved.
      if (first) onFirstFile();
      setFile(null);
      setLicence(false); // each upload is confirmed on its own
      if (fileRef.current) fileRef.current.value = "";
    },
    onError: (error) => setProblem(errorMessage(error)),
  });

  const remove = useMutation({
    mutationFn: (target: FontSlot) => brandingApi.removeFont(tenantId, target),
    meta: { handlesErrors: true },
    onSuccess: (updated, target) => {
      onStored(updated);
      toast.success(`${slotLabel(target)} removed`);
    },
    onError: (error) => setProblem(errorMessage(error)),
  });

  const busy = upload.isPending || remove.isPending;
  const submit = () => {
    setProblem(null);
    if (!licence || busy) return; // the line under the button says why
    if (!file) {
      setFileError("Choose a font file to upload.");
      fileRef.current?.focus();
      return;
    }
    upload.mutate();
  };

  return (
    <div className="space-y-4 border-t pt-5">
      <div className="space-y-1">
        <h3 className="text-sm font-semibold">Your own font</h3>
        <p className="max-w-[65ch] text-sm text-muted-foreground">
          A font file is saved as soon as you upload it. Use it by choosing Uploaded font above and pressing Save.
        </p>
      </div>

      {saved.fonts.length > 0 && (
        <div className="space-y-1.5">
          <ul aria-label="Font files" className="divide-y rounded-lg border">
            {saved.fonts.map((f) => (
              <li key={f.slot} className="flex items-center gap-3 px-3 py-2">
                <div className="min-w-0 flex-1">
                  <p className="text-sm font-medium">{slotLabel(f.slot)}</p>
                  <p className="text-xs text-muted-foreground tabular-nums">
                    {size(f.bytes)}
                    {f.slot === "variable" && ` · weights ${f.weight.replace(" ", "–")}`}
                  </p>
                </div>
                <Button
                  type="button"
                  variant="outline"
                  size="sm"
                  className="min-h-11 sm:min-h-0"
                  aria-label={`Remove ${slotLabel(f.slot)}`}
                  disabled={busy}
                  onClick={() => {
                    setProblem(null);
                    remove.mutate(f.slot as FontSlot);
                  }}
                >
                  Remove
                </Button>
              </li>
            ))}
          </ul>
          <p className="text-xs text-muted-foreground tabular-nums">
            {size(saved.fonts_total_bytes)} of {ALL_FONTS_MB} MB used
          </p>
        </div>
      )}

      <div className="grid gap-4 @min-[30rem]:grid-cols-[minmax(0,12rem)_minmax(0,1fr)]">
        <Field>
          <FieldLabel htmlFor={`${id}-slot`}>Weight</FieldLabel>
          <NativeSelect
            id={`${id}-slot`}
            value={slot}
            disabled={busy}
            className="min-h-11 sm:min-h-0"
            onChange={(e) => setSlot(e.target.value as FontSlot)}
          >
            {SLOTS.map((s) => (
              <option key={s.slot} value={s.slot}>
                {s.label}
              </option>
            ))}
          </NativeSelect>
        </Field>
        <Field data-invalid={!!fileError}>
          <FieldLabel htmlFor={`${id}-file`}>Font file</FieldLabel>
          <input
            ref={fileRef}
            id={`${id}-file`}
            type="file"
            accept=".woff2,.woff,font/woff2,font/woff"
            disabled={busy}
            aria-invalid={!!fileError}
            aria-describedby={`${id}-limits${fileError ? ` ${id}-file-error` : ""}`}
            className="block min-h-11 w-full min-w-0 text-sm file:me-3 file:rounded-md file:border file:bg-card file:px-3 file:py-1.5 file:text-sm file:font-medium sm:min-h-0"
            onChange={(e) => {
              setFile(e.target.files?.[0] ?? null);
              setFileError(null);
              setProblem(null);
            }}
          />
          <FieldDescription id={`${id}-limits`}>{FONT_LIMITS}</FieldDescription>
          <FieldError id={`${id}-file-error`}>{fileError}</FieldError>
        </Field>
      </div>

      {/* The licence confirmation, then the button it unlocks. */}
      <div className="flex min-h-11 items-start gap-3 sm:min-h-0">
        <Checkbox id={`${id}-licence`} className="mt-0.5" checked={licence} onCheckedChange={(checked) => setLicence(checked === true)} />
        <label htmlFor={`${id}-licence`} className="cursor-pointer text-sm">
          We have the right to use this font
        </label>
      </div>
      <div className="flex flex-wrap items-center gap-3">
        <Button
          type="button"
          variant="outline"
          className="min-h-11 aria-disabled:opacity-50 sm:min-h-0"
          aria-disabled={!licence || busy}
          aria-describedby={!licence ? `${id}-licence-needed` : undefined}
          onClick={submit}
        >
          {upload.isPending ? <Spinner data-icon="inline-start" aria-hidden="true" /> : <UploadIcon data-icon="inline-start" aria-hidden="true" />}
          Upload a font
        </Button>
        {!licence && (
          <p id={`${id}-licence-needed`} className="text-xs text-muted-foreground">
            Tick that you have the right to use the font to upload it.
          </p>
        )}
        {upload.isPending && (
          <p role="status" className="text-xs text-muted-foreground">
            Checking the font…
          </p>
        )}
      </div>
      <div role="alert" className="empty:hidden">
        {problem && <p className="text-sm text-destructive">{problem}</p>}
      </div>
    </div>
  );
}
