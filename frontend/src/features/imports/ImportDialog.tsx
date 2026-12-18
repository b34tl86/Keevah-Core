// Upload a list from a CSV or Excel file: choose the file, read the preview, pick Add new only or Add and update, apply.
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { ChevronDownIcon, UploadIcon } from "lucide-react";
import { useId, useMemo, useState } from "react";
import { toast } from "sonner";
import { ListToolbar } from "@/components/common/ListToolbar";
import { Segmented } from "@/components/common/Segmented";
import { FormError } from "@/components/common/states";
import { Button } from "@/components/ui/button";
import {
  Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle, DialogTrigger,
} from "@/components/ui/dialog";
import { DropdownMenu, DropdownMenuContent, DropdownMenuItem, DropdownMenuTrigger } from "@/components/ui/dropdown-menu";
import { Spinner } from "@/components/ui/spinner";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { memberKeys } from "@/features/members/api";
import { saveBlob } from "@/features/reports/api";
import { tenantKeys } from "@/features/tenants/api";
import { useListControls, type FilterDef } from "@/hooks/use-list-controls";
import { errorMessage } from "@/lib/errors";
import { importsApi, type ApplyResult, type ImportList, type ImportMode, type PreviewResult, type PreviewRow, type RowStatus } from "./api";
import { errorsCsv, rowsCsv } from "./errors-csv";

const STATUS_LABEL: Record<RowStatus, string> = { new: "New", update: "Update", same: "No change", error: "Error" };
const STATUS_CLASS: Record<RowStatus, string> = {
  new: "font-medium text-foreground",
  update: "font-medium text-foreground",
  same: "text-muted-foreground",
  error: "font-medium text-destructive",
};

const IMPORT_COLUMNS: Record<ImportList, { title: string; columns: string[] }> = {
  departments: { title: "Upload departments", columns: ["Name", "Extension", "Transfer"] },
  staff: { title: "Upload staff directory", columns: ["Name", "Extension", "Department", "Email", "Send notes"] },
  members: { title: "Upload members", columns: ["Name", "Email", "Role", "Extension", "Departments"] },
};

const plural = (n: number, one: string, many: string) => `${n} ${n === 1 ? one : many}`;

function summary({ counts, over_limit }: PreviewResult): string {
  const line = [
    `${counts.new} new`,
    plural(counts.update, "update", "updates"),
    `${counts.same} no change`,
    plural(counts.error, "error", "errors"),
  ].join(" · ");
  return over_limit > 0 ? `${line} · ${plural(over_limit, "row would go over the limit", "rows would go over the limit")}` : line;
}

const FILTERS: Record<"status", FilterDef<PreviewRow>> = {
  status: { label: "Rows", options: [{ value: "errors", label: "Errors only", test: (r) => r.status === "error" }] },
};
const SORTERS = { line: (r: PreviewRow) => r.line };
const searchText = (r: PreviewRow) => `${r.line} ${Object.values(r.values).join(" ")} ${r.reason ?? ""}`;

/** The Upload list button and the dialog it opens. */
export function ImportDialog({
  tenantId, list, title, columns, disabledReason, onApplied,
}: {
  tenantId: number;
  list: ImportList;
  title: string;
  columns: string[];
  /** Why Upload is off, shown beside it. */
  disabledReason?: string;
  onApplied: () => void;
}) {
  const [open, setOpen] = useState(false);
  const reasonId = useId();
  return (
    <div className="flex flex-col gap-1">
      <Dialog open={open} onOpenChange={setOpen}>
        <DialogTrigger asChild>
          <Button
            type="button"
            variant="outline"
            className="min-h-11 sm:min-h-0"
            disabled={!!disabledReason}
            aria-describedby={disabledReason ? reasonId : undefined}
          >
            <UploadIcon data-icon="inline-start" aria-hidden="true" />
            Upload list
          </Button>
        </DialogTrigger>
        <DialogContent className="max-h-[calc(100dvh-2rem)] overflow-y-auto sm:max-w-3xl">
          <ImportBody tenantId={tenantId} list={list} title={title} columns={columns} onDone={() => setOpen(false)} onApplied={onApplied} />
        </DialogContent>
      </Dialog>
      {disabledReason && (
        <p id={reasonId} className="text-sm text-muted-foreground">
          {disabledReason}
        </p>
      )}
    </div>
  );
}

