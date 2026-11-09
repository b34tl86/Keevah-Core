// Settings → Roles & permissions: the organisation's roles, how many people have each, and what each can do.
// Built-in roles are marked and can only be duplicated; the organisation's own can be changed and, once nobody has
// them, deleted. Members use their own organisation; an operator picks one with ?tenant_id=.
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { CopyIcon, EllipsisIcon, EyeIcon, PencilIcon, PlusIcon, ShieldIcon, Trash2Icon } from "lucide-react";
import { useRef, useState } from "react";
import { Navigate, useSearchParams } from "react-router";
import { toast } from "sonner";
import { useUser } from "@/auth/auth";
import { ToneBadge } from "@/components/common/badges";
import { useConfirm } from "@/components/common/confirm";
import { PageHeader, useDocumentTitle } from "@/components/common/PageHeader";
import { EmptyState, ErrorState } from "@/components/common/states";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { DropdownMenu, DropdownMenuContent, DropdownMenuItem, DropdownMenuTrigger } from "@/components/ui/dropdown-menu";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { roleKeys, rolesApi, rolesQuery } from "@/features/members/api";
import { tenantsQuery } from "@/features/tenants/api";
import { SkeletonRows } from "@/features/users/table-parts";
import { errorMessage } from "@/lib/errors";
import { refocusSoon } from "@/lib/focus";
import { parseTenantId } from "@/lib/params";
import type { RoleDef } from "@/types/api";
import { RoleDialog } from "./RoleDialog";

const PAGE_TITLE = "Roles & permissions";

export function RolesPage() {
  const me = useUser();
  const [params] = useSearchParams();
  const isSuper = me.is_super_admin;
  const tenantId = isSuper ? parseTenantId(params.get("tenant_id")) : (me.active?.tenant_id ?? null);
  const choosing = isSuper && tenantId === null && !params.has("tenant_id");
  const tenants = useQuery({ ...tenantsQuery(), enabled: choosing });
  useDocumentTitle(PAGE_TITLE);

  if (isSuper && tenantId === null) {
    if (!choosing) return <Navigate to="/settings/organisations" replace />;
    if (tenants.data) {
      const first = tenants.data[0];
      return <Navigate to={first ? `/settings/roles?tenant_id=${first.id}` : "/settings/organisations"} replace />;
    }
    if (tenants.isError) {
      return <ErrorState error={tenants.error} title="Couldn't load organisations" onRetry={() => void tenants.refetch()} />;
    }
    return null;
  }
  if (tenantId === null) {
    return <ErrorState title="Organisation not found" error={new Error("You aren't part of an organisation.")} className="min-h-[50vh]" />;
  }
  return <Roles key={tenantId} tenantId={tenantId} />;
}

