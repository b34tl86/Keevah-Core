import { useMutation, useQueryClient } from "@tanstack/react-query";
import { PlusIcon } from "lucide-react";
import { useEffect, useId, useRef, useState } from "react";
import { useConfirm } from "@/components/common/confirm";
import { Button } from "@/components/ui/button";
import { formatDate } from "@/lib/format";
import type { KnowledgeNote, KnowledgeQuestion } from "@/types/api";
import { knowledgeApi, knowledgeKeys, type KnowledgeScope } from "./api";
import { refocusSoon } from "@/lib/focus";
import { failureText, sentence } from "./format";
import { NoteForm } from "./NoteForm";
import { StateLine } from "./StateLine";
import { KnowledgeSection } from "./KnowledgeSection";

/** What is announced after a save; a note that was stored but couldn't be prepared for calls says so. */
const savedText = (note: KnowledgeNote, name: string) =>
  note.status === "failed" ? `Note saved, but ${name} can't use it yet. Save it again to retry.` : "Note saved.";

/** An open "Add a note" form; answering a caller's question carries the question. */
export interface NoteDraft {
  question: KnowledgeQuestion | null;
}

/**
 * Short facts in the organisation's own words, newest first, added, edited and removed in place. A note wins over
 * documents and URL links. "Answer" (under Questions to answer) opens the add form here.
 */
