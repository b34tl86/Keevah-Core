import { useMutation, useQueryClient } from "@tanstack/react-query";
import { DownloadIcon } from "lucide-react";
import { useState } from "react";
import { useNavigate } from "react-router";
import { toast } from "sonner";
import { Button } from "@/components/ui/button";
import { DropdownMenu, DropdownMenuContent, DropdownMenuItem, DropdownMenuTrigger } from "@/components/ui/dropdown-menu";
import { Spinner } from "@/components/ui/spinner";
import { errorMessage } from "@/lib/errors";
import { downloadReport, reportKeys } from "./api";
import { downloadTemplate } from "./templates";
import type { ExportFormat, ReportFilters, ReportKey } from "./types";

const FORMATS: { format: ExportFormat; label: string }[] = [
  { format: "pdf", label: "PDF" },
  { format: "xlsx", label: "Excel" },
  { format: "csv", label: "CSV" },
];

/**
 * Download the report as shown, in the order shown, as a PDF, a spreadsheet or the main table as CSV. Says how it
 * went in a toast.
 */
type Source =
  | { reportKey: ReportKey; filters: ReportFilters; templateId?: undefined; tenantId?: undefined }
  /** A saved template downloads as the server holds it, in the viewer's own access: no filters are sent. */
  | { templateId: number; tenantId: number | null; reportKey?: undefined; filters?: undefined };

export function DownloadMenu({ sort = null, desc = true, ...source }: Source & {
  sort?: string | null;
  desc?: boolean;
}) {
  const queryClient = useQueryClient();
  const navigate = useNavigate();
  const download = useMutation({
    mutationFn: (format: ExportFormat) =>
      source.templateId !== undefined
        ? downloadTemplate(source.templateId, { format, sort, desc }, source.tenantId)
        : downloadReport(source.reportKey, { filters: source.filters, format, sort, desc }),
    meta: { handlesErrors: true },
    onSuccess: (outcome) => {
      if (outcome.kind === "saved") {
        toast.success(`Downloaded ${outcome.name}`);
        return;
      }
      // A large download is built in the background: the list on the Reports page picks it up.
      toast.success("Preparing your download. Find it under Downloads on the Reports page.", {
        action: { label: "Open Downloads", onClick: () => void navigate("/reports#downloads") },
      });
      void queryClient.invalidateQueries({ queryKey: reportKeys.exportsAll });
    },
    onError: (error) => toast.error(errorMessage(error)),
  });
  const busy = download.isPending;
  const [open, setOpen] = useState(false);
  // aria-disabled, not disabled, while a file is prepared: a disabled trigger couldn't take focus back as the menu
  // closes. It doesn't open again until the file is ready.
  return (
    <DropdownMenu open={open} onOpenChange={(next) => setOpen(next && !busy)}>
      <DropdownMenuTrigger asChild>
        <Button variant="outline" aria-disabled={busy || undefined} className="aria-disabled:opacity-50">
          {busy ? (
            <>
              <Spinner data-icon="inline-start" aria-hidden="true" />
              Preparing…
            </>
          ) : (
            <>
              <DownloadIcon data-icon="inline-start" aria-hidden="true" />
              Download
            </>
          )}
        </Button>
      </DropdownMenuTrigger>
      <DropdownMenuContent align="end" className="w-auto">
        {FORMATS.map(({ format, label }) => (
          <DropdownMenuItem
            key={format}
            onSelect={() => {
              if (!busy) download.mutate(format);
            }}
          >
            {label}
          </DropdownMenuItem>
        ))}
      </DropdownMenuContent>
    </DropdownMenu>
  );
}
