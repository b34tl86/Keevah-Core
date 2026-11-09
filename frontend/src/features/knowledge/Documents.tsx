import { useMutation, useQueryClient } from "@tanstack/react-query";
import { UploadIcon } from "lucide-react";
import { useId, useRef, useState, type ChangeEvent } from "react";
import { cn } from "cn";
import { useConfirm } from "@/components/common/confirm";
import { Button, buttonVariants } from "@/components/ui/button";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { formatDate } from "@/lib/format";
import type { KnowledgeSource } from "@/types/api";
import { isReading, knowledgeApi, knowledgeKeys, type KnowledgeScope } from "./api";
import { refocusSoon } from "@/lib/focus";
import { failureText, formatBytes, formatCount, MAX_DOCUMENT_BYTES, sentence, TOO_LARGE } from "./format";
import { KnowledgeSection } from "./KnowledgeSection";
import { StateLine } from "./StateLine";

type Notice = { kind: "status" | "error"; text: string };

/**
 * PDF and Word documents on the board table: name and size, the state in words, pages read, who added it. Upload
 * returns at once; the row says Reading… until the background read is done. Replacing one is remove + upload.
 */
export function Documents({
  scope,
  documents,
  name,
  canEdit = true,
}: {
  scope: KnowledgeScope;
  documents: KnowledgeSource[];
  /** knowledge.edit: upload and remove. Without it the list is read only. */
  canEdit?: boolean;
  /** The receptionist's name, or "the receptionist". */
  name: string;
}) {
  const id = useId();
  const queryClient = useQueryClient();
  const confirm = useConfirm();
  const input = useRef<HTMLInputElement>(null);
  const [notice, setNotice] = useState<Notice | null>(null);
  const [rowError, setRowError] = useState<{ id: number; text: string } | null>(null);
  const refresh = () => queryClient.invalidateQueries({ queryKey: knowledgeKeys.all });

  const upload = useMutation({
    mutationFn: (file: File) => knowledgeApi.upload(scope, file),
    // Errors are shown where the action happened; no toast as well.
    meta: { handlesErrors: true },
    onMutate: (file) => setNotice({ kind: "status", text: `Uploading ${file.name}…` }),
    onSuccess: async (doc) => {
      setNotice({ kind: "status", text: `${doc.title} uploaded. ${sentence(name)} can answer from it once it has been read.` });
      await refresh();
    },
    onError: (error) => setNotice({ kind: "error", text: failureText(error, "file") }),
  });

  const remove = useMutation({
    mutationFn: (doc: KnowledgeSource) => knowledgeApi.removeSource(scope, doc.id),
    // Errors are shown where the action happened; no toast as well.
    meta: { handlesErrors: true },
    onMutate: () => setRowError(null),
    onSuccess: async (_data, doc) => {
      setNotice({ kind: "status", text: `${doc.title} removed.` });
      await refresh();
      input.current?.focus(); // its row, and the button that was pressed, are gone
    },
    onError: (error, doc) => setRowError({ id: doc.id, text: failureText(error) }),
  });

  const onPick = (event: ChangeEvent<HTMLInputElement>) => {
    const file = event.target.files?.[0];
    event.target.value = ""; // so choosing the same file again still counts
    if (!file) return;
    if (file.size > MAX_DOCUMENT_BYTES) {
      setNotice({ kind: "error", text: TOO_LARGE }); // don't send 20 MB just to hear it is too big
      return;
    }
    upload.mutate(file);
  };

  const onRemove = async (doc: KnowledgeSource, trigger: HTMLElement) => {
    const ok = await confirm({
      title: `Remove ${doc.title}?`,
      description: `${sentence(name)} stops answering from it.`,
      confirmLabel: "Remove",
      destructive: true,
    });
    if (ok) remove.mutate(doc);
    else refocusSoon(trigger);
  };

  const failed = notice?.kind === "error";
  return (
    <KnowledgeSection
      id="documents"
      title="Documents"
      flush
      description={
        <span id={`${id}-hint`}>
          Catalogues, price lists and policies as PDF or Word (.docx) files, up to 20 MB each and 50 in all. To replace
          one, remove it and upload the new version.
        </span>
      }
    >
      {canEdit && (
      <div className="border-b border-board-rule px-(--card-spacing) py-3">
        <input
          ref={input}
          id={`${id}-file`}
          type="file"
          accept=".pdf,.docx"
          className="peer sr-only"
          onChange={onPick}
          disabled={upload.isPending}
          aria-invalid={failed || undefined}
          aria-describedby={`${notice ? `${id}-notice ` : ""}${id}-hint`}
        />
        <label
          htmlFor={`${id}-file`}
          className={cn(
            buttonVariants({ variant: "outline" }),
            "cursor-pointer peer-focus-visible:border-ring peer-focus-visible:ring-3 peer-focus-visible:ring-ring/50 peer-disabled:pointer-events-none peer-disabled:opacity-50",
          )}
        >
          <UploadIcon data-icon="inline-start" aria-hidden="true" />
          Upload a document
        </label>
        {/* Where the upload happened: progress is announced politely, a refusal at once. Always rendered (an
            empty live region takes no room), so the first message is announced too. */}
        <div role="status">
          {notice?.kind === "status" && (
            <p id={`${id}-notice`} className="mt-2 text-sm text-muted-foreground">
              {notice.text}
            </p>
          )}
        </div>
        {failed && (
          <p id={`${id}-notice`} role="alert" className="mt-2 text-sm text-destructive">
            {notice.text}
          </p>
        )}
      </div>
      )}

      {documents.length === 0 ? (
        <p className="px-(--card-spacing) py-8 text-center text-sm text-muted-foreground">No documents yet.</p>
      ) : (
        <Table aria-label="Documents">
          <TableHeader>
            <TableRow>
              <TableHead scope="col" className="pl-(--card-spacing)">
                Document
              </TableHead>
              <TableHead scope="col">Status</TableHead>
              <TableHead scope="col" className="hidden text-right sm:table-cell">
                Pages
              </TableHead>
              <TableHead scope="col" className="hidden md:table-cell">
                Added
              </TableHead>
              <TableHead scope="col" className="pr-(--card-spacing)">
                <span className="sr-only">Actions</span>
              </TableHead>
            </TableRow>
          </TableHeader>
          <TableBody>
            {documents.map((doc) => {
              const added = [formatDate(doc.created_at), doc.added_by_name].filter(Boolean).join(" · ");
              const error = rowError?.id === doc.id ? rowError.text : null;
              return (
                <TableRow key={doc.id}>
                  <TableCell className="max-w-[24rem] min-w-36 pl-(--card-spacing) whitespace-normal">
                    <p className="font-medium [overflow-wrap:anywhere]">{doc.title}</p>
                    <p className="text-xs text-muted-foreground tabular-nums">
                      {formatBytes(doc.bytes)}
                      <span className="md:hidden"> · {added}</span>
                    </p>
                  </TableCell>
                  <TableCell className="whitespace-normal sm:min-w-40">
                    <StateLine item={doc} />
                  </TableCell>
                  <TableCell className="hidden text-right tabular-nums sm:table-cell">
                    {isReading(doc) && !doc.pages_read ? "—" : formatCount(doc.pages_read)}
                  </TableCell>
                  <TableCell className="hidden text-muted-foreground tabular-nums md:table-cell">{added}</TableCell>
                  <TableCell className="pr-(--card-spacing) text-right">
                    {canEdit && (
                      <Button
                        variant="destructive"
                        size="sm"
                        disabled={remove.isPending && remove.variables?.id === doc.id}
                        aria-label={`Remove ${doc.title}`}
                        onClick={(e) => void onRemove(doc, e.currentTarget)}
                      >
                        Remove
                      </Button>
                    )}
                    {error && (
                      <p role="alert" className="mt-1 max-w-56 text-left text-xs whitespace-normal text-destructive">
                        {error}
                      </p>
                    )}
                  </TableCell>
                </TableRow>
              );
            })}
          </TableBody>
        </Table>
      )}
    </KnowledgeSection>
  );
}
