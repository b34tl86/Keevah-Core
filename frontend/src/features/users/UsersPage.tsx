import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { EllipsisIcon, PencilIcon, PlusIcon, SearchXIcon, UserCheckIcon, UsersIcon, UserXIcon } from "lucide-react";
import { useMemo, useRef, useState, type MouseEvent } from "react";
import { toast } from "sonner";
import { cn } from "cn";
import { useUser } from "@/auth/auth";
import { ActiveBadge, RoleBadge } from "@/components/common/badges";
import { useConfirm } from "@/components/common/confirm";
import { useSearchParams } from "react-router";
import { PageHeader } from "@/components/common/PageHeader";
import { parseTenantId } from "@/lib/params";
import { EmptyState, ErrorState } from "@/components/common/states";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { signInOptionsQuery } from "@/features/login/api";
import { useTenantNames } from "@/features/tenants/api";
import { useTableControls } from "@/hooks/use-table-controls";
import { errorMessage, isStatus } from "@/lib/errors";
import { refocusSoon } from "@/lib/focus";
import { formatDateTime, parseUtc } from "@/lib/format";
import { ALL_ROLES, isSuper } from "@/lib/roles";
import { ROLES } from "@/lib/status";
import type { Role, User } from "@/types/api";
import { userApi, userKeys, usersQuery } from "./api";
import { FilterSelect, InviteStatus, SearchInput, SkeletonRows, SortableHead, TableSummary } from "./table-parts";
import { UserDialog } from "./UserDialog";

type RoleFilter = Role | "all";
type StatusFilter = "any" | "active" | "inactive";
type SortKey = "name" | "role" | "lastLogin";

const ROLE_RANK: Record<Role, number> = { super_admin: 0, admin: 1, viewer: 2 };
const STATUS_OPTIONS: ReadonlyArray<{ value: StatusFilter; label: string }> = [
  { value: "any", label: "Any status" },
  { value: "active", label: "Active" },
  { value: "inactive", label: "Inactive" },
];

// Module-level so useTableControls' memo isn't invalidated every render.
const searchText = (u: User) => `${u.full_name} ${u.email}`;
const sorters: Record<SortKey, (u: User) => string | number> = {
  name: (u) => u.full_name,
  role: (u) => ROLE_RANK[u.role],
  lastLogin: (u) => parseUtc(u.last_login_at)?.getTime() ?? 0,
};

