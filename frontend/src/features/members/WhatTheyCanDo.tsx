// "What they can do": a role's capabilities in plain words, grouped as on the Roles page, after the person's switches.
// Every group is listed, so what they can't do is as plain as what they can.
import { useQuery } from "@tanstack/react-query";
import { useId } from "react";
import type { Capability } from "@/lib/capabilities";
import type { Access } from "./AccessFields";
import { effectiveCaps, permissionsQuery } from "./api";

export function WhatTheyCanDo({ caps, fullAccess, access }: { caps: readonly Capability[]; fullAccess: boolean; access: Access }) {
  const id = useId();
  const groups = useQuery(permissionsQuery());
  if (!groups.data) return null;
  const held = effectiveCaps(caps, fullAccess, access);
  return (
    <section aria-labelledby={id} className="grid gap-2 rounded-lg border bg-muted/40 px-3 py-2.5">
      <h3 id={id} className="text-sm font-medium">
        What they can do
      </h3>
      <dl className="grid gap-1.5 text-sm sm:grid-cols-[8rem_1fr] sm:gap-x-3">
        {groups.data.map((group) => {
          const allowed = group.permissions.filter((p) => held.has(p.key));
          return (
            <div key={group.label} className="contents">
              <dt className="text-muted-foreground">{group.label}</dt>
              <dd className={allowed.length ? undefined : "text-muted-foreground"}>
                {allowed.length ? allowed.map((p) => p.label).join(", ") : "No access"}
              </dd>
            </div>
          );
        })}
      </dl>
    </section>
  );
}
