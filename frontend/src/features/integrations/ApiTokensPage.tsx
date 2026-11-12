// Settings → Integrations → API tokens (#40): keys other systems read calls and messages with, through Keevah's API
// (/api/v1). A token is shown once, when it's made; only a hash of it is kept.
import { zodResolver } from "@hookform/resolvers/zod";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { KeyRoundIcon, PlusIcon } from "lucide-react";
import { useId, useState } from "react";
import { Controller, useForm } from "react-hook-form";
import { toast } from "sonner";
import { z } from "zod";
import { ToneBadge } from "@/components/common/badges";
import { useConfirm } from "@/components/common/confirm";
import { PageHeader } from "@/components/common/PageHeader";
import { EmptyState, ErrorState, FormError } from "@/components/common/states";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { Checkbox } from "@/components/ui/checkbox";
import {
  Dialog,
  DialogClose,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import { Field, FieldError, FieldGroup, FieldLabel, FieldLegend, FieldSet } from "@/components/ui/field";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { NativeSelect } from "@/components/ui/native-select";
import { Spinner } from "@/components/ui/spinner";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { SkeletonRows } from "@/features/users/table-parts";
import { errorMessage } from "@/lib/errors";
import { formatDate, formatDateTime, parseUtc } from "@/lib/format";
import { integrationKeys, SCOPES, scopeLabel, tokenApi, tokensQuery, type ApiToken, type TokenScope } from "./api";
import { OrgGate, ShownOnceDialog } from "./parts";

export function ApiTokensPage() {
  return (
    <OrgGate path="/settings/api-tokens">
      {(tenantId, organisation) => <Tokens key={tenantId} tenantId={tenantId} organisation={organisation} />}
    </OrgGate>
  );
}

function state(token: ApiToken): { label: string; tone: "success" | "neutral" | "danger" } {
  if (token.revoked_at) return { label: "Revoked", tone: "neutral" };
  const expires = parseUtc(token.expires_at);
  if (expires && expires.getTime() <= Date.now()) return { label: "Expired", tone: "danger" };
  return { label: "Active", tone: "success" };
}

function Tokens({ tenantId, organisation }: { tenantId: number; organisation: string }) {
  const tokens = useQuery(tokensQuery(tenantId));
  const queryClient = useQueryClient();
  const confirm = useConfirm();
  const [creating, setCreating] = useState(false);
  const [shown, setShown] = useState<string | null>(null);
  const list = tokens.data ?? [];

  const revoke = useMutation({
    mutationFn: (token: ApiToken) => tokenApi.revoke(tenantId, token.id),
    meta: { handlesErrors: true },
    onSuccess: (_data, token) => toast.success(`${token.name} revoked`),
    onError: (error) => toast.error(errorMessage(error)),
    onSettled: () => void queryClient.invalidateQueries({ queryKey: integrationKeys.tokens(tenantId) }),
  });

  const onRevoke = async (token: ApiToken) => {
    const ok = await confirm({
      title: `Revoke ${token.name}?`,
      description: "It stops working at once, and can't be switched back on. Anything using it needs a new token.",
      confirmLabel: "Revoke",
      destructive: true,
    });
    if (ok) revoke.mutate(token);
  };

  const add = (
    <Button onClick={() => setCreating(true)}>
      <PlusIcon data-icon="inline-start" aria-hidden="true" />
      Create token
    </Button>
  );

  return (
    <div className="space-y-6">
      <PageHeader
        title="API tokens"
        description={`Let another system read ${organisation}'s calls and messages through Keevah's API.`}
        actions={list.length > 0 ? add : undefined}
      />
      <p className="max-w-prose text-sm text-muted-foreground">
        A token can only reach this organisation, and only what you tick when you make it. Keevah&apos;s API guide
        (docs/api.md) shows how to use one.
      </p>

      <Card className="gap-0 py-0">
        {tokens.isError ? (
          <ErrorState error={tokens.error} title="Couldn't load API tokens" onRetry={() => void tokens.refetch()} />
        ) : tokens.isPending ? (
          <>
            <p role="status" className="sr-only">
              Loading API tokens…
            </p>
            <SkeletonRows />
          </>
        ) : list.length === 0 ? (
          <EmptyState
            icon={KeyRoundIcon}
            title="No API tokens yet"
            description="Make one for each system that reads from Keevah, so you can revoke it on its own."
            action={add}
          />
        ) : (
          <Table aria-label="API tokens">
            <TableHeader>
              <TableRow className="hover:bg-transparent">
                <TableHead scope="col" className="pl-(--card-spacing)">
                  Name
                </TableHead>
                <TableHead scope="col">Can</TableHead>
                <TableHead scope="col" className="hidden md:table-cell">
                  Expires
                </TableHead>
                <TableHead scope="col" className="hidden md:table-cell">
                  Last used
                </TableHead>
                <TableHead scope="col" className="w-24 pr-(--card-spacing)">
                  <span className="sr-only">Actions</span>
                </TableHead>
              </TableRow>
            </TableHeader>
            <TableBody>
              {list.map((token) => {
                const s = state(token);
                return (
                  <TableRow key={token.id}>
                    <TableCell className="max-w-0 min-w-36 pl-(--card-spacing) whitespace-normal">
                      <div className="flex flex-wrap items-center gap-2">
                        <span className="font-medium break-words">{token.name}</span>
                        <ToneBadge tone={s.tone}>{s.label}</ToneBadge>
                      </div>
                      <div className="font-mono text-xs text-muted-foreground">{token.prefix}…</div>
                      {token.created_by && (
                        <div className="text-xs text-muted-foreground">
                          Made by {token.created_by} on {formatDate(token.created_at)}
                        </div>
                      )}
                    </TableCell>
                    <TableCell className="text-sm whitespace-normal">{token.scopes.map(scopeLabel).join(", ")}</TableCell>
                    <TableCell className="hidden tabular-nums md:table-cell">
                      {token.expires_at ? formatDate(token.expires_at) : "Never"}
                    </TableCell>
                    <TableCell className="hidden tabular-nums md:table-cell">
                      {token.last_used_at ? formatDateTime(token.last_used_at) : "Not yet"}
                    </TableCell>
                    <TableCell className="pr-(--card-spacing) text-right">
                      {!token.revoked_at && (
                        <Button
                          variant="outline"
                          size="sm"
                          onClick={() => void onRevoke(token)}
                          aria-label={`Revoke ${token.name}`}
                        >
                          Revoke
                        </Button>
                      )}
                    </TableCell>
                  </TableRow>
                );
              })}
            </TableBody>
          </Table>
        )}
      </Card>

      <Dialog open={creating} onOpenChange={setCreating}>
        <DialogContent className="max-h-[calc(100dvh-2rem)] overflow-y-auto sm:max-w-md">
          {creating && (
            <TokenForm
              tenantId={tenantId}
              onDone={(token) => {
                setCreating(false);
                setShown(token);
              }}
            />
          )}
        </DialogContent>
      </Dialog>
      <ShownOnceDialog
        value={shown}
        title="Copy your API token"
        description="Keep it as safe as a password. You won't see it again; if it's lost, revoke it and make a new one."
        onDone={() => setShown(null)}
      />
    </div>
  );
}

const schema = z.object({
  name: z.string().trim().min(1, "Give it a name, like the system that uses it.").max(80, "Up to 80 characters."),
  scopes: z.array(z.string()).min(1, "Choose at least one."),
  expiry: z.enum(["30", "90", "365", "never"]),
});
type Values = z.infer<typeof schema>;

function TokenForm({ tenantId, onDone }: { tenantId: number; onDone: (token: string) => void }) {
  const id = useId();
  const queryClient = useQueryClient();
  const [formError, setFormError] = useState<string | null>(null);
  const form = useForm<Values>({
    resolver: zodResolver(schema),
    mode: "onTouched",
    defaultValues: { name: "", scopes: ["calls:read"], expiry: "90" },
  });
  const { errors } = form.formState;
  const mutation = useMutation({
    mutationFn: (values: Values) =>
      tokenApi.create(tenantId, {
        name: values.name,
        scopes: values.scopes as TokenScope[],
        expires_in_days: values.expiry === "never" ? null : (Number(values.expiry) as 30 | 90 | 365),
      }),
    meta: { handlesErrors: true },
    onSuccess: (made) => {
      void queryClient.invalidateQueries({ queryKey: integrationKeys.tokens(tenantId) });
      onDone(made.token);
    },
    onError: (error) => setFormError(errorMessage(error)),
  });
  const onSubmit = form.handleSubmit((values) => {
    setFormError(null);
    mutation.mutate(values);
  });

  return (
    <form onSubmit={(event) => void onSubmit(event)} noValidate className="grid gap-4">
      <DialogHeader>
        <DialogTitle>Create API token</DialogTitle>
        <DialogDescription>Give the token only what the other system needs.</DialogDescription>
      </DialogHeader>
      <FormError message={formError} />
      <FieldGroup>
        <Field data-invalid={!!errors.name || undefined}>
          <FieldLabel htmlFor={`${id}-name`}>Name</FieldLabel>
          <Input id={`${id}-name`} placeholder="CRM" aria-invalid={!!errors.name || undefined} {...form.register("name")} />
          {errors.name && <FieldError>{errors.name.message}</FieldError>}
        </Field>
        <FieldSet data-invalid={!!errors.scopes || undefined}>
          <FieldLegend variant="label">It can</FieldLegend>
          <Controller
            control={form.control}
            name="scopes"
            render={({ field }) => (
              <div className="grid gap-2">
                {SCOPES.map((scope) => {
                  const checkId = `${id}-scope-${scope.value}`;
                  return (
                    <div key={scope.value} className="flex items-start gap-2">
                      <Checkbox
                        id={checkId}
                        checked={field.value.includes(scope.value)}
                        onCheckedChange={(v) =>
                          field.onChange(
                            v === true ? [...field.value, scope.value] : field.value.filter((s) => s !== scope.value),
                          )
                        }
                      />
                      <div className="grid gap-0.5">
                        <Label htmlFor={checkId} className="text-sm font-normal">
                          {scope.label}
                        </Label>
                        <p className="text-xs text-muted-foreground">{scope.hint}</p>
                      </div>
                    </div>
                  );
                })}
              </div>
            )}
          />
          {errors.scopes && <FieldError>{errors.scopes.message}</FieldError>}
        </FieldSet>
        <Field>
          <FieldLabel htmlFor={`${id}-expiry`}>Expires</FieldLabel>
          <NativeSelect id={`${id}-expiry`} {...form.register("expiry")}>
            <option value="30">In 30 days</option>
            <option value="90">In 90 days</option>
            <option value="365">In a year</option>
            <option value="never">Never</option>
          </NativeSelect>
        </Field>
      </FieldGroup>
      <DialogFooter>
        <DialogClose asChild>
          <Button type="button" variant="outline">
            Cancel
          </Button>
        </DialogClose>
        <Button type="submit" disabled={mutation.isPending}>
          {mutation.isPending && <Spinner data-icon="inline-start" />}
          Create token
        </Button>
      </DialogFooter>
    </form>
  );
}
