// Settings → Blocked numbers (issue #35): the organisation's blocklist and allow list, what a blocked caller gets, and
// auto-block. Anyone with calls.block keeps the lists (receptionists included: they see the spam first); what blocked
// callers get is settings.reception. Super admins pick an organisation with ?tenant_id=, and keep the platform's own
// blocklist on Settings → Platform → Blocked numbers (PlatformBlockedNumbersPage).
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { BanIcon, ShieldCheckIcon, Trash2Icon } from "lucide-react";
import { useId, useState, type FormEvent } from "react";
import { Navigate, useSearchParams } from "react-router";
import { toast } from "sonner";
import { useUser } from "@/auth/auth";
import { ToneBadge } from "@/components/common/badges";
import { useConfirm } from "@/components/common/confirm";
import { InfoTip } from "@/components/common/InfoTip";
import { PageHeader } from "@/components/common/PageHeader";
import { Section } from "@/components/common/Section";
import { EmptyState, ErrorState } from "@/components/common/states";
import { Button } from "@/components/ui/button";
import { Checkbox } from "@/components/ui/checkbox";
import { Field, FieldDescription, FieldError, FieldLabel } from "@/components/ui/field";
import { Input } from "@/components/ui/input";
import { NativeSelect } from "@/components/ui/native-select";
import { Skeleton } from "@/components/ui/skeleton";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { tenantsQuery } from "@/features/tenants/api";
import { can } from "@/lib/capabilities";
import { ApiError, errorMessage, isStatus } from "@/lib/errors";
import { formatDateTime } from "@/lib/format";
import { parseTenantId } from "@/lib/params";
import type { BlockedCallAction, BlockEntry, BlockingSettings } from "@/types/api";
import { blockingApi, blockingKeys, callBlockingQuery, platformBlockingQuery, type EntryInput } from "./api";

const SOURCES: Record<BlockEntry["source"], string> = {
  manual: "Added here",
  call: "Blocked from a call",
  auto: "Auto-blocked as likely spam",
};

const ACTIONS: Array<{ value: BlockedCallAction; title: string; detail: string }> = [
  { value: "hang_up", title: "Hang up", detail: "The call ends at once. The caller hears nothing." },
  { value: "message", title: "Play a short message, then hang up", detail: "Recorded once in the receptionist's voice." },
  { value: "fallback", title: "Send to the fallback extension", detail: "A person decides. The AI never answers." },
];

