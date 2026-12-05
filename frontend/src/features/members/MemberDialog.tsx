// Invite someone to the organisation (`member` null), or change a member's role, access and, for an account only
// this organisation uses, their sign-in details. Edits send only what changed.
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useId, useRef, useState, type FormEvent, type ReactNode } from "react";
import { toast } from "sonner";
import { useConfirm } from "@/components/common/confirm";
import { PasswordChecklist } from "@/components/common/PasswordChecklist";
import { PasswordInput } from "@/components/common/PasswordInput";
import { FormError } from "@/components/common/states";
import { Button } from "@/components/ui/button";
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
import { NativeSelect } from "@/components/ui/native-select";
import { Spinner } from "@/components/ui/spinner";
import { signInOptionsQuery } from "@/features/login/api";
import { passwordError } from "@/features/users/password";
import { ApiError, errorMessage, isStatus } from "@/lib/errors";
import { normalisePhone, PHONE_HINT, phoneForField } from "@/lib/phone";
import type { Member, MemberAccountUpdate, MemberInvite, MemberUpdate, RoleDef, StaffMember } from "@/types/api";
import { AccessFields, type Access } from "./AccessFields";
import { EXTENSION_RE, hasSwitches, memberKeys, membersApi, rolesQuery, STEWARDS_ONLY } from "./api";
import { WhatTheyCanDo } from "./WhatTheyCanDo";

type Errors = Partial<Record<"full_name" | "email" | "phone" | "password" | "extension", string>>;
const FIELDS = ["full_name", "email", "phone", "extension", "password"] as const;

/** A Staff directory entry whose name is this person's: its extension, when theirs is still empty. */
function suggestExtension(directory: StaffMember[], name: string, current: string): string | null {
  const wanted = name.trim().toLowerCase();
  if (!wanted || current.trim()) return null;
  const found = directory.find((s) => s.name.trim().toLowerCase() === wanted && EXTENSION_RE.test(s.extension));
  return found?.extension ?? null;
}

const EMAIL_RE = /^[^\s@]+@[^\s@]+\.[^\s@]+$/;

function TextField({
  id,
  label,
  error,
  hint,
  children,
}: {
  id: string;
  label: ReactNode;
  error?: string;
  hint?: ReactNode;
  children: ReactNode;
}) {
  return (
    <Field data-invalid={!!error}>
      <FieldLabel htmlFor={id}>{label}</FieldLabel>
      {children}
      {hint && <FieldDescription id={`${id}-hint`}>{hint}</FieldDescription>}
      <FieldError id={`${id}-error`}>{error}</FieldError>
    </Field>
  );
}

const describe = (...parts: Array<string | false | undefined>) => parts.filter(Boolean).join(" ") || undefined;

export function MemberDialog({
  open,
  onOpenChange,
  tenantId,
  member,
  organisationDepartments,
  staffDirectory = [],
  onCloseAutoFocus,
}: {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  tenantId: number;
  member: Member | null;
  organisationDepartments: string[];
  /** The organisation's Staff directory, to suggest an extension by name. */
  staffDirectory?: StaffMember[];
  onCloseAutoFocus?: (event: Event) => void;
}) {
  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="max-h-[calc(100dvh-2rem)] overflow-y-auto sm:max-w-lg" onCloseAutoFocus={onCloseAutoFocus}>
        <MemberForm
          key={member?.user_id ?? "new"}
          tenantId={tenantId}
          member={member}
          organisationDepartments={organisationDepartments}
          staffDirectory={staffDirectory}
          onDone={() => onOpenChange(false)}
        />
      </DialogContent>
    </Dialog>
  );
}

