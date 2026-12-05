// Settings → Platform → Calendar apps (super admins): the Google and Microsoft 365 apps organisations connect their
// calendars through. Secrets are write-only: the page only knows whether one is saved.
import { zodResolver } from "@hookform/resolvers/zod";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { CopyIcon } from "lucide-react";
import { useCallback, useEffect, useState, type ReactNode } from "react";
import { useForm } from "react-hook-form";
import { toast } from "sonner";
import { z } from "zod";
import { useConfirm } from "@/components/common/confirm";
import { PageHeader } from "@/components/common/PageHeader";
import { PasswordInput } from "@/components/common/PasswordInput";
import { Section } from "@/components/common/Section";
import { ErrorState, FormError } from "@/components/common/states";
import { Button } from "@/components/ui/button";
import { Checkbox } from "@/components/ui/checkbox";
import { Field, FieldDescription, FieldError, FieldGroup, FieldLabel } from "@/components/ui/field";
import { Input } from "@/components/ui/input";
import { Skeleton } from "@/components/ui/skeleton";
import { Spinner } from "@/components/ui/spinner";
import {
  appointmentApi,
  appointmentKeys,
  calendarAppsQuery,
  platformDefaultsQuery,
  type CalendarApps,
  type CalendarAppsUpdate,
  type CalendarProvider,
} from "@/features/appointments/api";
import { applyFieldErrors } from "@/features/users/form-errors";
import { useUnsavedChangesGuard } from "@/hooks/use-unsaved-changes";
import { ApiError, errorMessage } from "@/lib/errors";
import { PAGE_COLUMN } from "@/components/common/layout";
import { FieldRow } from "@/components/common/FieldRow";

export function CalendarAppsPage() {
  const apps = useQuery(calendarAppsQuery());
  // One guard for both forms: a router has room for one blocker.
  const [dirty, setDirty] = useState<Record<CalendarProvider, boolean>>({ google: false, microsoft: false });
  useUnsavedChangesGuard(dirty.google || dirty.microsoft);
  const onDirty = useCallback((provider: CalendarProvider, value: boolean) => setDirty((d) => (d[provider] === value ? d : { ...d, [provider]: value })), []);
  return (
    <div className={`${PAGE_COLUMN} space-y-6`}>
      <PageHeader
        title="Calendar apps"
        description="Set up Google and Microsoft 365 once here, and every organisation can connect its calendars for booking appointments."
      />
      {apps.isError ? (
        <ErrorState error={apps.error} title="Couldn't load the calendar apps" onRetry={() => void apps.refetch()} />
      ) : apps.isPending ? (
        <Skeleton className="h-96" aria-hidden="true" />
      ) : (
        <>
          <NewOrganisations />
          <RedirectUri uri={apps.data.redirect_uri} />
          <ProviderForm provider="google" apps={apps.data} onDirty={onDirty} />
          <ProviderForm provider="microsoft" apps={apps.data} onDirty={onDirty} />
        </>
      )}
    </div>
  );
}

/** What a new organisation starts with. Saves as soon as it's ticked; organisations that exist keep their own. */
function NewOrganisations() {
  const queryClient = useQueryClient();
  const defaults = useQuery(platformDefaultsQuery());
  const save = useMutation({
    mutationFn: (appointments_enabled: boolean) => appointmentApi.savePlatformDefaults({ appointments_enabled }),
    meta: { handlesErrors: true },
    onSuccess: (updated) => {
      queryClient.setQueryData(appointmentKeys.platformDefaults, updated);
      toast.success(updated.appointments_enabled ? "New organisations will get Appointments" : "New organisations won't get Appointments");
    },
    onError: (error) => toast.error(errorMessage(error)),
  });
  return (
    <Section
      id="new-organisations"
      title="New organisations"
      description="What an organisation gets when it's created. Ones that exist keep their own setting, under Settings → Phone system → Organisation."
    >
      {defaults.isError ? (
        <ErrorState error={defaults.error} title="Couldn't load this setting" onRetry={() => void defaults.refetch()} />
      ) : defaults.isPending ? (
        <Skeleton className="h-10" aria-hidden="true" />
      ) : (
        <Field orientation="horizontal">
          <Checkbox
            id="new-orgs-appointments"
            checked={defaults.data.appointments_enabled}
            aria-disabled={save.isPending || undefined}
            aria-describedby="new-orgs-appointments-description"
            onCheckedChange={(checked) => {
              // Not disabled while saving: that would drop keyboard focus to the page (WCAG 2.4.3).
              if (!save.isPending) save.mutate(checked === true);
            }}
          />
          <div className="grid gap-0.5">
            <FieldLabel htmlFor="new-orgs-appointments">New organisations get Appointments</FieldLabel>
            <FieldDescription id="new-orgs-appointments-description">
              Off, an operator turns it on for each organisation that should have it.
            </FieldDescription>
          </div>
        </Field>
      )}
    </Section>
  );
}

