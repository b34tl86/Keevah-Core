// Toolbar and table pieces shared by the two small admin tables (users, organisations).
// Candidates for components/common once a third table needs them.
import { ArrowDownIcon, ArrowUpIcon, ChevronsUpDownIcon, SearchIcon } from "lucide-react";
import type { ReactNode, Ref } from "react";
import { cn } from "cn";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { Skeleton } from "@/components/ui/skeleton";
import { TableHead } from "@/components/ui/table";
import type { User } from "@/types/api";

export function SearchInput({
  label,
  placeholder,
  value,
  onChange,
  inputRef,
  className,
}: {
  label: string;
  placeholder?: string;
  value: string;
  onChange: (value: string) => void;
  inputRef?: Ref<HTMLInputElement>;
  className?: string;
}) {
  return (
    <div className={cn("relative w-full", className)}>
      <SearchIcon
        aria-hidden="true"
        className="pointer-events-none absolute top-1/2 left-2.5 size-4 -translate-y-1/2 text-muted-foreground"
      />
      <Input
        ref={inputRef}
        type="search"
        aria-label={label}
        placeholder={placeholder}
        autoComplete="off"
        spellCheck={false}
        value={value}
        onChange={(e) => onChange(e.target.value)}
        className="pl-8"
      />
    </div>
  );
}

export function FilterSelect<V extends string>({
  label,
  value,
  onChange,
  options,
  className,
}: {
  /** Accessible name; the selected option is the visible label. */
  label: string;
  value: V;
  onChange: (value: V) => void;
  options: ReadonlyArray<{ value: V; label: string }>;
  className?: string;
}) {
  return (
    <Select value={value} onValueChange={(next) => onChange(next as V)}>
      <SelectTrigger aria-label={label} className={cn("w-full sm:w-40", className)}>
        <SelectValue />
      </SelectTrigger>
      <SelectContent>
        {options.map((option) => (
          <SelectItem key={option.value} value={option.value}>
            {option.label}
          </SelectItem>
        ))}
      </SelectContent>
    </Select>
  );
}

/** A column header that sorts: a real <button> inside <th aria-sort>. */
export function SortableHead({
  children,
  sort,
  onSort,
  className,
}: {
  children: ReactNode;
  sort: "ascending" | "descending" | "none";
  onSort: () => void;
  className?: string;
}) {
  const Icon = sort === "ascending" ? ArrowUpIcon : sort === "descending" ? ArrowDownIcon : ChevronsUpDownIcon;
  return (
    <TableHead scope="col" aria-sort={sort} className={className}>
      {/* Same voice as every board header label; a lighter strip on hover shows it's a control. */}
      <Button
        type="button"
        variant="ghost"
        size="sm"
        className="-ml-2.5 text-xs font-semibold tracking-[0.06em] text-board-head-foreground uppercase hover:bg-white/10 hover:text-white aria-expanded:bg-white/10"
        onClick={onSort}
      >
        {children}
        <Icon data-icon="inline-end" aria-hidden="true" className={cn(sort === "none" ? "opacity-60" : "opacity-100")} />
      </Button>
    </TableHead>
  );
}

/** "3 of 12 users" under a filtered table. Always mounted so screen readers hear the count change. */
export function TableSummary({ shown, total, noun }: { shown: number; total: number; noun: [string, string] }) {
  const filtered = shown < total;
  return (
    <div role="status" className={cn(filtered && "border-t px-(--card-spacing) py-3 text-sm text-muted-foreground")}>
      {filtered ? `${shown} of ${total} ${total === 1 ? noun[0] : noun[1]}` : null}
    </div>
  );
}

/** Placeholder rows while a table loads. Hidden from assistive tech; pair with a status message. */
export function SkeletonRows({ rows = 4 }: { rows?: number }) {
  return (
    <div aria-hidden="true" className="divide-y">
      {Array.from({ length: rows }, (_, i) => (
        <div key={i} className="flex items-center gap-4 px-(--card-spacing) py-3">
          <div className="min-w-0 flex-1 space-y-2">
            <Skeleton className="h-4 w-36 max-w-full" />
            <Skeleton className="h-3 w-52 max-w-full" />
          </div>
          <Skeleton className="h-5 w-16 rounded-full" />
          <Skeleton className="hidden h-4 w-28 sm:block" />
          <Skeleton className="size-7" />
        </div>
      ))}
    </div>
  );
}

/**
 * A user still to accept an emailed invite: "Invited · Resend", or "Invite not sent · Resend" when it couldn't be
 * emailed (or their address changed). A dot and a word, never colour alone; red only for the failure.
 */
export function InviteStatus({
  user,
  sending,
  onResend,
}: {
  user: User;
  sending: boolean;
  onResend: () => void;
}) {
  const failed = user.invite_status === "failed";
  return (
    <span className="inline-flex flex-wrap items-center gap-x-1.5 text-sm">
      <span
        aria-hidden="true"
        className={cn("size-2 rounded-full", failed ? "bg-tone-danger-fg" : "border border-muted-foreground")}
      />
      <span className={cn(failed && "text-tone-danger-fg")}>{failed ? "Invite not sent" : "Invited"}</span>{" "}
      <span aria-hidden="true" className="text-muted-foreground">
        ·
      </span>{" "}
      <Button
        type="button"
        variant="link"
        size="sm"
        className="h-auto px-0 aria-disabled:opacity-50"
        aria-label={`Resend invite to ${user.full_name}`}
        // Not `disabled`, which would drop keyboard focus while it sends.
        aria-disabled={sending}
        onClick={() => !sending && onResend()}
      >
        Resend
      </Button>
    </span>
  );
}