export function BlockedNumbersPage() {
  const user = useUser();
  const [params] = useSearchParams();
  const isSuper = user.is_super_admin;
  const tenantId = isSuper ? parseTenantId(params.get("tenant_id")) : (user.active?.tenant_id ?? null);
  const choosing = isSuper && tenantId === null && !params.has("tenant_id");
  const tenants = useQuery({ ...tenantsQuery(), enabled: choosing });

  if (isSuper && tenantId === null) {
    if (!choosing) return <Navigate to="/settings/organisations" replace />;
    if (tenants.data) {
      const first = tenants.data[0];
      return <Navigate to={first ? `/settings/blocked-numbers?tenant_id=${first.id}` : "/settings/organisations"} replace />;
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
  return <OrganisationBlocking key={tenantId} tenantId={tenantId} />;
}

function OrganisationBlocking({ tenantId }: { tenantId: number }) {
  const user = useUser();
  const blocking = useQuery(callBlockingQuery(tenantId));
  const queryClient = useQueryClient();
  const refresh = () => queryClient.invalidateQueries({ queryKey: blockingKeys.organisation(tenantId) });
  const entries = blocking.data?.entries ?? [];
  const blocked = entries.filter((e) => e.list === "block");
  const allowed = entries.filter((e) => e.list === "allow");

  return (
    <div className="space-y-6">
      <PageHeader
        title="Blocked numbers"
        description="Callers on the blocklist never reach the receptionist, and their calls don't count as AI usage. Staff extensions, contacts staff dial or an admin added, and numbers on the allow list are never blocked."
      />
      {blocking.isError ? (
        <ErrorState
          error={blocking.error}
          title={isStatus(blocking.error, 404) ? "Organisation not found" : "Couldn't load blocked numbers"}
          onRetry={isStatus(blocking.error, 404) ? undefined : () => void blocking.refetch()}
        />
      ) : (
        <>
          <Section id="add-number" title="Add a number" info="Block a number or a prefix, or always let a number through.">
            <AddEntryForm add={(body) => blockingApi.add(tenantId, body)} onAdded={refresh} allowList />
          </Section>
          <Section
            id="blocklist"
            title="Blocklist"
            description={
              blocking.data && blocking.data.platform_entries > 0
                ? `The platform also blocks ${blocking.data.platform_entries === 1 ? "1 number or prefix" : `${blocking.data.platform_entries} numbers or prefixes`} for every organisation.`
                : undefined
            }
          >
            <EntryTable
              label="Blocked numbers"
              loading={blocking.isPending}
              entries={blocked}
              empty="No numbers are blocked. Block one here, or from a call in Call logs."
              remove={(entry) => blockingApi.remove(tenantId, entry.id)}
              onRemoved={refresh}
            />
          </Section>
          <Section id="allow-list" title="Allow list" info="Numbers that are never blocked, even by a prefix or auto-block.">
            <EntryTable
              label="Allowed numbers"
              loading={blocking.isPending}
              entries={allowed}
              empty="No numbers on the allow list."
              remove={(entry) => blockingApi.remove(tenantId, entry.id)}
              onRemoved={refresh}
            />
          </Section>
          {blocking.data && (
            <BlockedCallerSettings
              key={JSON.stringify(blocking.data.settings)}
              tenantId={tenantId}
              settings={blocking.data.settings}
              canEdit={can(user, "settings.reception")}
              onSaved={refresh}
            />
          )}
        </>
      )}
    </div>
  );
}

/** Settings → Platform → Blocked numbers: numbers blocked for every organisation (super admins). */
export function PlatformBlockedNumbersPage() {
  const blocking = useQuery(platformBlockingQuery());
  const queryClient = useQueryClient();
  const refresh = () => queryClient.invalidateQueries({ queryKey: blockingKeys.platform });
  return (
    <div className="space-y-6">
      <PageHeader
        title="Blocked numbers (all organisations)"
        description="Numbers and prefixes blocked for every organisation, as well as each one's own blocklist. Each organisation's allow list, staff and contacts still get through."
      />
      {blocking.isError ? (
        <ErrorState error={blocking.error} title="Couldn't load blocked numbers" onRetry={() => void blocking.refetch()} />
      ) : (
        <>
          <Section id="add-number" title="Block a number">
            <AddEntryForm add={(body) => blockingApi.addPlatform(body)} onAdded={refresh} />
          </Section>
          <Section id="blocklist" title="Blocklist">
            <EntryTable
              label="Blocked numbers"
              loading={blocking.isPending}
              entries={blocking.data?.entries ?? []}
              empty="No numbers are blocked for every organisation."
              remove={(entry) => blockingApi.removePlatform(entry.id)}
              onRemoved={refresh}
            />
          </Section>
        </>
      )}
    </div>
  );
}

function AddEntryForm({
  add,
  onAdded,
  allowList = false,
}: {
  add: (body: EntryInput) => Promise<BlockEntry>;
  onAdded: () => void;
  /** The organisation's page also keeps an allow list; the platform's has a blocklist only. */
  allowList?: boolean;
}) {
  const id = useId();
  const [number, setNumber] = useState("");
  const [kind, setKind] = useState<EntryInput["kind"]>("number");
  const [list, setList] = useState<EntryInput["list"]>("block");
  const [note, setNote] = useState("");
  const [problem, setProblem] = useState<string | null>(null);
  const save = useMutation({
    mutationFn: add,
    meta: { handlesErrors: true },
    onSuccess: (entry) => {
      toast.success(entry.list === "allow" ? `${entry.number} will always get through` : `${entry.number} blocked`);
      setNumber("");
      setNote("");
      setProblem(null);
      onAdded();
    },
    onError: (error) => {
      const message = error instanceof ApiError ? (error.fieldErrors.number ?? error.message) : errorMessage(error);
      setProblem(message);
    },
  });
  const submit = (event: FormEvent) => {
    event.preventDefault();
    if (!number.trim()) {
      setProblem("Enter a number.");
      return;
    }
    save.mutate({ number: number.trim(), kind, list: allowList && kind === "number" ? list : "block", note: note.trim() || undefined });
  };
  return (
    <form onSubmit={submit} noValidate className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4 lg:items-start">
      <Field data-invalid={problem ? true : undefined}>
        <FieldLabel htmlFor={`${id}-number`}>{kind === "prefix" ? "Prefix" : "Number"}</FieldLabel>
        <Input
          id={`${id}-number`}
          inputMode="tel"
          autoComplete="off"
          maxLength={40}
          placeholder={kind === "prefix" ? "+234" : "+971 50 123 4567"}
          value={number}
          aria-invalid={problem ? true : undefined}
          aria-describedby={problem ? `${id}-problem` : undefined}
          onChange={(e) => setNumber(e.target.value)}
        />
        {problem && <FieldError id={`${id}-problem`}>{problem}</FieldError>}
      </Field>
      <Field>
        <FieldLabel htmlFor={`${id}-kind`}>Match</FieldLabel>
        <NativeSelect id={`${id}-kind`} value={kind} onChange={(e) => setKind(e.target.value as EntryInput["kind"])}>
          <option value="number">This number</option>
          <option value="prefix">Every number starting with it</option>
        </NativeSelect>
      </Field>
      {allowList && (
        <Field>
          <FieldLabel htmlFor={`${id}-list`}>List</FieldLabel>
          <NativeSelect
            id={`${id}-list`}
            value={kind === "prefix" ? "block" : list}
            disabled={kind === "prefix"}
            onChange={(e) => setList(e.target.value as EntryInput["list"])}
          >
            <option value="block">Block</option>
            <option value="allow">Always allow</option>
          </NativeSelect>
        </Field>
      )}
      <Field>
        <FieldLabel htmlFor={`${id}-note`}>Note (optional)</FieldLabel>
        <Input id={`${id}-note`} maxLength={200} value={note} onChange={(e) => setNote(e.target.value)} />
      </Field>
      <div className="sm:col-span-2 lg:col-span-4">
        <Button type="submit" disabled={save.isPending}>
          {kind === "number" && allowList && list === "allow" ? (
            <ShieldCheckIcon data-icon="inline-start" aria-hidden="true" />
          ) : (
            <BanIcon data-icon="inline-start" aria-hidden="true" />
          )}
          {kind === "number" && allowList && list === "allow" ? "Add to allow list" : "Block"}
        </Button>
      </div>
    </form>
  );
}

function EntryTable({
  label,
  loading,
  entries,
  empty,
  remove,
  onRemoved,
}: {
  label: string;
  loading: boolean;
  entries: BlockEntry[];
  empty: string;
  remove: (entry: BlockEntry) => Promise<unknown>;
  onRemoved: () => void;
}) {
  const confirm = useConfirm();
  const unblock = useMutation({
    mutationFn: remove,
    meta: { handlesErrors: true },
    onSuccess: (_data, entry) => toast.success(entry.list === "allow" ? `${entry.number} removed` : `${entry.number} unblocked`),
    onError: (error) => {
      if (!isStatus(error, 404)) toast.error(errorMessage(error));
    },
    onSettled: onRemoved,
  });
  const onRemove = async (entry: BlockEntry) => {
    const allow = entry.list === "allow";
    const ok = await confirm({
      title: allow ? `Take ${entry.number} off the allow list?` : `Unblock ${entry.number}?`,
      description: allow
        ? "Calls from it can be blocked again by a prefix or auto-block."
        : "Calls from it will reach the receptionist again.",
      confirmLabel: allow ? "Remove" : "Unblock",
    });
    if (ok) unblock.mutate(entry);
  };

  if (loading) {
    return (
      <div aria-hidden="true" className="space-y-2">
        <Skeleton className="h-5 w-full" />
        <Skeleton className="h-5 w-4/5" />
      </div>
    );
  }
  if (entries.length === 0) return <EmptyState icon={ShieldCheckIcon} title="Nothing here yet" description={empty} />;
  return (
    <Table aria-label={label}>
      <TableHeader>
        <TableRow className="hover:bg-transparent">
          <TableHead scope="col">Number</TableHead>
          <TableHead scope="col" className="hidden md:table-cell">
            Added
          </TableHead>
          <TableHead scope="col" className="hidden sm:table-cell">
            Calls blocked
          </TableHead>
          <TableHead scope="col" className="w-12">
            <span className="sr-only">Actions</span>
          </TableHead>
        </TableRow>
      </TableHeader>
      <TableBody>
        {entries.map((entry) => (
          <TableRow key={entry.id}>
            <TableCell className="max-w-0 min-w-40 whitespace-normal">
              <div className="flex flex-wrap items-center gap-2">
                <span className="font-mono tabular-nums">{entry.number}</span>
                {entry.kind === "prefix" && <ToneBadge tone="neutral">Prefix</ToneBadge>}
              </div>
              {entry.note && <div className="text-xs break-words text-muted-foreground">{entry.note}</div>}
            </TableCell>
            <TableCell className="hidden text-muted-foreground md:table-cell">
              <div className="tabular-nums">{formatDateTime(entry.created_at)}</div>
              <div className="text-xs">
                {SOURCES[entry.source]}
                {entry.created_by && entry.source !== "auto" ? ` by ${entry.created_by}` : ""}
              </div>
            </TableCell>
            <TableCell className="hidden tabular-nums sm:table-cell">
              {entry.list === "allow" ? "—" : entry.blocked_calls}
            </TableCell>
            <TableCell className="text-right">
              <Button
                variant="ghost"
                size="icon-sm"
                className="size-11 sm:size-7"
                aria-label={entry.list === "allow" ? `Remove ${entry.number} from the allow list` : `Unblock ${entry.number}`}
                onClick={() => void onRemove(entry)}
              >
                <Trash2Icon aria-hidden="true" />
              </Button>
            </TableCell>
          </TableRow>
        ))}
      </TableBody>
    </Table>
  );
}

function BlockedCallerSettings({
  tenantId,
  settings,
  canEdit,
  onSaved,
}: {
  tenantId: number;
  settings: BlockingSettings;
  canEdit: boolean;
  onSaved: () => void;
}) {
  const id = useId();
  const [action, setAction] = useState(settings.action);
  const [message, setMessage] = useState(settings.message ?? "");
  const [autoBlock, setAutoBlock] = useState(settings.auto_block);
  const [problem, setProblem] = useState<string | null>(null);
  const save = useMutation({
    mutationFn: () =>
      blockingApi.saveSettings(tenantId, { action, message: message.trim() || null, auto_block: autoBlock }),
    meta: { handlesErrors: true },
    onSuccess: () => {
      toast.success("Saved");
      setProblem(null);
      onSaved();
    },
    onError: (error) => {
      const fieldProblem = error instanceof ApiError ? error.fieldErrors.message : undefined;
      if (fieldProblem) setProblem(fieldProblem);
      else toast.error(errorMessage(error));
    },
  });
  return (
    <Section
      id="blocked-callers"
      title="What blocked callers get"
      description={canEdit ? undefined : "Only owners and admins can change this."}
    >
      <form
        className="space-y-5"
        onSubmit={(event) => {
          event.preventDefault();
          save.mutate();
        }}
      >
        <fieldset disabled={!canEdit} className="space-y-2">
          <legend className="mb-2 text-sm font-medium">When a blocked number calls</legend>
          {ACTIONS.map(({ value, title, detail }) => (
            <label
              key={value}
              className="flex cursor-pointer items-start gap-3 rounded-lg border px-3 py-2.5 has-checked:border-primary has-checked:bg-primary/[0.04]"
            >
              <input
                type="radio"
                name={`${id}-action`}
                value={value}
                checked={action === value}
                onChange={() => setAction(value)}
                aria-describedby={`${id}-${value}-detail`}
                className="mt-0.5 size-4 shrink-0 accent-primary"
              />
              <span className="grid gap-0.5">
                <span className="text-sm font-medium">{title}</span>
                <span id={`${id}-${value}-detail`} className="text-xs text-muted-foreground">
                  {value === "fallback" && !settings.has_fallback
                    ? "There's no fallback extension yet, so blocked callers are hung up on. Set one in Departments."
                    : detail}
                </span>
              </span>
            </label>
          ))}
        </fieldset>
        {action === "message" && (
          <Field data-invalid={problem ? true : undefined}>
            <FieldLabel htmlFor={`${id}-message`}>Message</FieldLabel>
            <Input
              id={`${id}-message`}
              maxLength={160}
              disabled={!canEdit}
              placeholder={settings.default_message}
              value={message}
              aria-invalid={problem ? true : undefined}
              aria-describedby={`${id}-message-help`}
              onChange={(e) => setMessage(e.target.value)}
            />
            <FieldDescription id={`${id}-message-help`}>
              Up to 160 characters. {"{organisation}"} is filled in with your organisation&apos;s name. Leave it empty
              for the default.
            </FieldDescription>
            {problem && <FieldError>{problem}</FieldError>}
          </Field>
        )}
        <Field orientation="horizontal" className="items-start gap-3">
          <Checkbox
            id={`${id}-auto`}
            className="mt-0.5"
            disabled={!canEdit}
            checked={autoBlock}
            aria-describedby={`${id}-auto-help`}
            onCheckedChange={(checked) => setAutoBlock(checked === true)}
          />
          <div className="flex items-center gap-1">
            <FieldLabel htmlFor={`${id}-auto`} className="cursor-pointer">
              Block likely spam automatically
            </FieldLabel>
            <InfoTip label="Block likely spam automatically" id={`${id}-auto-help`}>
              A number that keeps making very short calls, or rings many times in an hour, is added to the blocklist.
              You can unblock it here.
            </InfoTip>
          </div>
        </Field>
        {canEdit && (
          <Button type="submit" disabled={save.isPending}>
            Save
          </Button>
        )}
      </form>
    </Section>
  );
}