function RedirectUri({ uri }: { uri: string }) {
  const [announcement, setAnnouncement] = useState("");
  const copy = async () => {
    try {
      if (!navigator.clipboard) throw new Error("Clipboard unavailable");
      await navigator.clipboard.writeText(uri);
      toast.success("Redirect URI copied");
      setAnnouncement("Redirect URI copied");
    } catch {
      toast.error("Couldn't copy it. Select it and copy it yourself.");
      setAnnouncement("Couldn't copy the redirect URI.");
    }
  };
  return (
    <Section
      id="redirect-uri"
      title="Redirect URI"
      description="Add this address to both apps, exactly as it is."
      info="Google and Microsoft send people back to it after they sign in."
    >
      <div className="flex flex-wrap gap-2">
        <label htmlFor="calendar-redirect-uri" className="sr-only">
          Redirect URI
        </label>
        <Input id="calendar-redirect-uri" readOnly value={uri} className="min-w-0 flex-1 font-mono" onFocus={(e) => e.target.select()} />
        <Button type="button" variant="outline" onClick={() => void copy()}>
          <CopyIcon data-icon="inline-start" aria-hidden="true" />
          Copy
        </Button>
        <span role="status" className="sr-only">
          {announcement}
        </span>
      </div>
    </Section>
  );
}

const schema = z.object({
  client_id: z.string().trim().min(1, "Enter the client ID.").max(200, "That's too long for a client ID."),
  client_secret: z.string().trim().max(500, "That's too long for a client secret."),
  tenant: z
    .string()
    .trim()
    .regex(/^[A-Za-z0-9.-]{1,100}$/, "Use “common”, “organizations”, or your directory (tenant) ID."),
});
type Values = z.infer<typeof schema>;

const COPY: Record<CalendarProvider, { title: string; id: string; idLabel: string; help: ReactNode }> = {
  google: {
    title: "Google Calendar",
    id: "calendar-google",
    idLabel: "Client ID",
    help: (
      <ol className="list-decimal space-y-1 pl-5">
        <li>In the Google Cloud console, create a project (or choose one).</li>
        <li>Enable the Google Calendar API.</li>
        <li>Set up the OAuth consent screen, with the scopes calendar.events and calendar.readonly.</li>
        <li>Under Credentials, create an OAuth client ID of type &ldquo;Web application&rdquo;.</li>
        <li>Add the redirect URI above, then copy the client ID and secret here.</li>
      </ol>
    ),
  },
  microsoft: {
    title: "Microsoft 365 (Outlook)",
    id: "calendar-microsoft",
    idLabel: "Application (client) ID",
    help: (
      <ol className="list-decimal space-y-1 pl-5">
        <li>In the Microsoft Entra admin center, open App registrations → New registration.</li>
        <li>Choose the Web platform and add the redirect URI above.</li>
        <li>Under Certificates &amp; secrets, add a new client secret and copy its value.</li>
        <li>
          Under API permissions, add the Microsoft Graph delegated permissions Calendars.ReadWrite and offline_access.
        </li>
        <li>Copy the application (client) ID and the secret here.</li>
      </ol>
    ),
  },
};

function toValues(provider: CalendarProvider, apps: CalendarApps): Values {
  return {
    client_id: apps[provider].client_id ?? "",
    client_secret: "",
    tenant: provider === "microsoft" ? apps.microsoft.tenant || "common" : "common",
  };
}

