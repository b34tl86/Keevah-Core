// Settings → Platform → Accounts (operators): every login on the platform and how many organisations it belongs to.
// People are invited to an organisation from its Members page; here operators add other operators, fix an account's
// details, and switch a login off everywhere.
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { EllipsisIcon, HistoryIcon, PencilIcon, PlusIcon, SearchXIcon, Trash2Icon, UserCheckIcon, UsersIcon, UserXIcon } from "lucide-react";
import { useMemo, useRef, useState, type MouseEvent } from "react";
import { toast } from "sonner";
import { useNavigate } from "react-router";
import { cn } from "cn";
import { useUser } from "@/auth/auth";
import { ActiveBadge, RoleBadge } from "@/components/common/badges";
import { useConfirm } from "@/components/common/confirm";
import { PageHeader } from "@/components/common/PageHeader";
import { EmptyState, ErrorState } from "@/components/common/states";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuSeparator,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { useTableControls } from "@/hooks/use-table-controls";
import { errorMessage } from "@/lib/errors";
import { can } from "@/lib/capabilities";
import { refocusSoon } from "@/lib/focus";
import { formatDateTime, parseUtc } from "@/lib/format";
import type { Account } from "@/types/api";
import { accountApi, accountsQuery, userKeys } from "./api";
import { FilterSelect, SearchInput, SkeletonRows, SortableHead, TableSummary } from "./table-parts";
import { UserDialog } from "./UserDialog";

type KindFilter = "all" | "operators" | "members";
type StatusFilter = "any" | "active" | "inactive";
type SortKey = "name" | "organisations" | "lastLogin";

const KIND_OPTIONS: ReadonlyArray<{ value: KindFilter; label: string }> = [
  { value: "all", label: "Everyone" },
  { value: "operators", label: "Operators" },
  { value: "members", label: "Members" },
];
const STATUS_OPTIONS: ReadonlyArray<{ value: StatusFilter; label: string }> = [
  { value: "any", label: "Any status" },
  { value: "active", label: "Active" },
  { value: "inactive", label: "Switched off" },
];

// Module-level so useTableControls' memo isn't invalidated every render.
const searchText = (a: Account) => `${a.full_name} ${a.email}`;
const sorters: Record<SortKey, (a: Account) => string | number> = {
  name: (a) => a.full_name,
  organisations: (a) => a.organisations,
  lastLogin: (a) => parseUtc(a.last_login_at)?.getTime() ?? 0,
};

