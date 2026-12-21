// Settings → Members: the people in one organisation, with their role, what they can see, and whether they're in.
// Members manage their own organisation; an operator picks one with ?tenant_id= (the Settings menu's picker).
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { EllipsisIcon, HistoryIcon, MailIcon, PencilIcon, PlusIcon, Trash2Icon, UserCheckIcon, UsersIcon, UserXIcon } from "lucide-react";
import { useMemo, useRef, useState } from "react";
import { Navigate, useNavigate, useSearchParams } from "react-router";
import { toast } from "sonner";
import { useUser } from "@/auth/auth";
import { RoleBadge, StateWord } from "@/components/common/badges";
import { useConfirm } from "@/components/common/confirm";
import { PageHeader, useDocumentTitle } from "@/components/common/PageHeader";
import { EmptyState, ErrorState } from "@/components/common/states";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { DropdownMenu, DropdownMenuContent, DropdownMenuItem, DropdownMenuTrigger } from "@/components/ui/dropdown-menu";
import { ListToolbar } from "@/components/common/ListToolbar";
import { SortBar } from "@/components/common/SortBar";
import { SortHeader } from "@/components/common/SortHeader";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { ImportMenu } from "@/features/imports/ImportDialog";
import { signInOptionsQuery } from "@/features/login/api";
import { tenantQuery, tenantsQuery } from "@/features/tenants/api";
import { SkeletonRows } from "@/features/users/table-parts";
import { useIsMobile } from "@/hooks/use-mobile";
import { useListControls, type FilterDef } from "@/hooks/use-list-controls";
import { can } from "@/lib/capabilities";
import { errorMessage } from "@/lib/errors";
import { refocusSoon } from "@/lib/focus";
import { formatDateTime, humanize } from "@/lib/format";
import { parseTenantId } from "@/lib/params";
import type { Member } from "@/types/api";
import { accessSummary, memberKeys, membersApi, membersQuery, memberStatus, ROLE_ORDER, STATUS_TONE } from "./api";
import { MemberDialog } from "./MemberDialog";
import { MemberRows } from "./MemberRows";

const PAGE_TITLE = "Members";

type MemberSort = "name" | "email" | "role" | "status";
type MemberFilter = "role" | "access" | "status";

const SORT_LABELS: Record<MemberSort, string> = { name: "Name", email: "Email", role: "Role", status: "Status" };
const STATUS_RANK = { Active: 0, Invited: 1, "Invite failed": 2, "Switched off": 3 } as const;
const SORTERS: Record<MemberSort, (m: Member) => string | number | null> = {
  name: (m) => m.full_name,
  email: (m) => m.email,
  // Equal roles keep the list's own order (role, then name), so a custom role's people stay by name.
  role: (m) => ROLE_ORDER.indexOf(m.role),
  status: (m) => STATUS_RANK[memberStatus(m)],
};
const INITIAL_SORT: { key: MemberSort; direction: "asc" | "desc" } = { key: "role", direction: "asc" };
const searchText = (m: Member) =>
  [m.full_name, m.email, m.role_name, m.extension ?? "", ...(m.departments ?? []).flatMap((d) => [d, humanize(d)])].join(" ");

export function MembersPage() {
  const me = useUser();
  const [params] = useSearchParams();
  const isSuper = me.is_super_admin;
  const tenantId = isSuper ? parseTenantId(params.get("tenant_id")) : (me.active?.tenant_id ?? null);
  // An operator who hasn't chosen yet starts on the first organisation, as the other organisation pages do.
  const choosing = isSuper && tenantId === null && !params.has("tenant_id");
  const tenants = useQuery({ ...tenantsQuery(), enabled: choosing });
  useDocumentTitle(PAGE_TITLE);

  if (isSuper && tenantId === null) {
    if (!choosing) return <Navigate to="/settings/organisations" replace />;
    if (tenants.data) {
      const first = tenants.data[0];
      return <Navigate to={first ? `/settings/members?tenant_id=${first.id}` : "/settings/organisations"} replace />;
    }
    if (tenants.isError) {
      return <ErrorState error={tenants.error} title="Couldn't load organisations" onRetry={() => void tenants.refetch()} />;
    }
    return null;
  }
  if (tenantId === null) {
    return <ErrorState title="Organisation not found" error={new Error("You aren't part of an organisation.")} className="min-h-[50vh]" />;
  }
  return <Members key={tenantId} tenantId={tenantId} />;
}

/** A member as the Members upload columns name them. */
const memberRecord = (m: Member): Record<string, string> => ({
  Name: m.full_name,
  Email: m.email,
  Role: m.role_name,
  Extension: m.extension ?? "",
  Departments: m.full_access || m.departments === null ? "" : m.departments.join("; "),
});