function MemberForm({
  tenantId,
  member,
  organisationDepartments,
  staffDirectory,
  onDone,
}: {
  tenantId: number;
  member: Member | null;
  organisationDepartments: string[];
  staffDirectory: StaffMember[];
  onDone: () => void;
}) {
  const queryClient = useQueryClient();
  const id = useId();
  const editing = member !== null;
  const editAccount = !editing || member.can_edit_account;

  // The roles this person may give (the API says, by the subset rule). A member keeps showing their own role even if
  // it isn't one you could give (then nothing is editable anyway).
  const rolesList = useQuery(rolesQuery(tenantId));
  const allRoles = rolesList.data ?? [];
  const offered = allRoles.filter((r) => r.can_assign);
  const own = member ? allRoles.find((r) => r.id === member.role_id) : undefined;
  const roles: RoleDef[] = own && !own.can_assign ? [own, ...offered] : offered;
  const [roleId, setRoleId] = useState<number | null>(member?.role_id ?? null);
  const fallbackRole = offered.find((r) => r.key === "staff") ?? offered.at(-1);
  const role = allRoles.find((r) => r.id === (roleId ?? fallbackRole?.id));

  const [savedAccess, setAccess] = useState<Access>(
    member
      ? {
          can_read_transcripts: member.can_read_transcripts,
          can_export: member.can_export,
          departments: member.departments,
          extra_caps: member.extra_caps ?? [],
        }
      : { can_read_transcripts: true, can_export: false, departments: null, extra_caps: [] },
  );
  const [touchedSwitches, setTouchedSwitches] = useState(false);
  // A new person takes the chosen role's defaults until their switches are set by hand.
  const access: Access = !member && !touchedSwitches && role ? { ...savedAccess, ...role.defaults } : savedAccess;
  const [extension, setExtension] = useState(member?.extension ?? "");
  const suggested = suggestExtension(staffDirectory, member?.full_name ?? "", extension);
  const [fullName, setFullName] = useState(member?.full_name ?? "");
  const [email, setEmail] = useState(member?.email ?? "");
  const [phone, setPhone] = useState(phoneForField(member?.phone));
  const [password, setPassword] = useState("");
  const [errors, setErrors] = useState<Errors>({});
  const [formError, setFormError] = useState<string | null>(null);
  const [triedSave, setTriedSave] = useState(false);

  // Invite by email is the default once the email server and the public address are set; otherwise a password.
  const options = useQuery({ ...signInOptionsQuery(), enabled: !editing });
  const invitesOffered = !editing && options.data?.invites === true;
  const [chosen, setChosen] = useState<"invite" | "password" | null>(null);
  const method = invitesOffered ? (chosen ?? "invite") : "password";
  const inviting = !editing && method === "invite";

  const fieldRefs = useRef<Partial<Record<keyof Errors, HTMLInputElement | null>>>({});

  const validate = (): Errors => {
    const found: Errors = {};
    if (editAccount) {
      if (!fullName.trim()) found.full_name = "Enter their full name.";
      if (!email.trim()) found.email = "Enter their email address.";
      else if (!EMAIL_RE.test(email.trim())) found.email = "Enter a valid email address.";
      if (normalisePhone(phone) === undefined) found.phone = "Enter the number with its country code, like +971 50 123 4567.";
      if (!inviting && (password || !editing)) {
        const problem = password ? passwordError(password) : "Set a password for them.";
        if (problem) found.password = problem;
      }
    }
    if (extension.trim() && !EXTENSION_RE.test(extension.trim())) found.extension = "Use digits only, like 204.";
    return found;
  };

  const accessChanges = (): MemberUpdate => {
    if (!member) return {};
    const body: MemberUpdate = {};
    if (role && role.id !== member.role_id) body.role_id = role.id;
    const newExtension = extension.trim() || null;
    if (newExtension !== member.extension) body.extension = newExtension;
    if (hasSwitches(role)) {
      if (access.can_read_transcripts !== member.can_read_transcripts) body.can_read_transcripts = access.can_read_transcripts;
      if (access.can_export !== member.can_export) body.can_export = access.can_export;
      const before = member.departments === null ? null : [...member.departments].sort().join("\n");
      const after = access.departments === null ? null : [...access.departments].sort().join("\n");
      if (before !== after) body.departments = access.departments;
      // Sent only when it changed.
      const wasExtra = [...(member.extra_caps ?? [])].sort().join(",");
      if (wasExtra !== [...access.extra_caps].sort().join(",")) body.extra_caps = access.extra_caps;
    }
    return body;
  };

  const accountChanges = (): MemberAccountUpdate => {
    if (!member || !member.can_edit_account) return {};
    const body: MemberAccountUpdate = {};
    if (fullName.trim() !== member.full_name) body.full_name = fullName.trim();
    if (email.trim().toLowerCase() !== member.email.toLowerCase()) body.email = email.trim();
    const newPhone = normalisePhone(phone) ?? null;
    if (newPhone !== (member.phone ?? null)) body.phone = newPhone;
    if (password) body.password = password;
    return body;
  };

  const save = useMutation({
    mutationFn: async () => {
      if (!member) {
        const body: MemberInvite = {
          email: email.trim(),
          full_name: fullName.trim(),
          role_id: role!.id,
          phone: normalisePhone(phone) ?? null,
          invite: inviting,
        };
        if (extension.trim()) body.extension = extension.trim();
        if (hasSwitches(role)) {
          const { extra_caps, ...switches } = access;
          Object.assign(body, switches);
          if (extra_caps.length) body.extra_caps = extra_caps;
        }
        if (!inviting) body.password = password;
        await membersApi.invite(tenantId, body);
        return "added";
      }
      const changes = accessChanges();
      const account = accountChanges();
      if (Object.keys(changes).length) await membersApi.update(tenantId, member.user_id, changes);
      if (Object.keys(account).length) await membersApi.updateAccount(tenantId, member.user_id, account);
      return "saved";
    },
    meta: { handlesErrors: true },
    onSuccess: (outcome) => {
      toast.success(outcome === "saved" ? "Changes saved" : inviting ? `Invite on its way to ${email.trim()}.` : `${fullName.trim()} added`);
      void queryClient.invalidateQueries({ queryKey: memberKeys.all(tenantId) });
      onDone();
    },
    onError: (error) => {
      void queryClient.invalidateQueries({ queryKey: memberKeys.all(tenantId) });
      if (inviting && isStatus(error, 503)) void queryClient.invalidateQueries({ queryKey: signInOptionsQuery().queryKey });
      if (error instanceof ApiError && Object.keys(error.fieldErrors).length) {
        const placed: Errors = {};
        const rest: string[] = [];
        for (const [key, message] of Object.entries(error.fieldErrors)) {
          if ((FIELDS as readonly string[]).includes(key)) placed[key as keyof Errors] = message;
          else rest.push(message);
        }
        setErrors(placed);
        const first = FIELDS.find((k) => placed[k]);
        if (first) fieldRefs.current[first]?.focus();
        if (rest.length) setFormError(rest.join(" "));
        return;
      }
      setFormError(errorMessage(error));
    },
  });

  const submit = (event: FormEvent) => {
    event.preventDefault();
    setTriedSave(true);
    setFormError(null);
    const found = validate();
    setErrors(found);
    const first = FIELDS.find((k) => found[k]);
    if (first) {
      fieldRefs.current[first]?.focus();
      return;
    }
    if (!role) return;
    if (hasSwitches(role) && access.departments !== null && access.departments.length === 0) return;
    if (editing && !Object.keys(accessChanges()).length && !Object.keys(accountChanges()).length) {
      onDone();
      return;
    }
    save.mutate();
  };

  const ids = {
    name: `${id}-name`,
    email: `${id}-email`,
    phone: `${id}-phone`,
    role: `${id}-role`,
    password: `${id}-password`,
    extension: `${id}-extension`,
  };
  const manageable = !editing || member.can_manage;

  return (
    <form onSubmit={submit} noValidate className="grid gap-4">
      <DialogHeader>
        <DialogTitle>{member ? `Edit ${member.full_name}` : "Invite someone"}</DialogTitle>
        <DialogDescription>
          {member
            ? "Change their role and what they can see here."
            : inviting
              ? "We'll email them a link. Someone who already uses Keevah joins with the account they have."
              : "They can sign in as soon as you save. Share the password with them securely."}
        </DialogDescription>
      </DialogHeader>

      <FormError message={formError} />

      <FieldGroup>
        {editAccount ? (
          <>
            <TextField id={ids.name} label="Full name" error={errors.full_name}>
              <Input
                id={ids.name}
                ref={(el) => {
                  fieldRefs.current.full_name = el;
                }}
                autoComplete="off"
                value={fullName}
                onChange={(e) => setFullName(e.target.value)}
                aria-invalid={!!errors.full_name}
                aria-describedby={describe(errors.full_name && `${ids.name}-error`)}
              />
            </TextField>
            <TextField
              id={ids.email}
              label="Email"
              error={errors.email}
              hint={editing ? "Changing it signs them out everywhere: it's how they sign in." : undefined}
            >
              <Input
                id={ids.email}
                ref={(el) => {
                  fieldRefs.current.email = el;
                }}
                type="email"
                autoComplete="off"
                spellCheck={false}
                value={email}
                onChange={(e) => setEmail(e.target.value)}
                aria-invalid={!!errors.email}
                aria-describedby={describe(editing && `${ids.email}-hint`, errors.email && `${ids.email}-error`)}
              />
            </TextField>
            <TextField
              id={ids.phone}
              label={
                <>
                  Phone <span className="font-normal text-muted-foreground">(optional)</span>
                </>
              }
              error={errors.phone}
              hint={PHONE_HINT}
            >
              <Input
                id={ids.phone}
                ref={(el) => {
                  fieldRefs.current.phone = el;
                }}
                type="tel"
                autoComplete="off"
                value={phone}
                onChange={(e) => setPhone(e.target.value)}
                aria-invalid={!!errors.phone}
                aria-describedby={describe(`${ids.phone}-hint`, errors.phone && `${ids.phone}-error`)}
              />
            </TextField>
          </>
        ) : (
          member && (
            <div className="rounded-lg border bg-muted/40 px-3 py-2.5 text-sm">
              <p className="font-medium">{member.email}</p>
              {member.shared_account && <p className="mt-1 text-muted-foreground">{STEWARDS_ONLY}</p>}
            </div>
          )
        )}

        <Field>
          <FieldLabel htmlFor={ids.role}>Role</FieldLabel>
          <NativeSelect
            id={ids.role}
            value={role?.id ?? ""}
            disabled={!manageable || !role}
            onChange={(e) => setRoleId(Number(e.target.value))}
            aria-describedby={role?.description ? `${ids.role}-hint` : undefined}
          >
            {!role && <option value="">{rolesList.isError ? "Couldn't load roles" : "Loading roles…"}</option>}
            {roles.map((r) => (
              <option key={r.id} value={r.id}>
                {r.name}
              </option>
            ))}
          </NativeSelect>
          {role?.description && <FieldDescription id={`${ids.role}-hint`}>{role.description}.</FieldDescription>}
        </Field>

        {manageable && (
          <TextField
            id={ids.extension}
            label={
              <>
                Extension <span className="font-normal text-muted-foreground">(optional)</span>
              </>
            }
            error={errors.extension}
            hint={
              <>
                Their own phone here. Take call rings it.
                {suggested && (
                  <>
                    {" "}
                    <button
                      type="button"
                      className="font-medium text-foreground underline underline-offset-4"
                      onClick={() => setExtension(suggested)}
                    >
                      {`Use ${suggested} from the Staff directory`}
                    </button>
                  </>
                )}
              </>
            }
          >
            <Input
              id={ids.extension}
              ref={(el) => {
                fieldRefs.current.extension = el;
              }}
              inputMode="numeric"
              autoComplete="off"
              className="max-w-40"
              value={extension}
              onChange={(e) => setExtension(e.target.value)}
              aria-invalid={!!errors.extension}
              aria-describedby={describe(`${ids.extension}-hint`, errors.extension && `${ids.extension}-error`)}
            />
          </TextField>
        )}

        {hasSwitches(role) && manageable && (
          <AccessFields
            value={access}
            onChange={(next) => {
              setTouchedSwitches(true);
              setAccess(next);
            }}
            organisationDepartments={organisationDepartments}
            showEmptyError={triedSave}
          />
        )}

        {invitesOffered && (
          <FieldSet className="gap-2">
            <FieldLegend variant="label">How they get in</FieldLegend>
            {(
              [
                ["invite", "Email an invite", "They follow the emailed link to join, and choose a password if they're new."],
                ["password", "Set a password", "For someone new: you choose it now and share it with them securely."],
              ] as const
            ).map(([value, title, detail]) => (
              <label
                key={value}
                className="flex cursor-pointer items-start gap-3 rounded-lg border px-3 py-2.5 has-checked:border-primary has-checked:bg-primary/[0.04]"
              >
                <input
                  type="radio"
                  name={`${id}-method`}
                  value={value}
                  checked={method === value}
                  onChange={() => setChosen(value)}
                  aria-labelledby={`${id}-method-${value}`}
                  aria-describedby={`${id}-method-${value}-detail`}
                  className="mt-0.5 size-4 shrink-0 accent-primary"
                />
                <span className="grid gap-0.5">
                  <span id={`${id}-method-${value}`} className="text-sm font-medium">
                    {title}
                  </span>
                  <span id={`${id}-method-${value}-detail`} className="text-xs text-muted-foreground">
                    {detail}
                  </span>
                </span>
              </label>
            ))}
          </FieldSet>
        )}

        {role && <WhatTheyCanDo caps={role.caps} fullAccess={role.full_access} access={access} />}

        {editAccount && !inviting && (
          <TextField
            id={ids.password}
            label={editing ? "New password" : "Password"}
            error={errors.password}
            hint={editing ? "Leave blank to keep the current password." : undefined}
          >
            <PasswordInput
              id={ids.password}
              ref={(el) => {
                fieldRefs.current.password = el;
              }}
              autoComplete="new-password"
              value={password}
              onChange={(e) => setPassword(e.target.value)}
              aria-invalid={!!errors.password}
              aria-describedby={describe(
                editing && `${ids.password}-hint`,
                (!editing || password) && `${ids.password}-rules`,
                errors.password && `${ids.password}-error`,
              )}
            />
            {(!editing || password.length > 0) && (
              <PasswordChecklist id={`${ids.password}-rules`} value={password} invalid={!!errors.password} />
            )}
          </TextField>
        )}

        {member?.can_edit_account && member.two_step_enabled && (
          <TwoStepReset tenantId={tenantId} member={member} onError={(e) => setFormError(errorMessage(e))} />
        )}
      </FieldGroup>

      <DialogFooter>
        <DialogClose asChild>
          <Button type="button" variant="outline">
            Cancel
          </Button>
        </DialogClose>
        <Button type="submit" disabled={save.isPending}>
          {save.isPending && <Spinner data-icon="inline-start" aria-hidden="true" />}
          {editing ? "Save" : inviting ? "Send invite" : "Add"}
        </Button>
      </DialogFooter>
    </form>
  );
}

