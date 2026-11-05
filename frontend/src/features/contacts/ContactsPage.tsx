// Settings → Organisation → Contacts: the outside numbers staff can ask Keevah to dial by name. Each number staff
// dial is saved here with the name they gave; admins add, rename, change and delete them. Admins see their own
// organisation's; a super admin picks one with ?tenant_id=.
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { BookUserIcon, EllipsisIcon, PencilIcon, PlusIcon, SearchXIcon, Trash2Icon } from "lucide-react";
import { useRef, useState } from "react";
import { Link, Navigate, useSearchParams } from "react-router";
import { toast } from "sonner";
import { useUser } from "@/auth/auth";
import { useConfirm } from "@/components/common/confirm";
import { PageHeader } from "@/components/common/PageHeader";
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
import { tenantQuery, tenantsQuery } from "@/features/tenants/api";
import { SearchInput, SkeletonRows, SortableHead, TableSummary } from "@/features/users/table-parts";
import { useTableControls } from "@/hooks/use-table-controls";
import { errorMessage, isStatus } from "@/lib/errors";
import { refocusSoon } from "@/lib/focus";
import { formatDateTime, parseUtc } from "@/lib/format";
import { parseTenantId } from "@/lib/params";
import { formatUaeNational } from "@/lib/phone";
import { isSuper as isSuperRole } from "@/lib/roles";
import type { Contact } from "@/types/api";
import { contactApi, contactKeys, contactsQuery } from "./api";
import { ContactDialog } from "./ContactDialog";

type SortKey = "name" | "lastDialled" | "times";

// Module-level so useTableControls' memo isn't invalidated every render. A number is found however it's typed:
// "050 123", "0501234567" or "+97150…".
const searchText = (c: Contact) => {
  const national = formatUaeNational(c.number);
  return `${c.name} ${c.number} ${national} ${national.replace(/\s/g, "")}`;
};
const sorters: Record<SortKey, (c: Contact) => string | number | null> = {
  name: (c) => c.name,
  lastDialled: (c) => parseUtc(c.last_dialled_at)?.getTime() ?? null,
  times: (c) => c.times_dialled,
};

const times = (n: number) => (n === 1 ? "once" : `${n} times`);

export function ContactsPage() {
  const user = useUser();
  const [params] = useSearchParams();
  const isSuper = isSuperRole(user.role);
  const tenantId = isSuper ? parseTenantId(params.get("tenant_id")) : user.tenant_id;
  // A super admin who hasn't chosen yet starts on the first organisation, as Reception settings does.
  const choosing = isSuper && tenantId === null && !params.has("tenant_id");
  const tenants = useQuery({ ...tenantsQuery(), enabled: choosing });

  if (isSuper && tenantId === null) {
    if (!choosing) return <Navigate to="/settings/organisations" replace />;
    if (tenants.data) {
      const first = tenants.data[0];
      return <Navigate to={first ? `/settings/contacts?tenant_id=${first.id}` : "/settings/organisations"} replace />;
    }
    if (tenants.isError) {
      return <ErrorState error={tenants.error} title="Couldn't load organisations" onRetry={() => void tenants.refetch()} />;
    }
    return null;
  }
  if (tenantId === null) {
    return (
      <ErrorState
        title="Organisation not found"
        error={new Error("Your account isn't linked to an organisation.")}
        className="min-h-[50vh]"
      />
    );
  }
  return <Contacts key={tenantId} tenantId={tenantId} isSuper={isSuper} />;
}

