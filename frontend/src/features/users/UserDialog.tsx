import { zodResolver } from "@hookform/resolvers/zod";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useId, useMemo, useRef, useState } from "react";
import { Controller, useForm, useWatch } from "react-hook-form";
import { toast } from "sonner";
import { z } from "zod";
import { useUser } from "@/auth/auth";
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
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { Spinner } from "@/components/ui/spinner";
import { signInOptionsQuery } from "@/features/login/api";
import { tenantsQuery } from "@/features/tenants/api";
import { ApiError, errorMessage, isStatus } from "@/lib/errors";
import { normalisePhone, PHONE_HINT, phoneField, phoneForField } from "@/lib/phone";
import { ALL_ROLES, SUPER_ADMIN_ONLY, isSuper } from "@/lib/roles";
import { ROLES } from "@/lib/status";
import type { Role, User, UserCreate, UserUpdate } from "@/types/api";
import { userApi, userKeys } from "./api";
import { applyFieldErrors, charCount } from "./form-errors";
import { passwordError } from "./password";

const ROLE_VALUES = ["super_admin", "admin", "viewer"] as const satisfies readonly Role[];
const TENANT_ROLES: readonly Role[] = ["admin", "viewer"];
/** DOM order, so the first server error focused is the first one on screen. */
const FIELD_ORDER = ["full_name", "email", "phone", "role", "tenant_id", "password"] as const;

/** How a new person gets in: an emailed link to choose their own password, or one set for them now. */
type Method = "invite" | "password";

/** Mirrors backend/schemas/user.py (UserCreate / UserUpdate) and the role/tenant rules in routers/users.py. */
function userSchema({
  editing,
  inviting,
  roles,
  tenantRequired,
}: {
  editing: boolean;
  /** An invite carries no password: they choose it from the link. */
  inviting: boolean;
  roles: readonly Role[];
  tenantRequired: boolean;
}) {
  return z
    .object({
      full_name: z
        .string()
        .trim()
        .min(1, "Enter their full name.")
        .refine((v) => charCount(v) <= 200, "Use 200 characters or fewer."),
      email: z
        .string()
        .trim()
        .min(1, "Enter their work email.")
        .max(254, "Use 254 characters or fewer.")
        .email("Enter a valid email address."),
      phone: phoneField,
      role: z.enum(ROLE_VALUES).refine((role) => roles.includes(role), "Choose one of the listed roles."),
      tenant_id: z.string(),
      password: z.string().superRefine((value, ctx) => {
        if (inviting) return;
        if (!value) {
          if (!editing) ctx.addIssue({ code: "custom", message: "Set a password for them." });
          return;
        }
        const problem = passwordError(value);
        if (problem) ctx.addIssue({ code: "custom", message: problem });
      }),
    })
    .refine((v) => !(tenantRequired && v.role !== "super_admin" && !v.tenant_id), {
      message: "Choose an organisation.",
      path: ["tenant_id"],
      when: () => true,
    });
}
type UserFormInput = z.input<ReturnType<typeof userSchema>>;
type UserFormValues = z.output<ReturnType<typeof userSchema>>;

/**
 * Add a user (`user` null) or edit one. The form is mounted inside DialogContent, so it starts
 * fresh every time the dialog opens; the key resets it when the target changes.
 */
/** The server's email-clash detail, with or without its full stop. */
function isEmailClash(detail: string) {
  return detail.trim().replace(/\.$/, "").toLowerCase() === "a user with this email already exists";
}

export function UserDialog({
  open,
  onOpenChange,
  user,
  defaultTenantId = null,
  onCloseAutoFocus,
}: {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  user: User | null;
  /** A new user's organisation when the list is already showing one. */
  defaultTenantId?: number | null;
  onCloseAutoFocus?: (event: Event) => void;
}) {
  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="max-h-[calc(100dvh-2rem)] overflow-y-auto sm:max-w-md" onCloseAutoFocus={onCloseAutoFocus}>
        <UserForm key={user?.id ?? "new"} user={user} defaultTenantId={defaultTenantId} onDone={() => onOpenChange(false)} />
      </DialogContent>
    </Dialog>
  );
}