export function UsersPage() {
  const me = useUser();
  const accounts = useQuery(accountsQuery());
  const queryClient = useQueryClient();
  const confirm = useConfirm();

  const [kind, setKind] = useState<KindFilter>("all");
  const [statusFilter, setStatusFilter] = useState<StatusFilter>("any");
  const filtered = useMemo(
    () =>
      (accounts.data ?? []).filter(
        (a) =>
          (kind === "all" || a.is_super_admin === (kind === "operators")) &&
          (statusFilter === "any" || a.is_active === (statusFilter === "active")),
      ),
    [accounts.data, kind, statusFilter],
  );
  const table = useTableControls<Account, SortKey>({ rows: filtered, searchText, sorters, initialSort: { key: "name", direction: "asc" } });
  // Never-signed-in accounts go last whichever way the column is sorted (sort() is stable).
  const rows =
    table.sort.key === "lastLogin"
      ? [...table.visible.filter((a) => a.last_login_at), ...table.visible.filter((a) => !a.last_login_at)]
      : table.visible;
  const total = accounts.data?.length ?? 0;

  const [dialog, setDialog] = useState<{ open: boolean; account: Account | null }>({ open: false, account: null });
  const returnFocus = useRef<HTMLElement | null>(null);
  const addButton = useRef<HTMLButtonElement>(null);
  const searchInput = useRef<HTMLInputElement>(null);

  const openCreate = (event: MouseEvent<HTMLElement>) => {
    returnFocus.current = event.currentTarget;
    setDialog({ open: true, account: null });
  };
  const openEdit = (account: Account, trigger: HTMLElement | null) => {
    returnFocus.current = trigger;
    setDialog({ open: true, account });
  };
  const onDialogCloseAutoFocus = (event: Event) => {
    const target = returnFocus.current?.isConnected ? returnFocus.current : addButton.current;
    if (!target) return;
    event.preventDefault();
    target.focus();
  };

  const invalidate = () => void queryClient.invalidateQueries({ queryKey: userKeys.all });
  const switchOff = useMutation({
    mutationFn: (account: Account) => accountApi.switchOff(account.id),
    meta: { handlesErrors: true },
    onSuccess: (_d, account) => {
      toast.success(`${account.full_name} switched off everywhere`);
      invalidate();
    },
    // Say what the server said, such as "Every organisation needs an owner. Make someone else an owner first."
    onError: (error) => toast.error(errorMessage(error), { duration: Infinity }),
  });
  const switchOn = useMutation({
    mutationFn: (account: Account) => accountApi.switchOn(account.id),
    onSuccess: (_d, account) => {
      toast.success(`${account.full_name} switched back on`);
      invalidate();
    },
  });
  const deleteAccount = useMutation({
    mutationFn: (account: Account) => accountApi.remove(account.id),
    meta: { handlesErrors: true },
    onSuccess: (_d, account) => {
      toast.success(`${account.full_name} deleted`);
      invalidate();
    },
    onError: (error) => toast.error(errorMessage(error), { duration: Infinity }),
  });

  const onSwitchOff = async (account: Account, trigger: HTMLElement | null) => {
    const ok = await confirm({
      title: `Switch off ${account.full_name}?`,
      description: "They'll be signed out of every organisation.",
      confirmLabel: "Switch off",
      destructive: true,
    });
    refocusSoon(trigger);
    if (ok) switchOff.mutate(account);
  };
  const onDelete = async (account: Account, trigger: HTMLElement | null) => {
    const ok = await confirm({
      title: `Delete ${account.full_name}?`,
      description: "This permanently removes the account and all its memberships. This cannot be undone.",
      confirmLabel: "Delete account",
      destructive: true,
    });
    refocusSoon(trigger);
    if (ok) deleteAccount.mutate(account);
  };

  const clearFilters = () => {
    table.setQuery("");
    setKind("all");
    setStatusFilter("any");
    searchInput.current?.focus();
  };
  const searchOnly = kind === "all" && statusFilter === "any";

  return (
    <div className="space-y-6">
      <PageHeader
        title="Accounts"
        description="Every login on Keevah and how many organisations it belongs to. Invite people to an organisation from its Members page."
        actions={
          <Button ref={addButton} onClick={openCreate}>
            <PlusIcon data-icon="inline-start" aria-hidden="true" />
            Add an operator
          </Button>
        }
      />

      <Card className="gap-0 py-0">
        {accounts.isError ? (
          <ErrorState error={accounts.error} title="Couldn't load accounts" onRetry={() => void accounts.refetch()} />
        ) : accounts.isSuccess && total === 0 ? (
          <EmptyState icon={UsersIcon} title="No accounts yet" description="Accounts appear here once people are invited." />
        ) : (
          <>
            <div className="flex flex-col gap-2 border-b p-(--card-spacing) sm:flex-row sm:items-center">
              <SearchInput
                label="Search accounts"
                placeholder="Search by name or email"
                value={table.query}
                onChange={table.setQuery}
                inputRef={searchInput}
                className="sm:max-w-xs"
              />
              <div className="grid grid-cols-2 gap-2 sm:flex">
                <FilterSelect label="Filter by kind" value={kind} onChange={setKind} options={KIND_OPTIONS} />
                <FilterSelect label="Filter by status" value={statusFilter} onChange={setStatusFilter} options={STATUS_OPTIONS} />
              </div>
            </div>

            {accounts.isPending ? (
              <>
                <p role="status" className="sr-only">
                  Loading accounts…
                </p>
                <SkeletonRows />
              </>
            ) : rows.length === 0 ? (
              <EmptyState
                icon={SearchXIcon}
                title="No accounts match"
                description={table.query.trim() ? `Nobody matches “${table.query.trim()}”${searchOnly ? "" : " with these filters"}.` : "Nobody matches these filters."}
                action={
                  <Button variant="outline" onClick={clearFilters}>
                    Clear
                  </Button>
                }
              />
            ) : (
              <Table aria-label="Accounts">
                <TableHeader>
                  <TableRow className="hover:bg-transparent">
                    <SortableHead sort={table.ariaSort("name")} onSort={() => table.toggleSort("name")} className="pl-(--card-spacing)">
                      Name
                    </SortableHead>
                    <SortableHead sort={table.ariaSort("organisations")} onSort={() => table.toggleSort("organisations")}>
                      Organisations
                    </SortableHead>
                    <TableHead scope="col">Status</TableHead>
                    <TableHead scope="col" className="hidden w-24 xl:table-cell">
                      Two-step
                    </TableHead>
                    <SortableHead
                      sort={table.ariaSort("lastLogin")}
                      onSort={() => table.toggleSort("lastLogin")}
                      className="hidden sm:table-cell"
                    >
                      Last sign-in
                    </SortableHead>
                    <TableHead scope="col" className="w-12 pr-(--card-spacing)">
                      <span className="sr-only">Actions</span>
                    </TableHead>
                  </TableRow>
                </TableHeader>
                <TableBody>
                  {rows.map((account) => {
                    const isMe = account.id === me.id;
                    return (
                      <TableRow key={account.id}>
                        <TableCell className="pl-(--card-spacing)">
                          <div className="flex flex-wrap items-center gap-x-2 gap-y-1 font-medium">
                            <span className="break-words">{account.full_name}</span>
                            {isMe && <span className="font-normal text-muted-foreground">(you)</span>}
                            {account.is_super_admin && <RoleBadge role="operator" />}
                          </div>
                          <div className="text-xs break-all text-muted-foreground">{account.email}</div>
                        </TableCell>
                        <TableCell className="tabular-nums">{account.is_super_admin ? "—" : account.organisations}</TableCell>
                        <TableCell>
                          <ActiveBadge active={account.is_active} />
                        </TableCell>
                        <TableCell className={cn("hidden xl:table-cell", !account.two_step_enabled && "text-muted-foreground")}>
                          {account.two_step_enabled ? "On" : "Off"}
                        </TableCell>
                        <TableCell className="hidden text-muted-foreground tabular-nums sm:table-cell">
                          {account.last_login_at ? formatDateTime(account.last_login_at) : "Never"}
                        </TableCell>
                        <TableCell className="pr-(--card-spacing) text-right">
                          {isMe ? (
                            <span className="inline-flex size-7 items-center justify-center text-muted-foreground">
                              <span aria-hidden="true">—</span>
                              <span className="sr-only">Change your own account from My account</span>
                            </span>
                          ) : (
                            <RowActions
                              account={account}
                              onEdit={openEdit}
                              onSwitchOff={(a, trigger) => void onSwitchOff(a, trigger)}
                              onSwitchOn={(a) => switchOn.mutate(a)}
                              onDelete={(a, trigger) => void onDelete(a, trigger)}
                            />
                          )}
                        </TableCell>
                      </TableRow>
                    );
                  })}
                </TableBody>
              </Table>
            )}
            {accounts.isSuccess && <TableSummary shown={rows.length} total={total} noun={["account", "accounts"]} />}
          </>
        )}
      </Card>

      <UserDialog
        open={dialog.open}
        onOpenChange={(open) => setDialog((d) => ({ ...d, open }))}
        account={dialog.account}
        onCloseAutoFocus={onDialogCloseAutoFocus}
      />
    </div>
  );
}