function Contacts({ tenantId, isSuper }: { tenantId: number; isSuper: boolean }) {
  const user = useUser();
  const contacts = useQuery(contactsQuery(tenantId));
  // The organisation's name, for a super admin (an admin's is on their account already).
  const tenant = useQuery({ ...tenantQuery(tenantId), enabled: isSuper, staleTime: 60_000 });
  const organisation = (isSuper ? tenant.data?.name : user.tenant_name) ?? "this organisation";
  const queryClient = useQueryClient();
  const confirm = useConfirm();

  const table = useTableControls<Contact, SortKey>({
    rows: contacts.data ?? [],
    searchText,
    sorters,
    initialSort: { key: "name", direction: "asc" },
  });
  const rows = table.visible;
  const total = contacts.data?.length ?? 0;

  // `contact` survives closing so the dialog doesn't blank out mid-animation.
  const [dialog, setDialog] = useState<{ open: boolean; contact: Contact | null }>({ open: false, contact: null });
  const returnFocus = useRef<HTMLElement | null>(null);
  const addButton = useRef<HTMLButtonElement>(null);
  const searchInput = useRef<HTMLInputElement>(null);

  const openDialog = (contact: Contact | null, trigger: HTMLElement | null) => {
    returnFocus.current = trigger;
    setDialog({ open: true, contact });
  };
  // The dialog has no Radix trigger, so send focus back to whatever opened it.
  const onDialogCloseAutoFocus = (event: Event) => {
    const target = returnFocus.current?.isConnected ? returnFocus.current : addButton.current;
    if (!target) return;
    event.preventDefault();
    target.focus();
  };

  const remove = useMutation({
    mutationFn: (contact: Contact) => contactApi.remove(tenantId, contact.id),
    meta: { handlesErrors: true },
    onSuccess: (_data, contact) => toast.success(`${contact.name} deleted`),
    onError: (error) => {
      // Already gone: the list catches up, and that's all that was wanted.
      if (!isStatus(error, 404)) toast.error(errorMessage(error));
    },
    onSettled: () => void queryClient.invalidateQueries({ queryKey: contactKeys.list(tenantId) }),
  });

  const onDelete = async (contact: Contact, trigger: HTMLElement | null) => {
    const ok = await confirm({
      title: `Delete ${contact.name}?`,
      description: `Staff can't ask for ${contact.name} by name any more. If they dial ${formatUaeNational(contact.number)} again, it's saved again.`,
      confirmLabel: "Delete",
      destructive: true,
    });
    // After a delete the row has gone, so focus goes to the search box instead.
    refocusSoon(ok ? searchInput.current : trigger);
    if (ok) remove.mutate(contact);
  };

  const addLabel = (
    <>
      <PlusIcon data-icon="inline-start" aria-hidden="true" />
      Add contact
    </>
  );

  return (
    <div className="space-y-6">
      <PageHeader
        title="Contacts"
        description={`Outside numbers staff at ${organisation} can ask Keevah to dial by name. Every number staff dial is saved here with the name they gave.`}
        actions={
          <Button ref={addButton} onClick={(event) => openDialog(null, event.currentTarget)}>
            {addLabel}
          </Button>
        }
      />
      <p className="max-w-prose text-sm text-muted-foreground">
        Staff dial out only when it&apos;s turned on in{" "}
        <Link to={isSuper ? `/settings/reception?tenant_id=${tenantId}#call-handling` : "/settings/reception#call-handling"}>
          Reception settings
        </Link>
        , and only with their own PIN.
      </p>

      <Card className="gap-0 py-0">
        {contacts.isError ? (
          <ErrorState
            error={contacts.error}
            title={isStatus(contacts.error, 404) ? "Organisation not found" : "Couldn't load contacts"}
            onRetry={isStatus(contacts.error, 404) ? undefined : () => void contacts.refetch()}
          />
        ) : contacts.isSuccess && total === 0 ? (
          <EmptyState
            icon={BookUserIcon}
            title="No contacts yet"
            description="Numbers staff dial through Keevah are saved here. You can add them yourself too."
            action={<Button onClick={(event) => openDialog(null, event.currentTarget)}>{addLabel}</Button>}
          />
        ) : (
          <>
            <div className="border-b p-(--card-spacing)">
              <SearchInput
                label="Search contacts"
                placeholder="Search by name or number"
                value={table.query}
                onChange={table.setQuery}
                inputRef={searchInput}
                className="sm:max-w-xs"
              />
            </div>

            {contacts.isPending ? (
              <>
                <p role="status" className="sr-only">
                  Loading contacts…
                </p>
                <SkeletonRows />
              </>
            ) : rows.length === 0 ? (
              <EmptyState
                icon={SearchXIcon}
                title="No contacts match"
                description={`Nothing matches “${table.query.trim()}”.`}
                action={
                  <Button
                    variant="outline"
                    onClick={() => {
                      table.setQuery("");
                      searchInput.current?.focus();
                    }}
                  >
                    Clear search
                  </Button>
                }
              />
            ) : (
              <Table aria-label="Contacts">
                <TableHeader>
                  <TableRow className="hover:bg-transparent">
                    <SortableHead sort={table.ariaSort("name")} onSort={() => table.toggleSort("name")} className="pl-(--card-spacing)">
                      Name
                    </SortableHead>
                    <TableHead scope="col">Number</TableHead>
                    <SortableHead
                      sort={table.ariaSort("lastDialled")}
                      onSort={() => table.toggleSort("lastDialled")}
                      className="hidden md:table-cell"
                    >
                      Last dialled
                    </SortableHead>
                    <SortableHead
                      sort={table.ariaSort("times")}
                      onSort={() => table.toggleSort("times")}
                      className="hidden md:table-cell"
                    >
                      Times dialled
                    </SortableHead>
                    <TableHead scope="col" className="w-12 pr-(--card-spacing)">
                      <span className="sr-only">Actions</span>
                    </TableHead>
                  </TableRow>
                </TableHeader>
                <TableBody>
                  {rows.map((contact) => (
                    <TableRow key={contact.id}>
                      <TableCell className="max-w-0 min-w-32 pl-(--card-spacing) whitespace-normal">
                        <div className="font-medium break-words" dir="auto">
                          {contact.name}
                        </div>
                        {/* Phones: the dialling history in one line, where its columns don't fit. */}
                        <div className="text-xs text-muted-foreground md:hidden">
                          {contact.last_dialled_at
                            ? `Dialled ${times(contact.times_dialled)}, last on ${formatDateTime(contact.last_dialled_at)}`
                            : "Not dialled yet"}
                        </div>
                      </TableCell>
                      <TableCell className="font-mono whitespace-nowrap tabular-nums">
                        {formatUaeNational(contact.number)}
                      </TableCell>
                      <TableCell className="hidden text-muted-foreground tabular-nums md:table-cell">
                        {contact.last_dialled_at ? (
                          <>
                            <div>{formatDateTime(contact.last_dialled_at)}</div>
                            {contact.last_dialled_by && <div className="text-xs">by {contact.last_dialled_by}</div>}
                          </>
                        ) : (
                          "Never"
                        )}
                      </TableCell>
                      <TableCell className="hidden tabular-nums md:table-cell">{contact.times_dialled}</TableCell>
                      <TableCell className="pr-(--card-spacing) text-right">
                        <RowActions
                          contact={contact}
                          onEdit={(trigger) => openDialog(contact, trigger)}
                          onDelete={(trigger) => void onDelete(contact, trigger)}
                        />
                      </TableCell>
                    </TableRow>
                  ))}
                </TableBody>
              </Table>
            )}
            {contacts.isSuccess && <TableSummary shown={rows.length} total={total} noun={["contact", "contacts"]} />}
          </>
        )}
      </Card>

      <ContactDialog
        open={dialog.open}
        onOpenChange={(open) => setDialog((d) => ({ ...d, open }))}
        tenantId={tenantId}
        contact={dialog.contact}
        onCloseAutoFocus={onDialogCloseAutoFocus}
      />
    </div>
  );
}

function RowActions({
  contact,
  onEdit,
  onDelete,
}: {
  contact: Contact;
  onEdit: (trigger: HTMLElement | null) => void;
  onDelete: (trigger: HTMLElement | null) => void;
}) {
  const trigger = useRef<HTMLButtonElement>(null);
  // When an item opens a dialog, that dialog owns focus; don't let the menu pull it back.
  const handOff = useRef(false);
  return (
    <DropdownMenu>
      <DropdownMenuTrigger asChild>
        <Button
          ref={trigger}
          variant="ghost"
          size="icon-sm"
          className="size-11 sm:size-7"
          aria-label={`Actions for ${contact.name}`}
        >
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
            onEdit(trigger.current);
          }}
        >
          <PencilIcon aria-hidden="true" />
          Edit
        </DropdownMenuItem>
        <DropdownMenuItem
          variant="destructive"
          onSelect={() => {
            handOff.current = true;
            onDelete(trigger.current);
          }}
        >
          <Trash2Icon aria-hidden="true" />
          Delete
        </DropdownMenuItem>
      </DropdownMenuContent>
    </DropdownMenu>
  );
}