export function Notes({
  scope,
  notes,
  name,
  draft,
  onAdd,
  onClose,
  canEdit = true,
}: {
  scope: KnowledgeScope;
  notes: KnowledgeNote[];
  name: string;
  draft: NoteDraft | null;
  /** knowledge.edit: add, edit and remove. Without it the notes are read only. */
  canEdit?: boolean;
  onAdd: () => void;
  onClose: () => void;
}) {
  const id = useId();
  const queryClient = useQueryClient();
  const confirm = useConfirm();
  const list = useRef<HTMLDivElement>(null);
  const formArea = useRef<HTMLDivElement>(null);
  const addButton = useRef<HTMLButtonElement>(null);
  const [editing, setEditing] = useState<number | null>(null);
  const [announcement, setAnnouncement] = useState("");
  const [rowError, setRowError] = useState<{ id: number; text: string } | null>(null);
  // Where focus goes once the list has re-rendered: the add button, or a note's Edit button.
  const focusNext = useRef<"add" | number | null>(null);
  const refresh = () => queryClient.invalidateQueries({ queryKey: knowledgeKeys.all });

  useEffect(() => {
    const target = focusNext.current;
    if (target === null || draft !== null || editing !== null) return;
    focusNext.current = null;
    const el = target === "add" ? addButton.current : list.current?.querySelector<HTMLElement>(`[data-edit="${target}"]`);
    el?.focus();
  });

  const add = useMutation({
    mutationFn: ({ text, questionId }: { text: string; questionId?: number }) => knowledgeApi.addNote(scope, text, questionId),
    // Errors are shown where the action happened; no toast as well.
    meta: { handlesErrors: true },
    onSuccess: async (saved) => {
      setAnnouncement(savedText(saved, name));
      await refresh();
      focusNext.current = "add";
      onClose();
    },
  });

  const edit = useMutation({
    mutationFn: ({ note, text }: { note: KnowledgeNote; text: string }) => knowledgeApi.editNote(scope, note.id, text),
    // Errors are shown where the action happened; no toast as well.
    meta: { handlesErrors: true },
    onSuccess: async (saved, { note }) => {
      setAnnouncement(savedText(saved, name));
      await refresh();
      focusNext.current = note.id;
      setEditing(null);
    },
  });

  const remove = useMutation({
    mutationFn: (note: KnowledgeNote) => knowledgeApi.removeNote(scope, note.id),
    // Errors are shown where the action happened; no toast as well.
    meta: { handlesErrors: true },
    onMutate: () => setRowError(null),
    onSuccess: async () => {
      setAnnouncement("Note removed.");
      await refresh();
      // Its buttons are gone: focus the open add form's box, a note being edited, or else Add a note.
      const box = formArea.current?.querySelector("textarea") ?? list.current?.querySelector("textarea");
      (box ?? addButton.current)?.focus();
    },
    onError: (error, note) => setRowError({ id: note.id, text: failureText(error) }),
  });

  const openAdd = () => {
    add.reset();
    setEditing(null);
    onAdd();
  };
  const cancelAdd = () => {
    focusNext.current = "add";
    onClose();
  };

  const onRemove = async (note: KnowledgeNote, trigger: HTMLElement) => {
    const ok = await confirm({
      title: "Remove this note?",
      description: `${sentence(name)} stops answering from it.`,
      confirmLabel: "Remove",
      destructive: true,
    });
    if (ok) remove.mutate(note);
    else refocusSoon(trigger);
  };

  return (
    <KnowledgeSection
      id="notes"
      title="Notes"
      flush
      tabbed
      description="Up to 1,000 characters each and 100 in all."
      info="Short facts in your own words. A note wins over documents and URL links when they disagree."
    >
      {canEdit && (
      <div ref={formArea} className="border-b border-board-rule px-(--card-spacing) py-3">
        {draft ? (
          <NoteForm
            // A new question starts a new, empty form.
            key={draft.question?.id ?? "new"}
            question={draft.question?.text}
            saving={add.isPending}
            // Only this form's own failure, not one from answering a different question.
            error={add.isError && add.variables?.questionId === draft.question?.id ? failureText(add.error, "text") : null}
            onSave={(text) => add.mutate({ text, questionId: draft.question?.id })}
            onCancel={cancelAdd}
          />
        ) : (
          <Button ref={addButton} variant="outline" onClick={openAdd}>
            <PlusIcon data-icon="inline-start" aria-hidden="true" />
            Add a note
          </Button>
        )}
      </div>
      )}
      <p role="status" className="sr-only">
        {announcement}
      </p>

      <div ref={list}>
        {notes.length === 0 ? (
          <p className="px-(--card-spacing) py-3 text-sm text-muted-foreground">No notes yet.</p>
        ) : (
          <ul className="divide-y divide-board-rule">
            {notes.map((note) => {
              const textId = `${id}-${note.id}`;
              const error = rowError?.id === note.id ? rowError.text : null;
              return (
                <li key={note.id} className="flex flex-wrap items-start justify-between gap-x-4 gap-y-2 px-(--card-spacing) py-3">
                  {editing === note.id ? (
                    <NoteForm
                      initial={note.text}
                      saving={edit.isPending}
                      error={edit.isError ? failureText(edit.error, "text") : null}
                      onSave={(text) => edit.mutate({ note, text })}
                      onCancel={() => {
                        focusNext.current = note.id;
                        setEditing(null);
                      }}
                    />
                  ) : (
                    <>
                      <div className="min-w-0 flex-[1_1_20rem] space-y-1">
                        <p id={textId} className="max-w-prose whitespace-pre-line [overflow-wrap:anywhere]">
                          {note.text}
                        </p>
                        {note.status !== "ready" && <StateLine item={note.status === "failed" ? { ...note, status_detail: "Not in use yet · save it again to retry" } : note} />}
                        <p className="text-xs text-muted-foreground tabular-nums">
                          {[note.added_by_name, formatDate(note.created_at)].filter(Boolean).join(" · ")}
                        </p>
                      </div>
                      {canEdit && (
                      <div className="flex shrink-0 gap-2">
                        <Button
                          variant="outline"
                          size="sm"
                          data-edit={note.id}
                          aria-describedby={textId}
                          onClick={() => {
                            edit.reset();
                            onClose();
                            setEditing(note.id);
                          }}
                        >
                          Edit
                        </Button>
                        <Button
                          variant="destructive"
                          size="sm"
                          aria-describedby={textId}
                          disabled={remove.isPending && remove.variables?.id === note.id}
                          onClick={(e) => void onRemove(note, e.currentTarget)}
                        >
                          Remove
                        </Button>
                      </div>
                      )}
                      {error && (
                        <p role="alert" className="basis-full text-sm text-destructive">
                          {error}
                        </p>
                      )}
                    </>
                  )}
                </li>
              );
            })}
          </ul>
        )}
      </div>
    </KnowledgeSection>
  );
}
