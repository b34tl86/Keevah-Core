// A role's name, description and permissions: a new one (from a template or empty), one of the organisation's own to
// change, or a built-in to look at. Permissions the person doesn't hold are shown, but can't be ticked: nobody gives
// what they don't have (the API refuses it too).
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useId, useState, type FormEvent } from "react";
import { toast } from "sonner";
import { Pagination } from "@/components/common/Pagination";
import { FormError } from "@/components/common/states";
import { Button } from "@/components/ui/button";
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
import { Field, FieldDescription, FieldError, FieldGroup, FieldLabel, FieldLegend, FieldSet } from "@/components/ui/field";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { NativeSelect } from "@/components/ui/native-select";
import { Spinner } from "@/components/ui/spinner";
import { Textarea } from "@/components/ui/textarea";
import { permissionsQuery, roleKeys, rolesApi } from "@/features/members/api";
import type { Capability } from "@/lib/capabilities";
import { errorMessage } from "@/lib/errors";
import type { RoleDef, RoleInput } from "@/types/api";
import { BUILT_IN_READ_ONLY, NOT_YOURS, useGivable } from "./givable";

const PER_PAGE = 10;

export function RoleDialog({
  open,
  onOpenChange,
  tenantId,
  role,
  templates,
  onCloseAutoFocus,
}: {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  tenantId: number;
  /** null: a new role. */
  role: RoleDef | null;
  /** What a new role can start from. */
  templates: RoleDef[];
  onCloseAutoFocus?: (event: Event) => void;
}) {
  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="max-h-[calc(100dvh-2rem)] overflow-y-auto sm:max-w-xl" onCloseAutoFocus={onCloseAutoFocus}>
        <RoleForm key={role?.id ?? "new"} tenantId={tenantId} role={role} templates={templates} onDone={() => onOpenChange(false)} />
      </DialogContent>
    </Dialog>
  );
}