function Members({ tenantId }: { tenantId: number }) {
  const me = useUser();
  const isMobile = useIsMobile();
  const queryClient = useQueryClient();
  const confirm = useConfirm();
  const members = useQuery(membersQuery(tenantId));
  // The organisation's departments, for the access fields (and its name for operators).
  const tenant = useQuery({ ...tenantQuery(tenantId), enabled: can(me, "settings.view"), staleTime: 60_000 });
  // Asked now so Invite knows straight away whether invites can be sent.
  useQuery(signInOptionsQuery());
  const organisation = (me.is_super_admin ? tenant.data?.name : me.active?.tenant_name) ?? "this organisation";
  const departments = useMemo(() => Object.keys(tenant.data?.department_extensions ?? {}), [tenant.data]);
  const canInvite = can(me, "members.invite");

  const rows = useMemo(
    () =>
      [...(members.data ?? [])].sort(
        (a, b) =>
          ROLE_ORDER.indexOf(a.role) - ROLE_ORDER.indexOf(b.role) || a.full_name.localeCompare(b.full_name),
      ),
    [members.data],
  );

  const filters = useMemo<Record<MemberFilter, FilterDef<Member>>>(() => {
    const roleNames = [...new Set(rows.map((m) => m.role_name))];
    return {
      role: { label: "Role", options: roleNames.map((name) => ({ value: name, label: name, test: (m: Member) => m.role_name === name })) },
      access: {
        label: "Access",
        options: [
          { value: "transcripts", label: "Can read transcripts", test: (m) => m.full_access || m.can_read_transcripts },
          { value: "export", label: "Can export", test: (m) => m.full_access || m.can_export },
          { value: "all-departments", label: "All departments", test: (m) => m.full_access || m.departments === null },
          { value: "some-departments", label: "Some departments", test: (m) => !m.full_access && m.departments !== null },
        ],
      },
      status: {
        label: "Status",
        options: ["Active", "Switched off", "Invited"].map((label) => ({
          value: label,
          label,
          // A failed invite is still an invite.
          test: (m: Member) => {
            const status = memberStatus(m);
            return status === label || (label === "Invited" && status === "Invite failed");
          },
        })),
      },
    };
  }, [rows]);
  const controls = useListControls({
    rows,
    searchText,
    sorters: SORTERS,
    initialSort: INITIAL_SORT,
    labels: SORT_LABELS,
    filters,
    storageKey: `ng:list:members:${tenantId}`,
  });

  const [dialog, setDialog] = useState<{ open: boolean; member: Member | null }>({ open: false, member: null });
  const returnFocus = useRef<HTMLElement | null>(null);
  const inviteButton = useRef<HTMLButtonElement>(null);
  const open = (member: Member | null, trigger: HTMLElement | null) => {
    returnFocus.current = trigger;
    setDialog({ open: true, member });
  };
  const onDialogCloseAutoFocus = (event: Event) => {
    const target = returnFocus.current?.isConnected ? returnFocus.current : inviteButton.current;
    if (!target) return;
    event.preventDefault();
    target.focus();
  };

  const invalidate = () => void queryClient.invalidateQueries({ queryKey: memberKeys.all(tenantId) });
  // The server says why a change can't happen ("Every organisation needs an owner…"): keep it on screen.
  const failed = (error: unknown) => {
    toast.error(errorMessage(error), { duration: Infinity });
    invalidate();
  };
  const setActive = useMutation({
    mutationFn: ({ member, on }: { member: Member; on: boolean }) => membersApi.update(tenantId, member.user_id, { is_active: on }),
    meta: { handlesErrors: true },
    onSuccess: (_d, { member, on }) => {
      toast.success(on ? `${member.full_name} switched back on` : `${member.full_name} switched off`);
      invalidate();
    },
    onError: failed,
  });
  const remove = useMutation({
    mutationFn: (member: Member) => membersApi.remove(tenantId, member.user_id),
    meta: { handlesErrors: true },
    onSuccess: (_d, member) => {
      toast.success(`${member.full_name} removed from ${organisation}`);
      invalidate();
    },
    onError: failed,
  });
  const resend = useMutation({
    mutationFn: (member: Member) => membersApi.resend(tenantId, member.user_id),
    meta: { handlesErrors: true },
    onSuccess: (_d, member) => {
      toast.success(`Invite sent again to ${member.email}.`);
      invalidate();
    },
    onError: (error) => {
      toast.error(errorMessage(error));
      invalidate();
    },
  });

  const onSwitchOff = async (member: Member, trigger: HTMLElement | null) => {
    const ok = await confirm({
      title: `Switch off ${member.full_name}?`,
      description: `They can't use ${organisation} until they're switched back on. Anything else they use Keevah for stays as it is.`,
      confirmLabel: "Switch off",
      destructive: true,
    });
    refocusSoon(trigger);
    if (ok) setActive.mutate({ member, on: false });
  };
  const onRemove = async (member: Member, trigger: HTMLElement | null) => {
    const ok = await confirm({
      title: `Remove ${member.full_name}?`,
      description: member.invite_status
        ? "Their invite stops working."
        : `They lose access to ${organisation} straight away. To have them back, invite them again.`,
      confirmLabel: "Remove",
      destructive: true,
    });
    refocusSoon(trigger);
    if (ok) remove.mutate(member);
  };

  const inviteButtonEl = canInvite && (
    <Button ref={inviteButton} className={isMobile ? "min-h-11" : undefined} onClick={(e) => open(null, e.currentTarget)}>
      <PlusIcon data-icon="inline-start" aria-hidden="true" />
      Invite someone
    </Button>
  );
  // Upload and its downloads are for people who can invite and see members (the routes need both); anyone who sees
  // the list can download the rows shown.
  const inviteAction = (
    <div className="flex flex-wrap items-start gap-2">
      <ImportMenu
        tenantId={tenantId}
        list="members"
        canChange={canInvite && can(me, "members.view")}
        shown={members.data ? controls.visible.map(memberRecord) : undefined}
      />
      {inviteButtonEl}
    </div>
  );

  return (
    <div className="space-y-6">
      <PageHeader
        title={PAGE_TITLE}
        description={`The people who use Keevah for ${organisation}, their role and what they can see.`}
        actions={inviteAction}
      />

      <Card className="gap-0 py-0">
        {members.isError ? (
          <ErrorState error={members.error} title="Couldn't load members" onRetry={() => void members.refetch()} />
        ) : members.isPending ? (
          <>
            <p role="status" className="sr-only">
              Loading members…
            </p>
            <SkeletonRows />
          </>
        ) : rows.length === 0 ? (
          <EmptyState icon={UsersIcon} title="Nobody here yet" description="Invite the people who answer calls or run the receptionist." />
        ) : (
          <>
            <div className="p-(--card-spacing) pb-2">
              <ListToolbar controls={controls} searchLabel="Find a member" noun="members" />
            </div>
          {isMobile ? (
            <>
              <div className="px-(--card-spacing)">
                <SortBar controls={controls} columns={Object.entries(SORT_LABELS) as [MemberSort, string][]} />
              </div>
              {controls.visible.length === 0 ? (
                <p className="py-8 text-center text-muted-foreground">No members match.</p>
              ) : (
                <MemberRows
                  rows={controls.visible}
                  meId={me.id}
                  onEdit={(m, trigger) => open(m, trigger)}
                  onResend={(m) => resend.mutate(m)}
                  onSwitchOff={(m, trigger) => void onSwitchOff(m, trigger)}
                  onSwitchOn={(m) => setActive.mutate({ member: m, on: true })}
                  onRemove={(m, trigger) => void onRemove(m, trigger)}
                />
              )}
            </>
          ) : (
          <Table aria-label="Members">
            <TableHeader>
              <TableRow className="hover:bg-transparent">
                <SortHeader label="Name" sortKey="name" controls={controls} className="pl-(--card-spacing)" />
                <SortHeader label="Email" sortKey="email" controls={controls} className="hidden md:table-cell" />
                <SortHeader label="Role" sortKey="role" controls={controls} />
                <TableHead scope="col" className="hidden md:table-cell">
                  Access
                </TableHead>
                <SortHeader label="Status" sortKey="status" controls={controls} />
                <TableHead scope="col" className="hidden lg:table-cell">
                  Last sign-in
                </TableHead>
                <TableHead scope="col" className="pr-(--card-spacing)">
                  <span className="sr-only">Actions</span>
                </TableHead>
              </TableRow>
            </TableHeader>
            <TableBody>
              {controls.visible.length === 0 && (
                <TableRow className="hover:bg-transparent">
                  <TableCell colSpan={7} className="py-8 text-center text-muted-foreground">
                    No members match.
                  </TableCell>
                </TableRow>
              )}
              {controls.visible.map((member) => {
                const status = memberStatus(member);
                const isMe = member.user_id === me.id;
                return (
                  <TableRow key={member.user_id}>
                    {/* The long columns wrap, so the table fits its card instead of scrolling sideways. */}
                    <TableCell className="pl-(--card-spacing) whitespace-normal">
                      <div className="font-medium break-words">
                        {member.full_name}
                        {isMe && <span className="ml-1.5 font-normal text-muted-foreground">(you)</span>}
                      </div>
                      <div className="text-xs break-all text-muted-foreground md:hidden">{member.email}</div>
                      {/* Phones: the access summary goes under the name. */}
                      <div className="mt-1 text-xs text-muted-foreground md:hidden">{accessSummary(member)}</div>
                    </TableCell>
                    <TableCell className="hidden whitespace-normal [overflow-wrap:anywhere] text-muted-foreground md:table-cell">
                      {member.email}
                    </TableCell>
                    <TableCell>
                      <RoleBadge role={member.role} label={member.role_name} />
                    </TableCell>
                    <TableCell className="hidden min-w-40 whitespace-normal text-muted-foreground md:table-cell">
                      {accessSummary(member)}
                    </TableCell>
                    <TableCell>
                      <StateWord tone={STATUS_TONE[status]} className="font-medium">
                        {status}
                      </StateWord>
                    </TableCell>
                    <TableCell className="hidden min-w-28 whitespace-normal text-muted-foreground tabular-nums lg:table-cell">
                      {member.last_login_at ? formatDateTime(member.last_login_at) : "Never"}
                    </TableCell>
                    <TableCell className="pr-(--card-spacing) text-right">
                      {(member.can_manage || member.can_resend || can(me, "audit.view")) && (
                        <RowActions
                          member={member}
                          onEdit={(trigger) => open(member, trigger)}
                          onResend={() => resend.mutate(member)}
                          onSwitchOff={(trigger) => void onSwitchOff(member, trigger)}
                          onSwitchOn={() => setActive.mutate({ member, on: true })}
                          onRemove={(trigger) => void onRemove(member, trigger)}
                        />
                      )}
                    </TableCell>
                  </TableRow>
                );
              })}
            </TableBody>
          </Table>
          )}
          </>
        )}
      </Card>

      <MemberDialog
        open={dialog.open}
        onOpenChange={(isOpen) => setDialog((d) => ({ ...d, open: isOpen }))}
        tenantId={tenantId}
        member={dialog.member}
        organisationDepartments={departments}
        staffDirectory={tenant.data?.staff_directory}
        onCloseAutoFocus={onDialogCloseAutoFocus}
      />
    </div>
  );
}

