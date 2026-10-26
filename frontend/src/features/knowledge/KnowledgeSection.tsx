import type { ReactNode } from "react";
import { cn } from "cn";
import { Card, CardAction, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";

/**
 * One part of the Knowledge page: a hairline card that is a labelled region, like the Settings sections. `flush`
 * drops the content padding so a board table or a ruled list runs edge to edge under the header.
 */
export function KnowledgeSection({
  id,
  title,
  description,
  action,
  flush = false,
  children,
}: {
  id: string;
  title: string;
  description?: ReactNode;
  action?: ReactNode;
  flush?: boolean;
  children: ReactNode;
}) {
  const headingId = `${id}-heading`;
  return (
    <Card id={id} role="region" aria-labelledby={headingId} className={cn("scroll-mt-20", flush && "gap-0 pb-0")}>
      <CardHeader className="border-b">
        <CardTitle>
          <h2 id={headingId}>{title}</h2>
        </CardTitle>
        {description && <CardDescription className="max-w-prose">{description}</CardDescription>}
        {action && <CardAction>{action}</CardAction>}
      </CardHeader>
      {flush ? children : <CardContent>{children}</CardContent>}
    </Card>
  );
}