function ImportBody({
  tenantId, list, title, columns, onDone, onApplied,
}: {
  tenantId: number;
  list: ImportList;
  title: string;
  columns: string[];
  onDone: () => void;
  onApplied: () => void;
}) {
  const fileId = useId();
  const [file, setFile] = useState<File | null>(null);
  const [mode, setMode] = useState<ImportMode>("add");
  const [applied, setApplied] = useState<ApplyResult | null>(null);
  const [problem, setProblem] = useState<string | null>(null);
  const [result, setResult] = useState<PreviewResult | null>(null);

  const previewMutation = useMutation({
    mutationFn: (f: File) => importsApi.preview(tenantId, list, f),
    onSuccess: (r) => {
      setResult(r);
      setProblem(null);
    },
    onError: (e) => {
      setResult(null);
      setProblem(errorMessage(e));
    },
  });
  const applyMutation = useMutation({
    mutationFn: () => importsApi.apply(tenantId, list, file as File, mode),
    onSuccess: (r) => {
      onApplied();
      if (r.errors.length > 0) setApplied(r);
      else {
        toast.success(`Added ${r.added}, updated ${r.updated}, skipped ${r.skipped}`);
        onDone();
      }
    },
    onError: (e) => {
      onApplied(); // rows before the failure may already be saved (members are saved one at a time)
      setProblem(errorMessage(e));
    },
  });

  const rows = useMemo(() => result?.rows ?? [], [result]);
  const controls = useListControls({
    rows,
    searchText,
    sorters: SORTERS,
    initialSort: { key: "line", direction: "asc" },
    labels: { line: "Line" },
    filters: FILTERS,
  });

  const changes = result ? result.counts.new + (mode === "add_update" ? result.counts.update : 0) : 0;
  const busy = previewMutation.isPending || applyMutation.isPending;

  const downloadErrors = () => {
    const csv = errorsCsv(columns, rows);
    // The BOM lets Excel read Arabic names as UTF-8.
    saveBlob(new Blob(["﻿", csv], { type: "text/csv;charset=utf-8" }), `${list}-errors.csv`);
  };

  return (
    <>
      <DialogHeader>
        <DialogTitle>{title}</DialogTitle>
        <DialogDescription>Choose a CSV or Excel file. You will see what would change before anything is saved.</DialogDescription>
      </DialogHeader>
      <div className="space-y-4">
        <div className="space-y-1.5">
          <label htmlFor={fileId} className="text-sm font-medium">
            Choose a file
          </label>
          <input
            id={fileId}
            type="file"
            accept=".csv,.xlsx"
            disabled={busy}
            className="block min-h-11 w-full text-sm sm:min-h-0"
            onChange={(e) => {
              const f = e.target.files?.[0] ?? null;
              // Cleared so choosing the same file again (after fixing it) still counts as a new choice.
              e.target.value = "";
              setFile(f);
              setResult(null);
              setProblem(null);
              setApplied(null);
              controls.clear();
              if (f) previewMutation.mutate(f);
            }}
          />
        </div>
        <FormError message={problem} />
        {applied && (
          <div role="status" className="space-y-2 rounded-lg border p-3 text-sm">
            <p className="font-medium">{`Added ${applied.added}, updated ${applied.updated}, skipped ${applied.skipped}`}</p>
            <p>These rows were not saved:</p>
            <ul className="list-disc ps-5">
              {applied.errors.map((e) => (
                <li key={`${e.line}-${e.reason}`}>{`Line ${e.line}: ${e.reason}`}</li>
              ))}
            </ul>
          </div>
        )}
        {previewMutation.isPending && (
          <p className="flex items-center gap-2 text-sm text-muted-foreground" role="status">
            <Spinner aria-hidden="true" /> Reading the file
          </p>
        )}
        {result && (
          <div className="space-y-3">
            <p role="status" className="text-sm font-medium">
              {summary(result)}
            </p>
            {result.notice && <p className="text-sm text-muted-foreground">{result.notice}</p>}
            <ListToolbar controls={controls} searchLabel="Find a row" noun="rows" />
            <div className="max-h-80 overflow-auto rounded-lg border">
              <Table>
                <TableHeader>
                  <TableRow>
                    <TableHead className="text-start">Line</TableHead>
                    {columns.map((c) => (
                      <TableHead key={c} className="text-start">
                        {c}
                      </TableHead>
                    ))}
                    <TableHead className="text-start">Status</TableHead>
                    <TableHead className="text-start">Problem</TableHead>
                  </TableRow>
                </TableHeader>
                <TableBody>
                  {controls.visible.map((r) => (
                    <TableRow key={r.line}>
                      <TableCell className="text-start tabular-nums">{r.line}</TableCell>
                      {columns.map((c) => (
                        <TableCell key={c} className="text-start">
                          {r.values[c] ?? ""}
                        </TableCell>
                      ))}
                      <TableCell className={`text-start ${STATUS_CLASS[r.status]}`}>{STATUS_LABEL[r.status]}</TableCell>
                      <TableCell className="text-start whitespace-normal">{r.reason ?? ""}</TableCell>
                    </TableRow>
                  ))}
                </TableBody>
              </Table>
            </div>
            <Segmented<ImportMode>
              name={`${fileId}-mode`}
              legend="What to do"
              value={mode}
              onChange={setMode}
              choices={[
                { value: "add", label: "Add new only" },
                { value: "add_update", label: "Add and update" },
              ]}
            />
            {result.counts.error > 0 && (
              <Button type="button" variant="outline" className="min-h-11 sm:min-h-0" onClick={downloadErrors}>
                Download rows with errors
              </Button>
            )}
          </div>
        )}
      </div>
      <DialogFooter>
        <Button type="button" variant="outline" className="min-h-11 sm:min-h-0" onClick={onDone}>
          {applied ? "Close" : "Cancel"}
        </Button>
        {!applied && (
          <Button
            type="button"
            className="min-h-11 sm:min-h-0"
            disabled={!result || !file || changes === 0 || busy}
            onClick={() => applyMutation.mutate()}
          >
            {applyMutation.isPending && <Spinner data-icon="inline-start" aria-hidden="true" />}
            {applyMutation.isPending ? "Applying…" : "Apply"}
          </Button>
        )}
      </DialogFooter>
    </>
  );
}