function UserForm({ user, defaultTenantId, onDone }: { user: User | null; defaultTenantId: number | null; onDone: () => void }) {
  const me = useUser();
  const superActor = isSuper(me.role);
  const editing = user !== null;
  const queryClient = useQueryClient();
  const id = useId();
  const ids = {
    name: `${id}-name`,
    email: `${id}-email`,
    phone: `${id}-phone`,
    role: `${id}-role`,
    tenant: `${id}-tenant`,
    password: `${id}-password`,
  };
  const [formError, setFormError] = useState<string | null>(null);

  // Super admins have no organisation and everyone else needs one, so an existing user can't
  // cross that line (the API answers 422). Only a super admin may grant super admin.
  const roles: readonly Role[] = user
    ? user.tenant_id === null
      ? SUPER_ADMIN_ONLY
      : TENANT_ROLES
    : superActor
      ? ALL_ROLES
      : TENANT_ROLES;
  const roleLocked = roles.length === 1;
  const tenantRequired = superActor && !editing;

  // Invite by email is the default once the email server and the public address are set (UsersPage has
  // already asked); otherwise a password is set, as before.
  const options = useQuery({ ...signInOptionsQuery(), enabled: !editing });
  const invitesOffered = !editing && options.data?.invites === true;
  const [chosen, setChosen] = useState<Method | null>(null);
  const method: Method = invitesOffered ? (chosen ?? "invite") : "password";
  const inviting = method === "invite";

  const schema = useMemo(
    () => userSchema({ editing, inviting, roles, tenantRequired }),
    [editing, inviting, roles, tenantRequired],
  );

  const form = useForm<UserFormInput, unknown, UserFormValues>({
    resolver: zodResolver(schema),
    mode: "onTouched",
    defaultValues: {
      full_name: user?.full_name ?? "",
      email: user?.email ?? "",
      phone: phoneForField(user?.phone),
      role: user?.role ?? "viewer",
      tenant_id: defaultTenantId ? String(defaultTenantId) : "",
      password: "",
    },
  });
  const { errors } = form.formState;
  const role = useWatch({ control: form.control, name: "role" });
  const password = useWatch({ control: form.control, name: "password" });
  const showTenant = tenantRequired && role !== "super_admin";

  const tenants = useQuery({ ...tenantsQuery(), enabled: tenantRequired });
  const activeTenants = (tenants.data ?? []).filter((t) => t.is_active);

  const mutation = useMutation({
    mutationFn: (values: UserFormValues) =>
      user
        ? userApi.update(user.id, toUpdateBody(values, user))
        : userApi.create(toCreateBody(values, tenantRequired, inviting)),
    meta: { handlesErrors: true },
    onSuccess: (_user, values) => {
      toast.success(editing ? "Changes saved" : inviting ? `Invite on its way to ${values.email}.` : "User added");
      void queryClient.invalidateQueries({ queryKey: userKeys.all });
      onDone();
    },
    onError: (error) => {
      // Invites stopped working (the email server or the public address went away): say so, and ask again, so
      // only "set a password" is offered.
      if (inviting && isStatus(error, 503)) {
        setFormError(errorMessage(error));
        void queryClient.invalidateQueries({ queryKey: signInOptionsQuery().queryKey });
        return;
      }
      // A 409 is an email address someone else already signs in with, or (editing) a change that would leave the
      // organisation with no Owner. Only the first belongs on the email field; the rest shows the server's words.
      if (error instanceof ApiError && error.status === 409 && isEmailClash(error.message)) {
        form.setError("email", { type: "server", message: "A user with this email address already exists." });
        form.setFocus("email");
        return;
      }
      if (error instanceof ApiError && Object.keys(error.fieldErrors).length) {
        const tenantOnScreen = tenantRequired && form.getValues("role") !== "super_admin";
        const onScreen = FIELD_ORDER.filter((name) => name !== "tenant_id" || tenantOnScreen);
        setFormError(applyFieldErrors(form, error.fieldErrors, onScreen));
        return;
      }
      setFormError(errorMessage(error));
    },
  });

  const onSubmit = form.handleSubmit((values) => {
    setFormError(null);
    mutation.mutate(values);
  });

  const describe = (...parts: Array<string | false | undefined>) => parts.filter(Boolean).join(" ") || undefined;
  const showRules = !editing || password.length > 0;
  const pendingInvite = !!user?.invite_status;

  return (
    <form onSubmit={onSubmit} noValidate className="grid gap-4">
      <DialogHeader>
        <DialogTitle>{user ? `Edit ${user.full_name}` : "Add user"}</DialogTitle>
        <DialogDescription>
          {user
            ? "Update their name, email, phone, role or password."
            : inviting
              ? "We'll email them a link to choose their own password. It works once, for 72 hours."
              : "They can sign in as soon as you save. Share the password with them securely."}
        </DialogDescription>
      </DialogHeader>

      <FormError message={formError} />

      <FieldGroup>
        <Field data-invalid={!!errors.full_name}>
          <FieldLabel htmlFor={ids.name}>Full name</FieldLabel>
          <Input
            id={ids.name}
            autoComplete="off"
            aria-invalid={!!errors.full_name}
            aria-describedby={describe(errors.full_name && `${ids.name}-error`)}
            {...form.register("full_name")}
          />
          <FieldError id={`${ids.name}-error`}>{errors.full_name?.message}</FieldError>
        </Field>

        <Field data-invalid={!!errors.email}>
          <FieldLabel htmlFor={ids.email}>Work email</FieldLabel>
          <Input
            id={ids.email}
            type="email"
            autoComplete="off"
            spellCheck={false}
            aria-invalid={!!errors.email}
            aria-describedby={describe(editing && `${ids.email}-hint`, errors.email && `${ids.email}-error`)}
            {...form.register("email")}
          />
          {editing && (
            <FieldDescription id={`${ids.email}-hint`}>
              Changing it signs them out everywhere: it's how they sign in.
            </FieldDescription>
          )}
          <FieldError id={`${ids.email}-error`}>{errors.email?.message}</FieldError>
        </Field>

        <Field data-invalid={!!errors.phone}>
          <FieldLabel htmlFor={ids.phone}>
            Phone <span className="font-normal text-muted-foreground">(optional)</span>
          </FieldLabel>
          <Input
            id={ids.phone}
            type="tel"
            autoComplete="off"
            spellCheck={false}
            aria-invalid={!!errors.phone}
            aria-describedby={describe(`${ids.phone}-hint`, errors.phone && `${ids.phone}-error`)}
            {...form.register("phone")}
          />
          <FieldDescription id={`${ids.phone}-hint`}>{PHONE_HINT}</FieldDescription>
          <FieldError id={`${ids.phone}-error`}>{errors.phone?.message}</FieldError>
        </Field>

        <Controller
          control={form.control}
          name="role"
          render={({ field, fieldState }) => (
            <Field data-invalid={fieldState.invalid}>
              <FieldLabel htmlFor={ids.role}>Role</FieldLabel>
              <Select
                name={field.name}
                value={field.value}
                onValueChange={field.onChange}
                onOpenChange={(isOpen) => !isOpen && field.onBlur()}
                disabled={roleLocked}
              >
                <SelectTrigger
                  id={ids.role}
                  ref={field.ref}
                  className="w-full"
                  aria-invalid={fieldState.invalid}
                  aria-describedby={describe(roleLocked && `${ids.role}-hint`, fieldState.invalid && `${ids.role}-error`)}
                >
                  <SelectValue placeholder="Choose a role">{ROLES[field.value]?.label}</SelectValue>
                </SelectTrigger>
                <SelectContent>
                  {roles.map((r) => (
                    <SelectItem key={r} value={r} className="py-1.5">
                      <span className="flex flex-col gap-0.5">
                        <span className="font-medium">{ROLES[r].label}</span>
                        <span className="text-xs text-muted-foreground">{ROLES[r].description}</span>
                      </span>
                    </SelectItem>
                  ))}
                </SelectContent>
              </Select>
              {roleLocked ? (
                <FieldDescription id={`${ids.role}-hint`}>
                  Super admins don't belong to an organisation, so their role can't be changed.
                </FieldDescription>
              ) : (
                <FieldDescription>{ROLES[field.value]?.description}.</FieldDescription>
              )}
              <FieldError id={`${ids.role}-error`}>{fieldState.error?.message}</FieldError>
            </Field>
          )}
        />

        {showTenant && (
          <Controller
            control={form.control}
            name="tenant_id"
            render={({ field, fieldState }) => (
              <Field data-invalid={fieldState.invalid}>
                <FieldLabel htmlFor={ids.tenant}>Organisation</FieldLabel>
                <Select
                  name={field.name}
                  value={field.value}
                  onValueChange={field.onChange}
                  onOpenChange={(isOpen) => !isOpen && field.onBlur()}
                  disabled={tenants.isPending}
                >
                  <SelectTrigger
                    id={ids.tenant}
                    ref={field.ref}
                    className="w-full"
                    aria-invalid={fieldState.invalid}
                    aria-describedby={describe(
                      (tenants.isError || (tenants.isSuccess && !activeTenants.length)) && `${ids.tenant}-hint`,
                      fieldState.invalid && `${ids.tenant}-error`,
                    )}
                  >
                    <SelectValue placeholder={tenants.isPending ? "Loading organisations…" : "Choose an organisation"} />
                  </SelectTrigger>
                  <SelectContent>
                    {activeTenants.map((t) => (
                      <SelectItem key={t.id} value={String(t.id)}>
                        {t.name}
                      </SelectItem>
                    ))}
                  </SelectContent>
                </Select>
                {tenants.isError ? (
                  <FieldDescription id={`${ids.tenant}-hint`}>
                    Couldn't load organisations. Close this dialog and try again.
                  </FieldDescription>
                ) : tenants.isSuccess && !activeTenants.length ? (
                  <FieldDescription id={`${ids.tenant}-hint`}>
                    There are no active organisations yet. Create one first.
                  </FieldDescription>
                ) : null}
                <FieldError id={`${ids.tenant}-error`}>{fieldState.error?.message}</FieldError>
              </Field>
            )}
          />
        )}

        {invitesOffered && (
          <FieldSet className="gap-2">
            <FieldLegend variant="label">How they get in</FieldLegend>
            {(
              [
                ["invite", "Invite by email", "They choose their own password from the emailed link."],
                ["password", "Set a password", "You choose it now and share it with them securely."],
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

        {!inviting && (
          <Field data-invalid={!!errors.password}>
            <FieldLabel htmlFor={ids.password}>{editing ? "New password" : "Password"}</FieldLabel>
            <PasswordInput
              id={ids.password}
              autoComplete="new-password"
              aria-invalid={!!errors.password}
              aria-describedby={describe(
                editing && `${ids.password}-hint`,
                showRules && `${ids.password}-rules`,
                errors.password && `${ids.password}-error`,
              )}
              {...form.register("password")}
            />
            {editing && (
              <FieldDescription id={`${ids.password}-hint`}>
                {pendingInvite
                  ? "Leave blank to keep their invite. Setting a password cancels it."
                  : "Leave blank to keep the current password."}
              </FieldDescription>
            )}
            {showRules && <PasswordChecklist id={`${ids.password}-rules`} value={password} invalid={!!errors.password} />}
            <FieldError id={`${ids.password}-error`}>{errors.password?.message}</FieldError>
          </Field>
        )}

        {user && (
          <TwoStepRow
            user={user}
            onError={(error) => setFormError(errorMessage(error))}
            onStart={() => setFormError(null)}
          />
        )}
      </FieldGroup>

      <DialogFooter>
        <DialogClose asChild>
          <Button type="button" variant="outline">
            Cancel
          </Button>
        </DialogClose>
        <Button type="submit" disabled={mutation.isPending}>
          {mutation.isPending && <Spinner data-icon="inline-start" aria-hidden="true" />}
          {mutation.isPending
            ? inviting
              ? "Sending…"
              : "Saving…"
            : editing
              ? "Save changes"
              : inviting
                ? "Send invite"
                : "Add user"}
        </Button>
      </DialogFooter>
    </form>
  );
}

/**
 * Their two-step sign-in, on or off, with a reset for someone who lost their phone and recovery codes.
 * The reset happens straight away (it isn't part of Save), so it asks first.
 */
function TwoStepRow({
  user,
  onStart,
  onError,
}: {
  user: User;
  onStart: () => void;
  onError: (error: unknown) => void;
}) {
  const queryClient = useQueryClient();
  const confirm = useConfirm();
  const statusId = useId();
  const status = useRef<HTMLParagraphElement>(null);
  const button = useRef<HTMLButtonElement>(null);
  // The dialog holds a snapshot of the user, so the row keeps its own copy of the setting.
  const [on, setOn] = useState(user.two_step_enabled);

  const reset = useMutation({
    mutationFn: () => userApi.resetTwoStep(user.id),
    meta: { handlesErrors: true },
    onSuccess: () => {
      setOn(false);
      toast.success(`Two-step sign-in reset for ${user.full_name}.`);
      void queryClient.invalidateQueries({ queryKey: userKeys.all });
      // The Reset button goes away; leave focus on the line that now says Off.
      setTimeout(() => status.current?.focus(), 0);
    },
    onError,
  });

  const onReset = async () => {
    if (reset.isPending) return;
    const ok = await confirm({
      title: `Reset two-step sign-in for ${user.full_name}?`,
      description:
        "Use this if they lost their phone and recovery codes. They'll be signed out everywhere, and set it up again at their next sign-in if it's required.",
      confirmLabel: "Reset",
      destructive: true,
    });
    // The confirm has no trigger of its own, so put focus back on Reset once it has closed.
    setTimeout(() => {
      if (button.current?.isConnected) button.current.focus();
    }, 0);
    if (!ok) return;
    onStart();
    reset.mutate();
  };

  return (
    <div className="flex min-h-8 items-center justify-between gap-3 border-t pt-4">
      <p id={statusId} ref={status} tabIndex={-1} className="text-sm outline-none">
        {`Two-step sign-in: ${on ? "On" : "Off"}`}
      </p>
      {on && (
        <Button
          ref={button}
          type="button"
          variant="outline"
          size="sm"
          // Not `disabled`, which would drop keyboard focus while it works.
          aria-disabled={reset.isPending}
          className="aria-disabled:opacity-50"
          aria-describedby={statusId}
          onClick={() => void onReset()}
        >
          {reset.isPending && <Spinner data-icon="inline-start" aria-hidden="true" />}
          {reset.isPending ? "Resetting…" : "Reset"}
        </Button>
      )}
    </div>
  );
}

function toCreateBody(values: UserFormValues, withTenant: boolean, inviting: boolean): UserCreate {
  const body: UserCreate = {
    email: values.email,
    full_name: values.full_name,
    role: values.role,
    phone: normalisePhone(values.phone) ?? null,
  };
  // Never both: an invite leaves the password out, and they choose it from the link.
  if (inviting) body.invite = true;
  else body.password = values.password;
  if (withTenant && values.role !== "super_admin") body.tenant_id = Number(values.tenant_id);
  return body;
}

function toUpdateBody(values: UserFormValues, user: User): UserUpdate {
  const body: UserUpdate = { full_name: values.full_name, role: values.role, phone: normalisePhone(values.phone) ?? null };
  // A new address signs them out everywhere, so only send it when it really changed (the API stores it lowercased).
  if (values.email.toLowerCase() !== user.email.toLowerCase()) body.email = values.email;
  if (values.password) body.password = values.password;
  return body;
}
