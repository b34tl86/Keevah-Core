import { useContext, type ReactNode } from "react";
import { cn } from "cn";
import { BOARD_CARD, BOARD_DESCRIPTION, BOARD_HEADER, BOARD_TIP, BOARD_TITLE } from "@/components/common/board-head";
import { InfoTip } from "@/components/common/InfoTip";
import { Card, CardAction, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { PageLabel } from "./page-label";
import type { SectionId } from "./settings-form";
import { SoleSection } from "./sole-section";

/**
 * One settings card: an anchor target for links and the search, and a labelled region. Its header is one row
 * (title, a "?" for `info`, then `action`), with `description` under it only for what must stay in view.
 */
export function SettingsSection({
  id,
  title,
  description,
  info,
  action,
  children,
  className,
}: {
  id: SectionId;
  title: string;
  description?: ReactNode;
  info?: ReactNode;
  action?: ReactNode;
  children: ReactNode;
  className?: string;
}) {
  const sole = useContext(SoleSection);
  const page = useContext(PageLabel);
  const headingId = `${id}-heading`;
  const tip = info ? <InfoTip label={title}>{info}</InfoTip> : null;
  const headTip = info ? <InfoTip label={title} className={BOARD_TIP}>{info}</InfoTip> : null;
  if (sole) {
    // A one-card page has no page description, so the card's own stays in view: `info` too when it's all there is.
    const lead = description ?? info;
    return (
      <Card id={id} role="region" aria-label={title} className={cn("scroll-mt-20", className)}>
        <CardContent className="space-y-6">
          {lead && (
            <p className="max-w-[65ch] text-sm text-muted-foreground">
              {lead} {description && tip}
            </p>
          )}
          {children}
        </CardContent>
      </Card>
    );
  }
  // The page's lead card: the page header above already gives its title and what it's for.
  if (page !== null && title === page) {
    return (
      <Card id={id} role="region" aria-label={title} className={cn("relative scroll-mt-20", className)}>
        {tip && <div className="absolute top-3 right-3">{tip}</div>}
        {/* No space is kept for the "?": it sits over the empty end of the first line (column heads end in the
            delete column), so the content keeps its full width. */}
        <CardContent>{children}</CardContent>
      </Card>
    );
  }
  return (
    <Card id={id} role="region" aria-labelledby={headingId} className={cn("scroll-mt-20", BOARD_CARD, className)}>
      <SectionHeader headingId={headingId} title={title} description={description} tip={headTip} action={action} />
      <CardContent>{children}</CardContent>
    </Card>
  );
}

/** A card's header in one row: title, its "?", then any action on the right; a kept description under it. */
export function SectionHeader({ headingId, title, description, tip, action }: {
  headingId: string;
  title: string;
  description?: ReactNode;
  tip?: ReactNode;
  action?: ReactNode;
}) {
  return (
    <CardHeader className={BOARD_HEADER}>
      <CardTitle className={cn("flex items-center gap-1", BOARD_TITLE)}>
        <h2 id={headingId}>{title}</h2>
        {tip}
      </CardTitle>
      {description && <CardDescription className={cn("max-w-[65ch]", BOARD_DESCRIPTION)}>{description}</CardDescription>}
      {action && <CardAction>{action}</CardAction>}
    </CardHeader>
  );
}
