// How Keeva says names that aren't contacts (a colleague, a department head): the organisation's own list.
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { PlusIcon, Trash2Icon } from "lucide-react";
import { useId, useRef, useState } from "react";
import { toast } from "sonner";
import { ErrorState, FormError } from "@/components/common/states";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Spinner } from "@/components/ui/spinner";
import { ApiError, errorMessage } from "@/lib/errors";
import type { NameSound } from "@/types/api";
import { contactApi, contactKeys, nameSoundsQuery } from "./api";
import { SayItButton, sayAsProblem } from "./SayItButton";

const MAX_ROWS = 100;
type Row = NameSound & { key: number };

export function NameSoundsCard({ tenantId, canEdit }: { tenantId: number; canEdit: boolean }) {
  const sounds = useQuery(nameSoundsQuery(tenantId));
  return (
    <Card role="region" aria-labelledby="name-sounds-heading">
      <CardHeader>
        <CardTitle>
          <h2 id="name-sounds-heading">How to say names</h2>
        </CardTitle>
        <CardDescription>For names Keeva might say that aren't contacts, such as a colleague or department head.</CardDescription>
      </CardHeader>
      <CardContent>
        {sounds.isError ? (
          <ErrorState error={sounds.error} title="Couldn't load these names" onRetry={() => void sounds.refetch()} />
        ) : sounds.data ? (
          <NameSoundsForm tenantId={tenantId} saved={sounds.data} canEdit={canEdit} />
        ) : (
          <p role="status" className="text-sm text-muted-foreground">
            Loading…
          </p>
        )}
      </CardContent>
    </Card>
  );
}

