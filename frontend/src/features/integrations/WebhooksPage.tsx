// Settings → Integrations → Webhooks (#40): addresses that get call events from Keevah as they happen, each with its
// own signing secret (shown once) and a log of what was sent, with Resend.
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { EllipsisIcon, PlusIcon, SendIcon, WebhookIcon } from "lucide-react";
import { useState } from "react";
import { toast } from "sonner";
import { ToneBadge } from "@/components/common/badges";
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
import { SkeletonRows } from "@/features/users/table-parts";
import { errorMessage } from "@/lib/errors";
import { formatDateTime } from "@/lib/format";
import {
  deliveriesQuery,
  eventLabel,
  integrationKeys,
  webhookApi,
  webhooksQuery,
  type Webhook,
  type WebhookDelivery,
} from "./api";
import { OrgGate, ShownOnceDialog } from "./parts";
import { WebhookDialog } from "./WebhookDialog";

export function WebhooksPage() {
  return (
    <OrgGate path="/settings/webhooks">
      {(tenantId, organisation) => <Webhooks key={tenantId} tenantId={tenantId} organisation={organisation} />}
    </OrgGate>
  );
}

const SECRET_HELP =
  "Give it to whoever looks after the other system: it checks the Keevah-Signature header on each request with it. " +
  "You won't see it again; if it's lost, make a new one.";

function Webhooks({ tenantId, organisation }: { tenantId: number; organisation: string }) {
  const hooks = useQuery(webhooksQuery(tenantId));
  const [dialog, setDialog] = useState<{ open: boolean; webhook: Webhook | null }>({ open: false, webhook: null });
  const [secret, setSecret] = useState<string | null>(null);
  const list = hooks.data ?? [];
  const add = (
    <Button onClick={() => setDialog({ open: true, webhook: null })}>
      <PlusIcon data-icon="inline-start" aria-hidden="true" />
      Add webhook
    </Button>
  );

  return (
    <div className="space-y-6">
      <PageHeader
        title="Webhooks"
        description={`Send call events from ${organisation} to other systems, like a CRM, a helpdesk or Zapier, as they happen.`}
        actions={list.length > 0 ? add : undefined}
      />
      <p className="max-w-prose text-sm text-muted-foreground">
        Each request is a signed JSON POST. Failed ones are tried again for about a day. Keevah&apos;s API guide
        (docs/api.md) shows what&apos;s sent and how to check the signature.
      </p>

      {hooks.isError ? (
        <Card>
          <ErrorState error={hooks.error} title="Couldn't load webhooks" onRetry={() => void hooks.refetch()} />
        </Card>
      ) : hooks.isPending ? (
        <Card className="py-0">
          <p role="status" className="sr-only">
            Loading webhooks…
          </p>
          <SkeletonRows />
        </Card>
      ) : list.length === 0 ? (
        <Card>
          <EmptyState
            icon={WebhookIcon}
            title="No webhooks yet"
            description="Add one to tell another system each time a call ends, a caller leaves a message, and more."
            action={add}
          />
        </Card>
      ) : (
        <ul className="space-y-4" aria-label="Webhooks">
          {list.map((hook) => (
            <li key={hook.id}>
              <WebhookCard
                tenantId={tenantId}
                hook={hook}
                onEdit={() => setDialog({ open: true, webhook: hook })}
                onSecret={setSecret}
              />
            </li>
          ))}
        </ul>
      )}

      <WebhookDialog
        open={dialog.open}
        onOpenChange={(open) => setDialog((d) => ({ ...d, open }))}
        tenantId={tenantId}
        webhook={dialog.webhook}
        onCreated={setSecret}
      />
      <ShownOnceDialog
        value={secret}
        title="Copy the signing secret"
        description={SECRET_HELP}
        onDone={() => setSecret(null)}
      />
    </div>
  );
}

function hostOf(url: string): string {
  try {
    return new URL(url).host;
  } catch {
    return url;
  }
}

function StatusBadge({ hook }: { hook: Webhook }) {
  if (!hook.is_active) return <ToneBadge tone={hook.disabled_reason ? "danger" : "neutral"}>Off</ToneBadge>;
  if (hook.consecutive_failures > 0) return <ToneBadge tone="warning">Failing</ToneBadge>;
  return <ToneBadge tone="success">On</ToneBadge>;
}

