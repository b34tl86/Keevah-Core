import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useEffect, useId, useRef, useState } from "react";
import { Button } from "@/components/ui/button";
import { useNow } from "@/hooks/use-now";
import type { KnowledgeQuestion } from "@/types/api";
import { knowledgeApi, knowledgeKeys, type KnowledgeScope } from "./api";
import { askedLine, failureText } from "./format";
import { KnowledgeSection } from "./KnowledgeSection";

/**
 * What callers asked over the last 30 days that wasn't in the knowledge base: the question only, never who asked.
 * Answer one with a note (it then leaves the list) or dismiss it; either comes back if it is asked again.
 */
export function CouldntAnswer({
  scope,
  questions,
  name,
  onAnswer,
  canEdit = true,
}: {
  scope: KnowledgeScope;
  questions: KnowledgeQuestion[];
  name: string;
  onAnswer: (question: KnowledgeQuestion) => void;
  /** knowledge.edit: answer with a note, or dismiss. Without it the questions are listed only. */
  canEdit?: boolean;
}) {
  const id = useId();
  const now = useNow();
  const queryClient = useQueryClient();
  const list = useRef<HTMLDivElement>(null);
  const [announcement, setAnnouncement] = useState("");
  const [rowError, setRowError] = useState<{ id: number; text: string } | null>(null);
  // Where focus goes once the dismissed question has left the list: the one that takes its place, or the list.
  const refocus = useRef<{ id: number; index: number } | null>(null);

  const dismiss = useMutation({
    mutationFn: (question: KnowledgeQuestion) => knowledgeApi.dismissQuestion(scope, question.id),
    // Errors are shown where the action happened; no toast as well.
    meta: { handlesErrors: true },
    onMutate: () => setRowError(null),
    onSuccess: async (_data, question) => {
      refocus.current = { id: question.id, index: questions.findIndex((q) => q.id === question.id) };
      setAnnouncement("Question dismissed.");
      await queryClient.invalidateQueries({ queryKey: knowledgeKeys.all });
    },
    onError: (error, question) => setRowError({ id: question.id, text: failureText(error) }),
  });

  useEffect(() => {
    const target = refocus.current;
    if (!target || questions.some((q) => q.id === target.id)) return;
    refocus.current = null;
    const buttons = list.current?.querySelectorAll<HTMLButtonElement>("button[data-answer]");
    (buttons?.[Math.min(target.index, buttons.length - 1)] ?? list.current)?.focus();
  }, [questions]);

  return (
    <KnowledgeSection
      id="couldnt-answer"
      title={
        questions.length === 0 ? "No questions to answer" : `${questions.length} ${questions.length === 1 ? "question" : "questions"} to answer`
      }
      flush
      // The amber edge marks the only thing on the page that is waiting for someone.
      className={questions.length > 0 ? "border-l-3 border-l-sidebar-primary" : undefined}
      info={`Questions callers asked in the last 30 days that ${name} couldn't find here, without anything about who asked. Answer one with a note, or dismiss it; it comes back if it is asked again.`}
    >
      <p role="status" className="sr-only">
        {announcement}
      </p>
      {/* A focus target when the last question goes, so focus stays here rather than falling to the page. */}
      <div ref={list} tabIndex={-1} className="outline-none">
        {questions.length === 0 ? (
          <p className="px-(--card-spacing) py-3 text-sm text-muted-foreground">
            Nothing waiting. Questions callers ask that {name} can't answer appear here.
          </p>
        ) : (
          <ul className="divide-y divide-board-rule">
            {questions.map((q, index) => {
              const textId = `${id}-${q.id}`;
              const error = rowError?.id === q.id ? rowError.text : null;
              return (
                <li key={q.id} className="flex flex-wrap items-start justify-between gap-x-4 gap-y-2 px-(--card-spacing) py-3">
                  <div className="min-w-0 flex-[1_1_20rem] space-y-0.5">
                    <p id={textId} className="font-medium [overflow-wrap:anywhere]">{`“${q.text}”`}</p>
                    <p className="text-xs text-muted-foreground tabular-nums">{askedLine(q, now)}</p>
                  </div>
                  {canEdit && (
                  <div className="flex shrink-0 gap-2">
                    <Button
                      variant={index === 0 ? "default" : "outline"}
                      size="sm"
                      data-answer=""
                      aria-describedby={textId}
                      onClick={() => onAnswer(q)}
                    >
                      Answer
                    </Button>
                    <Button
                      variant="ghost"
                      size="sm"
                      aria-describedby={textId}
                      disabled={dismiss.isPending && dismiss.variables?.id === q.id}
                      onClick={() => dismiss.mutate(q)}
                    >
                      Dismiss
                    </Button>
                  </div>
                  )}
                  {error && (
                    <p role="alert" className="basis-full text-sm text-destructive">
                      {error}
                    </p>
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
