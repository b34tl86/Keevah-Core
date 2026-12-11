import { ChevronLeftIcon, ChevronRightIcon } from "lucide-react";
import { Button } from "@/components/ui/button";
import { useIsMobile } from "@/hooks/use-mobile";

export function Pagination({
  page,
  pageSize,
  total,
  onPageChange,
  busy = false,
}: {
  page: number;
  pageSize: number;
  total: number;
  onPageChange: (page: number) => void;
  busy?: boolean;
}) {
  const phoneButton = useIsMobile() ? "min-h-11" : undefined;
  if (total === 0) return null;
  const first = (page - 1) * pageSize + 1;
  const last = Math.min(page * pageSize, total);
  const pages = Math.max(1, Math.ceil(total / pageSize));
  return (
    <nav aria-label="Pagination" className="flex items-center justify-between gap-4 text-sm">
      <p className="text-muted-foreground tabular-nums" aria-live="polite">
        <span className="font-medium text-foreground">
          {first.toLocaleString()}–{last.toLocaleString()}
        </span>{" "}
        of <span className="font-medium text-foreground">{total.toLocaleString()}</span>
      </p>
      <div className="flex items-center gap-2">
        <span className="hidden text-muted-foreground tabular-nums sm:inline">
          Page {page} of {pages}
        </span>
        <Button type="button" variant="outline" size="sm" className={phoneButton} disabled={page <= 1 || busy} onClick={() => onPageChange(page - 1)}>
          <ChevronLeftIcon data-icon="inline-start" aria-hidden="true" />
          Previous
        </Button>
        <Button type="button" variant="outline" size="sm" className={phoneButton} disabled={last >= total || busy} onClick={() => onPageChange(page + 1)}>
          Next
          <ChevronRightIcon data-icon="inline-end" aria-hidden="true" />
        </Button>
      </div>
    </nav>
  );
}
