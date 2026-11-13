import { possessive } from "@/lib/wording";
import { salesRule, sentence, type SalesRoute } from "./format";

/** The four rules the receptionist follows with this material, in its own name: behind the page title's "?". */
export function HowItAnswers({ name, organisation, route }: { name: string; organisation: string; route: SalesRoute }) {
  return (
    <div className="space-y-2">
      <p className="font-medium">How {name} uses this</p>
      <ul className="list-disc space-y-1.5 pl-5 marker:text-muted-foreground">
        <li>
          {sentence(name)} answers only from {possessive(organisation)} own documents, URL links and notes, never from general
          knowledge.
        </li>
        <li>While looking something up it says “let me check that for you”, then answers in a sentence or two.</li>
        <li>{salesRule(route)}</li>
        <li>Nothing here is ever shared with another organisation.</li>
      </ul>
    </div>
  );
}
