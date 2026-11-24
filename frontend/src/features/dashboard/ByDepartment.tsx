import { useId } from "react";
import { RankedBars } from "./RankedBars";
import { departmentRanking, NOBODY_TO_STAFF } from "./breakdowns";
import { count } from "./figures";

/** Calls the receptionist put through to staff, by the department they went to. */
export function ByDepartment({ departments }: { departments: Record<string, number> }) {
  const { items, total } = departmentRanking(departments);
  const id = useId();
  return (
    <RankedBars
      id={`${id}-title`}
      title="Put through to staff"
      items={items}
      total={total}
      note={`${count(total)} ${total === 1 ? "call" : "calls"}, by department`}
      empty={NOBODY_TO_STAFF}
    />
  );
}