export function UsersPage() {
  const me = useUser();
  const superActor = isSuper(me.role);
  const [params] = useSearchParams();
  // In Settings, a super admin looks at one organisation's users (?tenant_id=); without it, everyone.
  const scopedTenant = superActor ? parseTenantId(params.get("tenant_id")) : null;
  const users = useQuery(usersQuery());
  // Asked now so Add user knows straight away whether invites can be sent.
  useQuery(signInOptionsQuery());
  const tenantNames = useTenantNames();
  const queryClient = useQueryClient();
  const confirm = useConfirm();

  const [roleFilter, setRoleFilter] = useState<RoleFilter>("all");
  const [statusFilter, setStatusFilter] = useState<StatusFilter>("any");
  const filtered = useMemo(
    () =>
      (users.data ?? []).filter(
        (u) =>
          (scopedTenant === null || u.tenant_id === scopedTenant) &&
          (roleFilter === "all" || u.role === roleFilter) &&
          (statusFilter === "any" || u.is_active === (statusFilter === "active")),
      ),
    [users.data, roleFilter, statusFilter, scopedTenant],
  );
  const table = useTableControls<User, SortKey>({ rows: filtered, searchText, sorters, initialSort: { key: "name", direction: "asc" } });
  // Never-signed-in users go last whichever way the column is sorted (sort() is stable).
  const rows =
    table.sort.key === "lastLogin"
      ? [...table.visible.filter((u) => u.last_login_at), ...table.visible.filter((u) => !u.last_login_at)]
      : table.visible;
  const total = users.data?.length ?? 0;

  const roleOptions = useMemo(
    () => [
      { value: "all" as RoleFilter, label: "All roles" },
      ...ALL_ROLES.filter((r) => superActor || r !== "super_admin").map((r) => ({ value: r as RoleFilter, label: ROLES[r].label })),
    ],
    [superActor],
  );

  // Dialog state. `user` survives closing so the content doesn't blank out mid-animation.
  const [dialog, setDialog] = useState<{ open: boolean; user: User | null }>({ open: false, user: null });
  const returnFocus = useRef<HTMLElement | null>(null);
  const addButton = useRef<HTMLButtonElement>(null);
  const searchInput = useRef<HTMLInputElement>(null);

  const openCreate = (event: MouseEvent<HTMLElement>) => {
    returnFocus.current = event.currentTarget;
    setDialog({ open: true, user: null });
  };
  const openEdit = (user: User, trigger: HTMLElement | null) => {
    returnFocus.current = trigger;
    setDialog({ open: true, user });
  };
  // The dialog has no Radix trigger, so send focus back to whatever opened it.
  const onDialogCloseAutoFocus = (event: Event) => {
    const target = returnFocus.current?.isConnected ? returnFocus.current : addButton.current;
    if (!target) return;
    event.preventDefault();
    target.focus();
  };

  const invalidate = () => void queryClient.invalidateQueries({ queryKey: userKeys.all });
  const deactivate = useMutation({
    mutationFn: (user: User) => userApi.deactivate(user.id),
    meta: { handlesErrors: true },
    onSuccess: (_data, user) => {
      toast.success(`${user.full_name} deactivated`);
      invalidate();
    },
    // Say what the server said, such as "Every organisation needs an owner. Make someone else an owner first."
    onError: (error) => toast.error(errorMessage(error), { duration: Infinity }),
  });
  const reactivate = useMutation({
    mutationFn: (user: User) => userApi.reactivate(user.id),
    onSuccess: (_data, user) => {
      toast.success(`${user.full_name} reactivated`);
      invalidate();
    },
  });
  // Focus stays on Resend: the row keeps its place and the button, whichever way the status changes.
  const resend = useMutation({
    mutationFn: (user: User) => userApi.resendInvite(user.id),
    meta: { handlesErrors: true },
    onSuccess: (_data, user) => {
      toast.success(`Invite sent again to ${user.email}.`);
      invalidate();
    },
    onError: (error) => {
      // 429: within a minute of the last one; 503: invites aren't set up. The API says which, plainly.
      toast.error(errorMessage(error));
      if (isStatus(error, 409)) invalidate(); // they've set a password since the list was loaded
    },
  });

  const onDeactivate = async (user: User, trigger: HTMLElement | null) => {
    const ok = await confirm({
      title: `Deactivate ${user.full_name}?`,
      description: "They'll be signed out straight away and can't sign in until they're reactivated.",
      confirmLabel: "Deactivate",
      destructive: true,
    });
    refocusSoon(trigger);
    if (ok) deactivate.mutate(user);
  };

  const clearFilters = () => {
    table.setQuery("");
    setRoleFilter("all");
    setStatusFilter("any");
    searchInput.current?.focus();
  };
  const filtersOnly = table.query.trim() === "";
  const searchOnly = roleFilter === "all" && statusFilter === "any";
  const clearLabel = filtersOnly ? "Clear filters" : searchOnly ? "Clear search" : "Clear search and filters";

  return (
    <div className="space-y-6">
      <PageHeader
        title="Users"
        description={
          superActor
            ? scopedTenant !== null
              ? `People who can sign in for ${tenantNames.get(scopedTenant) ?? "this organisation"}.`
              : "Everyone who can sign in, across all organisations."
            : `People who can sign in for ${me.tenant_name ?? "your organisation"}.`
        }
        actions={
          <Button ref={addButton} onClick={openCreate}>
            <PlusIcon data-icon="inline-start" aria-hidden="true" />
            Add user
          </Button>
        }
      />

      <Card className="gap-0 py-0">
        {users.isError ? (
          <ErrorState error={users.error} title="Couldn't load users" onRetry={() => void users.refetch()} />
        ) : users.isSuccess && total === 0 ? (
          <EmptyState
            icon={UsersIcon}
            title="No users yet"
            description="Add the people who should see call logs or manage the receptionist."
            action={
              <Button onClick={openCreate}>
                <PlusIcon data-icon="inline-start" aria-hidden="true" />
                Add user
              </Button>
            }
          />
        ) : (
          <>
            <div className="flex flex-col gap-2 border-b p-(--card-spacing) sm:flex-row sm:items-center">
              <SearchInput
                label="Search users"
                placeholder="Search by name or email"
                value={table.query}
                onChange={table.setQuery}
                inputRef={searchInput}
                className="sm:max-w-xs"
              />
              <div className="grid grid-cols-2 gap-2 sm:flex">
                <FilterSelect label="Filter by role" value={roleFilter} onChange={setRoleFilter} options={roleOptions} />
                <FilterSelect
                  label="Filter by status"
                  value={statusFilter}
                  onChange={setStatusFilter}
                  options={STATUS_OPTIONS}
                />
              </div>
            </div>

            {users.isPending ? (
              <>
                <p role="status" className="sr-only">
                  Loading users…
                </p>
                <SkeletonRows />
              </>
            ) : rows.length === 0 ? (
              <EmptyState
                icon={SearchXIcon}
                title="No users match"
                description={
                  table.query.trim()
                    ? `Nobody matches “${table.query.trim()}”${searchOnly ? "" : " with these filters"}.`
                    : "Nobody matches these filters."
                }
                action={
                  <Button variant="outline" onClick={clearFilters}>
                    {clearLabel}
                  </Button>
                }
              />
            ) : (
              <Table aria-label="Users">
                <TableHeader>
                  <TableRow className="hover:bg-transparent">
                    <SortableHead
                      sort={table.ariaSort("name")}
                      onSort={() => table.toggleSort("name")}
                      className="pl-(--card-spacing)"
                    >
                      Name
                    </SortableHead>
                    {superActor && (
                      <TableHead scope="col" className="hidden md:table-cell">
                        Organisation
                      </TableHead>
                    )}
                    <SortableHead sort={table.ariaSort("role")} onSort={() => table.toggleSort("role")}>
                      Role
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
                  {rows.map((user) => {
                    const isMe = user.id === me.id;
                    return (
                      <TableRow key={user.id}>
                        <TableCell className="pl-(--card-spacing)">
                          <div className="font-medium">
                            {user.full_name}
                            {isMe && <span className="ml-1.5 font-normal text-muted-foreground">(you)</span>}
                          </div>
                          <div className="text-xs text-muted-foreground">{user.email}</div>
                        </TableCell>
                        {superActor && (
                          <TableCell className="hidden text-muted-foreground md:table-cell">
                            {user.tenant_id === null ? "Platform" : (tenantNames.get(user.tenant_id) ?? "—")}
                          </TableCell>
                        )}
                        <TableCell>
                          <RoleBadge role={user.role} />
                        </TableCell>
                        <TableCell>
                          {user.is_active && user.invite_status ? (
                            <InviteStatus
                              user={user}
                              sending={resend.isPending && resend.variables?.id === user.id}
                              onResend={() => resend.mutate(user)}
                            />
                          ) : (
                            <ActiveBadge active={user.is_active} />
                          )}
                        </TableCell>
                        <TableCell className={cn("hidden xl:table-cell", !user.two_step_enabled && "text-muted-foreground")}>
                          {user.two_step_enabled ? "On" : "Off"}
                        </TableCell>
                        <TableCell className="hidden text-muted-foreground tabular-nums sm:table-cell">
                          {user.last_login_at ? formatDateTime(user.last_login_at) : "Never"}
                        </TableCell>
                        <TableCell className="pr-(--card-spacing) text-right">
                          {isMe ? (
                            <span className="inline-flex size-7 items-center justify-center text-muted-foreground">
                              <span aria-hidden="true">—</span>
                              <span className="sr-only">You can't change your own account here</span>
                            </span>
                          ) : (
                            <RowActions
                              user={user}
                              onEdit={openEdit}
                              onDeactivate={(u, trigger) => void onDeactivate(u, trigger)}
                              onReactivate={(u) => reactivate.mutate(u)}
                            />
                          )}
                        </TableCell>
                      </TableRow>
                    );
                  })}
                </TableBody>
              </Table>
            )}
            {users.isSuccess && <TableSummary shown={rows.length} total={total} noun={["user", "users"]} />}
          </>
        )}
      </Card>

      <UserDialog
        open={dialog.open}
        onOpenChange={(open) => setDialog((d) => ({ ...d, open }))}
        user={dialog.user}
        defaultTenantId={scopedTenant}
        onCloseAutoFocus={onDialogCloseAutoFocus}
      />
    </div>
  );
}

