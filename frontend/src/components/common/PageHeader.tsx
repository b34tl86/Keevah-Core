import { ChevronLeftIcon } from "lucide-react";
import { useEffect, type ReactNode } from "react";
import { Link } from "react-router";
import { cn } from "cn";
import { InfoTip } from "@/components/common/InfoTip";
import { APP_NAME } from "@/lib/app";

export function useDocumentTitle(title: string) {
  useEffect(() => {
    document.title = title ? `${title} · ${APP_NAME}` : APP_NAME;
  }, [title]);
}

/**
 * Page title (the page's <h1>), optional description, back link and actions. `aside` sits beside the title
 * (the dashboard's status pill). `info` is a "?" after the title for what the page is about. Sets document.title.
 */
export function PageHeader({
  title,
  description,
  actions,
  back,
  aside,
  info,
}: {
  title: string;
  description?: ReactNode;
  actions?: ReactNode;
  /** `className` adds to the link's own (a report hides it in print). */
  back?: { to: string; label: string; className?: string };
  aside?: ReactNode;
  info?: ReactNode;
}) {
  useDocumentTitle(title);
  const h1 = (
    <h1 className="font-heading text-[2rem] leading-tight font-semibold tracking-[-0.02em] text-balance">{title}</h1>
  );
  const heading = info ? (
    <div className="flex items-center gap-1.5">
      {h1}
      <InfoTip label={title}>{info}</InfoTip>
    </div>
  ) : (
    h1
  );
  return (
    <div className="flex flex-col gap-4 sm:flex-row sm:items-end sm:justify-between">
      <div className="min-w-0 space-y-1">
        {back && (
          <Link
            to={back.to}
            // 44px to tap, though the line is 20px: the target reaches 24px above it and stops at its foot, never into the title.
            className={cn(
              "relative -ml-1 inline-flex items-center gap-1 text-sm text-muted-foreground before:absolute before:inset-x-0 before:-top-6 before:bottom-0 hover:text-foreground",
              back.className,
            )}
          >
            <ChevronLeftIcon className="size-4" aria-hidden="true" />
            {back.label}
          </Link>
        )}
        {aside ? (
          <div className="flex flex-wrap items-center gap-x-3 gap-y-1">
            {heading}
            {aside}
          </div>
        ) : (
          heading
        )}
        {description && <p className="max-w-prose text-sm text-muted-foreground">{description}</p>}
      </div>
      {actions && <div className="flex shrink-0 flex-wrap items-center gap-2">{actions}</div>}
    </div>
  );
}
