import { useId } from "react";
import { RankedBars } from "./RankedBars";
import { departmentLabel } from "./breakdowns";
import { count } from "./figures";

/** Calls the receptionist put through to staff, by the department they went to. */
export function ByDepartment({ departments }: { departments: Record<string, number> }) {
  const items = Object.entries(departments).map(([key, calls]) => ({ key, label: departmentLabel(key), count: calls }));
  const id = useId();
  const total = items.reduce((sum, item) => sum + item.count, 0);
  return (
    <RankedBars
      id={`${id}-title`}
      title="Put through to staff"
      items={items}
      total={total}
      note={`${count(total)} ${total === 1 ? "call" : "calls"}, by department`}
      empty="Nobody was put through to staff in these dates."
    />
  );
}
