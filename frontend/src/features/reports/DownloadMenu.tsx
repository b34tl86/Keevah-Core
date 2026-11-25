import { useMutation } from "@tanstack/react-query";
import { DownloadIcon } from "lucide-react";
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

/** Download the report as shown, as a PDF, a spreadsheet or the main table as CSV. Says how it went in a toast. */
export function DownloadMenu({ reportKey, filters }: { reportKey: ReportKey; filters: ReportFilters }) {
  const download = useMutation({
    mutationFn: (format: ExportFormat) => downloadReport(reportKey, { filters, format }),
    meta: { handlesErrors: true },
    onSuccess: (name) => toast.success(`Downloaded ${name}`),
    onError: (error) => toast.error(errorMessage(error)),
  });
  return (
    <DropdownMenu>
      <DropdownMenuTrigger asChild>
        <Button variant="outline" disabled={download.isPending}>
          {download.isPending ? (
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
          <DropdownMenuItem key={format} onSelect={() => download.mutate(format)}>
            {label}
          </DropdownMenuItem>
        ))}
      </DropdownMenuContent>
    </DropdownMenu>
  );
}
