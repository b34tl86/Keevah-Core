import type { ReactNode } from "react";
import { Link } from "react-router";
import { cn } from "cn";

const BODY = "flex min-h-16 items-center gap-3 ps-4 pe-1 py-2";

/** The inside of a phone list row: up to three lines of text and, at the inline end, a badge or two. */
export function RowBody({
  primary,
  secondary,
  tertiary,
  end,
  to,
  current,
  label,
  dir = "auto",
}: {
  primary: ReactNode;
  secondary?: ReactNode;
  tertiary?: ReactNode;
  end?: ReactNode;
  to?: string;
  current?: boolean;
  /** The link's accessible name, when its text alone doesn't say where it goes. */
  label?: string;
  /** Direction of the primary line; auto so a name in another script lines up its own way. */
  dir?: "auto" | "ltr" | "rtl";
}) {
  const content = (
    <>
      <span className="min-w-0 flex-1">
        <span dir={dir} className="block truncate font-medium">{primary}</span>
        {secondary != null && <span className="block truncate text-sm text-muted-foreground">{secondary}</span>}
        {tertiary != null && <span className="block truncate text-sm text-muted-foreground">{tertiary}</span>}
      </span>
      {end != null && <span className="flex max-w-[45%] shrink-0 flex-col items-end gap-1">{end}</span>}
    </>
  );
  if (to) {
    return (
      <Link
        to={to}
        aria-label={label}
        aria-current={current ? "true" : undefined}
        className={cn(BODY, "outline-none focus-visible:ring-2 focus-visible:ring-ring focus-visible:ring-inset", current && "bg-muted/50")}
      >
        {content}
      </Link>
    );
  }
  return <div className={cn(BODY, current && "bg-muted/50")}>{content}</div>;
}
