import type { ReactNode } from "react";
import { cn } from "cn";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import type { SectionId } from "./settings-form";

/** One settings card: an anchor target for the section nav and a labelled region. */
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
  const headingId = `${id}-heading`;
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