/** Turns their two-step sign-in off (a lost phone) and signs them out everywhere. Happens at once, so it asks first. */
function TwoStepReset({ tenantId, member, onError }: { tenantId: number; member: Member; onError: (error: unknown) => void }) {
  const queryClient = useQueryClient();
  const confirm = useConfirm();
  const statusId = useId();
  const [on, setOn] = useState(true);
  const reset = useMutation({
    mutationFn: () => membersApi.resetTwoStep(tenantId, member.user_id),
    meta: { handlesErrors: true },
    onSuccess: () => {
      setOn(false);
      toast.success(`Two-step sign-in reset for ${member.full_name}.`);
      void queryClient.invalidateQueries({ queryKey: memberKeys.all(tenantId) });
    },
    onError,
  });
  const onReset = async () => {
    const ok = await confirm({
      title: `Reset two-step sign-in for ${member.full_name}?`,
      description: "Use this if they lost their phone and recovery codes. They'll be signed out everywhere.",
      confirmLabel: "Reset",
      destructive: true,
    });
    if (ok) reset.mutate();
  };
  return (
    <div className="flex min-h-8 items-center justify-between gap-3 border-t pt-4">
      <p id={statusId} className="text-sm">{`Two-step sign-in: ${on ? "On" : "Off"}`}</p>
      {on && (
        <Button type="button" variant="outline" size="sm" aria-describedby={statusId} disabled={reset.isPending} onClick={() => void onReset()}>
          {reset.isPending && <Spinner data-icon="inline-start" aria-hidden="true" />}
          Reset
        </Button>
      )}
    </div>
  );
}