function RowActions({
  user,
  onEdit,
  onDeactivate,
  onReactivate,
}: {
  user: User;
  onEdit: (user: User, trigger: HTMLElement | null) => void;
  onDeactivate: (user: User, trigger: HTMLElement | null) => void;
  onReactivate: (user: User) => void;
}) {
  const trigger = useRef<HTMLButtonElement>(null);
  // When an item opens a dialog, that dialog owns focus; don't let the menu pull it back.
  const handOff = useRef(false);
  return (
    <DropdownMenu>
      <DropdownMenuTrigger asChild>
        <Button ref={trigger} variant="ghost" size="icon-sm" aria-label={`Actions for ${user.full_name}`}>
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
            onEdit(user, trigger.current);
          }}
        >
          <PencilIcon aria-hidden="true" />
          Edit
        </DropdownMenuItem>
        {user.is_active ? (
          <DropdownMenuItem
            variant="destructive"
            onSelect={() => {
              handOff.current = true;
              onDeactivate(user, trigger.current);
            }}
          >
            <UserXIcon aria-hidden="true" />
            Deactivate
          </DropdownMenuItem>
        ) : (
          <DropdownMenuItem onSelect={() => onReactivate(user)}>
            <UserCheckIcon aria-hidden="true" />
            Reactivate
          </DropdownMenuItem>
        )}
      </DropdownMenuContent>
    </DropdownMenu>
  );
}
