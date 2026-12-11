import type { ReactNode } from "react";
import { cn } from "cn";
import { Card, CardAction, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { InfoTip } from "@/components/common/InfoTip";

/**
 * One part of the Knowledge page: a hairline card that is a labelled region, like the Settings sections. `info` is a
 * "?" beside the title; `description` stays in view. `flush` drops the content padding so a board table or a ruled
 * list runs edge to edge under the header.
 */
export function KnowledgeSection({
  id,
  title,
  description,
  info,
  action,
  flush = false,
  tabbed = false,
  className,
  children,
}: {
  id: string;
  title: string;
  description?: ReactNode;
  info?: ReactNode;
  action?: ReactNode;
  flush?: boolean;
  /** Under a tab that already names it: the heading is for screen readers only. */
  tabbed?: boolean;
  className?: string;
  children: ReactNode;
}) {
  const headingId = `${id}-heading`;
  return (
    <Card id={id} role="region" aria-labelledby={headingId} className={cn("scroll-mt-20", flush && "gap-0 pb-0", className)}>
      {tabbed ? (
        <CardHeader className={cn(flush && "pb-3")}>
          <h2 id={headingId} className="sr-only">
            {title}
          </h2>
          <CardDescription className="flex items-center gap-1">
            {description}
            {info && <InfoTip label={title}>{info}</InfoTip>}
          </CardDescription>
        </CardHeader>
      ) : (
        <CardHeader>
          <CardTitle className="flex items-center gap-1">
            <h2 id={headingId}>{title}</h2>
            {info && <InfoTip label={title}>{info}</InfoTip>}
          </CardTitle>
          {description && <CardDescription className="max-w-prose">{description}</CardDescription>}
          {action && <CardAction>{action}</CardAction>}
        </CardHeader>
      )}
      {flush ? children : <CardContent>{children}</CardContent>}
    </Card>
  );
}
