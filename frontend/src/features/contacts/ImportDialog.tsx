import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useId, useState } from "react";
import { FormError } from "@/components/common/states";
import { Button } from "@/components/ui/button";
import { Dialog, DialogClose, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { Field, FieldDescription, FieldLabel } from "@/components/ui/field";
import { Input } from "@/components/ui/input";
import { Spinner } from "@/components/ui/spinner";
import { errorMessage } from "@/lib/errors";
import type { ContactImportResult } from "@/types/api";
import { contactApi, contactKeys } from "./api";

/** Add or update contacts from a CSV file (the Export CSV columns; only name and number are needed). */
export function ImportDialog({
  open,
  onOpenChange,
  tenantId,
  onCloseAutoFocus,
}: {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  tenantId: number;
  onCloseAutoFocus?: (event: Event) => void;
}) {
  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="max-h-[calc(100dvh-2rem)] overflow-y-auto sm:max-w-md" onCloseAutoFocus={onCloseAutoFocus}>
        <ImportForm tenantId={tenantId} />
      </DialogContent>
    </Dialog>
  );
}

function ImportForm({ tenantId }: { tenantId: number }) {
  const id = useId();
  const queryClient = useQueryClient();
  const [file, setFile] = useState<File | null>(null);
  const [result, setResult] = useState<ContactImportResult | null>(null);
  const run = useMutation({
    mutationFn: (chosen: File) => contactApi.importFile(tenantId, chosen),
    meta: { handlesErrors: true },
    onSuccess: (done) => {
      setResult(done);
      void queryClient.invalidateQueries({ queryKey: contactKeys.list(tenantId) });
    },
  });
  return (
    <>
      <DialogHeader>
        <DialogTitle>Import contacts</DialogTitle>
        <DialogDescription>
          Choose a CSV file, like one from Export CSV. Only name and number are needed. A contact with a number that&apos;s
          already saved is updated.
        </DialogDescription>
      </DialogHeader>
      <Field>
        <FieldLabel htmlFor={`${id}-file`}>CSV file</FieldLabel>
        <Input
          id={`${id}-file`}
          type="file"
          accept=".csv,text/csv"
          onChange={(event) => {
            setFile(event.target.files?.[0] ?? null);
            setResult(null);
            run.reset();
          }}
        />
        <FieldDescription>Rows that don&apos;t work are listed after the others are saved.</FieldDescription>
      </Field>
      {run.isError && <FormError message={errorMessage(run.error)} />}
      {result && (
        <div role="status" className="space-y-2 text-sm">
          <p className="font-medium">{`Added ${result.added}, updated ${result.updated}`}</p>
          {result.problems.length > 0 && (
            <ul className="max-h-48 list-disc space-y-1 overflow-y-auto ps-5 text-muted-foreground">
              {result.problems.map((p, i) => (
                <li key={`${p.row}-${i}`}>{`Row ${p.row}: ${p.message}`}</li>
              ))}
            </ul>
          )}
        </div>
      )}
      <DialogFooter>
        <DialogClose asChild>
          <Button variant="outline">{result ? "Done" : "Cancel"}</Button>
        </DialogClose>
        <Button disabled={!file || run.isPending} onClick={() => file && run.mutate(file)}>
          {run.isPending && <Spinner data-icon="inline-start" />}
          Import
        </Button>
      </DialogFooter>
    </>
  );
}
