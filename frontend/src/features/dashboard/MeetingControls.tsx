// What a live card offers for meetings: the panel once the call is one, "Add someone" before. Both live cards load this
// with React.lazy, because the live strip's sheet is part of the app shell and its first download must stay small.
import type { LiveCall } from "@/types/api";
import { AddSomeone } from "./AddSomeone";
import { MeetingPanel } from "./MeetingPanel";

export default function MeetingControls({ call }: { call: LiveCall }) {
  return call.status === "meeting" ? <MeetingPanel call={call} /> : <AddSomeone call={call} />;
}