function NameSoundsForm({ tenantId, saved, canEdit }: { tenantId: number; saved: NameSound[]; canEdit: boolean }) {
  const id = useId();
  const queryClient = useQueryClient();
  const nextKey = useRef(0);
  const toRows = (items: NameSound[]): Row[] => items.map((item) => ({ ...item, key: nextKey.current++ }));
  // From the server on first load and after a save only: a background refetch must not wipe unsaved edits.
  const [rows, setRows] = useState<Row[]>(() => toRows(saved));
  const [serverErrors, setServerErrors] = useState<Record<string, string>>({});
  const [formError, setFormError] = useState<string | null>(null);
  const [checked, setChecked] = useState(false);
  const inputs = useRef(new Map<string, HTMLInputElement>());

  const problem = (row: Row, index: number, field: "name" | "say_as") =>
    serverErrors[`items.${index}.${field}`] ?? (checked && field === "say_as" ? sayAsProblem(row.say_as) : null);

  const mutation = useMutation({
    mutationFn: (items: NameSound[]) => contactApi.saveNameSounds(tenantId, items),
    meta: { handlesErrors: true },
    onSuccess: (next) => {
      toast.success("Names saved");
      queryClient.setQueryData(contactKeys.nameSounds(tenantId), next);
      setRows(toRows(next));
    },
    onError: (error) => {
      if (error instanceof ApiError && Object.keys(error.fieldErrors).length) {
        setServerErrors(error.fieldErrors);
        const first = Object.keys(error.fieldErrors).find((key) => inputs.current.has(key));
        if (first) inputs.current.get(first)?.focus();
        else setFormError(Object.values(error.fieldErrors).join(" "));
        return;
      }
      setFormError(errorMessage(error));
    },
  });

  /** Drop row `index`'s server errors; with `remove`, the rows after it move up one. */
  const clearErrors = (index: number, remove = false) =>
    setServerErrors((all) => {
      const next: Record<string, string> = {};
      for (const [key, message] of Object.entries(all)) {
        const m = /^items\.(\d+)\.(.+)$/.exec(key);
        if (!m) next[key] = message;
        else if (Number(m[1]) < index) next[key] = message;
        else if (remove && Number(m[1]) > index) next[`items.${Number(m[1]) - 1}.${m[2]}`] = message;
      }
      return remove ? next : Object.fromEntries(Object.entries(next).filter(([k]) => !k.startsWith(`items.${index}.`)));
    });

  const update = (key: number, patch: Partial<NameSound>) => {
    clearErrors(rows.findIndex((r) => r.key === key));
    setRows((all) => all.map((row) => (row.key === key ? { ...row, ...patch } : row)));
  };

  const save = () => {
    setFormError(null);
    setServerErrors({});
    setChecked(true);
    const bad = rows.findIndex((row) => sayAsProblem(row.say_as));
    if (bad >= 0) {
      inputs.current.get(`items.${bad}.say_as`)?.focus();
      return;
    }
    mutation.mutate(rows.map(({ name, say_as }) => ({ name: name.trim(), say_as: say_as.trim() })));
  };

  if (!canEdit) {
    return rows.length ? (
      <ul className="grid gap-1 text-sm">
        {rows.map((row) => (
          <li key={row.key}>
            <span dir="auto">{row.name}</span> <span className="text-muted-foreground">is said as</span>{" "}
            <span dir="auto">{row.say_as}</span>
          </li>
        ))}
      </ul>
    ) : (
      <p className="text-sm text-muted-foreground">No names yet.</p>
    );
  }

  return (
    <div className="grid gap-3">
      <FormError message={formError} />
      {rows.length === 0 && <p className="text-sm text-muted-foreground">No names yet.</p>}
      <ul className="grid gap-3">
        {rows.map((row, i) => {
          const nameError = problem(row, i, "name");
          const sayError = problem(row, i, "say_as");
          return (
            <li key={row.key} className="grid gap-1">
              <div className="flex flex-wrap items-center gap-2">
                <Input
                  ref={(el) => {
                    if (el) inputs.current.set(`items.${i}.name`, el);
                    else inputs.current.delete(`items.${i}.name`);
                  }}
                  aria-label={`Name ${i + 1}`}
                  aria-invalid={!!nameError}
                  aria-describedby={nameError ? `${id}-${i}-name` : undefined}
                  className="min-w-0 flex-1 basis-40"
                  dir="auto"
                  autoComplete="off"
                  spellCheck={false}
                  placeholder="Name"
                  value={row.name}
                  onChange={(event) => update(row.key, { name: event.target.value })}
                />
                <Input
                  ref={(el) => {
                    if (el) inputs.current.set(`items.${i}.say_as`, el);
                    else inputs.current.delete(`items.${i}.say_as`);
                  }}
                  aria-label={`Said as ${i + 1}`}
                  aria-invalid={!!sayError}
                  aria-describedby={sayError ? `${id}-${i}-say` : undefined}
                  className="min-w-0 flex-1 basis-40"
                  dir="auto"
                  autoComplete="off"
                  spellCheck={false}
                  placeholder="Said as"
                  value={row.say_as}
                  onChange={(event) => update(row.key, { say_as: event.target.value })}
                />
                <SayItButton tenantId={tenantId} text={row.say_as} />
                <Button
                  type="button"
                  variant="ghost"
                  size="icon-sm"
                  aria-label={`Remove ${row.name || `name ${i + 1}`}`}
                  onClick={() => {
                    clearErrors(i, true);
                    setRows((all) => all.filter((r) => r.key !== row.key));
                  }}
                >
                  <Trash2Icon aria-hidden="true" />
                </Button>
              </div>
              {nameError && (
                <p id={`${id}-${i}-name`} className="text-xs text-destructive">
                  {nameError}
                </p>
              )}
              {sayError && (
                <p id={`${id}-${i}-say`} className="text-xs text-destructive">
                  {sayError}
                </p>
              )}
            </li>
          );
        })}
      </ul>
      <div className="flex flex-wrap items-center gap-2">
        <Button
          type="button"
          variant="outline"
          size="sm"
          disabled={rows.length >= MAX_ROWS}
          onClick={() => setRows((all) => [...all, { key: nextKey.current++, name: "", say_as: "" }])}
        >
          <PlusIcon data-icon="inline-start" aria-hidden="true" />
          Add a name
        </Button>
        {rows.length >= MAX_ROWS && <span className="text-xs text-muted-foreground">Up to {MAX_ROWS} names</span>}
        <Button type="button" size="sm" disabled={mutation.isPending} onClick={save}>
          {mutation.isPending && <Spinner data-icon="inline-start" aria-hidden="true" />}
          {mutation.isPending ? "Saving…" : "Save"}
        </Button>
      </div>
    </div>
  );
}
