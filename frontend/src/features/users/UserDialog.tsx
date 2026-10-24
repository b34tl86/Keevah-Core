import { zodResolver } from "@hookform/resolvers/zod";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { CheckIcon, CircleIcon, EyeIcon, EyeOffIcon, XIcon } from "lucide-react";
import { useId, useMemo, useState } from "react";
import { Controller, useForm, useWatch } from "react-hook-form";
import { toast } from "sonner";
import { z } from "zod";
import { cn } from "cn";
import { useUser } from "@/auth/auth";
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
import { Field, FieldDescription, FieldError, FieldGroup, FieldLabel } from "@/components/ui/field";
import { Input } from "@/components/ui/input";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { Spinner } from "@/components/ui/spinner";
import { tenantsQuery } from "@/features/tenants/api";
import { ApiError, errorMessage } from "@/lib/errors";
import { ALL_ROLES, SUPER_ADMIN_ONLY, isSuper } from "@/lib/roles";
import { ROLES } from "@/lib/status";
import type { Role, User, UserCreate, UserUpdate } from "@/types/api";
import { userApi, userKeys } from "./api";
import { applyFieldErrors, charCount } from "./form-errors";
import { PASSWORD_RULES, passwordError } from "./password";

const ROLE_VALUES = ["super_admin", "admin", "viewer"] as const satisfies readonly Role[];
const TENANT_ROLES: readonly Role[] = ["admin", "viewer"];
/** DOM order, so the first server error focused is the first one on screen. */
const FIELD_ORDER = ["full_name", "email", "role", "tenant_id", "password"] as const;

/** Mirrors backend/schemas/user.py (UserCreate / UserUpdate) and the role/tenant rules in routers/users.py. */
function userSchema({ editing, roles, tenantRequired }: { editing: boolean; roles: readonly Role[]; tenantRequired: boolean }) {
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
      role: z.enum(ROLE_VALUES).refine((role) => roles.includes(role), "Choose one of the listed roles."),
      tenant_id: z.string(),
      password: z.string().superRefine((value, ctx) => {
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
    role: `${id}-role`,
    tenant: `${id}-tenant`,
    password: `${id}-password`,
  };
  const [formError, setFormError] = useState<string | null>(null);
  const [showPassword, setShowPassword] = useState(false);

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
  const schema = useMemo(() => userSchema({ editing, roles, tenantRequired }), [editing, roles, tenantRequired]);

  const form = useForm<UserFormInput, unknown, UserFormValues>({
    resolver: zodResolver(schema),
    mode: "onTouched",
    defaultValues: {
      full_name: user?.full_name ?? "",
      email: user?.email ?? "",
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
      user ? userApi.update(user.id, toUpdateBody(values)) : userApi.create(toCreateBody(values, tenantRequired)),
    meta: { handlesErrors: true },
    onSuccess: () => {
      toast.success(editing ? "Changes saved" : "User added");
      void queryClient.invalidateQueries({ queryKey: userKeys.all });
      onDone();
    },
    onError: (error) => {
      if (error instanceof ApiError && error.status === 409 && !editing) {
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

  return (
    <form onSubmit={onSubmit} noValidate className="grid gap-4">
      <DialogHeader>
        <DialogTitle>{user ? `Edit ${user.full_name}` : "Add user"}</DialogTitle>
        <DialogDescription>
          {user
            ? "Update their name, role or password."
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
            readOnly={editing}
            className="read-only:bg-muted/50"
            aria-invalid={!!errors.email}
            aria-describedby={describe(editing && `${ids.email}-hint`, errors.email && `${ids.email}-error`)}
            {...form.register("email")}
          />
          {editing && <FieldDescription id={`${ids.email}-hint`}>Email addresses can't be changed.</FieldDescription>}
          <FieldError id={`${ids.email}-error`}>{errors.email?.message}</FieldError>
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

        <Field data-invalid={!!errors.password}>
          <FieldLabel htmlFor={ids.password}>{editing ? "New password" : "Password"}</FieldLabel>
          <div className="relative">
            <Input
              id={ids.password}
              type={showPassword ? "text" : "password"}
              autoComplete="new-password"
              spellCheck={false}
              className="pr-10"
              aria-invalid={!!errors.password}
              aria-describedby={describe(
                editing && `${ids.password}-hint`,
                showRules && `${ids.password}-rules`,
                errors.password && `${ids.password}-error`,
              )}
              {...form.register("password")}
            />
            <Button
              type="button"
              variant="ghost"
              size="icon-sm"
              className="absolute top-1/2 right-1 -translate-y-1/2"
              aria-label={showPassword ? "Hide password" : "Show password"}
              aria-pressed={showPassword}
              onClick={() => setShowPassword((s) => !s)}
            >
              {showPassword ? <EyeOffIcon aria-hidden="true" /> : <EyeIcon aria-hidden="true" />}
            </Button>
          </div>
          {editing && (
            <FieldDescription id={`${ids.password}-hint`}>Leave blank to keep the current password.</FieldDescription>
          )}
          {showRules && <PasswordChecklist id={`${ids.password}-rules`} value={password} invalid={!!errors.password} />}
          <FieldError id={`${ids.password}-error`}>{errors.password?.message}</FieldError>
        </Field>
      </FieldGroup>

      <DialogFooter>
        <DialogClose asChild>
          <Button type="button" variant="outline">
            Cancel
          </Button>
        </DialogClose>
        <Button type="submit" disabled={mutation.isPending}>
          {mutation.isPending && <Spinner data-icon="inline-start" aria-hidden="true" />}
          {mutation.isPending ? "Saving…" : editing ? "Save changes" : "Add user"}
        </Button>
      </DialogFooter>
    </form>
  );
}

/** Live password rules. Met/unmet is stated in text and by icon shape, not only by colour. */
export function PasswordChecklist({ id, value, invalid }: { id: string; value: string; invalid: boolean }) {
  return (
    <ul id={id} aria-label="Password requirements" className="grid gap-1 text-sm sm:grid-cols-2">
      {PASSWORD_RULES.map((rule) => {
        const met = rule.test(value);
        const failed = !met && invalid;
        const Icon = met ? CheckIcon : failed ? XIcon : CircleIcon;
        return (
          <li
            key={rule.key}
            data-met={met}
            className={cn(
              "flex items-center gap-2",
              met ? "text-foreground" : failed ? "text-destructive" : "text-muted-foreground",
            )}
          >
            <Icon aria-hidden="true" className={cn("size-4 shrink-0", met && "text-primary", !met && !failed && "size-3.5")} />
            <span>
              {rule.label}
              <span className="sr-only">{met ? " (met)" : " (not met)"}</span>
            </span>
          </li>
        );
      })}
    </ul>
  );
}

function toCreateBody(values: UserFormValues, withTenant: boolean): UserCreate {
  const body: UserCreate = {
    email: values.email,
    password: values.password,
    full_name: values.full_name,
    role: values.role,
  };
  if (withTenant && values.role !== "super_admin") body.tenant_id = Number(values.tenant_id);
  return body;
}

function toUpdateBody(values: UserFormValues): UserUpdate {
  const body: UserUpdate = { full_name: values.full_name, role: values.role };
  if (values.password) body.password = values.password;
  return body;
}