function WebhookCard({
  tenantId,
  hook,
  onEdit,
  onSecret,
}: {
  tenantId: number;
  hook: Webhook;
  onEdit: () => void;
  onSecret: (secret: string) => void;
}) {
  const queryClient = useQueryClient();
  const confirm = useConfirm();
  const [showLog, setShowLog] = useState(false);
  const name = hook.description || hostOf(hook.url);
  const refresh = () => {
    void queryClient.invalidateQueries({ queryKey: integrationKeys.webhooks(tenantId) });
    void queryClient.invalidateQueries({ queryKey: integrationKeys.deliveries(tenantId, hook.id) });
  };

  const change = useMutation({
    mutationFn: (fn: () => Promise<unknown>) => fn(),
    meta: { handlesErrors: true },
    onError: (error) => toast.error(errorMessage(error)),
    onSettled: refresh,
  });

  const sendTest = () =>
    change.mutate(async () => {
      await webhookApi.test(tenantId, hook.id);
      setShowLog(true);
      toast.success("Test sent. Its result shows in the log below in a few seconds.");
    });

  const switchOnOff = () =>
    change.mutate(async () => {
      await webhookApi.update(tenantId, hook.id, { is_active: !hook.is_active });
      toast.success(hook.is_active ? `${name} switched off` : `${name} switched on`);
    });

  const rotate = async () => {
    const ok = await confirm({
      title: "Make a new signing secret?",
      description: "The old secret stops working at once: requests are signed with the new one from now on.",
      confirmLabel: "Make new secret",
    });
    if (ok) change.mutate(async () => onSecret((await webhookApi.rotate(tenantId, hook.id)).secret));
  };

  const remove = async () => {
    const ok = await confirm({
      title: `Delete ${name}?`,
      description: "Nothing more is sent to it, and its delivery log goes too.",
      confirmLabel: "Delete",
      destructive: true,
    });
    if (ok)
      change.mutate(async () => {
        await webhookApi.remove(tenantId, hook.id);
        toast.success(`${name} deleted`);
      });
  };

  return (
    <Card className="gap-3 p-(--card-spacing)">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div className="min-w-0 space-y-1">
          <div className="flex flex-wrap items-center gap-2">
            <h2 className="text-base font-semibold break-words">{name}</h2>
            <StatusBadge hook={hook} />
            {hook.include_transcript && <ToneBadge tone="info">Transcript included</ToneBadge>}
          </div>
          <p className="font-mono text-xs break-all text-muted-foreground">{hook.url}</p>
        </div>
        <div className="flex items-center gap-2">
          <Button variant="outline" size="sm" onClick={sendTest} disabled={!hook.is_active || change.isPending}>
            <SendIcon data-icon="inline-start" aria-hidden="true" />
            Send test
          </Button>
          <DropdownMenu>
            <DropdownMenuTrigger asChild>
              <Button variant="ghost" size="icon-sm" className="size-11 sm:size-8" aria-label={`Actions for ${name}`}>
                <EllipsisIcon aria-hidden="true" />
              </Button>
            </DropdownMenuTrigger>
            <DropdownMenuContent align="end">
              <DropdownMenuItem onSelect={onEdit}>Edit</DropdownMenuItem>
              <DropdownMenuItem onSelect={() => void rotate()}>New signing secret</DropdownMenuItem>
              <DropdownMenuItem onSelect={switchOnOff}>{hook.is_active ? "Switch off" : "Switch on"}</DropdownMenuItem>
              <DropdownMenuSeparator />
              <DropdownMenuItem variant="destructive" onSelect={() => void remove()}>
                Delete
              </DropdownMenuItem>
            </DropdownMenuContent>
          </DropdownMenu>
        </div>
      </div>

      {hook.disabled_reason && (
        <p className="text-sm text-destructive">
          Keevah switched this off: {hook.disabled_reason}. Fix the receiver, switch it back on, then resend what failed.
        </p>
      )}
      <p className="text-sm">
        <span className="text-muted-foreground">Sends: </span>
        {hook.events.map(eventLabel).join(", ")}
      </p>
      <p className="text-xs text-muted-foreground">
        {hook.last_success_at ? `Last delivered ${formatDateTime(hook.last_success_at)}` : "Nothing delivered yet"}
        {hook.consecutive_failures > 0 &&
          ` · ${hook.consecutive_failures} failed ${hook.consecutive_failures === 1 ? "attempt" : "attempts"} in a row`}
      </p>
      <div>
        <Button variant="link" size="sm" className="h-auto px-0" aria-expanded={showLog} onClick={() => setShowLog((v) => !v)}>
          {showLog ? "Hide delivery log" : "Show delivery log"}
        </Button>
      </div>
      {showLog && <DeliveryLog tenantId={tenantId} hook={hook} />}
    </Card>
  );
}