function RoleForm({
  tenantId,
  role,
  templates,
  onDone,
}: {
  tenantId: number;
  role: RoleDef | null;
  templates: RoleDef[];
  onDone: () => void;
}) {
  const id = useId();
  const queryClient = useQueryClient();
  const groups = useQuery(permissionsQuery());
  const givable = useGivable();
  const readOnly = role !== null && !role.can_edit;
  const [name, setName] = useState(role?.name ?? "");
  const [description, setDescription] = useState(role?.description ?? "");
  const [caps, setCaps] = useState<Set<Capability>>(new Set(role?.caps ?? []));
  const [template, setTemplate] = useState("");
  const [leftOut, setLeftOut] = useState(false);
  const [nameError, setNameError] = useState<string | null>(null);
  const [formError, setFormError] = useState<string | null>(null);
  const [search, setSearch] = useState("");
  const [page, setPage] = useState(1);

  // Every word typed must be in the permission's name, explanation or group. What's ticked is kept in `caps`, so
  // searching or changing page never loses it.
  const words = search.toLowerCase().split(/\s+/).filter(Boolean);
  const matches = (groups.data ?? []).flatMap((group) =>
    group.permissions
      .filter((p) => {
        const text = `${group.label} ${p.label} ${p.explanation}`.toLowerCase();
        return words.every((word) => text.includes(word));
      })
      .map((permission) => ({ group: group.label, permission })),
  );
  const onPage = matches.slice((page - 1) * PER_PAGE, page * PER_PAGE);
  const shownGroups = [...new Set(onPage.map((m) => m.group))].map((label) => ({
    label,
    permissions: onPage.filter((m) => m.group === label).map((m) => m.permission),
  }));

  const startFrom = (value: string) => {
    setTemplate(value);
    const chosen = templates.find((t) => String(t.id) === value);
    const wanted = chosen?.caps ?? [];
    const kept = wanted.filter(givable);
    setCaps(new Set(kept));
    setLeftOut(kept.length < wanted.length);
    if (chosen && !description.trim()) setDescription(chosen.description);
  };

  const toggle = (cap: Capability, on: boolean) =>
    setCaps((current) => {
      const next = new Set(current);
      if (on) next.add(cap);
      else next.delete(cap);
      return next;
    });

  const save = useMutation({
    mutationFn: async () => {
      const body: RoleInput = { name: name.trim(), description: description.trim(), caps: [...caps].sort() };
      if (!role) return rolesApi.create(tenantId, body);
      const changes: Partial<RoleInput> = {};
      if (body.name !== role.name) changes.name = body.name;
      if (body.description !== role.description) changes.description = body.description;
      if (body.caps.join() !== [...role.caps].sort().join()) changes.caps = body.caps;
      return rolesApi.update(tenantId, role.id, changes);
    },
    meta: { handlesErrors: true },
    onSuccess: (saved) => {
      toast.success(role ? "Changes saved" : `${saved.name} added`);
      void queryClient.invalidateQueries({ queryKey: roleKeys.all(tenantId) });
      onDone();
    },
    onError: (error) => setFormError(errorMessage(error)),
  });

  const submit = (event: FormEvent) => {
    event.preventDefault();
    setFormError(null);
    if (!name.trim()) {
      setNameError("Give the role a name.");
      document.getElementById(`${id}-name`)?.focus();
      return;
    }
    setNameError(null);
    save.mutate();
  };

  const title = role === null ? "New role" : readOnly ? role.name : `Edit ${role.name}`;

  return (
    <form onSubmit={submit} noValidate className="grid gap-4">
      <DialogHeader>
        <DialogTitle>{title}</DialogTitle>
        <DialogDescription>
          {readOnly
            ? role?.is_builtin
              ? BUILT_IN_READ_ONLY
              : "This role has permissions you don't have, so you can't change it."
            : "Tick what people with this role can do. Changes apply to everyone with it straight away."}
        </DialogDescription>
      </DialogHeader>

      <FormError message={formError} />

      <FieldGroup>
        {role === null && (
          <Field>
            <FieldLabel htmlFor={`${id}-template`}>Start from</FieldLabel>
            <NativeSelect id={`${id}-template`} value={template} onChange={(e) => startFrom(e.target.value)} aria-describedby={`${id}-template-hint`}>
              <option value="">Empty</option>
              {templates.map((t) => (
                <option key={t.id} value={t.id}>
                  {t.name}
                </option>
              ))}
            </NativeSelect>
            <FieldDescription id={`${id}-template-hint`}>
              {leftOut
                ? "Some of its permissions aren't yours to give, so they're left out."
                : "Copies its permissions. You can change them below."}
            </FieldDescription>
          </Field>
        )}

        {!readOnly && (
          <>
            <Field data-invalid={!!nameError}>
              <FieldLabel htmlFor={`${id}-name`}>Name</FieldLabel>
              <Input
                id={`${id}-name`}
                value={name}
                maxLength={60}
                autoComplete="off"
                onChange={(e) => setName(e.target.value)}
                aria-invalid={!!nameError}
                aria-describedby={nameError ? `${id}-name-error` : undefined}
              />
              <FieldError id={`${id}-name-error`}>{nameError}</FieldError>
            </Field>
            <Field>
              <FieldLabel htmlFor={`${id}-description`}>
                Description <span className="font-normal text-muted-foreground">(optional)</span>
              </FieldLabel>
              <Textarea
                id={`${id}-description`}
                value={description}
                maxLength={200}
                rows={2}
                onChange={(e) => setDescription(e.target.value)}
              />
            </Field>
          </>
        )}

        {groups.isError && <FormError message="Couldn't load the list of permissions." />}
        {groups.data && (
          <Field>
            <FieldLabel htmlFor={`${id}-search`}>Search permissions</FieldLabel>
            <Input
              id={`${id}-search`}
              type="search"
              value={search}
              autoComplete="off"
              onChange={(e) => {
                setSearch(e.target.value);
                setPage(1);
              }}
              onKeyDown={(e) => {
                if (e.key === "Enter") e.preventDefault(); // don't save the role
              }}
            />
          </Field>
        )}
        {groups.data && matches.length === 0 && (
          <p className="text-sm text-muted-foreground" role="status">
            No permissions match.
          </p>
        )}
        {shownGroups.map((group) => (
          <FieldSet key={group.label} className="gap-3">
            <FieldLegend variant="label">{group.label}</FieldLegend>
            {group.permissions.map((p) => {
              const boxId = `${id}-${p.key}`;
              const mine = givable(p.key);
              const disabled = readOnly || !mine;
              return (
                <div key={p.key} className="flex items-start gap-3">
                  <Checkbox
                    id={boxId}
                    className="mt-0.5"
                    checked={caps.has(p.key)}
                    disabled={disabled}
                    onCheckedChange={(on) => toggle(p.key, on === true)}
                    aria-describedby={`${boxId}-hint`}
                  />
                  <div className="grid gap-0.5">
                    <Label htmlFor={boxId} className="font-medium">
                      {p.label}
                    </Label>
                    <p id={`${boxId}-hint`} className="text-xs text-muted-foreground">
                      {p.explanation}
                      {!readOnly && !mine && <span className="block text-tone-warning-fg">{NOT_YOURS}</span>}
                    </p>
                  </div>
                </div>
              );
            })}
          </FieldSet>
        ))}
        {matches.length > PER_PAGE && (
          <Pagination page={page} pageSize={PER_PAGE} total={matches.length} onPageChange={setPage} />
        )}
      </FieldGroup>

      <DialogFooter>
        <DialogClose asChild>
          <Button type="button" variant="outline">
            {readOnly ? "Close" : "Cancel"}
          </Button>
        </DialogClose>
        {!readOnly && (
          <Button type="submit" disabled={save.isPending}>
            {save.isPending && <Spinner data-icon="inline-start" aria-hidden="true" />}
            {role ? "Save" : "Create role"}
          </Button>
        )}
      </DialogFooter>
    </form>
  );
}
