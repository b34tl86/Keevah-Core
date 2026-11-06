import { useContext, type ReactNode } from "react";
import { cn } from "cn";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import type { SectionId } from "./settings-form";
import { SoleSection } from "./sole-section";

/** One settings card: an anchor target for links and the search, and a labelled region. */
export function SettingsSection({
  id,
  title,
  description,
  children,
  className,
}: {
  id: SectionId;
  title: string;
  description: ReactNode;
  children: ReactNode;
  className?: string;
}) {
  const sole = useContext(SoleSection);
  const headingId = `${id}-heading`;
  if (sole) {
    return (
      <Card id={id} role="region" aria-label={title} className={cn("scroll-mt-20", className)}>
        <CardContent className="space-y-6">
          <p className="max-w-[65ch] text-sm text-muted-foreground">{description}</p>
          {children}
        </CardContent>
      </Card>
    );
  }
  return (
    <Card id={id} role="region" aria-labelledby={headingId} className={cn("scroll-mt-20", className)}>
      <CardHeader className="border-b">
        <CardTitle>
          <h2 id={headingId}>{title}</h2>
        </CardTitle>
        <CardDescription>{description}</CardDescription>
      </CardHeader>
      <CardContent>{children}</CardContent>
    </Card>
  );
}