function RowActions({
  account,
  onEdit,
  onSwitchOff,
  onSwitchOn,
  onDelete,
}: {
  account: Account;
  onEdit: (account: Account, trigger: HTMLElement | null) => void;
  onSwitchOff: (account: Account, trigger: HTMLElement | null) => void;
  onSwitchOn: (account: Account) => void;
  onDelete: (account: Account, trigger: HTMLElement | null) => void;
}) {
  const trigger = useRef<HTMLButtonElement>(null);
  const me = useUser();
  const navigate = useNavigate();
  // When an item opens a dialog, that dialog owns focus; don't let the menu pull it back.
  const handOff = useRef(false);
  return (
    <DropdownMenu>
      <DropdownMenuTrigger asChild>
        <Button ref={trigger} variant="ghost" size="icon-sm" aria-label={`Actions for ${account.full_name}`}>
          <EllipsisIcon aria-hidden="true" />
        </Button>
      </DropdownMenuTrigger>
      <DropdownMenuContent
        align="end"
        onCloseAutoFocus={(event) => {
          if (!handOff.current) return;
          handOff.current = false;
          event.preventDefault();
        }}
      >
        <DropdownMenuItem
          onSelect={() => {
            handOff.current = true;
            onEdit(account, trigger.current);
          }}
        >
          <PencilIcon aria-hidden="true" />
          Edit
        </DropdownMenuItem>
        {can(me, "audit.view") && (
          <DropdownMenuItem onSelect={() => void navigate(`/audit/people/${account.id}`)}>
            <HistoryIcon aria-hidden="true" />
            View activity
          </DropdownMenuItem>
        )}
        {account.is_active ? (
          <DropdownMenuItem
            variant="destructive"
            onSelect={() => {
              handOff.current = true;
              onSwitchOff(account, trigger.current);
            }}
          >
            <UserXIcon aria-hidden="true" />
            Switch off everywhere
          </DropdownMenuItem>
        ) : (
          <DropdownMenuItem onSelect={() => onSwitchOn(account)}>
            <UserCheckIcon aria-hidden="true" />
            Switch on
          </DropdownMenuItem>
        )}
        <DropdownMenuSeparator />
        <DropdownMenuItem
          variant="destructive"
          onSelect={() => {
            handOff.current = true;
            onDelete(account, trigger.current);
          }}
        >
          <Trash2Icon aria-hidden="true" />
          Delete
        </DropdownMenuItem>
      </DropdownMenuContent>
    </DropdownMenu>
  );
}