function ProviderForm({
  provider,
  apps,
  onDirty,
}: {
  provider: CalendarProvider;
  apps: CalendarApps;
  onDirty: (provider: CalendarProvider, dirty: boolean) => void;
}) {
  const queryClient = useQueryClient();
  const confirm = useConfirm();
  const copy = COPY[provider];
  const saved = apps[provider];
  const configured = Boolean(saved.client_id);
  const [formError, setFormError] = useState<string | null>(null);
  const form = useForm<Values>({ resolver: zodResolver(schema), mode: "onTouched", defaultValues: toValues(provider, apps) });
  const { errors, isDirty } = form.formState;
  useEffect(() => onDirty(provider, isDirty), [onDirty, provider, isDirty]);
  // Only this provider's own saved values reset it, so saving the other one keeps an edit here.
  const savedKey = JSON.stringify(toValues(provider, apps));
  useEffect(() => form.reset(JSON.parse(savedKey) as Values), [form, savedKey]);

  const save = useMutation({
    mutationFn: (body: CalendarAppsUpdate) => appointmentApi.saveCalendarApps(body),
    meta: { handlesErrors: true },
    onSuccess: (updated, body) => {
      queryClient.setQueryData(appointmentKeys.calendarApps, updated);
      form.reset(toValues(provider, updated));
      toast.success(body[provider]?.client_id ? `${copy.title} saved` : `${copy.title} removed`);
    },
    onError: (error) => {
      if (error instanceof ApiError && Object.keys(error.fieldErrors).length) {
        // The API names fields under the provider: "google.client_id".
        const own = Object.fromEntries(
          Object.entries(error.fieldErrors).map(([key, msg]) => [key.replace(`${provider}.`, ""), msg]),
        );
        setFormError(applyFieldErrors(form, own, ["client_id", "client_secret", "tenant"]));
        return;
      }
      setFormError(errorMessage(error));
    },
  });

  const onSubmit = form.handleSubmit((v) => {
    setFormError(null);
    if (!saved.has_secret && !v.client_secret) {
      form.setError("client_secret", { type: "required", message: "Enter the client secret." }, { shouldFocus: true });
      return;
    }
    const secret = v.client_secret || null;
    save.mutate(
      provider === "google"
        ? { google: { client_id: v.client_id, client_secret: secret } }
        : { microsoft: { client_id: v.client_id, client_secret: secret, tenant: v.tenant } },
    );
  });

  const onRemove = async () => {
    const ok = await confirm({
      title: `Remove ${copy.title}?`,
      description:
        "Organisations can't connect new calendars through it, and calendars already connected through it stop working until it's set up again.",
      confirmLabel: "Remove",
      destructive: true,
    });
    if (ok) {
      setFormError(null);
      save.mutate(provider === "google" ? { google: { client_id: "" } } : { microsoft: { client_id: "" } });
    }
  };

  const id = (field: string) => `${copy.id}-${field}`;
  const describe = (field: keyof Values, help = true) =>
    [help && id(`${field}-help`), errors[field] && id(`${field}-error`)].filter(Boolean).join(" ") || undefined;

  return (
    <form onSubmit={(e) => void onSubmit(e)} noValidate aria-label={copy.title}>
      <Section
        id={copy.id}
        title={copy.title}
        description={configured ? "Set up: organisations can connect calendars." : "Not set up yet."}
        // The setup steps are what you need while setting it up; once it is, they wait behind the "?".
        info={configured ? copy.help : undefined}
      >
        <div className="space-y-6">
          {!configured && <div className="text-sm text-muted-foreground">{copy.help}</div>}
          <FormError message={formError} />
          <FieldGroup className="grid gap-4">
            <FieldRow>
            <Field data-invalid={!!errors.client_id}>
              <FieldLabel htmlFor={id("client_id")}>{copy.idLabel}</FieldLabel>
              <Input
                id={id("client_id")}
                autoComplete="off"
                spellCheck={false}
                className="font-mono"
                aria-invalid={!!errors.client_id}
                aria-describedby={describe("client_id", false)}
                {...form.register("client_id")}
              />
              <FieldError id={id("client_id-error")}>{errors.client_id?.message}</FieldError>
            </Field>
            <Field data-invalid={!!errors.client_secret}>
              <FieldLabel htmlFor={id("client_secret")}>Client secret</FieldLabel>
              <div>
                <PasswordInput
                  id={id("client_secret")}
                  autoComplete="off"
                  toggleLabel="client secret"
                  className="font-mono"
                  placeholder={saved.has_secret ? "Saved" : undefined}
                  aria-invalid={!!errors.client_secret}
                  aria-describedby={describe("client_secret")}
                  {...form.register("client_secret")}
                />
              </div>
              <FieldDescription id={id("client_secret-help")}>
                {saved.has_secret ? "Saved. Leave it blank to keep it." : "Stored encrypted; never shown again."}
              </FieldDescription>
              <FieldError id={id("client_secret-error")}>{errors.client_secret?.message}</FieldError>
            </Field>
            </FieldRow>
            {provider === "microsoft" && (
              <Field data-invalid={!!errors.tenant}>
                <FieldLabel htmlFor={id("tenant")}>Directory (tenant) ID</FieldLabel>
                <Input
                  id={id("tenant")}
                  autoComplete="off"
                  spellCheck={false}
                  className="max-w-md font-mono"
                  aria-invalid={!!errors.tenant}
                  aria-describedby={describe("tenant")}
                  {...form.register("tenant")}
                />
                <FieldDescription id={id("tenant-help")}>
                  &ldquo;common&rdquo; lets any Microsoft 365 or Outlook account connect. Your directory ID keeps it to
                  your own organisation&apos;s accounts.
                </FieldDescription>
                <FieldError id={id("tenant-error")}>{errors.tenant?.message}</FieldError>
              </Field>
            )}
          </FieldGroup>
          <div className="flex flex-wrap gap-2">
            <Button type="submit" disabled={!isDirty || save.isPending}>
              {save.isPending && <Spinner data-icon="inline-start" aria-hidden="true" />}
              {save.isPending ? "Saving…" : "Save"}
            </Button>
            <Button
              type="button"
              variant="outline"
              disabled={!isDirty || save.isPending}
              onClick={() => {
                setFormError(null);
                form.reset(toValues(provider, apps));
              }}
            >
              Cancel
            </Button>
            {configured && (
              <Button type="button" variant="ghost" className="ml-auto text-destructive" disabled={save.isPending} onClick={() => void onRemove()}>
                Remove
              </Button>
            )}
          </div>
        </div>
      </Section>
    </form>
  );
}
