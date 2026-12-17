import type { ReactNode } from "react";
import { cn } from "cn";
import { BOARD_CARD, BOARD_DESCRIPTION, BOARD_HEADER, BOARD_TIP, BOARD_TITLE } from "@/components/common/board-head";
import { InfoTip } from "@/components/common/InfoTip";
import { Card, CardAction, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";

/**
 * A titled card that is also a labelled page region (and an anchor target for deep links). The header is one
 * row: title, a "?" for `info`, then `action`; `description` sits under it only for what must stay in view.
 */
export function Section({
  id,
  title,
  description,
  info,
  action,
  children,
  className,
}: {
  id: string;
  title: string;
  description?: ReactNode;
  info?: ReactNode;
  action?: ReactNode;
  children: ReactNode;
  className?: string;
}) {
  const headingId = `${id}-heading`;
  return (
    <Card id={id} role="region" aria-labelledby={headingId} className={cn("scroll-mt-20", BOARD_CARD, className)}>
      <CardHeader className={BOARD_HEADER}>
        <CardTitle className={cn("flex items-center gap-1", BOARD_TITLE)}>
          <h2 id={headingId}>{title}</h2>
          {info && <InfoTip label={title} className={BOARD_TIP}>{info}</InfoTip>}
        </CardTitle>
        {description && <CardDescription className={cn("max-w-[65ch]", BOARD_DESCRIPTION)}>{description}</CardDescription>}
        {action && <CardAction>{action}</CardAction>}
      </CardHeader>
      <CardContent>{children}</CardContent>
    </Card>
  );
}