function Result({ delivery }: { delivery: WebhookDelivery }) {
  if (delivery.status === "delivered") return <ToneBadge tone="success">Delivered</ToneBadge>;
  if (delivery.status === "failed") return <ToneBadge tone="danger">Failed</ToneBadge>;
  return <ToneBadge tone="warning">{delivery.attempts ? "Retrying" : "Sending"}</ToneBadge>;
}

function DeliveryLog({ tenantId, hook }: { tenantId: number; hook: Webhook }) {
  const queryClient = useQueryClient();
  const log = useQuery(deliveriesQuery(tenantId, hook.id));
  const resend = useMutation({
    mutationFn: (delivery: WebhookDelivery) => webhookApi.resend(tenantId, hook.id, delivery.id),
    meta: { handlesErrors: true },
    onSuccess: () => toast.success("Sending it again."),
    onError: (error) => toast.error(errorMessage(error)),
    onSettled: () => void queryClient.invalidateQueries({ queryKey: integrationKeys.deliveries(tenantId, hook.id) }),
  });

  if (log.isError) return <ErrorState error={log.error} title="Couldn't load the log" onRetry={() => void log.refetch()} />;
  if (log.isPending) return <p className="text-sm text-muted-foreground">Loading the log…</p>;
  if (log.data.length === 0) return <p className="text-sm text-muted-foreground">Nothing sent yet.</p>;
  return (
    <div className="overflow-x-auto">
      <Table aria-label={`Delivery log for ${hook.description || hostOf(hook.url)}`}>
        <TableHeader>
          <TableRow className="hover:bg-transparent">
            <TableHead scope="col">When</TableHead>
            <TableHead scope="col">Event</TableHead>
            <TableHead scope="col">Result</TableHead>
            <TableHead scope="col" className="hidden sm:table-cell">
              Last answer
            </TableHead>
            <TableHead scope="col">
              <span className="sr-only">Actions</span>
            </TableHead>
          </TableRow>
        </TableHeader>
        <TableBody>
          {log.data.map((delivery) => (
            <TableRow key={delivery.id}>
              <TableCell className="whitespace-nowrap tabular-nums">{formatDateTime(delivery.created_at)}</TableCell>
              <TableCell>{eventLabel(delivery.event)}</TableCell>
              <TableCell>
                <Result delivery={delivery} />
                <div className="mt-0.5 text-xs text-muted-foreground">
                  {delivery.attempts} {delivery.attempts === 1 ? "attempt" : "attempts"}
                  {delivery.status === "pending" && delivery.next_attempt_at && delivery.attempts > 0
                    ? ` · next ${formatDateTime(delivery.next_attempt_at)}`
                    : ""}
                </div>
              </TableCell>
              <TableCell className="hidden max-w-64 text-xs whitespace-normal text-muted-foreground sm:table-cell">
                {delivery.last_error ?? (delivery.last_status_code ? `${delivery.last_status_code} OK` : "—")}
                {delivery.last_duration_ms !== null && ` · ${delivery.last_duration_ms} ms`}
              </TableCell>
              <TableCell className="text-right">
                {delivery.status !== "pending" && (
                  <Button
                    variant="outline"
                    size="sm"
                    disabled={!hook.is_active || resend.isPending}
                    onClick={() => resend.mutate(delivery)}
                    aria-label={`Resend ${eventLabel(delivery.event)} from ${formatDateTime(delivery.created_at)}`}
                  >
                    Resend
                  </Button>
                )}
              </TableCell>
            </TableRow>
          ))}
        </TableBody>
      </Table>
    </div>
  );
}
