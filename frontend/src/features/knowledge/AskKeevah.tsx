import { useMutation } from "@tanstack/react-query";
import { useId, useState, type FormEvent } from "react";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { isStatus } from "@/lib/errors";
import { possessive } from "@/lib/wording";
import { knowledgeApi, type KnowledgeScope } from "./api";
import { ASK_LIMITED, answerSources, failureText, QUESTION_MAX, salesAdvice, seconds, sentence, sourceLabel, type SalesRoute } from "./format";
import { KnowledgeSection } from "./KnowledgeSection";

/**
 * Try a question the way a caller would ask it: the answer they would hear, where it came from and how long it
 * took. The API allows 10 a minute per person.
 */
export function AskKeevah({ scope, organisation, route }: { scope: KnowledgeScope; organisation: string; route: SalesRoute }) {
  const id = useId();
  const [question, setQuestion] = useState("");
  const [problem, setProblem] = useState<string | null>(null);
  const ask = useMutation({
    mutationFn: (text: string) => knowledgeApi.ask(scope, text),
    // Errors are shown where the action happened; no toast as well.
    meta: { handlesErrors: true },
    onError: (error) => setProblem(isStatus(error, 429) ? ASK_LIMITED : failureText(error, "question")),
  });

  const onSubmit = (event: FormEvent) => {
    event.preventDefault();
    const text = question.trim();
    if (!text) {
      setProblem("Type a question to ask.");
      return;
    }
    setProblem(null);
    ask.mutate(text);
  };

  const answer = ask.data;
  const sources = answer?.found ? answerSources(answer) : [];
  const took = answer ? `answered in ${seconds(answer.ms)} s` : "";

  return (
    <KnowledgeSection
      id="ask"
      title="Ask Keevah"
      info="Ask what a caller might ask, to see the answer they would hear and the passages it came from."
    >

      {/* Announced when it arrives; the same words a caller would hear. */}
      <div aria-live="polite" aria-atomic="true" className="space-y-3">
        {answer && (
          <p className="ml-auto w-fit max-w-[88%] rounded-xl rounded-br-sm bg-muted px-3 py-2 text-sm [overflow-wrap:anywhere]">
            {ask.variables}
          </p>
        )}
        {answer && (
          <div className="mr-4 space-y-2 rounded-xl rounded-bl-sm border border-border px-3 py-2">
            <p className="max-w-prose text-sm whitespace-pre-line [overflow-wrap:anywhere]">
              {answer.found
                ? answer.answer
                : `I couldn't find that in ${possessive(organisation)} knowledge. ${salesAdvice(route)}`}
            </p>
            {sources.length === 1 ? (
              <p className="text-xs text-muted-foreground tabular-nums [overflow-wrap:anywhere]">
                {`${sources[0]} · ${took}`}
              </p>
            ) : (
              <>
                {sources.length > 1 && (
                  <ul className="space-y-0.5 text-xs text-muted-foreground [overflow-wrap:anywhere]">
                    {sources.map((line) => (
                      <li key={line}>{line}</li>
                    ))}
                  </ul>
                )}
                <p className="text-xs text-muted-foreground tabular-nums">{sentence(took)}</p>
              </>
            )}
            {answer.found && answer.sources.length > 0 && (
              // The passages themselves, so an admin can check the answer against what it came from.
              <details className="text-xs">
                <summary className="cursor-pointer font-medium text-foreground underline underline-offset-2 hover:no-underline">
                  {answer.sources.length === 1 ? "Show the passage it came from" : `Show the ${answer.sources.length} passages it came from`}
                </summary>
                <ol className="mt-2 space-y-2">
                  {answer.sources.map((source, i) => (
                    <li key={i} className="space-y-0.5">
                      <p className="font-medium text-muted-foreground [overflow-wrap:anywhere]">{sentence(sourceLabel(source))}</p>
                      <blockquote className="border-l-2 border-board-rule pl-2 whitespace-pre-line [overflow-wrap:anywhere]">
                        {source.text}
                      </blockquote>
                    </li>
                  ))}
                </ol>
              </details>
            )}
          </div>
        )}
      </div>

      <form onSubmit={onSubmit} noValidate className="mt-4 grid grid-cols-[minmax(0,1fr)_auto] gap-x-2 gap-y-1.5">
        <Label htmlFor={`${id}-question`} className="sr-only">
          Question
        </Label>
        <Input
          id={`${id}-question`}
          value={question}
          onChange={(e) => setQuestion(e.target.value)}
          maxLength={QUESTION_MAX}
          autoComplete="off"
          placeholder="Do you deliver on Saturdays?"
          aria-invalid={problem ? true : undefined}
          aria-describedby={problem ? `${id}-problem` : undefined}
        />
        <Button type="submit" disabled={ask.isPending}>
          {ask.isPending ? "Asking…" : "Ask"}
        </Button>
        {problem && (
          <p id={`${id}-problem`} role="alert" className="text-sm text-destructive col-span-2">
            {problem}
          </p>
        )}
      </form>
    </KnowledgeSection>
  );
}
