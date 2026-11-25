import { useMutation } from "@tanstack/react-query";
import { DownloadIcon } from "lucide-react";
import { useState } from "react";
import { toast } from "sonner";
import { Button } from "@/components/ui/button";
import { DropdownMenu, DropdownMenuContent, DropdownMenuItem, DropdownMenuTrigger } from "@/components/ui/dropdown-menu";
import { Spinner } from "@/components/ui/spinner";
import { errorMessage } from "@/lib/errors";
import { downloadReport } from "./api";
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
export function DownloadMenu({ reportKey, filters, sort = null, desc = true }: {
  reportKey: ReportKey;
  filters: ReportFilters;
  sort?: string | null;
  desc?: boolean;
}) {
  const download = useMutation({
    mutationFn: (format: ExportFormat) => downloadReport(reportKey, { filters, format, sort, desc }),
    meta: { handlesErrors: true },
    onSuccess: (name) => toast.success(`Downloaded ${name}`),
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
