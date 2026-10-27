import { possessive } from "@/lib/wording";
import { KnowledgeSection } from "./KnowledgeSection";
import { salesRule, sentence, type SalesRoute } from "./format";

/** The four rules the receptionist follows with this material, in its own name. */
export function HowItAnswers({ name, organisation, route }: { name: string; organisation: string; route: SalesRoute }) {
  return (
    <KnowledgeSection id="how" title={`How ${name} uses this`}>
      <ul className="max-w-prose list-disc space-y-1.5 pl-5 text-sm marker:text-muted-foreground">
        <li>
          {sentence(name)} answers only from {possessive(organisation)} own documents, URL links and notes, never from general
          knowledge.
        </li>
        <li>While looking something up it says “let me check that for you”, then answers in a sentence or two.</li>
        <li>{salesRule(route)}</li>
        <li>Nothing here is ever shared with another organisation.</li>
      </ul>
    </KnowledgeSection>
  );
}
