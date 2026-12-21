// Settings → Routing → Contacts: callers who gave their name on a call (Keeva recognises them next time), the outside
// numbers staff can ask Keevah to dial by name, and contacts an admin added. Admins filter them by where they came from,
// add, rename, merge and delete them, accept or dismiss a name a later caller gave, and set how returning callers are
// recognised. Admins see their own organisation's; a super admin picks one with ?tenant_id=.
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  BookUserIcon,
  CombineIcon,
  DownloadIcon,
  EllipsisIcon,
  PencilIcon,
  PhoneIcon,
  PlusIcon,
  SearchXIcon,
  Trash2Icon,
  UploadIcon,
} from "lucide-react";
import { cn } from "cn";
import { useMemo, useRef, useState } from "react";
import { Link, Navigate, useSearchParams } from "react-router";
import { toast } from "sonner";
import { useUser } from "@/auth/auth";
import { useConfirm } from "@/components/common/confirm";
import { PhoneListBar } from "@/components/common/PhoneFilters";
import { SortBar } from "@/components/common/SortBar";
import { PageHeader } from "@/components/common/PageHeader";
import { EmptyState, ErrorState } from "@/components/common/states";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { Checkbox } from "@/components/ui/checkbox";
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { tenantQuery, tenantsQuery } from "@/features/tenants/api";
import { FilterSelect, SearchInput, SkeletonRows, SortableHead, TableSummary } from "@/features/users/table-parts";
import { useIsMobile } from "@/hooks/use-mobile";
import { useTableControls } from "@/hooks/use-table-controls";
import { useCan } from "@/lib/capabilities";
import { errorMessage, isStatus } from "@/lib/errors";
import { refocusSoon } from "@/lib/focus";
import { formatDateTime, parseUtc } from "@/lib/format";
import { parseTenantId } from "@/lib/params";
import { formatUaeNational } from "@/lib/phone";
import { isSuper as isSuperRole } from "@/lib/roles";
import type { Contact, ContactSource } from "@/types/api";
import { contactApi, contactKeys, contactsQuery, exportUrl } from "./api";
import { CallerSettingsCard } from "./CallerSettingsCard";
import { ContactDetails } from "./ContactDetails";
import { ContactDialog } from "./ContactDialog";
import { NameSoundsCard } from "./NameSoundsCard";
import { ImportDialog } from "./ImportDialog";
import { ContactRows, Suggestion } from "./ContactRows";
import { KeptPin } from "./KeptPin";
import { canExpire, historyLine, SOURCE_LABELS } from "./labels";
import { MergeDialog } from "./MergeDialog";

type SortKey = "name" | "lastCall" | "calls";
type SourceFilter = "all" | ContactSource;
type KeptFilter = "all" | "kept" | "expire";

const KEPT_OPTIONS: ReadonlyArray<{ value: KeptFilter; label: string }> = [
  { value: "all", label: "Kept or not" },
  { value: "kept", label: "Kept" },
  { value: "expire", label: "Can expire" },
];

const SOURCE_OPTIONS: ReadonlyArray<{ value: SourceFilter; label: string }> = [
  { value: "all", label: "Any source" },
  { value: "call", label: SOURCE_LABELS.call },
  { value: "dial_out", label: SOURCE_LABELS.dial_out },
  { value: "admin", label: SOURCE_LABELS.admin },
];

// Module-level so useTableControls' memo isn't invalidated every render. A number is found however it's typed:
// "050 123", "0501234567" or "+97150…".
const searchText = (c: Contact) => {
  const numbers = [c.number, ...c.other_numbers.map((o) => o.number)].map((n) => {
    const national = formatUaeNational(n);
    return `${n} ${national} ${national.replace(/\s/g, "")}`;
  });
  const details = [c.company, c.email, c.job_title, c.notes, c.say_as].filter(Boolean).join(" ");
  return `${c.name} ${details} ${numbers.join(" ")}`;
};
const sorters: Record<SortKey, (c: Contact) => string | number | null> = {
  name: (c) => c.name,
  lastCall: (c) => parseUtc(c.last_called_at)?.getTime() ?? null,
  calls: (c) => c.times_called,
};