function RowActions({
  member,
  onEdit,
  onResend,
  onSwitchOff,
  onSwitchOn,
  onRemove,
}: {
  member: Member;
  onEdit: (trigger: HTMLElement | null) => void;
  onResend: () => void;
  onSwitchOff: (trigger: HTMLElement | null) => void;
  onSwitchOn: () => void;
  onRemove: (trigger: HTMLElement | null) => void;
}) {
  const me = useUser();
  const navigate = useNavigate();
  const edit = useRef<HTMLButtonElement>(null);
  const more = useRef<HTMLButtonElement>(null);
  // When an item opens a dialog, that dialog owns focus; don't let the menu pull it back.
  const handOff = useRef(false);
  return (
    <div className="flex items-center justify-end gap-1">
      {member.can_manage && (
        <Button ref={edit} variant="ghost" size="sm" onClick={() => onEdit(edit.current)} aria-label={`Edit ${member.full_name}`}>
          <PencilIcon data-icon="inline-start" aria-hidden="true" />
          <span className="hidden sm:inline">Edit</span>
        </Button>
      )}
      <DropdownMenu>
        <DropdownMenuTrigger asChild>
          <Button ref={more} variant="ghost" size="icon-sm" aria-label={`More actions for ${member.full_name}`}>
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
          {member.invite_status && member.is_active && member.can_resend && (
            <DropdownMenuItem onSelect={onResend}>
              <MailIcon aria-hidden="true" />
              Resend invite
            </DropdownMenuItem>
          )}
          {can(me, "audit.view") && (
            <DropdownMenuItem onSelect={() => void navigate(`/audit/people/${member.user_id}`)}>
              <HistoryIcon aria-hidden="true" />
              View activity
            </DropdownMenuItem>
          )}
          {!member.can_manage ? null : member.is_active ? (
            <DropdownMenuItem
              onSelect={() => {
                handOff.current = true;
                onSwitchOff(more.current);
              }}
            >
              <UserXIcon aria-hidden="true" />
              Switch off
            </DropdownMenuItem>
          ) : (
            <DropdownMenuItem onSelect={onSwitchOn}>
              <UserCheckIcon aria-hidden="true" />
              Switch on
            </DropdownMenuItem>
          )}
          {(member.can_manage || (member.invite_status && member.can_resend)) && (
            <DropdownMenuItem
              variant="destructive"
              onSelect={() => {
                handOff.current = true;
                onRemove(more.current);
              }}
            >
              <Trash2Icon aria-hidden="true" />
              Remove
            </DropdownMenuItem>
          )}
        </DropdownMenuContent>
      </DropdownMenu>
    </div>
  );
}