function Roles({ tenantId }: { tenantId: number }) {
  const me = useUser();
  const queryClient = useQueryClient();
  const confirm = useConfirm();
  const roles = useQuery(rolesQuery(tenantId));
  const organisation = me.is_super_admin ? "this organisation" : (me.active?.tenant_name ?? "this organisation");

  const [dialog, setDialog] = useState<{ open: boolean; role: RoleDef | null }>({ open: false, role: null });
  const returnFocus = useRef<HTMLElement | null>(null);
  const newButton = useRef<HTMLButtonElement>(null);
  const open = (role: RoleDef | null, trigger: HTMLElement | null) => {
    returnFocus.current = trigger;
    setDialog({ open: true, role });
  };
  const onDialogCloseAutoFocus = (event: Event) => {
    const target = returnFocus.current?.isConnected ? returnFocus.current : newButton.current;
    if (!target) return;
    event.preventDefault();
    target.focus();
  };

  const invalidate = () => void queryClient.invalidateQueries({ queryKey: roleKeys.all(tenantId) });
  const failed = (error: unknown) => {
    toast.error(errorMessage(error), { duration: Infinity });
    invalidate();
  };
  const duplicate = useMutation({
    mutationFn: (role: RoleDef) => rolesApi.duplicate(tenantId, role.id),
    meta: { handlesErrors: true },
    onSuccess: (copy) => {
      toast.success(`${copy.name} added`);
      invalidate();
    },
    onError: failed,
  });
  const remove = useMutation({
    mutationFn: (role: RoleDef) => rolesApi.remove(tenantId, role.id),
    meta: { handlesErrors: true },
    onSuccess: (_d, role) => {
      toast.success(`${role.name} deleted`);
      invalidate();
    },
    onError: failed,
  });

  const onDelete = async (role: RoleDef, trigger: HTMLElement | null) => {
    if (role.member_count > 0) {
      // The API refuses it too (409); saying so here saves a round trip.
      const people = role.member_count === 1 ? "person" : "people";
      toast.error(`Move its ${role.member_count} ${people} to another role first.`);
      refocusSoon(trigger);
      return;
    }
    const ok = await confirm({
      title: `Delete ${role.name}?`,
      description: "Nobody has this role, so nothing else changes.",
      confirmLabel: "Delete",
      destructive: true,
    });
    refocusSoon(trigger);
    if (ok) remove.mutate(role);
  };

  const rows = roles.data ?? [];

  return (
    <div className="space-y-6">
      <PageHeader
        title={PAGE_TITLE}
        description={`What each role can do in ${organisation}. Changes apply to everyone with the role straight away.`}
        actions={
          <Button ref={newButton} onClick={(e) => open(null, e.currentTarget)}>
            <PlusIcon data-icon="inline-start" aria-hidden="true" />
            New role
          </Button>
        }
      />

      <Card className="gap-0 py-0">
        {roles.isError ? (
          <ErrorState error={roles.error} title="Couldn't load roles" onRetry={() => void roles.refetch()} />
        ) : roles.isPending ? (
          <>
            <p role="status" className="sr-only">
              Loading roles…
            </p>
            <SkeletonRows />
          </>
        ) : rows.length === 0 ? (
          <EmptyState icon={ShieldIcon} title="No roles" description="Make one with New role." />
        ) : (
          <Table aria-label="Roles">
            <TableHeader>
              <TableRow className="hover:bg-transparent">
                <TableHead scope="col" className="pl-(--card-spacing)">
                  Role
                </TableHead>
                <TableHead scope="col" className="text-right">
                  People
                </TableHead>
                <TableHead scope="col" className="hidden text-right sm:table-cell">
                  Permissions
                </TableHead>
                <TableHead scope="col" className="pr-(--card-spacing)">
                  <span className="sr-only">Actions</span>
                </TableHead>
              </TableRow>
            </TableHeader>
            <TableBody>
              {rows.map((role) => (
                <TableRow key={role.id}>
                  <TableCell className="pl-(--card-spacing) whitespace-normal">
                    <div className="flex flex-wrap items-center gap-2 font-medium break-words">
                      {role.name}
                      {role.is_builtin && <ToneBadge tone="neutral">Built-in</ToneBadge>}
                    </div>
                    {role.description && <div className="text-xs text-muted-foreground">{role.description}</div>}
                  </TableCell>
                  <TableCell className="text-right tabular-nums">{role.member_count}</TableCell>
                  <TableCell className="hidden text-right text-muted-foreground tabular-nums sm:table-cell">
                    {role.full_access ? "All" : role.caps.length}
                  </TableCell>
                  <TableCell className="pr-(--card-spacing) text-right">
                    <RowActions
                      role={role}
                      onOpen={(trigger) => open(role, trigger)}
                      onDuplicate={() => duplicate.mutate(role)}
                      onDelete={(trigger) => void onDelete(role, trigger)}
                    />
                  </TableCell>
                </TableRow>
              ))}
            </TableBody>
          </Table>
        )}
      </Card>

      <RoleDialog
        open={dialog.open}
        onOpenChange={(isOpen) => setDialog((d) => ({ ...d, open: isOpen }))}
        tenantId={tenantId}
        role={dialog.role}
        templates={rows}
        onCloseAutoFocus={onDialogCloseAutoFocus}
      />
    </div>
  );
}

function RowActions({
  role,
  onOpen,
  onDuplicate,
  onDelete,
}: {
  role: RoleDef;
  onOpen: (trigger: HTMLElement | null) => void;
  onDuplicate: () => void;
  onDelete: (trigger: HTMLElement | null) => void;
}) {
  const view = useRef<HTMLButtonElement>(null);
  const more = useRef<HTMLButtonElement>(null);
  const handOff = useRef(false);
  return (
    <div className="flex items-center justify-end gap-1">
      <Button ref={view} variant="ghost" size="sm" onClick={() => onOpen(view.current)} aria-label={`${role.can_edit ? "Edit" : "View"} ${role.name}`}>
        {role.can_edit ? <PencilIcon data-icon="inline-start" aria-hidden="true" /> : <EyeIcon data-icon="inline-start" aria-hidden="true" />}
        <span className="hidden sm:inline">{role.can_edit ? "Edit" : "View"}</span>
      </Button>
      <DropdownMenu>
        <DropdownMenuTrigger asChild>
          <Button ref={more} variant="ghost" size="icon-sm" aria-label={`More actions for ${role.name}`}>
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
          <DropdownMenuItem onSelect={onDuplicate}>
            <CopyIcon aria-hidden="true" />
            Duplicate
          </DropdownMenuItem>
          {role.can_edit && (
            <DropdownMenuItem
              variant="destructive"
              onSelect={() => {
                handOff.current = true;
                onDelete(more.current);
              }}
            >
              <Trash2Icon aria-hidden="true" />
              Delete
            </DropdownMenuItem>
          )}
        </DropdownMenuContent>
      </DropdownMenu>
    </div>
  );
}