/** The last nine digits: in every form a caller ID is stored in, so the call log's caller filter finds them all. */
const callerFilter = (number: string) => number.replace(/\D/g, "").slice(-9);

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
  const isMobile = useIsMobile();
  const can = useCan();
  // Contacts has its own permissions: look, add and change, merge and delete. Dialling out and the caller settings stay with dial_out.manage.
  const canEdit = can("contacts.edit");
  const canDelete = can("contacts.delete");
  const canDialOut = can("dial_out.manage");
  const contacts = useQuery(contactsQuery(tenantId));
  // The organisation's name, for a super admin (an admin's is on their account already).
  const tenant = useQuery({ ...tenantQuery(tenantId), enabled: isSuper, staleTime: 60_000 });
  const organisation = (isSuper ? tenant.data?.name : user.tenant_name) ?? "this organisation";
  const queryClient = useQueryClient();
  const confirm = useConfirm();
  const [source, setSource] = useState<SourceFilter>("all");
  const [keptFilter, setKeptFilter] = useState<KeptFilter>("all");
  const [selected, setSelected] = useState<ReadonlySet<number>>(new Set());
  const [detail, setDetail] = useState<Contact | null>(null);
  const [importing, setImporting] = useState(false);

  const all = contacts.data;
  const fromSource = useMemo(
    () =>
      (all ?? []).filter(
        (c) =>
          (source === "all" || c.source === source) &&
          (keptFilter === "all" || (keptFilter === "kept" ? c.kept : canExpire(c))),
      ),
    [all, source, keptFilter],
  );
  const table = useTableControls<Contact, SortKey>({
    rows: fromSource,
    searchText,
    sorters,
    initialSort: { key: "name", direction: "asc" },
  });
  const rows = table.visible;
  const total = all?.length ?? 0;
  // Only contacts still in the list count, so a deleted or filtered-out one isn't kept by mistake.
  const chosen = rows.filter((c) => selected.has(c.id));
  const allChosen = rows.length > 0 && chosen.length === rows.length;
  const toggle = (id: number, on: boolean) =>
    setSelected((prev) => {
      const next = new Set(prev);
      if (on) next.add(id);
      else next.delete(id);
      return next;
    });

  // `contact` survives closing so the dialog doesn't blank out mid-animation.
  const [dialog, setDialog] = useState<{ open: boolean; contact: Contact | null }>({ open: false, contact: null });
  const [merging, setMerging] = useState<{ open: boolean; contact: Contact | null }>({ open: false, contact: null });
  const returnFocus = useRef<HTMLElement | null>(null);
  const addButton = useRef<HTMLButtonElement>(null);
  const searchInput = useRef<HTMLInputElement>(null);

  const openDialog = (contact: Contact | null, trigger: HTMLElement | null) => {
    returnFocus.current = trigger;
    setDialog({ open: true, contact });
  };
  const openMerge = (contact: Contact, trigger: HTMLElement | null) => {
    returnFocus.current = trigger;
    setMerging({ open: true, contact });
  };
  // The dialogs have no Radix trigger, so send focus back to whatever opened them.
  const onDialogCloseAutoFocus = (event: Event) => {
    const target = returnFocus.current?.isConnected ? returnFocus.current : addButton.current;
    if (!target) return;
    event.preventDefault();
    target.focus();
  };
  const refresh = () => void queryClient.invalidateQueries({ queryKey: contactKeys.list(tenantId) });

  const remove = useMutation({
    mutationFn: (contact: Contact) => contactApi.remove(tenantId, contact.id),
    meta: { handlesErrors: true },
    onSuccess: (_data, contact) => toast.success(`${contact.name} deleted`),
    onError: (error) => {
      // Already gone: the list catches up, and that's all that was wanted.
      if (!isStatus(error, 404)) toast.error(errorMessage(error));
    },
    onSettled: refresh,
  });

  const keep = useMutation({
    mutationFn: ({ ids, kept }: { ids: number[]; kept: boolean }) => contactApi.keep(tenantId, ids, kept),
    meta: { handlesErrors: true },
    onSuccess: ({ updated }, { ids, kept }) => {
      setSelected(new Set());
      // Retention only ever removes contacts saved from a call, so only those can "expire again".
      const fromCalls = (contacts.data ?? []).filter((c) => ids.includes(c.id) && c.source === "call").length;
      toast.success(
        kept
          ? `Kept ${updated} ${updated === 1 ? "contact" : "contacts"}`
          : fromCalls > 0
            ? `${fromCalls} ${fromCalls === 1 ? "contact can" : "contacts can"} expire again`
            : `Updated ${updated} ${updated === 1 ? "contact" : "contacts"}`,
      );
    },
    onError: (error) => toast.error(errorMessage(error)),
    onSettled: refresh,
  });

  const suggestion = useMutation({
    mutationFn: ({ contact, accept, field }: { contact: Contact; accept: boolean; field: "name" | "say_as" }) =>
      contactApi.answerSuggestion(tenantId, contact.id, accept, field),
    meta: { handlesErrors: true },
    onSuccess: (saved, { accept, field }) =>
      toast.success(
        field === "say_as"
          ? accept
            ? `Keeva will say ${saved.name} as ${saved.say_as}`
            : `Kept the way ${saved.name} is said`
          : accept
            ? `Renamed to ${saved.name}`
            : `Kept ${saved.name}`,
      ),
    onError: (error) => {
      if (!isStatus(error, 404) && !isStatus(error, 409)) toast.error(errorMessage(error));
    },
    onSettled: refresh,
  });

  const onDelete = async (contact: Contact, trigger: HTMLElement | null) => {
    const ok = await confirm({
      title: `Delete ${contact.name}?`,
      description:
        contact.source === "call"
          ? `Keeva won't know ${contact.name} by name any more. If they call again and give their name, they're saved again.`
          : `Staff can't ask for ${contact.name} by name any more. If they dial ${formatUaeNational(contact.number)} again, it's saved again.`,
      confirmLabel: "Delete",
      destructive: true,
    });
    // After a delete the row has gone, so focus goes to the search box instead.
    refocusSoon(ok ? searchInput.current : trigger);
    if (ok) remove.mutate(contact);
  };

  const callsHref = (contact: Contact) => {
    const query = new URLSearchParams({ caller_id: callerFilter(contact.number) });
    if (isSuper) query.set("tenant_id", String(tenantId));
    return `/call-logs?${query.toString()}`;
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
        description={
          <>
            {`People and numbers ${organisation} knows: callers who gave their name, outside numbers staff dial through Keevah, and contacts you add.`}{" "}
            {canDialOut ? (
              <>
                Staff dial out only when it&apos;s turned on in{" "}
                <Link to={isSuper ? `/settings/dial-out?tenant_id=${tenantId}` : "/settings/dial-out"}>Dialling out</Link>, and
                only with their own PIN.
              </>
            ) : (
              "Staff dial out only when it's turned on, and only with their own PIN."
            )}
          </>
        }
        actions={
          <div className="flex flex-wrap gap-2">
            <Button variant="outline" className={isMobile ? "min-h-11" : undefined} asChild>
              <a href={exportUrl(tenantId)} download>
                <DownloadIcon data-icon="inline-start" aria-hidden="true" />
                Export CSV
              </a>
            </Button>
            {canEdit && (
              <>
                <Button variant="outline" className={isMobile ? "min-h-11" : undefined} onClick={() => setImporting(true)}>
                  <UploadIcon data-icon="inline-start" aria-hidden="true" />
                  Import CSV
                </Button>
                <Button ref={addButton} className={isMobile ? "min-h-11" : undefined} onClick={(event) => openDialog(null, event.currentTarget)}>
                  {addLabel}
                </Button>
              </>
            )}
          </div>
        }
      />

      {canDialOut && <CallerSettingsCard tenantId={tenantId} />}

      <NameSoundsCard tenantId={tenantId} canEdit={canEdit} />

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
            description={
              canEdit
                ? "Callers who give their name and numbers staff dial through Keevah are saved here. You can add them yourself too."
                : "Callers who give their name and numbers staff dial through Keevah are saved here."
            }
            action={canEdit ? <Button className={isMobile ? "min-h-11" : undefined} onClick={(event) => openDialog(null, event.currentTarget)}>{addLabel}</Button> : undefined}
          />
        ) : (
          <>
            {isMobile ? (
              <div className="flex flex-col gap-2 border-b p-(--card-spacing)">
                <PhoneListBar
                  search={<div className="min-w-0 flex-1"><SearchInput label="Search contacts" placeholder="Search by name or number" value={table.query} onChange={table.setQuery} inputRef={searchInput} /></div>}
                  chips={[
                    ...(source === "all" ? [] : [{ key: "source", label: "From", value: SOURCE_LABELS[source] }]),
                    ...(keptFilter === "all" ? [] : [{ key: "kept", label: "Kept", value: KEPT_OPTIONS.find((o) => o.value === keptFilter)!.label }]),
                  ]}
                  onRemove={(key) => (key === "kept" ? setKeptFilter("all") : setSource("all"))}
                  onClearAll={() => {
                    setSource("all");
                    setKeptFilter("all");
                  }}
                  title="Filter contacts"
                  doneLabel="Show contacts"
                >
                  <FilterSelect label="Filter by where they came from" value={source} onChange={setSource} options={SOURCE_OPTIONS} />
                  <FilterSelect label="Filter by whether they're kept" value={keptFilter} onChange={setKeptFilter} options={KEPT_OPTIONS} />
                </PhoneListBar>
                <SortBar
                  controls={table}
                  columns={[
                    ["name", "Name"],
                    ["lastCall", "Last call"],
                    ["calls", "Calls"],
                  ]}
                />
              </div>
            ) : (
              <>
              <div className="flex flex-col gap-2 border-b p-(--card-spacing) sm:flex-row sm:items-center">
                <SearchInput
                  label="Search contacts"
                  placeholder="Search by name or number"
                  value={table.query}
                  onChange={table.setQuery}
                  inputRef={searchInput}
                  className="sm:max-w-xs"
                />
                <FilterSelect
                  label="Filter by where they came from"
                  value={source}
                  onChange={setSource}
                  options={SOURCE_OPTIONS}
                  className="sm:w-48"
                />
                <FilterSelect
                  label="Filter by whether they're kept"
                  value={keptFilter}
                  onChange={setKeptFilter}
                  options={KEPT_OPTIONS}
                  className="sm:w-40"
                />
              </div>
              {canEdit && chosen.length > 0 && (
                <div role="group" aria-label="Selected contacts" className="flex flex-wrap items-center gap-2 border-b bg-muted/40 px-(--card-spacing) py-2">
                  <span className="me-2 text-sm font-medium">{chosen.length} selected</span>
                  <Button size="sm" disabled={keep.isPending} onClick={() => keep.mutate({ ids: chosen.map((c) => c.id), kept: true })}>
                    Keep permanently
                  </Button>
                  <Button size="sm" variant="outline" disabled={keep.isPending} onClick={() => keep.mutate({ ids: chosen.map((c) => c.id), kept: false })}>
                    Let expire
                  </Button>
                  <Button size="sm" variant="ghost" onClick={() => setSelected(new Set())}>
                    Clear
                  </Button>
                </div>
              )}
              </>
            )}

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
                description={
                  table.query.trim()
                    ? `Nothing matches “${table.query.trim()}”.`
                    : `No contacts match these filters.`
                }
                action={
                  <Button
                    variant="outline"
                    onClick={() => {
                      table.setQuery("");
                      setSource("all");
                      setKeptFilter("all");
                      searchInput.current?.focus();
                    }}
                  >
                    Clear search
                  </Button>
                }
              />
            ) : (
              isMobile ? (
                <ContactRows
                  rows={rows}
                  canEdit={canEdit}
                  canMerge={canDelete && total > 1}
                  canDelete={canDelete}
                  callsHref={callsHref}
                  onEdit={openDialog}
                  onMerge={openMerge}
                  onDelete={(c, t) => void onDelete(c, t)}
                  onOpen={(c, t) => {
                    returnFocus.current = t;
                    setDetail(c);
                  }}
                  suggestion={{ busy: suggestion.isPending, answer: (contact, accept, field) => suggestion.mutate({ contact, accept, field }) }}
                />
              ) : (
              <Table aria-label="Contacts">
                <TableHeader>
                  <TableRow className="hover:bg-transparent">
                    {canEdit && (
                      <TableHead scope="col" className="w-10 pl-(--card-spacing)">
                        <Checkbox
                          aria-label="Select all contacts"
                          checked={allChosen ? true : chosen.length > 0 ? "indeterminate" : false}
                          onCheckedChange={(on) => setSelected(on === true ? new Set(rows.map((c) => c.id)) : new Set())}
                        />
                      </TableHead>
                    )}
                    <SortableHead sort={table.ariaSort("name")} onSort={() => table.toggleSort("name")} className={canEdit ? undefined : "pl-(--card-spacing)"}>
                      Name
                    </SortableHead>
                    <TableHead scope="col">Company</TableHead>
                    <TableHead scope="col">Number</TableHead>
                    <SortableHead
                      sort={table.ariaSort("lastCall")}
                      onSort={() => table.toggleSort("lastCall")}
                      className="hidden md:table-cell"
                    >
                      Last call
                    </SortableHead>
                    <SortableHead
                      sort={table.ariaSort("calls")}
                      onSort={() => table.toggleSort("calls")}
                      className="hidden md:table-cell"
                    >
                      Calls
                    </SortableHead>
                    <TableHead scope="col" className="hidden lg:table-cell">
                      Last dialled
                    </TableHead>
                    <TableHead scope="col" className="hidden lg:table-cell">
                      Times dialled
                    </TableHead>
                    <TableHead scope="col" className="w-12 pr-(--card-spacing)">
                      <span className="sr-only">Actions</span>
                    </TableHead>
                  </TableRow>
                </TableHeader>
                <TableBody>
                  {rows.map((contact) => (
                    <TableRow key={contact.id} data-state={selected.has(contact.id) ? "selected" : undefined}>
                      {canEdit && (
                        <TableCell className="w-10 pl-(--card-spacing)">
                          <Checkbox
                            aria-label={`Select ${contact.name}`}
                            checked={selected.has(contact.id)}
                            onCheckedChange={(on) => toggle(contact.id, on === true)}
                          />
                        </TableCell>
                      )}
                      <TableCell className={cn("max-w-0 min-w-32 whitespace-normal", !canEdit && "pl-(--card-spacing)")}>
                        <div className="flex items-center gap-1.5 font-medium">
                          <button
                            type="button"
                            className="min-w-0 rounded-sm text-start break-words underline-offset-4 outline-none hover:underline focus-visible:ring-2 focus-visible:ring-ring"
                            dir="auto"
                            onClick={(event) => {
                              returnFocus.current = event.currentTarget;
                              setDetail(contact);
                            }}
                          >
                            {contact.name}
                          </button>
                          {contact.kept && <KeptPin />}
                        </div>
                        {contact.job_title && (
                          <div className="text-xs text-muted-foreground" dir="auto">
                            {contact.job_title}
                          </div>
                        )}
                        <div className="text-xs text-muted-foreground">{SOURCE_LABELS[contact.source] ?? contact.source}</div>
                        {/* Phones: the history in a line or two, where its columns don't fit. */}
                        <div className="text-xs text-muted-foreground md:hidden">{historyLine(contact)}</div>
                        {contact.suggested_name && canEdit && (
                          <Suggestion
                            contact={contact}
                            busy={suggestion.isPending}
                            onAnswer={(accept) => suggestion.mutate({ contact, accept, field: "name" })}
                          />
                        )}
                        {contact.suggested_say_as && canEdit && (
                          <Suggestion
                            contact={contact}
                            field="say_as"
                            busy={suggestion.isPending}
                            onAnswer={(accept) => suggestion.mutate({ contact, accept, field: "say_as" })}
                          />
                        )}
                      </TableCell>
                      <TableCell className="max-w-48 break-words whitespace-normal" dir="auto">
                        {contact.company}
                      </TableCell>
                      <TableCell className="font-mono whitespace-nowrap tabular-nums">
                        <div>{formatUaeNational(contact.number)}</div>
                        {contact.other_numbers.length > 0 && (
                          <div className="text-xs text-muted-foreground">+{contact.other_numbers.length} other</div>
                        )}
                      </TableCell>
                      <TableCell className="hidden text-muted-foreground tabular-nums md:table-cell">
                        {contact.last_called_at ? formatDateTime(contact.last_called_at) : "No calls yet"}
                      </TableCell>
                      <TableCell className="hidden tabular-nums md:table-cell">
                        {contact.times_called > 0 ? (
                          <Link to={callsHref(contact)} aria-label={`See calls from ${contact.name}`}>
                            {contact.times_called}
                          </Link>
                        ) : (
                          contact.times_called
                        )}
                      </TableCell>
                      <TableCell className="hidden text-muted-foreground tabular-nums lg:table-cell">
                        {contact.last_dialled_at ? (
                          <>
                            <div>{formatDateTime(contact.last_dialled_at)}</div>
                            {contact.last_dialled_by && <div className="text-xs">by {contact.last_dialled_by}</div>}
                          </>
                        ) : (
                          "Never"
                        )}
                      </TableCell>
                      <TableCell className="hidden tabular-nums lg:table-cell">{contact.times_dialled}</TableCell>
                      <TableCell className="pr-(--card-spacing) text-right">
                        <RowActions
                          contact={contact}
                          callsHref={callsHref(contact)}
                          canEdit={canEdit}
                          canMerge={canDelete && total > 1}
                          canDelete={canDelete}
                          onEdit={(trigger) => openDialog(contact, trigger)}
                          onMerge={(trigger) => openMerge(contact, trigger)}
                          onDelete={(trigger) => void onDelete(contact, trigger)}
                        />
                      </TableCell>
                    </TableRow>
                  ))}
                </TableBody>
              </Table>
              )
            )}
            {contacts.isSuccess && (
              <TableSummary shown={rows.length} total={total} noun={["contact", "contacts"]} />
            )}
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
        {detail && (
          <ContactDetails
            contact={detail}
            tenantId={tenantId}
            onClose={() => setDetail(null)}
            canEdit={canEdit}
            canDelete={canDelete}
            onEdit={(c) => {
              setDetail(null);
              openDialog(c, returnFocus.current);
            }}
            onDelete={(c) => {
              setDetail(null);
              void onDelete(c, returnFocus.current);
            }}
          />
        )}
        {importing && (
          <ImportDialog open onOpenChange={setImporting} tenantId={tenantId} onCloseAutoFocus={onDialogCloseAutoFocus} />
        )}
      <MergeDialog
        open={merging.open}
        onOpenChange={(open) => setMerging((m) => ({ ...m, open }))}
        tenantId={tenantId}
        contact={merging.contact}
        contacts={all ?? []}
        onCloseAutoFocus={onDialogCloseAutoFocus}
      />
    </div>
  );
}

function RowActions({
  contact,
  callsHref,
  canEdit,
  canMerge,
  canDelete,
  onEdit,
  onMerge,
  onDelete,
}: {
  contact: Contact;
  callsHref: string;
  canEdit: boolean;
  canMerge: boolean;
  canDelete: boolean;
  onEdit: (trigger: HTMLElement | null) => void;
  onMerge: (trigger: HTMLElement | null) => void;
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
        {canEdit && (
          <DropdownMenuItem
            onSelect={() => {
              handOff.current = true;
              onEdit(trigger.current);
            }}
          >
            <PencilIcon aria-hidden="true" />
            Edit
          </DropdownMenuItem>
        )}
        {canMerge && (
          <DropdownMenuItem
            onSelect={() => {
              handOff.current = true;
              onMerge(trigger.current);
            }}
          >
            <CombineIcon aria-hidden="true" />
            Merge…
          </DropdownMenuItem>
        )}
        <DropdownMenuItem asChild>
          <Link to={callsHref}>
            <PhoneIcon aria-hidden="true" />
            See their calls
          </Link>
        </DropdownMenuItem>
        {canDelete && (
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
        )}
      </DropdownMenuContent>
    </DropdownMenu>
  );
}