/** Upload list, plus a Download menu: the rows shown for anyone, the template and current list for those who can change the list. */
export function ImportMenu({
  tenantId, list, canChange = true, shown, disabledReason, onApplied,
}: {
  tenantId: number;
  list: ImportList;
  /** Whether this person can change the list: Upload, Template and Current list show only then. */
  canChange?: boolean;
  /** The rows the page is showing now, by column name, for "Shown rows (CSV)". */
  shown?: Array<Record<string, string>>;
  disabledReason?: string;
  /** Runs after an apply, once the tenant and member lists have been refreshed. */
  onApplied?: () => void;
}) {
  const queryClient = useQueryClient();
  const { title, columns } = IMPORT_COLUMNS[list];
  if (!canChange && !shown) return null;
  const download = async (kind: "template" | "current", format: "csv" | "xlsx") => {
    try {
      await importsApi.download(tenantId, list, kind, format);
    } catch (e) {
      toast.error(errorMessage(e));
    }
  };
  const downloadShown = () => {
    // The BOM lets Excel read Arabic names as UTF-8.
    saveBlob(new Blob(["﻿", rowsCsv(columns, shown ?? [])], { type: "text/csv;charset=utf-8" }), `${list}-shown.csv`);
  };
  const item = (label: string, kind: "template" | "current", format: "csv" | "xlsx") => (
    <DropdownMenuItem className="min-h-11 sm:min-h-0" onSelect={() => void download(kind, format)}>
      {label}
    </DropdownMenuItem>
  );
  return (
    <div className="flex flex-wrap items-start gap-2">
      {canChange && (
        <ImportDialog
          tenantId={tenantId}
          list={list}
          title={title}
          columns={columns}
          disabledReason={disabledReason}
          onApplied={() => {
            void queryClient.invalidateQueries({ queryKey: tenantKeys.detail(tenantId) });
            void queryClient.invalidateQueries({ queryKey: memberKeys.all(tenantId) });
            onApplied?.();
          }}
        />
      )}
      <DropdownMenu>
        <DropdownMenuTrigger asChild>
          <Button type="button" variant="outline" className="min-h-11 sm:min-h-0">
            Download
            <ChevronDownIcon data-icon="inline-end" aria-hidden="true" />
          </Button>
        </DropdownMenuTrigger>
        <DropdownMenuContent align="end">
          {canChange && item("Template (CSV)", "template", "csv")}
          {canChange && item("Template (Excel)", "template", "xlsx")}
          {canChange && item("Current list (CSV)", "current", "csv")}
          {canChange && item("Current list (Excel)", "current", "xlsx")}
          {shown && (
            <DropdownMenuItem className="min-h-11 sm:min-h-0" onSelect={downloadShown}>
              Shown rows (CSV)
            </DropdownMenuItem>
          )}
        </DropdownMenuContent>
      </DropdownMenu>
    </div>
  );
}
