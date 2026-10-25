import { KnowledgeSection } from "./KnowledgeSection";
import { sentence } from "./format";

/** The four rules the receptionist follows with this material, in its own name. */
export function HowItAnswers({ name, organisation }: { name: string; organisation: string }) {
  return (
    <KnowledgeSection id="how" title={`How ${name} uses this`}>
      <ul className="max-w-prose list-disc space-y-1.5 pl-5 text-sm marker:text-muted-foreground">
        <li>
          {sentence(name)} answers only from {organisation}'s own documents, URL links and notes, never from general
          knowledge.
        </li>
        <li>While looking something up it says “let me check that for you”, then answers in a sentence or two.</li>
        <li>
          A sales question it can't answer goes to Sales, or becomes a message outside opening hours.
        </li>
        <li>Nothing here is ever shared with another organisation.</li>
      </ul>
    </KnowledgeSection>
  );
}
